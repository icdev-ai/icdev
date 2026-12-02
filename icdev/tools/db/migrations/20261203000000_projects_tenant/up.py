# CUI // SP-CTI
"""Migration 20261203000000 — a project carries its tenant (icx-sec-02).

Every modernisation record is a project's: a legacy application names its ``project_id``, and its assessments and
plans name the application. Until now ``projects`` had no tenant, so nothing could say whose a modernisation record
was, and the twin's threads to them (``legacy_app``, ``mdz_assessment``, ``migration_plan``) resolved for anyone
holding an id. This adds ``projects.tenant_id`` and ``mc_projects.tenant_id`` (the CAM projects a refactor job runs
under, where they share this database) and gives an existing project its creator's tenant.

A project whose creator is no person with a tenant (``icdev-cli``, ``icdev-yaml``, a seed) keeps NULL. The rule reads
NULL as the single tenant's on a single-tenant install and no one's on a shared one
(``tools/saas/auth/middleware.item_org``), so nothing here writes a value that depends on how the install is run.

Idempotent on SQLite and PostgreSQL: a column already present is left alone, and the backfill only touches NULL rows.
A database with no ``projects`` table has nothing to change.
"""
from __future__ import annotations

_TAG = "[20261203000000_projects_tenant]"

BACKFILL = (
    "UPDATE projects SET tenant_id = (SELECT u.tenant_id FROM dashboard_users u WHERE u.id = projects.created_by) "
    "WHERE (tenant_id IS NULL OR tenant_id = '') AND EXISTS (SELECT 1 FROM dashboard_users u "
    "WHERE u.id = projects.created_by AND u.tenant_id IS NOT NULL AND u.tenant_id <> '')"
)


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001
        pass


def _has(conn, table: str, column: str | None = None) -> bool:
    """Does ``table`` (and ``column``) exist? A probe SELECT: the same SQL on both backends."""
    try:
        conn.execute(f"SELECT {column or '*'} FROM {table} WHERE 1 = 0").fetchall()  # nosec B608 — fixed names
        return True
    except Exception:  # noqa: BLE001
        _rollback(conn)
        return False


def _add_tenant(conn, table: str) -> str:
    if not _has(conn, table):
        return "absent"
    if _has(conn, table, "tenant_id"):
        return "present"
    conn.execute(f"ALTER TABLE {table} ADD COLUMN tenant_id TEXT")  # nosec B608 — fixed names
    conn.commit()
    return "added"


def up(conn) -> dict:
    projects = _add_tenant(conn, "projects")
    mc = _add_tenant(conn, "mc_projects")
    rows = 0
    if projects != "absent" and _has(conn, "dashboard_users", "tenant_id"):
        cur = conn.execute(BACKFILL)
        conn.commit()
        rows = getattr(cur, "rowcount", 0) or 0
    print(f"{_TAG} projects.tenant_id {projects}, mc_projects.tenant_id {mc}; "
          f"projects given their creator's tenant: {rows}")
    return {"status": "applied", "projects": projects, "mc_projects": mc, "rows": rows}
