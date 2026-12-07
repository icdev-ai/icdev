# [TEMPLATE: CUI // SP-CTI]
"""Network Canvas — Exception registry with ISSO/ISSM/AO approval chain."""
from __future__ import annotations

from datetime import datetime, timezone

from tools.network.db.init_db import get_connection


def list_exceptions(status: str | None = None, limit: int = 500) -> list[dict]:
    conn = get_connection()
    try:
        sql = "SELECT * FROM nc_exceptions WHERE 1=1"
        params: list = []
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def file_exception(data: dict) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    advisory_id = data.get("advisory_id")
    if advisory_id is not None:
        try:
            advisory_id = int(advisory_id)
        except (TypeError, ValueError):
            advisory_id = None
    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO nc_exceptions
               (device_id, device_name, exception_type, risk_acceptance_level,
                justification, expiry_date, advisory_id, status, updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                data.get("device_id", ""),
                data.get("device_name", ""),
                data.get("exception_type", "risk-acceptance"),
                data.get("risk_level", "medium"),
                data.get("justification", ""),
                data.get("expiry_date") or None,
                advisory_id,
                "pending",
                now,
            ),
        )
        conn.commit()
        new_id = cur.lastrowid
        row = conn.execute("SELECT * FROM nc_exceptions WHERE id = %s", (new_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()


_APPROVAL_LEVELS = {
    "isso": ("isso_approved", "isso_approved_by", "isso_approved_at", "isso-approved"),
    "issm": ("issm_approved", "issm_approved_by", "issm_approved_at", "issm-approved"),
    "ao":   ("ao_approved",   "ao_approved_by",   "ao_approved_at",   "fully-approved"),
}


#: R28: the chain is strict -- each level acts only on the status the previous one
#: left, so ISSO, then ISSM, then AO.
_REQUIRED_STATUS = {"isso": "pending", "issm": "isso-approved", "ao": "issm-approved"}


#: R28: the roles that hold a level of the chain -- one each. Gated on these and
#: not on security_decision_roles(): `ao` (the Authorizing Official) has no other
#: power, and admin does not stand in for any level.
EXCEPTION_CHAIN_ROLES = tuple(_APPROVAL_LEVELS)


def level_for_role(role: str) -> str | None:
    """R28: the approval level a VERIFIED role holds -- isso, issm or ao, and nothing
    else (an admin does not stand in for any level)."""
    return role if role in _APPROVAL_LEVELS else None


def approve_exception(exc_id: int | str, level: str, approver: str) -> dict:
    """Approve one level of the chain (R28).

    Raises LookupError (no such exception) or ValueError (unknown level, out of
    order, or an approver who already approved an earlier level) before writing.
    """
    if level not in _APPROVAL_LEVELS:
        raise ValueError(f"Unknown approval level: {level}")
    if not approver:
        raise ValueError("an approver is required")
    col_flag, col_by, col_at, new_status = _APPROVAL_LEVELS[level]
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM nc_exceptions WHERE id = %s", (exc_id,)).fetchone()
        if row is None:
            raise LookupError(f"exception {exc_id} not found")
        current = dict(row)
        if current.get("status") != _REQUIRED_STATUS[level]:
            raise ValueError(f"exception is {current.get('status')}; the {level.upper()} level approves "
                             f"only a {_REQUIRED_STATUS[level]} exception (ISSO, then ISSM, then AO)")
        earlier = {current.get(_APPROVAL_LEVELS[lv][1]) for lv in _APPROVAL_LEVELS if lv != level}
        if approver in earlier:
            raise ValueError("each level must be approved by a different person")
        now = datetime.now(timezone.utc).isoformat()
        # R28 (review round 16): the order AND the distinct-person rule are IN the
        # UPDATE. Read-then-write let two concurrent ISSM approvals both succeed.
        others = [_APPROVAL_LEVELS[lv][1] for lv in _APPROVAL_LEVELS if lv != level]
        distinct = "".join(f" AND COALESCE({c}, '') <> %s" for c in others)
        cur = conn.execute(
            f"""UPDATE nc_exceptions
                SET {col_flag}=1, {col_by}=%s, {col_at}=%s, status=%s, updated_at=%s
                WHERE id=%s AND status=%s{distinct}""",  # nosec B608 - column names are module constants
            (approver, now, new_status, now, exc_id, _REQUIRED_STATUS[level], *([approver] * len(others))),
        )
        if getattr(cur, "rowcount", 1) != 1:
            conn.rollback()
            raise ValueError("exception was approved concurrently at this level; reload and retry")
        conn.commit()
        row = conn.execute("SELECT * FROM nc_exceptions WHERE id = %s", (exc_id,)).fetchone()
        return dict(row) if row else {}
    finally:
        conn.close()
