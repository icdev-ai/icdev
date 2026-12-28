# CUI // SP-CTI
"""Down for 20261207220907 -- deliberately a no-op: the canvas audit tables do not become mutable again."""
from __future__ import annotations


def down(conn=None) -> dict:
    return {"status": "skipped", "reason": "the canvas audit tables stay append-only"}
