# CUI // SP-CTI
"""Create ai_system_suspensions and admit its audit event type (aia-act-01).

The ledger a named person writes to suspend or resume ONE AI use case; the router
refuses a suspended use case's llm functions. Append-only: the latest row per
(project_id, use_case) is the current state. The DDL is
tools.compliance.ai_suspension.SCHEMA_SQL, whose CHECK values come from the module's
constants.

In the same migration, audit_trail's event_type CHECK is regenerated from
VALID_EVENT_TYPES so it admits ``ai.system_suspension``: every suspend/resume writes
that audit row in the ledger row's transaction, and a database holding the table but
refusing the event type would refuse every act. Doing both here keeps the two from
ever existing apart. ``rebuild_event_type_constraint`` is a no-op on SQLite, where a
fresh database takes the CHECK from init_icdev_db.py, generated from the same tuple.
"""
from __future__ import annotations


def up(conn) -> dict:
    from tools.audit.audit_logger import rebuild_event_type_constraint
    from tools.compliance.ai_suspension import SCHEMA_SQL

    for statement in (s.strip() for s in SCHEMA_SQL.split(";")):
        if statement:
            conn.execute(statement)
    rebuilt = rebuild_event_type_constraint(conn)
    return {"status": "applied", "event_type_constraint_rebuilt": bool(rebuilt)}
