# CUI // SP-CTI
"""Down for 20261208000738 -- deliberately a no-op: SOP authorship logs are append-only evidence."""
from __future__ import annotations


def down(conn=None) -> dict:
    return {"status": "skipped", "reason": "the SOP authorship logs are append-only and stay"}
