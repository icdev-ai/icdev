# CUI // SP-CTI
"""Which organisation a platform user may sign for (R22b).

Peering agreements and IP-space definitions are approved by TWO parties, each an
organisation named on the record. A party's approval must come from a decision-role
holder who is a MEMBER of that party's organisation -- and nothing linked a platform
user to an organisation, so the party was whatever the request body said.

Membership is an append-only log of ``grant`` and ``revoke`` events written only by
an administrator (the route enforces ``require_role("admin")``); a user is a member
of an organisation when their latest event for it is a ``grant``. The log refuses
UPDATE and DELETE at the database (SQLite RAISE(ABORT) / PostgreSQL trigger), so a
membership that was in force when an approval was given stays on record.

Organisation names are compared case-insensitively with surrounding whitespace
removed, because the party fields are free text typed into a form.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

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


def norm(org: str | None) -> str:
    return " ".join((org or "").split()).casefold()


def ensure_schema(conn) -> None:
    """Create the log and its append-only triggers (idempotent)."""
    from tools.db.storage import is_pg

    for stmt in DDL:
        conn.execute(stmt)
    for stmt in (PG_TRIGGERS if is_pg(conn) else SQLITE_TRIGGERS):
        conn.execute(stmt)


def record(conn, user_id: str, org_name: str, event: str, actor: str, reason: str = "") -> dict:
    """Append one grant/revoke. ``actor`` is the verified administrator."""
    if event not in ("grant", "revoke"):
        raise ValueError("event must be 'grant' or 'revoke'")
    if not (user_id and org_name.strip() and actor):
        raise ValueError("user_id, org_name and actor are required")
    if event == "grant" and actor == user_id:
        # review round 16: an admin could grant itself both orgs and approve both sides
        raise ValueError("an administrator cannot grant a membership to themselves")
    row = {"id": str(uuid.uuid4()), "user_id": user_id, "org_name": org_name.strip(), "event": event,
           "actor": actor, "reason": reason, "recorded_at": datetime.now(timezone.utc).isoformat()}
    conn.execute(
        f"INSERT INTO {TABLE} (id, user_id, org_name, event, actor, reason, recorded_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        tuple(row.values()),
    )
    return row


def orgs_of(conn, user_id: str) -> set:
    """Normalised names of the organisations ``user_id`` is currently a member of."""
    rows = conn.execute(
        f"SELECT org_name, event FROM {TABLE} WHERE user_id = %s ORDER BY recorded_at, id",
        (user_id,),
    ).fetchall()
    latest: dict = {}
    for r in rows:
        r = dict(r) if hasattr(r, "keys") else {"org_name": r[0], "event": r[1]}
        latest[norm(r["org_name"])] = r["event"]
    return {org for org, ev in latest.items() if ev == "grant"}


def sides_for(conn, user_id: str, parties: dict) -> list:
    """The party keys of ``parties`` ({side: org name}) whose organisation
    ``user_id`` belongs to. An empty org name matches nobody."""
    mine = orgs_of(conn, user_id)
    return [side for side, org in parties.items() if norm(org) and norm(org) in mine]
