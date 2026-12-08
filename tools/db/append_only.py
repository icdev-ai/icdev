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


#: Serialises concurrent guard() calls on PostgreSQL (review round 17: 138 of 240
#: concurrent initialisers failed "tuple concurrently updated" on CREATE OR REPLACE
#: FUNCTION / DROP+CREATE TRIGGER). Transaction-scoped: released at the caller's
#: commit or rollback.
PG_LOCK = "SELECT pg_advisory_xact_lock(hashtext('icdev_append_only_guard'))"


def guard(conn, *tables: str) -> None:
    """Refuse UPDATE/DELETE on each table in this connection's database."""
    pg = _is_pg(conn)
    if pg:
        conn.execute(PG_LOCK)
        conn.execute(PG_FUNCTION)
    for table in tables:
        for stmt in statements(table, pg):
            conn.execute(stmt)


def rebuild_without_fk(conn, table: str, create_sql: str, columns: tuple) -> bool:
    """SQLite: rebuild ``table`` from ``create_sql`` (which declares no FK), keeping every row.

    For an audit table whose ``ON DELETE SET NULL`` foreign key makes deleting the
    referenced row an UPDATE of the audit row. SQLite cannot drop a constraint, so
    the table is renamed aside, recreated and copied -- in ONE transaction: done as
    separate autocommitted statements (review round 17), a failure after the rename
    stranded every row in ``<table>__fk``. A ``<table>__fk`` left behind by that
    older code is recovered first. Returns True when the table was rebuilt.
    """
    if not _NAME.match(table):
        raise ValueError(f"not a plain table name: {table!r}")
    aside = f"{table}__fk"
    cols = ", ".join(columns)

    # pg-portability: sqlite-only path -- rebuild_without_fk exists because SQLite
    # cannot drop a constraint; PostgreSQL callers DROP CONSTRAINT instead.
    def _exists(name: str) -> bool:
        return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None

    stranded = _exists(aside)
    # pg-portability: sqlite-only path -- SQLite's FK introspection (see above).
    if not stranded and not conn.execute(f"PRAGMA foreign_key_list({table})").fetchall():
        return False
    conn.commit()  # BEGIN cannot nest inside an implicit transaction
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(f"DROP TRIGGER IF EXISTS {table}_no_update")
        conn.execute(f"DROP TRIGGER IF EXISTS {table}_no_delete")
        if not stranded:
            conn.execute(f"ALTER TABLE {table} RENAME TO {aside}")
        elif _exists(table):
            # A crash after the old code's CREATE: keep whatever reached the new
            # table, and bring the rest back from the aside copy.
            conn.execute(f"ALTER TABLE {table} RENAME TO {table}__partial")
            conn.execute(f"INSERT INTO {aside} ({cols}) SELECT {cols} FROM {table}__partial "  # nosec B608 - table is checked against _NAME; columns are the caller's constants
                         f"WHERE id NOT IN (SELECT id FROM {aside})")
            conn.execute(f"DROP TABLE {table}__partial")
        conn.execute(create_sql)
        conn.execute(f"INSERT INTO {table} ({cols}) SELECT {cols} FROM {aside}")  # nosec B608 - table is checked against _NAME; columns are the caller's constants
        conn.execute(f"DROP TABLE {aside}")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return True
