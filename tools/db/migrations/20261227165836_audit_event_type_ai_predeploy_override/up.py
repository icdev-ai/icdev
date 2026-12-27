#!/usr/bin/env python3
# CUI // SP-CTI
"""Re-derive audit_trail.event_type CHECK from VALID_EVENT_TYPES (aia-eval-03).

Admits ``ai.predeploy_gate_override``: the append-only record of a deliberate,
time-boxed override of the AI pre-deployment gate, written by
tools/compliance/ai_predeploy_gate.py::record_override with raise_on_error=True.
Without this rebuild PostgreSQL refuses the row and the override is refused with
it -- which is the safe direction, but it would make the override unusable.

The body is just the rebuild call, per the template in
20260802205402_audit_event_type_procurement_vehicle.
"""
from __future__ import annotations

from tools.audit.audit_logger import (
    VALID_EVENT_TYPES,
    rebuild_event_type_constraint,
)
from tools.db.storage import get_connection

NAME = "20261227165836_audit_event_type_ai_predeploy_override"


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
