# [CUI // SP-CTI]
"""ndx-clean-01: a new SQLite database has what the signed-in home page reads."""
import sqlite3

from tools.db import init_icdev_db
from tools.kanban.init_db import init_kanban_tables


def _columns(conn, table):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def test_a_fresh_database_stores_onboarding_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    init_icdev_db.init_db(tmp_path / "fresh.db")

    conn = sqlite3.connect(tmp_path / "fresh.db")
    columns = _columns(conn, "user_preferences")
    conn.close()

    assert {"user_id", "tenant_id", "onboarding_state", "updated_at"} <= columns


def test_task_rows_carry_the_label_signed_in_reads_filter_on(tmp_path):
    conn = sqlite3.connect(tmp_path / "board.db")
    conn.execute("CREATE TABLE kanban_tasks (id TEXT PRIMARY KEY, title TEXT NOT NULL, status TEXT)")
    conn.execute("INSERT INTO kanban_tasks (id, title) VALUES ('old', 'before')")

    init_kanban_tables(conn)

    assert conn.execute("SELECT classification FROM kanban_tasks WHERE id='old'").fetchone()[0] == "CUI"
    conn.close()


def test_the_task_poller_has_its_notification_table(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    init_icdev_db.init_db(tmp_path / "fresh.db")

    conn = sqlite3.connect(tmp_path / "fresh.db")
    columns = _columns(conn, "notifications")
    conn.close()

    assert {"source", "created_at", "classification"} <= columns
