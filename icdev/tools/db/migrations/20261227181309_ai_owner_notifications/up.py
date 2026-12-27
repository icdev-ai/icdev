# CUI // SP-CTI
"""Create ai_owner_notifications and admit its audit event type (aia-act-03).

The append-only sent-log the owner-notification sweep dedupes against: one row per
send (notified / reminded) and one per cleared condition; the latest row per
(project_id, use_case, trigger_kind, subject) is the state. The DDL is
tools.compliance.ai_owner_notifications.SCHEMA_SQL, whose CHECK values come from
the module's constants.

audit_trail's event_type CHECK is regenerated from VALID_EVENT_TYPES in the same
migration so it admits ``ai.owner_notification``: every send writes that audit row
in the log row's transaction. ``rebuild_event_type_constraint`` is a no-op on
SQLite, where a fresh database takes the CHECK from init_icdev_db.py.
"""
from __future__ import annotations


def up(conn) -> dict:
    from tools.audit.audit_logger import rebuild_event_type_constraint
    from tools.compliance.ai_owner_notifications import SCHEMA_SQL

    for statement in (s.strip() for s in SCHEMA_SQL.split(";")):
        if statement:
            conn.execute(statement)
    rebuilt = rebuild_event_type_constraint(conn)
    return {"status": "applied", "event_type_constraint_rebuilt": bool(rebuilt)}
