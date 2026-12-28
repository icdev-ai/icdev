# CUI // SP-CTI
"""Append-only batch 3: the design-canvas audit tables refuse UPDATE/DELETE at the database.

The census listed 14 canvas audit tables with nothing at the database behind them:
aadc, aiify, aiml, ccc, dsoc, noc, pmc, qdc, slides, mc, od, pc, idc and the network
NQE audit log. Each canvas's init_db now calls tools.db.append_only.guard after its
schema (canvas SQLite files a migration never reaches); the batch-3 migration covers
the shared database with literal statements. Two things deleted audit rows and no
longer do: deleting a design (infra, agentic) cascaded into its audit table -- the
record of the design now outlives it -- and four demo seeders' resets cleared the
audit table (seed_pdc_demo's PROTECTED pattern).
"""
from __future__ import annotations

import ast
import importlib
import importlib.util
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MIG_DIR = next((ROOT / "tools/db/migrations").glob("*_canvas_audit_append_only"), None)

SITES = {
    "tools/agentic_ai_canvas/db/init_db.py": ["aadc_audit"],
    "tools/aiify/db/init_db.py": ["aiify_audit_log"],
    "tools/aiml_canvas/db/init_db.py": ["aiml_audit"],
    "tools/ccc_canvas/db/init_db.py": ["ccc_audit"],
    "tools/dsoc_canvas/db/init_db.py": ["dsoc_audit"],
    "tools/noc_canvas/db/init_db.py": ["noc_audit"],
    "tools/pmc_canvas/db/init_db.py": ["pmc_audit"],
    "tools/qdc_canvas/db/init_db.py": ["qdc_audit"],
    "tools/slides/db/init_db.py": ["slides_audit"],
    "tools/migration_canvas/db/init_db.py": ["mc_audit"],
    "tools/observability_canvas/db/init_db.py": ["od_audit"],
    "tools/pipeline/db/init_db.py": ["pc_audit"],
    "tools/infra_canvas/db/init_db.py": ["idc_audit"],
    "tools/network/db/init_db.py": ["nc_nqe_audit_log"],
}
TABLES = sorted(t for ts in SITES.values() for t in ts)


@pytest.mark.parametrize("rel", sorted(SITES))
def test_every_creation_site_guards_its_audit_table(rel):
    """A literal guard(conn, "<table>") call in the module that creates the table."""
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    guarded = {a.value for n in ast.walk(tree) if isinstance(n, ast.Call)
               and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("guard", "_ao_guard")
               for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, str)}
    assert set(SITES[rel]) <= guarded, f"{rel}: not guarded: {set(SITES[rel]) - guarded}"


def test_the_migration_guards_every_table_on_sqlite_and_skips_absent_ones():
    assert MIG_DIR is not None, "the batch-3 migration is missing"
    spec = importlib.util.spec_from_file_location("ao_b3", MIG_DIR / "up.py")
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert sorted(mig.TABLES) == TABLES
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE qdc_audit (id TEXT PRIMARY KEY, action TEXT)")
        conn.execute("INSERT INTO qdc_audit VALUES ('a', 'x')")
        result = mig.up(conn)
        assert result["guarded"] == ["qdc_audit"] and "noc_audit" in result["absent"]
        for stmt in ("UPDATE qdc_audit SET action='y'", "DELETE FROM qdc_audit"):
            with pytest.raises(sqlite3.DatabaseError, match="qdc_audit is append-only"):
                conn.execute(stmt)
        mig.up(conn)  # idempotent
    finally:
        conn.close()


def test_a_real_canvas_init_produces_a_guarded_audit_table(tmp_path, monkeypatch):
    m = importlib.import_module("tools.dsoc_canvas.db.init_db")
    monkeypatch.setenv("DSOC_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(m, "DB_PATH", tmp_path / "dsoc.db")
    for attr in [a for a in dir(m) if a.endswith("_BACKEND") and isinstance(getattr(m, a), str)]:
        monkeypatch.setattr(m, attr, "sqlite")
    m.init_db()
    conn = sqlite3.connect(tmp_path / "dsoc.db")
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    finally:
        conn.close()
    assert {"dsoc_audit_no_update", "dsoc_audit_no_delete"} <= names


@pytest.mark.parametrize("rel,listname", [
    ("tools/infra_canvas/blueprint.py", "_IDC_CHILD_TABLES"),
    ("tools/agentic_ai_canvas/blueprint.py", "_DESIGN_CHILD_TABLES"),
])
def test_deleting_a_design_no_longer_deletes_its_audit_rows(rel, listname):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign))
                and any(getattr(t, "id", None) == listname for t in
                        (n.targets if isinstance(n, ast.Assign) else [n.target])))
    names = {e.value for e in node.value.elts}
    assert not names & set(TABLES), names & set(TABLES)


@pytest.mark.parametrize("rel", ["tools/db/seeds/seed_qdc_demo.py", "tools/db/seeds/seed_mc_demo.py",
                                 "tools/db/seeds/seed_odc_demo.py", "tools/db/seeds/seed_idc_demo.py"])
def test_a_demo_reset_never_clears_an_audit_table(rel):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    reset = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_reset_demo_data")
    names = {n.value for n in ast.walk(reset) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not names & set(TABLES), names & set(TABLES)
