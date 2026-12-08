# CUI // SP-CTI
"""Down for 20261206210125 -- deliberately a no-op.

Narrowing dashboard_users.role back would reject any user who by then holds issm,
security_officer or compliance_officer, so the ADD CONSTRAINT would fail or those
users would have to be deleted. A widened CHECK is not a state worth rolling back
to (the same reasoning as 20260803204235's down).
"""
from __future__ import annotations


def down(conn=None) -> dict:
    return {"status": "skipped",
            "reason": "narrowing the role CHECK would reject users who hold the new roles"}
