# CUI // SP-CTI
"""cf_cost_records / cf_budgets are RETIRED (migration 20261129164035).

They were CloudForge FinOps schema with no writer and no reader (0 rows on the canonical database);
IT run-cost and budgets live in the ICDEV[TBM] parent. These tests keep them retired: a fresh
database does not recreate them, the migration drops them and rolls back cleanly, and no code
outside the migration, the PG snapshot and the generated ownership manifest names them.
"""
from __future__ import annotations

import re
import sqlite3
import subprocess
from pathlib import Path

from tools.db.init_icdev_db import SCHEMA_SQL

ROOT = Path(__file__).resolve().parents[2]
MIG = ROOT / "tools" / "db" / "migrations" / "20261129164035_retire_cloudforge_finops_cost_tables"
RETIRED = ("cf_cost_records", "cf_budgets")


def _tables(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_fresh_schema_does_not_recreate_them():
    for t in RETIRED:
        assert not re.search(rf"CREATE TABLE IF NOT EXISTS {t}\b", SCHEMA_SQL), t


def test_migration_drops_them_and_rolls_back(tmp_path):
    conn = sqlite3.connect(tmp_path / "x.db")
    conn.executescript((MIG / "down.sql").read_text(encoding="utf-8"))          # the pre-retirement shape
    conn.execute("INSERT INTO cf_budgets (id, name, monthly_limit_usd, period) VALUES ('b', 'n', 1, 'm')")
    assert set(RETIRED) <= _tables(conn)
    conn.executescript((MIG / "up.sql").read_text(encoding="utf-8"))
    assert not set(RETIRED) & _tables(conn)
    conn.executescript((MIG / "up.sql").read_text(encoding="utf-8"))            # idempotent re-run
    conn.executescript((MIG / "down.sql").read_text(encoding="utf-8"))          # reversible
    assert set(RETIRED) <= _tables(conn)


def test_no_code_names_them_outside_the_allowed_records():
    allowed = ("tools/db/migrations/20261129164035_retire_cloudforge_finops_cost_tables/",
               "icdev/tools/db/migrations/20261129164035_retire_cloudforge_finops_cost_tables/",
               "tools/db/schema/pg_consolidated.sql", "icdev/tools/db/schema/pg_consolidated.sql",
               "tools/db/schema/tables.yaml", "icdev/tools/db/schema/tables.yaml",
               "tools/db/init_icdev_db.py", "icdev/tools/db/init_icdev_db.py",     # the retirement note only
               "tests/db/test_cf_finops_tables_retired.py")
    out = subprocess.run(["git", "grep", "-l", "-E", r"\bcf_(cost_records|budgets)\b"], cwd=ROOT,
                         capture_output=True, text=True, encoding="utf-8", check=False).stdout.split()
    assert [f for f in out if not f.startswith(allowed)] == []
