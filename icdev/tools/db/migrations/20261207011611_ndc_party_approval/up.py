# CUI // SP-CTI
"""Migration 20261207011611 — NDC per-party approval (R22b).

Peering agreements and IP-space definitions are approved by two parties, and each
party's approval must come from a member of that party's organisation. This adds:

* ``nc_org_membership_events`` -- the admin-written, append-only log of who is a
  member of which organisation (UPDATE/DELETE refused by trigger, SQLite or PG);
* ``nc_peering_agreements.our_org``, ``our_approver_id``, ``peer_approver_id``;
* ``federal_ip_space_definitions.initiating_approver_id``, ``responding_approver_id``.

On PostgreSQL the network canvas uses the shared icdev database, so this reaches
its tables. A SQLite canvas database gets the same from ``tools/network/db/init_db``
and ``tools/network/ip_address_space._init_schema``. A table that does not exist
yet is skipped: its CREATE TABLE already carries the columns.

The DDL is literal on purpose (a migration is a frozen statement); the test file
compares it with ``tools/network/org_membership.py``.
"""
from __future__ import annotations

_TAG = "[20261207011611_ndc_party_approval]"
TABLE = "nc_org_membership_events"

DDL = (
    f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    org_name    TEXT NOT NULL,
    event       TEXT NOT NULL CHECK (event IN ('grant','revoke')),
    actor       TEXT NOT NULL,
    reason      TEXT DEFAULT '',
    recorded_at TEXT NOT NULL
)""",
    f"CREATE INDEX IF NOT EXISTS idx_{TABLE}_user ON {TABLE}(user_id)",
)

SQLITE_TRIGGERS = tuple(
    f"CREATE TRIGGER IF NOT EXISTS {TABLE}_no_{op} BEFORE {op.upper()} ON {TABLE} "
    f"BEGIN SELECT RAISE(ABORT, '{TABLE} is append-only'); END"
    for op in ("update", "delete")
)

PG_TRIGGERS = (
    f"""CREATE OR REPLACE FUNCTION {TABLE}_immutable()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = TG_TABLE_NAME || ' is append-only';
END;
$$ LANGUAGE plpgsql""",
) + tuple(
    stmt
    for op in ("update", "delete")
    for stmt in (
        f"DROP TRIGGER IF EXISTS {TABLE}_no_{op} ON {TABLE}",
        (f"CREATE TRIGGER {TABLE}_no_{op} BEFORE {op.upper()} ON {TABLE} "
         f"FOR EACH ROW EXECUTE FUNCTION {TABLE}_immutable()"),
    )
) + (
    # review round 16: TRUNCATE bypasses row triggers; refuse it per statement
    f"DROP TRIGGER IF EXISTS {TABLE}_no_truncate ON {TABLE}",
    (f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} "
     f"FOR EACH STATEMENT EXECUTE FUNCTION {TABLE}_immutable()"),
)

COLUMNS = (
    ("nc_peering_agreements", "our_org", "TEXT DEFAULT ''"),
    ("nc_peering_agreements", "our_approver_id", "TEXT"),
    ("nc_peering_agreements", "peer_approver_id", "TEXT"),
    ("federal_ip_space_definitions", "initiating_approver_id", "TEXT"),
    ("federal_ip_space_definitions", "responding_approver_id", "TEXT"),
)


def _is_pg(conn) -> bool:
    from tools.db.storage import is_pg

    return is_pg(conn)


def _columns(conn, table: str, pg: bool) -> set | None:
    """Column names of ``table``, or None when it does not exist."""
    if pg:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name=?", (table,)).fetchall()
        names = {(r["column_name"] if hasattr(r, "keys") else r[0]) for r in rows}
        return names or None
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return None
    return {(r["name"] if hasattr(r, "keys") else r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def up(conn) -> dict:
    pg = _is_pg(conn)
    for stmt in DDL:
        conn.execute(stmt)
    for stmt in (PG_TRIGGERS if pg else SQLITE_TRIGGERS):
        conn.execute(stmt)
    actions = [f"{TABLE}: created, append-only"]
    for table, col, coltype in COLUMNS:
        have = _columns(conn, table, pg)
        if have is None:
            actions.append(f"{table}: absent (its CREATE TABLE carries {col})")
        elif col in have:
            actions.append(f"{table}.{col}: present")
        else:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype}")
            actions.append(f"{table}.{col}: added")
    conn.commit()
    print(f"{_TAG} " + "; ".join(actions))
    return {"status": "applied", "actions": actions}
