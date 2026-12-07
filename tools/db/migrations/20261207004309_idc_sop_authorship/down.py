# CUI // SP-CTI
"""Rollback 20261207004309 — drop the infra SOP authorship log, only while it is empty.

The log is the record of who wrote each SOP; dropping a populated one would erase
audit history, so the rollback refuses instead.
"""
from __future__ import annotations

TABLE = "idc_sop_authorship"


def down(conn) -> dict:
    from tools.db.storage import is_pg

    try:
        rows = conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
    except Exception:  # noqa: BLE001 -- absent table: nothing to roll back
        conn.rollback()
        rows = 0
    if rows:
        raise RuntimeError(f"{TABLE} holds {rows} authorship row(s); refusing to drop audit history")
    conn.execute(f"DROP TABLE IF EXISTS {TABLE}")
    if is_pg(conn):
        conn.execute(f"DROP FUNCTION IF EXISTS {TABLE}_immutable()")
    conn.commit()
    return {"status": "rolled_back"}
