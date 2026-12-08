# CUI // SP-CTI
"""Down for 20261207011611 -- deliberately a no-op.

The membership log is the record of who could sign for which party when an
approval was given, and the approver columns hold those approvals; dropping either
would erase audit history.
"""
from __future__ import annotations


def down(conn=None) -> dict:
    return {"status": "skipped",
            "reason": "dropping the membership log or the approver columns would erase audit history"}
