# [CUI // SP-CTI]
"""ndx-fix-06: a SQLite database has the row label column a signed-in read filters on."""
import glob
import importlib.util
import sqlite3
from pathlib import Path

from tools.db import init_icdev_db

ROOT = Path(__file__).resolve().parents[1]
TABLES = (
    "alerts", "dashboard_api_keys", "dashboard_auth_log", "dashboard_user_llm_keys",
    "dashboard_users", "failure_log", "self_healing_events",
)


def _columns(conn, table):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def test_a_fresh_database_labels_existing_and_new_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    init_icdev_db.init_db(tmp_path / "fresh.db")

    conn = sqlite3.connect(tmp_path / "fresh.db")
    missing = [t for t in TABLES if "classification" not in _columns(conn, t)]
    conn.execute("INSERT INTO dashboard_users (id, email, display_name) VALUES ('u', 'u@example.invalid', 'U')")

    label = conn.execute("SELECT classification FROM dashboard_users WHERE id='u'").fetchone()[0]
    conn.rollback()
    conn.close()

    assert missing == []
    assert label == "CUI"


def test_the_migration_adds_the_column_to_an_older_database(tmp_path):
    path = glob.glob(str(ROOT / "tools/db/migrations/*_sqlite_row_label_columns/up.py"))[0]
    spec = importlib.util.spec_from_file_location("row_label_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.execute("""CREATE TABLE dashboard_api_keys (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        key_hash TEXT NOT NULL,
        key_prefix TEXT NOT NULL
    )""")
    conn.execute("INSERT INTO dashboard_api_keys VALUES ('k', 'u', 'h', 'p')")

    migration.up(conn)
    migration.up(conn)

    assert conn.execute("SELECT classification FROM dashboard_api_keys").fetchone()[0] == "CUI"
