# CUI // SP-CTI
"""Rollback 20261203000000 — nothing: dropping a tenant would make every project's records no one's or everyone's,
and which rows were NULL before is not recorded."""
from __future__ import annotations


def down(conn) -> dict:
    return {"status": "irreversible", "reason": "a project's tenant is not cleared again"}
