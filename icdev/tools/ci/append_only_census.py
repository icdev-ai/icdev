#!/usr/bin/env python3
# CUI // SP-CTI
"""Append-only census: audit-like tables with nothing at the DATABASE that stops UPDATE/DELETE.

The R30 follow-up survey found 93 audit/history/ledger/journal tables declared in this
repo with no trigger and no REVOKE behind them -- the PreToolUse hook's
APPEND_ONLY_TABLES list is the only thing between them and an UPDATE, and it only
sees an agent's tool calls, never the application's own SQL.

This census lists them (approved shape (a)), report-only:
- ``justified`` in args/append_only_census.yaml: tables that are NOT evidence (a
  user-editable history, a cache), each with a reason;
- ``open``: the unguarded tables at adoption, enumerated BY NAME. The list only
  shrinks -- trigger migrations (shape (b), in subsystem batches) remove entries.
``--check`` exits 0 in ``mode: report``; under ``mode: enforce`` it fails on an
unguarded audit-like table that is neither justified nor enumerated (a NEW one).

Same table pattern as tools/workflow/app_coherence.check_append_only (FORGE-11's
child check), but scoped to DDL sources and indexed, so it runs in seconds.

    python tools/ci/append_only_census.py [--json] [--check]
"""
from __future__ import annotations

import argparse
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
CONFIG = Path("args") / "append_only_census.yaml"

_TABLE = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:public\.)?[\"`\[]?(\w*(?:audit|history|ledger|journal)\w*)",
                    re.IGNORECASE)
_TRIGGER = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?TRIGGER[\s\S]{0,400}?(?:UPDATE|DELETE)[\s\S]{0,200}?"
                      r"ON\s+(?:public\.)?[\"`\[]?(\w+)", re.IGNORECASE)
_REVOKE = re.compile(r"REVOKE\s+[\w,\s]*(?:UPDATE|DELETE)[\w,\s]*ON\s+(?:TABLE\s+)?(?:public\.)?[\"`\[]?(\w+)",
                     re.IGNORECASE)


def _sources(root: Path) -> list:
    """Where tables are declared: the platform DDL, canvas init_db modules,
    migrations, and the PostgreSQL snapshot. Never icdev/ (the mirror) or tests."""
    tools = root / "tools"
    out = [tools / "db" / "init_icdev_db.py", tools / "db" / "schema" / "pg_consolidated.sql"]
    out += sorted(tools.glob("*/db/init_db*.py"))  # init_db_*.py: split-out DDL
    out += sorted(p for p in (tools / "db" / "migrations").rglob("*") if p.suffix in (".py", ".sql"))
    return [p for p in out if p.is_file() and "__pycache__" not in p.parts]


def scan(root: Optional[Path] = None) -> dict:
    root = root or ROOT
    """``{table: declared_in}`` for audit-like tables, and the set with a DB guard."""
    tables, guarded = {}, set()
    for p in _sources(root):
        text = p.read_text(encoding="utf-8", errors="replace")
        rel = p.relative_to(root).as_posix()
        for m in _TABLE.finditer(text):
            tables.setdefault(m.group(1).lower(), rel)
        guarded |= {m.group(1).lower() for m in _TRIGGER.finditer(text)}
        guarded |= {m.group(1).lower() for m in _REVOKE.finditer(text)}
    return {"tables": tables, "guarded": guarded}


def load_config(root: Optional[Path] = None) -> dict:
    import yaml
    path = (root or ROOT) / CONFIG
    data = (yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None) or {}
    return {"mode": data.get("mode", "report"), "justified": dict(data.get("justified") or {}),
            "open": list(data.get("open") or []), "open_max": int(data.get("open_max", 0))}


def census(root: Optional[Path] = None) -> dict:
    root = root or ROOT
    found, cfg = scan(root), load_config(root)
    unguarded = sorted(t for t in found["tables"] if t not in found["guarded"])
    pending = [t for t in unguarded if t not in cfg["justified"]]
    return {
        "mode": cfg["mode"],
        "audit_like": len(found["tables"]),
        "guarded": sorted(t for t in found["tables"] if t in found["guarded"]),
        "justified": sorted(t for t in unguarded if t in cfg["justified"]),
        "open": [t for t in pending if t in cfg["open"]],
        "new": [t for t in pending if t not in cfg["open"]],
        "stale": sorted(t for t in cfg["open"] if t not in pending),
        "declared_in": {t: found["tables"][t] for t in pending},
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Audit-like tables with no DB-level append-only guard")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    r = census()
    if args.json:
        print(json.dumps(r, indent=2))
    else:
        for t in r["new"]:
            print(f"  NEW  {t} ({r['declared_in'][t]})")
        for t in r["stale"]:
            print(f"  stale (now guarded or gone; remove from {CONFIG}): {t}")
        print(f"append-only census ({r['mode']}): {r['audit_like']} audit-like, {len(r['guarded'])} guarded, "
              f"{len(r['justified'])} justified, {len(r['open'])} open, {len(r['new'])} new")
    return 1 if (args.check and r["mode"] == "enforce" and r["new"]) else 0


if __name__ == "__main__":
    sys.exit(main())
