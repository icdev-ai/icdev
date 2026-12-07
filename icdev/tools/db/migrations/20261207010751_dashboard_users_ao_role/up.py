# CUI // SP-CTI
"""Widen dashboard_users.role CHECK with the Authorizing Official role ``ao`` (R28).

R28 gives NDC security exceptions a strict ISSO -> ISSM -> AO approval chain, each
level held by the matching verified role (owner decision: a dedicated ``ao`` role,
assignable by an admin only, granted to nobody, and with no permission beyond the
AO level of that chain; admin does NOT stand in for it). This adds it to the
PostgreSQL CHECK.

PostgreSQL only, like migrations 247 and 20260803204235: SQLite cannot ALTER a
CHECK constraint without rebuilding the table. A FRESH SQLite database gets the
widened constraint from ``tools/db/init_icdev_db.py``'s CREATE TABLE; an EXISTING
SQLite database keeps its narrower CHECK until it is rebuilt, so the new role
cannot be assigned there yet. That is reported in this migration's actions.

Unlike 247, a failure is NOT swallowed: a CHECK that did not widen must fail the
migration, not report "applied" (ground rule 5).
"""
from __future__ import annotations

# The same vocabulary as tools/dashboard/auth.py::VALID_DASHBOARD_ROLES at the time
# of writing. Literal ON PURPOSE: a migration is a frozen historical statement.
# tests/test_decision_roles_assignable.py compares the two SETS.
_ROLES = (
    "admin", "pm", "developer", "isso", "co", "cor",
    "migration_engineer", "component_admin", "auditor", "ciso",
    "bd", "capture_mgr", "contract_mgr", "reviewer",
    "issm", "security_officer", "compliance_officer",
    "ao",
)


def _is_pg(conn) -> bool:
    return getattr(conn, "_backend", "sqlite") == "postgresql"


def _table_exists(conn, table: str) -> bool:
    if _is_pg(conn):
        row = conn.execute(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema='public' AND table_name=?",
            (table,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ).fetchone()
    return row is not None


def up(conn) -> dict:
    if not _table_exists(conn, "dashboard_users"):
        return {"status": "skipped", "reason": "dashboard_users absent"}
    if not _is_pg(conn):
        return {"status": "skipped",
                "reason": "SQLite: a fresh database gets the widened CHECK from "
                          "init_icdev_db.py; an existing one keeps the narrower CHECK "
                          "until rebuilt, so ao "
                          "cannot be assigned there yet"}
    row = conn.execute(
        "SELECT pg_get_constraintdef(c.oid) AS def "
        "FROM pg_constraint c JOIN pg_class t ON c.conrelid = t.oid "
        "WHERE t.relname = ? AND c.conname = ?",
        ("dashboard_users", "dashboard_users_role_check"),
    ).fetchone()
    current = dict(row).get("def", "") if row else ""
    if current and all(f"'{r}'" in current for r in _ROLES):
        return {"status": "applied", "actions": ["role_check: already current"]}
    conn.execute("ALTER TABLE dashboard_users DROP CONSTRAINT IF EXISTS dashboard_users_role_check")
    role_list = ", ".join(f"'{r}'::text" for r in _ROLES)
    conn.execute(
        "ALTER TABLE dashboard_users ADD CONSTRAINT dashboard_users_role_check "
        f"CHECK (role = ANY (ARRAY[{role_list}]))"
    )
    conn.commit()
    return {"status": "applied", "actions": [f"role_check: widened to {len(_ROLES)} roles"]}
