# CUI // SP-CTI
"""A fresh install has the tables the canvas APIs read; a migration gives them
to an existing database: tools.db.schema_repair and tools.db.init_icdev_db (cnvopt-small-06)."""
import os
import sqlite3
from pathlib import Path

import pytest

from tools.db import init_icdev_db, schema_repair
from tools.db.storage import get_connection

LEDGERS = (
    "aibom_export_events", "coe_adr_events", "coe_conformance_events", "coe_golden_path_events",
    "coe_standard_events", "cop_academy_events", "data_discovery_export_events", "ec_events",
    "fb_events", "finops_focus_events", "sp_events", "vr_events", "wf_decision_steps",
)
#: Tables whose migration shares its number with another, so the runner skips it.
SHADOWED = ("sg_ccir_trigger_events", "sg_intsums", "sg_intsum_paragraphs", "user_identity_profiles",
            "user_daily_briefings", "user_knowledge_items")
#: Created by a migration the fresh install never ran.
CHAIN = ("sg_supply_nodes", "sg_sources", "canvas_ai_decisions", "idr_sessions", "kg_nodes")
#: Columns the code reads that the SQLite shape lacked.
COLUMNS = {"audit_trail": "hash", "wg_style_profiles": "content_type", "sg_orbat_units": "lat",
           "translation_jobs": "llm_tokens_input", "sg_ghost_signals": "mmsi"}


def _tables(db):
    with sqlite3.connect(db) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(db, table):
    with sqlite3.connect(db) as conn:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _monolith(path):
    init_icdev_db.init_db(path)
    return path


@pytest.fixture(scope="module")
def install(tmp_path_factory):
    """A fresh install, minus the canvas files (they are not under the temp path)."""
    path = tmp_path_factory.mktemp("install") / "icdev.db"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
        mp.setenv("ICDEV_DB_PATH", str(path))
        mp.setattr(schema_repair, "init_canvas_databases", lambda: {"failed": {}})
        _monolith(path)
        init_icdev_db._finish_sqlite_install(path)
    return path


def test_fresh_install_has_the_tables(install):
    missing = set(LEDGERS + SHADOWED + CHAIN) - _tables(install)
    assert not missing


def test_fresh_install_has_the_columns(install):
    missing = {t: c for t, c in COLUMNS.items() if c not in _columns(install, t)}
    assert not missing


def test_tables_beyond_the_monolith_carry_classification(install):
    for table in LEDGERS + SHADOWED + CHAIN:
        if not schema_repair._declared_without_label(table):
            assert "classification" in _columns(install, table), table


def test_ledgers_are_append_only(install):
    with sqlite3.connect(install) as conn:
        triggers = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    for table in LEDGERS:
        assert {f"{table}_no_update", f"{table}_no_delete"} <= triggers, table


def test_repair_gives_an_existing_database_its_tables_twice(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    db = _monolith(tmp_path / "old.db")
    assert "vr_events" not in _tables(db)
    for _ in range(2):
        conn = get_connection(db_path=str(db))
        try:
            assert schema_repair.repair_platform(conn)["failed"] == {}
        finally:
            conn.close()
    assert set(LEDGERS + SHADOWED) <= _tables(db)


def test_the_repair_is_a_migration():
    from tools.db.migration_runner import MigrationRunner

    names = [m["name"] for m in MigrationRunner(engine="sqlite").discover_migrations()]
    assert any("repair_missing_tables" in n for n in names)


def test_snapshot_columns_are_read_from_the_schema_of_record():
    columns = dict(schema_repair._snapshot_columns("sg_orbat_units"))
    assert columns["lat"].startswith("REAL")


def test_canvas_initialisers_include_the_schemas_no_init_db_declares():
    assert callable(schema_repair._security_canvas_core)
    assert callable(schema_repair._pulse_schema)
    assert Path(os.fspath(schema_repair._TOOLS / "security_canvas/db/migrations/001_security_canvas_core.sql")).is_file()


def test_fresh_install_accepts_every_citation_type(install):
    from tools.provenance.citation_types import CITATION_TYPES

    with sqlite3.connect(install) as conn:
        sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'source_citation_registry'").fetchone()[0]
    assert all(f"'{t}'" in sql for t in CITATION_TYPES), sql
