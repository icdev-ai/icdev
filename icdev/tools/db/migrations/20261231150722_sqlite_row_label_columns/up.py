#!/usr/bin/env python3
# CUI // SP-CTI
"""Row label columns that SQLite databases were created without (ndx-fix-06).

``get_connection`` adds a ``classification`` predicate to reads made under a
security context. PostgreSQL has the column on these tables; a SQLite database
did not, so every dashboard login raised "no such column". Adds the column with
the PostgreSQL default. Access rules are unchanged.
"""

_TABLES = (
    "alerts",
    "dashboard_api_keys",
    "dashboard_auth_log",
    "dashboard_user_llm_keys",
    "dashboard_users",
    "failure_log",
    "self_healing_events",
)


def up(conn=None) -> None:
    if conn is None or getattr(conn, "_backend", "sqlite") == "postgresql":
        return
    for table in _TABLES:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        columns = {r[1] for r in rows}
        if columns and "classification" not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN classification TEXT DEFAULT 'CUI'")
    conn.commit()
