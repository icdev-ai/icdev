#!/usr/bin/env python3
# CUI // SP-CTI
"""Request-identity census: no caller identity is read from the request (R8).

R2/R2b/R2c/R2e/R2f/R15 made every recorded decider and author the VERIFIED user
(``authenticated_user_id()``). This is the guard that keeps it that way: an AST scan
of the modules that record identities, failing on any read of a caller-identity key
from the request, in any form the R2e pin missed --

* ``request`` under any alias (``from flask import request as rq``);
* values derived from it through any number of hops: plain, annotated and augmented
  assignments (``b: dict = request.get_json()``; ``c = b``);
* a request-derived value passed into a helper in the same module (the helper's
  parameter is then request-derived too);
* the key spelled as a constant OR held in a variable bound to one;
* ``.get`` / ``.setdefault`` / ``.pop`` / a subscript READ (writing the verified
  identity, ``data["actor"] = ...``, is the fix, not a read).

Keys that DESIGNATE someone (``reviewer`` on submit, a team member's ``user_id``) are
not caller identity and are not in ``IDENTITY_KEYS``. Data read back from storage
(an approval history row) is not request-derived and is never flagged.

Usage::

    python tools/ci/request_identity_census.py --check     # exit 1 on any finding
    python tools/ci/request_identity_census.py --json
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

# Run by path, sys.path[0] is this file's directory, never the import root.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from icdev.core.paths import repo_root  # noqa: E402

ROOT = repo_root(__file__)

#: Keys whose value names the CALLER (who did it). Designations are deliberately absent.
IDENTITY_KEYS = frozenset({
    "actor", "author", "approver", "submitted_by", "created_by", "updated_by",
    "approved_by", "rejected_by", "decided_by", "decision_by", "reviewed_by",
    "X-User", "X-ICDEV-User", "X-User-ID",
})

#: Modules that record a caller identity. Add one when it is clean.
SCANNED = (
    "tools/dashboard/api/ndc_sops.py",
    "tools/dashboard/api/poam.py",
    "tools/workflow_hitl/blueprint.py",
    "tools/infra_canvas/blueprint.py",
)

_READS = ("get", "setdefault", "pop")


_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _walk_scope(scope: ast.AST):
    """Nodes in ``scope`` itself, not inside nested functions (their own scopes)."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, _FUNCS):
            stack.extend(ast.iter_child_nodes(node))


def _request_aliases(scope: ast.AST) -> set:
    names = set()
    for node in _walk_scope(scope):
        if isinstance(node, ast.ImportFrom) and (node.module or "") in ("flask", "werkzeug.local"):
            for a in node.names:
                if a.name == "request":
                    names.add(a.asname or a.name)
    return names


def _mentions(node: ast.AST, names: set) -> bool:
    return any(isinstance(n, ast.Name) and n.id in names for n in ast.walk(node))


def _targets(node: ast.AST) -> list:
    if isinstance(node, ast.Assign):
        return [t for t in node.targets if isinstance(t, ast.Name)]
    if isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and isinstance(node.target, ast.Name):
        return [node.target]
    return []


def _value(node: ast.AST):
    return getattr(node, "value", None)


def _scopes(tree: ast.AST) -> list:
    return [tree] + [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def tainted_by_scope(tree: ast.AST) -> dict:
    """``{scope: names holding a request-derived value}``, to a fixpoint. A name
    is tainted only in the scope that assigns it (module-level taint is visible in
    every function); a helper's parameter is tainted inside the helper when a call
    passes it a request-derived value."""
    scopes = _scopes(tree)
    funcs = {n.name: n for n in scopes[1:]}
    module_aliases = _request_aliases(tree) | {"request"}
    tainted = {sc: set(module_aliases) | _request_aliases(sc) for sc in scopes}
    changed = True
    while changed:
        changed = False
        for sc in scopes:
            visible = tainted[sc] | tainted[tree]
            for node in _walk_scope(sc):
                val = _value(node)
                if val is not None and _targets(node) and _mentions(val, visible):
                    for t in _targets(node):
                        if t.id not in tainted[sc]:
                            tainted[sc].add(t.id)
                            changed = True
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in funcs:
                    callee = funcs[node.func.id]
                    params = [a.arg for a in callee.args.args]
                    flows = [params[i] for i, a in enumerate(node.args) if i < len(params) and _mentions(a, visible)]
                    flows += [k.arg for k in node.keywords if k.arg in params and _mentions(k.value, visible)]
                    for name in flows:
                        if name not in tainted[callee]:
                            tainted[callee].add(name)
                            changed = True
    return tainted


def _constants(scope: ast.AST) -> dict:
    """Names bound in ``scope`` to a string constant."""
    out = {}
    for node in _walk_scope(scope):
        val = _value(node)
        if isinstance(val, ast.Constant) and isinstance(val.value, str):
            for t in _targets(node):
                out[t.id] = val.value
    return out


def _key(node: ast.AST, consts: dict):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    return None


def findings(source: str, filename: str = "<src>") -> list:
    """``[(line, key)]`` for every request read of a caller-identity key."""
    tree = ast.parse(source, filename=filename)
    tainted = tainted_by_scope(tree)
    module_consts = _constants(tree)
    hits = []
    for sc, names in tainted.items():
        visible = names | tainted[tree]
        consts = {**module_consts, **_constants(sc)}
        for node in _walk_scope(sc):
            key = base = None
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in _READS and node.args):
                key, base = _key(node.args[0], consts), node.func.value
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
                key, base = _key(node.slice, consts), node.value
            if key in IDENTITY_KEYS and base is not None and _mentions(base, visible):
                hits.append((node.lineno, key))
    return sorted(set(hits))


def census(root: Path = ROOT) -> dict:
    out = {}
    for rel in SCANNED:
        path = root / rel
        out[rel] = findings(path.read_text(encoding="utf-8"), rel) if path.exists() else "missing"
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="No caller identity is read from the request (R8)")
    ap.add_argument("--check", action="store_true", help="exit 1 on any finding or missing module")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = census()
    bad = {k: v for k, v in result.items() if v}
    if args.json:
        print(json.dumps({"scanned": list(SCANNED), "findings": bad}, indent=2))
    else:
        for rel, hits in bad.items():
            for item in (hits if isinstance(hits, list) else [hits]):
                print(f"{rel}: {item}")
        print(f"request-identity census: {len(SCANNED)} module(s), {len(bad)} with findings")
    return 1 if (args.check and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
