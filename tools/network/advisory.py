# [TEMPLATE: CUI // SP-CTI]
"""Network Canvas — CVE advisory data access."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from tools.network.db.init_db import get_connection


def list_advisories(
    vendor: str | None = None,
    severity: str | None = None,
    status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 500,
) -> list[dict]:
    conn = get_connection()
    try:
        sql = "SELECT * FROM nc_advisories WHERE 1=1"
        params: list = []
        if vendor:
            sql += " AND vendor = ?"
            params.append(vendor)
        if severity:
            sql += " AND severity = ?"
            params.append(severity)
        if status:
            sql += " AND status = ?"
            params.append(status)
        if date_from:
            sql += " AND published_date >= ?"
            params.append(date_from)
        if date_to:
            sql += " AND published_date <= ?"
            params.append(date_to)
        sql += " ORDER BY published_date DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_vendors() -> list[str]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT DISTINCT vendor FROM nc_advisories WHERE vendor != '' ORDER BY vendor"
        ).fetchall()
        return [r[0] for r in rows]
    finally:
        conn.close()


def column_types(conn, table: str) -> dict:
    """{column: type} as the database really has it.

    The advisory tables differ between installs: PostgreSQL ones built by
    migration 220 number their rows, the canvas schema uses text ids.
    """
    if getattr(conn, "_backend", "") == "postgresql":
        rows = conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = %s", (table,)
        ).fetchall()
        return {r[0]: r[1].lower() for r in rows}
    return {r[1]: r[2].lower() for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def insert_row(conn, table: str, values: dict) -> str:
    """Insert the columns of ``values`` that ``table`` has; return the new id.

    ``table`` and the keys of ``values`` come from code, never from a request.
    """
    columns = column_types(conn, table)
    row = {k: v for k, v in values.items() if k in columns}
    numbered = "int" in columns["id"]
    if not numbered:
        row["id"] = str(uuid.uuid4())
    sql = (f"INSERT INTO {table} ({', '.join(row)}) "  # nosec B608
           f"VALUES ({', '.join(['%s'] * len(row))})")
    if numbered:
        return str(conn.execute(sql + " RETURNING id", tuple(row.values())).fetchone()[0])
    conn.execute(sql, tuple(row.values()))
    return row["id"]


def get_advisory(advisory_id: str) -> dict | None:
    conn = get_connection()
    try:
        if "int" in column_types(conn, "nc_advisories").get("id", "") and not str(advisory_id).isdigit():
            return None
        row = conn.execute(
            "SELECT * FROM nc_advisories WHERE id = %s", (advisory_id,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_advisory(data: dict) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    try:
        adv_id = insert_row(conn, "nc_advisories", {
            "cve_id": data.get("cve_id", ""),
            "vendor": data.get("vendor", ""),
            "severity": data.get("severity", "medium"),
            "published_date": data.get("published_date", now[:10]),
            "total_devices": data.get("total_devices", 0),
            "impacted_devices": data.get("impacted_devices", 0),
            "remediation_pct": data.get("remediation_pct", 0.0),
            "data_source": data.get("data_source", "manual"),
            "hitl_status": data.get("hitl_status", "pending"),
            "description": data.get("description", ""),
            "remediation_guidance": data.get("remediation_guidance", ""),
            "status": data.get("status", "open"),
            "created_at": now,
            "updated_at": now,
        })
        conn.commit()
    finally:
        conn.close()
    return get_advisory(adv_id)
