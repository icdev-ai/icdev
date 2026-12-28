# CUI // SP-CTI
"""Down for 20261207233158 -- a no-op: dropping created_by would discard who created each row."""
from __future__ import annotations


def down(conn=None) -> dict:
    return {"status": "skipped", "reason": "created_by records the verified creator; it is kept"}
