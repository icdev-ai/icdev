#!/usr/bin/env python3
# CUI // SP-CTI
"""Make a table append-only AT THE DATABASE: UPDATE and DELETE (and, on PostgreSQL,
TRUNCATE) are refused by trigger (append-only shape (b)).

The PreToolUse hook's APPEND_ONLY_TABLES list only sees an agent's tool calls, never
the application's own SQL. A module that creates an audit table calls ``guard`` right
after its CREATE TABLE, so every database it creates the table in -- a SQLite canvas
database, a lazily created table, the shared PostgreSQL database -- gets the triggers
too, not only the one a migration reaches. Idempotent.
"""
from __future__ import annotations

import re

_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")

PG_FUNCTION = """CREATE OR REPLACE FUNCTION icdev_append_only()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = TG_TABLE_NAME || ' is append-only';
END;
$$ LANGUAGE plpgsql"""


def statements(table: str, pg: bool) -> list:
    """The trigger statements for ``table`` (a plain identifier)."""
    if not _NAME.match(table):
        raise ValueError(f"not a plain table name: {table!r}")
    if not pg:
        return [f"CREATE TRIGGER IF NOT EXISTS {table}_no_{op.lower()} BEFORE {op} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END" for op in ("UPDATE", "DELETE")]
    out = []
    for op, scope in (("UPDATE", "ROW"), ("DELETE", "ROW"), ("TRUNCATE", "STATEMENT")):
        out.append(f"DROP TRIGGER IF EXISTS {table}_no_{op.lower()} ON {table}")
        out.append(f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} "
                   f"FOR EACH {scope} EXECUTE FUNCTION icdev_append_only()")
    return out


def _is_pg(conn) -> bool:
    try:
        from tools.db.storage import is_pg
        return bool(is_pg(conn))
    except Exception:  # noqa: BLE001 -- a raw sqlite3 connection is not a StorageConnection
        return False


def guard(conn, *tables: str) -> None:
    """Refuse UPDATE/DELETE on each table in this connection's database."""
    pg = _is_pg(conn)
    if pg:
        conn.execute(PG_FUNCTION)
    for table in tables:
        for stmt in statements(table, pg):
            conn.execute(stmt)
