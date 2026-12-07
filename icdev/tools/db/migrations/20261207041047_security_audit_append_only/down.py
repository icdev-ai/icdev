# CUI // SP-CTI
"""Down for 20261207041047 -- deliberately a no-op: the security audit tables do not become mutable again."""
from __future__ import annotations


def down(conn=None) -> dict:
    return {"status": "skipped", "reason": "the security audit tables stay append-only"}
