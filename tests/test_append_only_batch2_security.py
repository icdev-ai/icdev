# CUI // SP-CTI
"""Append-only batch 2: the security audit tables refuse UPDATE/DELETE at the database.

The census found the AAC/AIIFY audit logs, RLS / column-mask / field-filter
decisions, OSINT privacy, ACE, Cortex, the LLM gateway and prompt-registry audits,
redaction, egress policy, encryption key history and ZTA LAC with nothing at the
database behind them. Modules that create these tables lazily (canvas databases a
migration never reaches) now call tools.db.append_only.guard after CREATE TABLE;
migration 20261207041047 covers the shared database. The AAC and AIIFY scan FKs
were ON DELETE SET NULL -- an UPDATE of audit rows -- and are dropped first.
"""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest

from tools.db import append_only

ROOT = Path(__file__).resolve().parents[1]
MIG = ROOT / "tools/db/migrations/20261207041047_security_audit_append_only/up.py"


@pytest.fixture(autouse=True)
def _close_connections(monkeypatch):
    """Every sqlite3 connection a test opens is closed at teardown."""
    opened = []
    real = sqlite3.connect

    def tracking(*a, **k):
        c = real(*a, **k)
        opened.append(c)
        return c
    monkeypatch.setattr(sqlite3, "connect", tracking)
    yield
    for c in opened:
        c.close()


def _mig():
    spec = importlib.util.spec_from_file_location("ao_b2", MIG)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── the helper ──────────────────────────────────────────────────────────────

def test_guard_refuses_update_and_delete_but_not_insert():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE x_audit (id INTEGER PRIMARY KEY, v TEXT)")
    append_only.guard(conn, "x_audit")
    append_only.guard(conn, "x_audit")  # idempotent
    conn.execute("INSERT INTO x_audit (v) VALUES ('a')")
    for stmt in ("UPDATE x_audit SET v='b'", "DELETE FROM x_audit"):
        with pytest.raises(sqlite3.DatabaseError, match="x_audit is append-only"):
            conn.execute(stmt)


def test_guard_rejects_a_non_identifier_and_pg_refuses_truncate():
    with pytest.raises(ValueError):
        append_only.statements("x; DROP TABLE y", pg=False)
    assert any("BEFORE TRUNCATE ON x_audit" in s for s in append_only.statements("x_audit", pg=True))


# ── every lazy creation site calls the guard ────────────────────────────────

SITES = {
    "tools/ace/step_executor.py": ["ace_step_audit_log"],
    "tools/ace/db/init_db.py": ["ace_audit_log"],
    "tools/nova/db/init_db.py": ["ace_trust_ledger"],
    "tools/cortex/db/init_db.py": ["cortex_audit", "cortex_search_history"],
    "tools/llm/gateway.py": ["llm_gateway_audit"],
    "tools/llm/prompt_registry.py": ["prompt_audit_log"],
    "tools/redaction/anonymizer.py": ["redaction_audit"],
    "tools/security/egress_policy_manager.py": ["egress_policy_audit"],
    "tools/security/encryption_at_rest.py": ["encryption_key_history"],
    "tools/zta/db/init_db.py": ["zta_lac_audit"],
}


@pytest.mark.parametrize("path,tables", sorted(SITES.items()))
def test_each_creation_site_guards_its_table(path, tables):
    text = (ROOT / path).read_text(encoding="utf-8")
    call = "_ao_guard(conn, " + ", ".join(f'"{t}"' for t in tables) + ")"
    assert call in text, f"{path} creates {tables} without guarding them"


def test_a_lazily_created_table_is_guarded_behaviourally():
    from tools.llm import prompt_registry
    conn = sqlite3.connect(":memory:")
    prompt_registry._init_tables(conn)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    assert {"prompt_audit_log_no_update", "prompt_audit_log_no_delete"} <= names


# ── AIIFY: the ON DELETE SET NULL FK is gone, rows kept ─────────────────────

def _fk_db(table: str, scans: str):
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"CREATE TABLE {scans} (scan_id INTEGER PRIMARY KEY)")
    conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, "
                 f"scan_id INTEGER REFERENCES {scans}(scan_id) ON DELETE SET NULL, "
                 "actor TEXT NOT NULL DEFAULT 'system', detail TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    conn.execute(f"INSERT INTO {scans} VALUES (7)")
    conn.execute(f"INSERT INTO {table} (event_type, scan_id, actor) VALUES ('scan', 7, 'carol')")
    conn.commit()
    return conn


def _assert_converted(conn, table: str, scans: str):
    assert conn.execute(f"PRAGMA foreign_key_list({table})").fetchall() == []
    conn.execute(f"DELETE FROM {scans}")  # a scan still deletes...
    assert conn.execute(f"SELECT scan_id, actor FROM {table}").fetchall() == [(7, "carol")]  # ...the record stays
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute(f"UPDATE {table} SET actor='mallory'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute(f"DELETE FROM {table}")


def test_aiify_audit_log_loses_its_fk_and_becomes_append_only():
    from tools.aiify.db import init_db as aiify
    conn = _fk_db("aiify_audit_log", "aiify_scans")
    aiify._audit_log_append_only(conn, "sqlite")
    aiify._audit_log_append_only(conn, "sqlite")  # converges
    _assert_converted(conn, "aiify_audit_log", "aiify_scans")


def test_the_aiify_schema_no_longer_declares_the_fk():
    from tools.aiify.db import init_db as aiify
    assert "REFERENCES aiify_scans(scan_id) ON DELETE SET NULL" not in aiify.SCHEMA_SQLITE


# ── the migration: AAC FK dropped, shared-database tables guarded ───────────

def test_migration_converts_aac_and_guards_present_tables():
    from tools.db.storage import StorageConnection
    raw = _fk_db("aac_audit_log", "aac_scans")
    raw.execute("CREATE TABLE rls_audit (id INTEGER PRIMARY KEY, decision TEXT)")
    raw.execute("INSERT INTO rls_audit (decision) VALUES ('deny')")
    result = _mig().up(StorageConnection(raw, "sqlite"))
    assert result["guarded"] == ["aac_audit_log", "rls_audit"]
    assert "zta_lac_audit" in result["absent"]
    _assert_converted(raw, "aac_audit_log", "aac_scans")
    with pytest.raises(sqlite3.DatabaseError, match="rls_audit is append-only"):
        raw.execute("DELETE FROM rls_audit")


def test_migration_on_postgres_drops_the_aac_fk_by_name():
    src = MIG.read_text(encoding="utf-8")
    assert "DROP CONSTRAINT IF EXISTS aac_audit_log_scan_id_fkey" in src
    mod = _mig()
    assert all(any(f"BEFORE TRUNCATE ON {t}" in s for _t, s in mod.PG) for t in mod.TABLES)
