# CUI // SP-CTI
"""Migration 20261207233158 -- the creator of an NDC facility, rack or alert rule (review round 24).

The generic NDC delete routes let any signed-in user delete any facility, rack or
alert rule by id. A delete is now allowed to the row's creator or an admin, so the
creator -- the VERIFIED user -- is recorded in ``created_by``. Rows that predate this
column keep NULL and are admin-only to delete.

On PostgreSQL the network canvas uses the shared icdev database, so this reaches its
tables; a SQLite canvas database gets the same column from tools/network/db/init_db.
A table that does not exist yet is skipped: its CREATE TABLE already carries it.
"""
from __future__ import annotations

_TAG = "[20261207233158_ndc_crud_created_by]"
COLUMNS = (
    ("nc_alert_rules", "created_by", "TEXT"),
    ("nc_facilities", "created_by", "TEXT"),
    ("nc_racks", "created_by", "TEXT"),
)


def _is_pg(conn) -> bool:
    from tools.db.storage import is_pg

    return is_pg(conn)


def _columns(conn, table: str, pg: bool):
    if pg:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = ?", (table,)).fetchall()
        names = {(r["column_name"] if hasattr(r, "keys") else r[0]) for r in rows}
        return names or None
    # pg-portability: sqlite-only path -- the SQLite branch of the pg check above.
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {(r["name"] if hasattr(r, "keys") else r[1]) for r in rows} or None


def up(conn) -> dict:
    pg = _is_pg(conn)
    added = []
    for table, col, coltype in COLUMNS:
        have = _columns(conn, table, pg)
        if have is None or col in have:
            continue
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype}")
        added.append(f"{table}.{col}")
    conn.commit()
    print(f"{_TAG} added: {added or 'nothing'}")
    return {"status": "applied", "added": added}
