# CUI // SP-CTI
"""Migration 20261225232746 -- objects whose migrations are recorded applied but are absent (svc-fu-05).

Measured on the reference database (2026-12-25): ``schema_migrations`` records 213,
214 and 293 as applied, and the objects they create are not there. 213 created
``usage_events`` and stopped before ``usage_daily_rollup``; 214 never added
``tenants.billing_status``; 293 never created ``divergence_idea_scores``. Their
recorded checksums match no revision of their files in git -- each ran from
content that was never committed here -- so re-running them by version is not
possible, and their writers (genesis/reflexes/usage_rollup.py,
billing/stripe_handler.py, quality/divergence_critic.py) fail against a database
that says it is current.

This creates exactly what those three declare, idempotently: a database that
already has an object keeps it untouched. The shapes are copied from 213, 214 and
293 as they stand on main.
"""
from __future__ import annotations

_TAG = "[20261225232746_reconcile_recorded_but_absent]"

_BILLING_STATUS = ("active", "past_due", "cancelled", "unknown")

TABLES = (
    ("usage_daily_rollup", """
CREATE TABLE IF NOT EXISTS usage_daily_rollup (
    tenant_id      TEXT NOT NULL,
    event_type     TEXT NOT NULL,
    model          TEXT NOT NULL DEFAULT '',
    rollup_date    TEXT NOT NULL,
    total_quantity REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (tenant_id, event_type, model, rollup_date)
)""", ("CREATE INDEX IF NOT EXISTS idx_usage_rollup_tenant ON usage_daily_rollup(tenant_id, rollup_date)",)),
    ("divergence_idea_scores", """
CREATE TABLE IF NOT EXISTS divergence_idea_scores (
    id                 TEXT PRIMARY KEY,
    trace_id           TEXT NOT NULL,
    function           TEXT NOT NULL,
    idea_index         INTEGER NOT NULL,
    frame              TEXT DEFAULT '',
    idea_text          TEXT NOT NULL,
    novelty            TEXT DEFAULT 'unknown',
    viability          TEXT DEFAULT 'unknown',
    fit                TEXT DEFAULT 'unknown',
    composite          REAL DEFAULT 0.0,
    rationale          TEXT DEFAULT '',
    vocabulary_version TEXT DEFAULT '',
    tenant_id          TEXT NOT NULL DEFAULT 'default',
    classification     TEXT NOT NULL DEFAULT 'CUI'
        CHECK (classification IN ('PUBLIC', 'CUI', 'ECI', 'SECRET', 'TOP SECRET', 'TOP SECRET//SCI')),
    created_at         TEXT
)""", ("CREATE INDEX IF NOT EXISTS idx_divergence_scores_trace ON divergence_idea_scores (trace_id)",
       "CREATE INDEX IF NOT EXISTS idx_divergence_scores_tenant ON divergence_idea_scores (tenant_id)")),
)


def _is_pg(conn) -> bool:
    from tools.db.storage import is_pg
    return is_pg(conn)


def _columns(conn, table: str, pg: bool):
    if pg:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s", (table,)).fetchall()
        names = {(r["column_name"] if hasattr(r, "keys") else r[0]) for r in rows}
        return names or None
    # pg-portability: sqlite-only path -- the SQLite branch of the pg check above.
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {(r["name"] if hasattr(r, "keys") else r[1]) for r in rows} or None


def up(conn) -> dict:
    pg = _is_pg(conn)
    created = []
    for table, ddl, indexes in TABLES:
        if _columns(conn, table, pg) is None:
            created.append(table)
        conn.execute(ddl)
        for index in indexes:
            conn.execute(index)
    have = _columns(conn, "tenants", pg)
    if have is not None and "billing_status" not in have:
        check = ", ".join(f"'{s}'" for s in _BILLING_STATUS)
        conn.execute("ALTER TABLE tenants ADD COLUMN billing_status TEXT NOT NULL DEFAULT 'unknown' "
                     f"CHECK (billing_status IN ({check}))")
        created.append("tenants.billing_status")
    conn.commit()
    print(f"{_TAG} created: {created or 'nothing'}")
    return {"status": "applied", "created": created}
