#!/usr/bin/env python3
# CUI // SP-CTI
"""Network route census: every tools/network Flask route carries a route-level gate.

376 of the network canvas's routes carry ``@nc_login_required`` (or a
``require_role(...)`` gate); at adoption 100 carry neither. In the running dashboard
those 100 are still authenticated -- the global ``before_request`` hook in
tools/dashboard/auth.py 401s an anonymous request to any non-public endpoint, and no
network endpoint is public -- so this is defence in depth, not an open door: a route
whose own gate is missing is open wherever the blueprint is mounted without that hook
(a test app, a generated child, another host), and a reviewer reading the route
cannot tell it is protected.

A route is GATED when one of its decorators is ``nc_login_required``,
``login_required`` or ``require_role(...)``. Routes are keyed ``<file>::<function>``.

Ships REPORT-ONLY (ground rule 4): ``args/network_route_gate.yaml`` ``mode: report``,
with the routes open at adoption enumerated BY NAME. The list only shrinks (gate a
route, delete its line, lower ``open_max``). Arming is ``mode: enforce``, after which
``--check`` fails on an ungated route not in the list; a stale entry is reported,
never a failure.

Usage::

    python tools/ci/network_route_gate_census.py            # survey
    python tools/ci/network_route_gate_census.py --json
    python tools/ci/network_route_gate_census.py --check    # exit 1 only when armed
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path
from typing import Optional

# Run by path, sys.path[0] is this file's directory, never the import root.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from icdev.core.paths import repo_root  # noqa: E402

ROOT = repo_root(__file__)
CONFIG = Path("args") / "network_route_gate.yaml"
SCOPE = Path("tools") / "network"
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_GATES = ("nc_login_required", "login_required", "require_role")


def _decorator_name(d: ast.AST) -> str:
    target = d.func if isinstance(d, ast.Call) else d
    return ast.unparse(target).rsplit(".", 1)[-1]


def routes(source: str, filename: str = "<src>") -> list:
    """Every Flask route function in ``source``: name, methods, gated."""
    out = []
    for fn in ast.walk(ast.parse(source, filename)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        methods, is_route, gated = set(), False, False
        for d in fn.decorator_list:
            name = _decorator_name(d)
            if name == "route" and isinstance(d, ast.Call):
                is_route = True
                found = [k.value for k in d.keywords if k.arg == "methods"]
                if found and isinstance(found[0], (ast.List, ast.Tuple)):
                    methods |= {e.value for e in found[0].elts if isinstance(e, ast.Constant)}
                else:
                    methods.add("GET")
            elif name in _GATES:
                gated = True
        if is_route:
            out.append({"route": fn.name, "line": fn.lineno, "methods": sorted(methods),
                        "writes": bool(methods & WRITE_METHODS), "gated": gated})
    return out


def load_config(root: Optional[Path] = None) -> dict:
    import yaml
    path = (root or ROOT) / CONFIG
    data = (yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}) or {}
    return {"mode": data.get("mode", "report"), "open": dict(data.get("open") or {}),
            "open_max": data.get("open_max")}


def census(root: Optional[Path] = None) -> dict:
    root = root or ROOT
    cfg = load_config(root)
    ungated, gated, errors = [], 0, []
    for p in sorted((root / SCOPE).rglob("*.py")):
        rel = p.relative_to(root).as_posix()
        try:
            found = routes(p.read_text(encoding="utf-8-sig"), rel)
        except (SyntaxError, UnicodeDecodeError) as exc:
            errors.append(f"{rel}: {exc}")
            continue
        for r in found:
            if r["gated"]:
                gated += 1
            else:
                ungated.append({"key": f"{rel}::{r['route']}", "writes": r["writes"], "methods": r["methods"]})
    errors += [f"open entry without a reason: {k}" for k, why in cfg["open"].items() if not str(why or "").strip()]
    keys = [u["key"] for u in ungated]
    known = set(cfg["open"])
    return {
        "mode": cfg["mode"],
        "gated": gated,
        "ungated": ungated,
        "ungated_writes": sum(1 for u in ungated if u["writes"]),
        "new": sorted(set(keys) - known),
        "stale": sorted(known - set(keys)),
        "open_max": cfg["open_max"],
        "errors": errors,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Every tools/network route carries a route-level gate")
    ap.add_argument("--check", action="store_true", help="exit 1 on a new ungated route (only when armed)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = census()
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for u in result["ungated"]:
            tag = "NEW " if u["key"] in result["new"] else "open"
            print(f"  {tag} {'write' if u['writes'] else 'read '} {u['key']}")
        for item in result["stale"]:
            print(f"  stale (now gated or gone; remove from {CONFIG}): {item}")
        print(f"network route census ({result['mode']}): {result['gated']} gated, "
              f"{len(result['ungated'])} ungated ({result['ungated_writes']} state-changing), "
              f"{len(result['new'])} not enumerated")
    armed = result["mode"] == "enforce"
    return 1 if (args.check and armed and (result["new"] or result["errors"])) else 0


if __name__ == "__main__":
    sys.exit(main())
