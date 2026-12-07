# CUI // SP-CTI
"""Migration 20261207004309 — the infra-canvas SOP authorship log (R2f-2).

``idc_sop_authorship`` records the VERIFIED user who created or edited an infra SOP,
so the two-person rule can refuse them as its approver or rejecter. It used to be
created only by ``tools/infra_canvas/db/init_db.py``, which nothing runs at startup,
so on an existing database every infra SOP create, update and decision raised.

Append-only at the DATABASE, not only in the PreToolUse hook: SQLite RAISE(ABORT)
triggers or a PostgreSQL trigger function refuse UPDATE and DELETE (the
``wf_declared_decisions`` pattern). On PostgreSQL the infra canvas uses the shared
icdev database, so this migration reaches its tables; a SQLite deployment keeps the
canvas in ``data/infra_canvas.db``, where ``init_db`` applies the same triggers.

Every statement is IF NOT EXISTS / OR REPLACE, so a re-run converges. The PG
message is concatenated rather than a RAISE format string (the storage layer
rewrites ``%`` in SQL text).
"""
from __future__ import annotations

_TAG = "[20261207004309_idc_sop_authorship]"
TABLE = "idc_sop_authorship"

DDL = (
    f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    id              TEXT PRIMARY KEY,
    sop_id          TEXT NOT NULL,
    actor           TEXT NOT NULL,
    action          TEXT NOT NULL CHECK (action IN ('created','updated')),
    recorded_at     TEXT DEFAULT CURRENT_TIMESTAMP
)""",
    f"CREATE INDEX IF NOT EXISTS idx_{TABLE}_sop ON {TABLE}(sop_id)",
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
)


def _is_pg(conn) -> bool:
    from tools.db.storage import is_pg

    return is_pg(conn)


def up(conn) -> dict:
    for stmt in DDL:
        conn.execute(stmt)
    for stmt in (PG_TRIGGERS if _is_pg(conn) else SQLITE_TRIGGERS):
        conn.execute(stmt)
    conn.commit()
    print(f"{_TAG} {TABLE} created, append-only")
    return {"status": "applied", "tables": [TABLE]}
