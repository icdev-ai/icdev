#!/usr/bin/env python3
# CUI // SP-CTI
"""Re-derive audit_trail.event_type CHECK from VALID_EVENT_TYPES (svc-fu-24).

Admits the 21 ``<FRAMEWORK_ID>_assessed`` event types that
tools/compliance/base_assessor.py writes after every ``assess()``. None was ever
admitted, so the CHECK refused every assessment's audit row and the writer swallowed
the refusal: no compliance assessment has ever left an audit record.

The body is just the rebuild call, per the template in
20261227165836_audit_event_type_ai_predeploy_override.
"""
from __future__ import annotations

from tools.audit.audit_logger import (
    VALID_EVENT_TYPES,
    rebuild_event_type_constraint,
)
from tools.db.storage import get_connection

NAME = "20261227210846_audit_event_type_assessor_assessed"


def up(conn=None) -> None:
    """Rebuild the constraint from the constant. ``conn`` is caller-owned when passed."""
    owned = conn is None
    if owned:
        conn = get_connection()
    try:
        if rebuild_event_type_constraint(conn):
            print(f"[{NAME}] up: audit_trail_event_type_check rebuilt with "
                  f"{len(VALID_EVENT_TYPES)} event types")
        else:
            print(f"[{NAME}] up: SQLite -- no-op (CHECK is generated at schema-init time)")
    finally:
        if owned:
            conn.close()


if __name__ == "__main__":
    up()
