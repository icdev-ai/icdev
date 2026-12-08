# CUI // SP-CTI
"""Down for 20261207025944 -- deliberately a no-op: the table, and the default
credential it held, are not coming back."""
from __future__ import annotations


def down(conn=None) -> dict:
    return {"status": "skipped", "reason": "nc_users held only a default credential; it is not restored"}
