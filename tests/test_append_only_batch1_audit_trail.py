# CUI // SP-CTI
"""Append-only batch 1: the platform audit trail refuses UPDATE/DELETE at the database.

audit_trail (the hash-chained NIST AU log), audit, audit_chain_genesis and
audit_trail_archive had no trigger behind them; only the PreToolUse hook's list,
which never sees the application's own SQL. Surveyed before arming: with the same
triggers in the test schema, none of the 227 test files that touch the audit trail
failed because of them.
"""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MIG = ROOT / "tools/db/migrations/20261207040153_audit_trail_append_only/up.py"


def _mig():
    spec = importlib.util.spec_from_file_location("ao_b1", MIG)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def db(tmp_path):
    from tools.db.storage import StorageConnection
    raw = sqlite3.connect(tmp_path / "icdev.db")
    # The schema of record's shape (schema drift census), as tests/conftest.py declares it.
    raw.execute("""CREATE TABLE audit_trail (
        id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, event_type TEXT NOT NULL,
        actor TEXT NOT NULL, action TEXT NOT NULL, details TEXT, affected_files TEXT,
        classification TEXT DEFAULT 'CUI', ip_address TEXT, session_id TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, hash TEXT, previous_hash TEXT, signature TEXT)""")
    raw.execute("CREATE TABLE audit_chain_genesis (chain_start_id INTEGER PRIMARY KEY)")
    raw.commit()
    result = _mig().up(StorageConnection(raw, "sqlite"))
    yield raw, result
    raw.rollback()
    raw.close()


def test_absent_tables_are_skipped_present_ones_guarded(db):
    _raw, result = db
    assert result["guarded"] == ["audit_chain_genesis", "audit_trail"]
    assert result["absent"] == ["audit", "audit_trail_archive"]


@pytest.mark.parametrize("stmt", ["UPDATE audit_trail SET actor='mallory'", "DELETE FROM audit_trail",
                                  "DELETE FROM audit_chain_genesis"])
def test_updates_and_deletes_are_refused(db, stmt):
    raw, _ = db
    raw.execute("INSERT INTO audit_trail (event_type, actor, action) VALUES ('test', 'carol', 'write')")
    raw.execute("INSERT INTO audit_chain_genesis VALUES (1)")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        raw.execute(stmt)


def test_inserts_still_work_and_the_migration_converges(db, tmp_path):
    raw, _ = db
    raw.execute("INSERT INTO audit_trail (event_type, actor, action) VALUES ('test', 'carol', 'write')")
    from tools.db.storage import StorageConnection
    _mig().up(StorageConnection(raw, "sqlite"))
    assert raw.execute("SELECT COUNT(*) FROM audit_trail").fetchone()[0] == 1


def test_postgres_also_refuses_truncate():
    mod = _mig()
    assert all(any(f"BEFORE TRUNCATE ON {t}" in s for _t, s in mod.PG) for t in mod.TABLES)


def test_the_test_schema_matches_production():
    """The survey ran with these triggers in conftest; keep them there."""
    text = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    for t in ("audit_trail", "audit_chain_genesis"):
        assert f"{t}_no_update BEFORE UPDATE ON {t}" in text and f"{t}_no_delete BEFORE DELETE ON {t}" in text
