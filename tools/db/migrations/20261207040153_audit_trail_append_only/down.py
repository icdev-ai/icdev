# CUI // SP-CTI
"""Down for 20261207040153 -- deliberately a no-op: the audit trail does not become mutable again."""
from __future__ import annotations


def down(conn=None) -> dict:
    return {"status": "skipped", "reason": "the audit trail stays append-only"}
