# CUI // SP-CTI
"""agent_loop_checkpoints exists wherever session_store runs (svc-fu-21).

bootstrap_pg.py stamps legacy migrations <= 341 applied without running them, trusting
tools/db/schema/pg_consolidated.sql to carry their effect. The snapshot had no CREATE TABLE
for agent_loop_checkpoints (migrations 227 + 228), so on the live PostgreSQL database the
table never existed and every save_checkpoint was swallowed as a WARNING.

These tests hold: (1) session_store round-trips on a SQLite database built the way an install
builds one (init_icdev_db.py + migrate.py --up --converge); (2) the restoring migration
creates the table on a database that lacks it -- the PG-bootstrap state -- and is idempotent;
(3) the snapshot declares the same columns the migrations produce.
"""
from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from icdev.tools.db.migration_runner import MigrationRunner
from icdev.tools.db.storage import get_connection
from icdev.tools.llm import session_store

REPO_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (REPO_ROOT / "tools" / "db" / "migrations"
             / "20261227160002_restore_agent_loop_checkpoints" / "up.sql")
SNAPSHOT = REPO_ROOT / "tools" / "db" / "schema" / "pg_consolidated.sql"
EXPECTED_COLUMNS = {
    "session_id", "parent_session_id", "turn_number", "messages_json", "model_id", "provider",
    "input_tokens", "output_tokens", "cost_usd", "updated_at", "tenant_id", "user_id",
}


def _columns(db: Path) -> set[str]:
    raw = sqlite3.connect(str(db))
    try:
        return {r[1] for r in raw.execute("PRAGMA table_info(agent_loop_checkpoints)")}
    finally:
        raw.close()


def _apply_restoring_migration(db: Path) -> None:
    runner = MigrationRunner(db_path=db, engine="sqlite")
    conn = runner._get_connection()
    try:
        runner._executescript(conn, runner._filter_sql(MIGRATION.read_text(encoding="utf-8")))
    finally:
        conn.close()


@pytest.fixture(scope="module")
def fresh_db(tmp_path_factory):
    db = tmp_path_factory.mktemp("svc_fu_21") / "icdev.db"
    env = {k: v for k, v in os.environ.items() if k != "ICDEV_DATABASE_URL"}
    env["ICDEV_STORAGE_BACKEND"] = "sqlite"
    for argv in (["tools/db/init_icdev_db.py", "--db-path", str(db)],
                 ["tools/db/migrate.py", "--db-path", str(db), "--up", "--converge", "--json"]):
        subprocess.run([sys.executable, *argv], cwd=REPO_ROOT, env=env, capture_output=True,
                       text=True, timeout=600)
    return db


def test_session_store_round_trips_on_a_fresh_init_and_migrate_build(fresh_db, monkeypatch):
    assert MIGRATION.exists()
    assert _columns(fresh_db) == EXPECTED_COLUMNS
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(session_store, "_conn", lambda: get_connection(db_path=str(fresh_db)))

    messages = [{"role": "user", "content": "map AU-6"}, {"role": "assistant", "content": "done"}]
    session_store.save_checkpoint("s-21", 1, messages, parent_session_id="p-1", model_id="m",
                                  provider="ollama", input_tokens=10, output_tokens=4, cost_usd=0.5)
    session_store.save_checkpoint("s-21", 2, messages + [{"role": "user", "content": "next"}],
                                  parent_session_id="p-1", model_id="m", provider="ollama")

    loaded = session_store.load_checkpoint("s-21")
    assert loaded is not None, "save_checkpoint wrote nothing (its failure is only a WARNING)"
    assert loaded["turn_number"] == 2
    assert loaded["messages"][-1] == {"role": "user", "content": "next"}
    assert loaded["parent_session_id"] == "p-1"
    assert [c["session_id"] for c in session_store.list_checkpoints()] == ["s-21"]

    session_store.delete_checkpoint("s-21")
    assert session_store.load_checkpoint("s-21") is None


def test_the_restoring_migration_creates_the_table_where_it_is_absent_and_is_idempotent(tmp_path):
    db = tmp_path / "stamped.db"  # the bootstrap_pg state: 227/228 recorded, table never created
    sqlite3.connect(str(db)).close()
    assert _columns(db) == set()

    _apply_restoring_migration(db)
    assert _columns(db) == EXPECTED_COLUMNS
    _apply_restoring_migration(db)  # a second run is a no-op, not an error
    assert _columns(db) == EXPECTED_COLUMNS

    raw = sqlite3.connect(str(db))
    indexes = {r[1] for r in raw.execute("PRAGMA index_list(agent_loop_checkpoints)")}
    raw.close()
    assert {"idx_alc_parent_session", "idx_alc_updated_at", "idx_alc_tenant_id",
            "idx_alc_user_id"} <= indexes


def test_the_restoring_migration_is_a_no_op_on_a_fully_migrated_build(fresh_db):
    _apply_restoring_migration(fresh_db)
    assert _columns(fresh_db) == EXPECTED_COLUMNS


def test_the_pg_snapshot_declares_the_table_with_every_migrated_column():
    snapshot = SNAPSHOT.read_text(encoding="utf-8-sig", errors="replace")
    m = re.search(r"CREATE TABLE IF NOT EXISTS public\.agent_loop_checkpoints \((.*?)\n\);",
                  snapshot, re.DOTALL)
    assert m, "bootstrap_pg stamps 227/228 applied: the snapshot is the only source of this table"
    declared = {line.split()[0] for line in m.group(1).strip().splitlines() if line.strip()}
    assert declared == EXPECTED_COLUMNS
