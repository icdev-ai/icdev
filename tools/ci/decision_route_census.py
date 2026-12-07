#!/usr/bin/env python3
# CUI // SP-CTI
"""Decision-route census: a route that records a decision carries the decision-role gate.

R2e/R2f/R15/R16/R17 put ``require_role(*security_decision_roles(), jwt=True)`` on
every route that approves or rejects. Each one was found by hand, one canvas at a
time; qdc (R16) and the data canvas (R17) were live holes a full round after R15.
This is the sweep that finds the next one without a reviewer: an AST scan of every
Flask route under ``tools/``, flagging a route that WRITES a decision and is not
gated.

A route WRITES a decision when its body, or a same-module function it calls (to a
fixpoint), either

* holds a SQL string that assigns a decision column
  (``approval_status``/``approved_by``/``approved_at``/``rejected_by``/``approver``/
  ``decided_by``/``decision_by``) from a parameter in an ``UPDATE ... SET`` or as a
  bare ``"col = ?"`` fragment, or
* calls a function named ``approve*``/``reject*``/``decide*`` (a store's decision).

It is GATED when a decorator is ``require_role(...)`` whose arguments include
``*security_decision_roles()``.

Known limits (each was weighed against the survey, not assumed): an INSERT that
sets a decision column on CREATE is not flagged, because every create inserts a
default status and the check would refuse every create route (the
request-identity census catches a create that takes the approver from the body);
a table or column name built at runtime is invisible.

Ships REPORT-ONLY (ground rule 4): ``args/decision_route_gate.yaml`` ``mode: report``
and the routes open at adoption enumerated BY NAME with their finding id. Arming is
``mode: enforce``, after which ``--check`` fails on any ungated decision route not
in that list (a stale entry is reported, never a failure).

Usage::

    python tools/ci/decision_route_census.py            # survey
    python tools/ci/decision_route_census.py --json
    python tools/ci/decision_route_census.py --check    # exit 1 only when armed
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Optional

# Run by path, sys.path[0] is this file's directory, never the import root.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from icdev.core.paths import repo_root  # noqa: E402

ROOT = repo_root(__file__)
CONFIG = Path("args") / "decision_route_gate.yaml"

DECISION_COLUMNS = ("approval_status", "approved_by", "approved_at", "rejected_by",
                    "approver", "decided_by", "decision_by")
_COL = "|".join(DECISION_COLUMNS)
_ASSIGN = re.compile(rf"\b({_COL})\s*=\s*(\?|%s|%\(|:\w|\$\d)", re.I)
_FRAGMENT = re.compile(rf"^\s*({_COL})\s*=\s*(\?|%s|%\(|:\w|\$\d)\s*,?\s*$", re.I)
_UPDATE = re.compile(r"\bUPDATE\b[\s\S]*\bSET\b", re.I)
_DECIDER = re.compile(r"^_*(approve|reject|decide)(_|$)", re.I)


def _strings(node: ast.AST):
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            yield n.value


def _writes_sql(func: ast.AST) -> bool:
    for s in _strings(func):
        if _FRAGMENT.match(s) or (_UPDATE.search(s) and _ASSIGN.search(s)):
            return True
    return False


def _called_names(func: ast.AST) -> set:
    out = set()
    for n in ast.walk(func):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name):
                out.add(f.id)
            elif isinstance(f, ast.Attribute):
                out.add(f.attr)
    return out


def _is_route(func: ast.AST) -> bool:
    return any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == "route"
               for d in func.decorator_list)


def _is_gated(func: ast.AST) -> bool:
    for d in func.decorator_list:
        if not isinstance(d, ast.Call):
            continue
        name = d.func.id if isinstance(d.func, ast.Name) else getattr(d.func, "attr", "")
        if name != "require_role":
            continue
        for a in d.args:
            if (isinstance(a, ast.Starred) and isinstance(a.value, ast.Call)
                    and getattr(a.value.func, "id", getattr(a.value.func, "attr", "")) == "security_decision_roles"):
                return True
    return False


def decision_routes(source: str, filename: str = "<src>") -> list:
    """``[{"route": name, "line": n, "gated": bool, "why": str}]`` for every route
    that writes a decision, directly or through same-module helpers."""
    tree = ast.parse(source, filename=filename)
    funcs = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs.setdefault(n.name, n)
    writes = {name: ("sql" if _writes_sql(f) else "") for name, f in funcs.items()}
    for name in funcs:
        if not writes[name] and _DECIDER.match(name):
            writes[name] = "decider"
    changed = True
    while changed:  # a helper that reaches a writer is a writer
        changed = False
        for name, f in funcs.items():
            if writes[name]:
                continue
            for callee in _called_names(f):
                if writes.get(callee) or _DECIDER.match(callee):
                    writes[name] = f"calls {callee}"
                    changed = True
                    break
    out = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_route(n):
            why = _writes_sql(n) and "sql" or next(
                (f"calls {c}" for c in sorted(_called_names(n)) if writes.get(c) or _DECIDER.match(c)), "")
            if why:
                out.append({"route": n.name, "line": n.lineno, "gated": _is_gated(n), "why": why})
    return sorted(out, key=lambda r: r["line"])


def _modules(root: Path) -> list:
    out = []
    for p in sorted((root / "tools").rglob("*.py")):
        rel = p.relative_to(root).as_posix()
        try:
            text = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if ".route(" in text:
            out.append((rel, text))
    return out


def load_config(root: Optional[Path] = None) -> dict:
    import yaml
    path = (root or ROOT) / CONFIG
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    data = data or {}
    return {"mode": data.get("mode", "report"), "open": dict(data.get("open") or {}),
            "not_decisions": dict(data.get("not_decisions") or {})}


def census(root: Optional[Path] = None) -> dict:
    root = root or ROOT
    cfg = load_config(root)
    ungated, gated, errors = [], 0, []
    for rel, text in _modules(root):
        try:
            routes = decision_routes(text, rel)
        except SyntaxError as exc:
            errors.append(f"{rel}: {exc}")
            continue
        for r in routes:
            if r["gated"]:
                gated += 1
            else:
                ungated.append(f"{rel}::{r['route']}")
    # A route the heuristic flags but a reviewer has read and found records no
    # decision (e.g. a submit-for-review that only ever writes 'pending_review').
    # Each needs a written reason; one without is an error, not an exemption.
    not_decisions = {k for k, why in cfg["not_decisions"].items() if str(why or "").strip()}
    errors += [f"not_decisions entry without a reason: {k}" for k in cfg["not_decisions"] if k not in not_decisions]
    ungated = [u for u in ungated if u not in not_decisions]
    known = set(cfg["open"])
    return {
        "mode": cfg["mode"],
        "gated": gated,
        "ungated": ungated,
        "new": sorted(set(ungated) - known),
        "stale": sorted(known - set(ungated)),
        "errors": errors,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Decision routes carry the decision-role gate")
    ap.add_argument("--check", action="store_true", help="exit 1 on a new ungated route (only when armed)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = census()
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for item in result["ungated"]:
            tag = "NEW " if item in result["new"] else "open"
            print(f"  {tag} {item}")
        for item in result["stale"]:
            print(f"  stale (now gated or gone; remove from {CONFIG}): {item}")
        print(f"decision-route census ({result['mode']}): {result['gated']} gated, "
              f"{len(result['ungated'])} ungated, {len(result['new'])} not enumerated")
    armed = result["mode"] == "enforce"
    return 1 if (args.check and armed and (result["new"] or result["errors"])) else 0


if __name__ == "__main__":
    sys.exit(main())
