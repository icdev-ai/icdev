# CUI // SP-CTI
"""Create ai_risk_acceptances and admit its audit event type (aia-act-02).

The ledger a named person writes to accept, for a limited time, a risk on ONE AI use
case instead of suspending it, or to revoke that acceptance. Append-only: the latest
row per (project_id, use_case, scope) is the current state, and an acceptance whose
expires_at has passed is inactive at read time. The DDL is
tools.compliance.ai_risk_acceptance.SCHEMA_SQL, whose CHECK values come from the
module's constants.

As in aia-act-01, audit_trail's event_type CHECK is regenerated from
VALID_EVENT_TYPES in the same migration so it admits ``ai.risk_acceptance``: every
accept/revoke writes that audit row in the ledger row's transaction.
``rebuild_event_type_constraint`` is a no-op on SQLite, where a fresh database takes
the CHECK from init_icdev_db.py, generated from the same tuple.
"""
from __future__ import annotations


def up(conn) -> dict:
    from tools.audit.audit_logger import rebuild_event_type_constraint
    from tools.compliance.ai_risk_acceptance import SCHEMA_SQL

    for statement in (s.strip() for s in SCHEMA_SQL.split(";")):
        if statement:
            conn.execute(statement)
    rebuilt = rebuild_event_type_constraint(conn)
    return {"status": "applied", "event_type_constraint_rebuilt": bool(rebuilt)}
