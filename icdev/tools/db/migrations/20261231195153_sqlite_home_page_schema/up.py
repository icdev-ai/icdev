#!/usr/bin/env python3
# CUI // SP-CTI
"""Home page tables for SQLite databases created without them (ndx-clean-01).

Only migrations 215 and 017 made them, and the fresh initializer ran neither.
PostgreSQL databases are left alone.
"""


def up(conn=None) -> None:
    if conn is None or getattr(conn, "_backend", "sqlite") == "postgresql":
        return
    from tools.db.init_icdev_db import HOME_PAGE_SQL

    for sql in HOME_PAGE_SQL:
        conn.execute(sql)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(notifications)").fetchall()}
    if "classification" not in columns:
        conn.execute("ALTER TABLE notifications ADD COLUMN classification TEXT DEFAULT 'CUI'")
    conn.commit()
