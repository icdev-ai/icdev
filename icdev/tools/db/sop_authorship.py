#!/usr/bin/env python3
# CUI // SP-CTI
"""SOP authorship logs and the two-person rule, shared by the canvas SOP stores (R15-2).

R2f-2 gave the infra canvas an append-only ``idc_sop_authorship`` log of the VERIFIED
user who created or edited each SOP, so its approve/reject routes can refuse an author
as the decider. R15 put a decision role and the verified decider on four more canvases
(boundary, migration, observability, security) but they recorded no authorship, so the
rule could not be checked there. This is R2f-2's mechanism with the table as a
parameter: ``<prefix>_sop_authorship`` per canvas, created with the canvas schema,
append-only at the database (tools.db.append_only), and probed BEFORE any write so a
missing log can never leave an SOP created or edited unattributed.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

_NAME = re.compile(r"^[a-z][a-z0-9_]*_sop_authorship$")


class AuthorshipLogMissing(RuntimeError):
    """The authorship log does not exist, so authorship cannot be recorded or the
    two-person rule checked. Writes and decisions refuse rather than proceed."""


def _table(name: str) -> str:
    if not _NAME.match(name):
        raise ValueError(f"not an SOP authorship table: {name!r}")
    return name


def ddl(table: str) -> tuple:
    """The CREATE statements for an authorship log (both backends)."""
    t = _table(table)
    return (
        f"""CREATE TABLE IF NOT EXISTS {t} (
    id              TEXT PRIMARY KEY,
    sop_id          TEXT NOT NULL,
    actor           TEXT NOT NULL,
    action          TEXT NOT NULL CHECK (action IN ('created','updated')),
    recorded_at     TEXT DEFAULT CURRENT_TIMESTAMP
)""",
        f"CREATE INDEX IF NOT EXISTS idx_{t}_sop ON {t}(sop_id)",
    )


def ensure(conn, table: str) -> None:
    """Create the log if needed and make it append-only at the database."""
    from tools.db.append_only import guard

    for stmt in ddl(table):
        conn.execute(stmt)
    guard(conn, _table(table))
    conn.commit()


def _missing_hint(table: str) -> str:
    return (f"{table} is missing: run `python tools/db/migrate.py --up` (PostgreSQL) "
            "or the canvas's init_db (SQLite canvas database)")


def _is_missing_table(exc, table: str) -> bool:
    if getattr(exc, "pgcode", None) == "42P01":  # undefined_table
        return True
    msg = str(exc).lower()
    return table in msg and ("no such table" in msg or "does not exist" in msg)


def require(conn, table: str) -> None:
    """Probe the log BEFORE any write; AuthorshipLogMissing if it does not exist."""
    t = _table(table)
    try:
        conn.execute(f"SELECT 1 FROM {t} WHERE 1=0").fetchall()  # nosec B608 -- validated name
    except Exception as exc:
        if _is_missing_table(exc, t):
            raise AuthorshipLogMissing(_missing_hint(t)) from exc
        raise


def record(conn, table: str, sop_id: str, actor: str, action: str) -> None:
    """Append one authorship row (append-only: a correction is a new row)."""
    t = _table(table)
    conn.execute(
        f"INSERT INTO {t} (id, sop_id, actor, action, recorded_at) VALUES (%s,%s,%s,%s,%s)",  # nosec B608
        (str(uuid.uuid4()), sop_id, actor, action, datetime.now(timezone.utc).isoformat()),
    )


def contributors(conn, table: str, sop_id: str) -> set:
    """Everyone who ever created or edited this SOP -- whom the two-person rule refuses
    as its decider. Empty for SOPs older than the log."""
    require(conn, table)
    rows = conn.execute(f"SELECT DISTINCT actor FROM {_table(table)} WHERE sop_id=%s",  # nosec B608
                        (sop_id,)).fetchall()
    return {(r["actor"] if hasattr(r, "keys") else r[0]) for r in rows}


def decision_refusal(store, sop_id: str, decider: str):
    """``None`` if ``decider`` may approve or reject this SOP, else ``(status, error)``:
    403 for an author or editor (the two-person rule), 503 when the log is missing --
    never decide unchecked. ``store`` is the canvas's sops module."""
    try:
        authors = store.contributors(sop_id)
    except AuthorshipLogMissing as exc:
        return 503, str(exc)
    if decider in authors:
        return 403, "an author or editor of an SOP may not decide it"
    return None
