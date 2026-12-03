#!/usr/bin/env python3
# CUI // SP-CTI
"""Assign a project's tenant -- an admin's act, recorded (icx-sec-03).

A project carries its tenant (``projects.tenant_id``, migration 20261203000000), and every modernisation record is
held to it (``tools/modernization/visibility``). The migration gave an existing project its creator's tenant, but a
project made from the CLI records ``created_by = 'icdev-cli'``, so on most installs it matched nothing: those projects
keep no tenant, which a single-tenant install reads as its one tenant's and a SHARED install reads as NO ONE's. Their
tenant is not guessed. An admin assigns it here, by name, with a reason, and the assignment is written to the audit
trail in the same transaction as the change (append-only, hash-chained): either both happen or neither does.

    python tools/project/project_tenant.py --list-unassigned [--json]
    python tools/project/project_tenant.py --assign <project id> --tenant <tenant> --by <admin id or email> \\
        --reason "<why this project is this tenant's>" [--reassign] [--json]

Refused (exit 2, nothing written):
  * ``--by`` is not an active person with the ``admin`` role (read from ``dashboard_users``);
  * the tenant is no tenant a person belongs to (``dashboard_users.tenant_id``) -- assigning one would make the
    project no reader's, which is what this tool exists to undo;
  * the project does not exist, or already has a tenant (``--reassign`` moves it; the audit row names both);
  * no reason.

The runbook is ``docs/features/icx-sec-03-tenant-held-modernisation.md`` ("Assigning a project's tenant").
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

TENANT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")


class Refused(Exception):
    """An assignment that is not made; nothing was written."""


def _connection():
    from tools.db.storage import get_connection

    return get_connection()


def _admin(conn, who: str) -> dict:
    rows = conn.execute("SELECT id, email, role, status FROM dashboard_users WHERE id = %s OR email = %s",
                        (who, who)).fetchall()
    people = [dict(r) if hasattr(r, "keys") else dict(zip(("id", "email", "role", "status"), tuple(r)))
              for r in rows]
    if len(people) != 1:
        raise Refused(f"{who!r} is not one person here")
    p = people[0]
    if str(p.get("role") or "") != "admin" or str(p.get("status") or "active") != "active":
        raise Refused(f"{who!r} is not an active admin: only an admin assigns a project's tenant")
    return p


def _known_tenant(conn, tenant: str) -> bool:
    return conn.execute("SELECT 1 FROM dashboard_users WHERE tenant_id = %s LIMIT 1", (tenant,)).fetchone() is not None


def unassigned(conn=None) -> list[dict]:
    """Projects that record no tenant: the single tenant's on a single-tenant install, no one's on a shared one."""
    own = conn is None
    conn = conn or _connection()
    try:
        rows = conn.execute("SELECT id, name, created_by, created_at FROM projects "
                            "WHERE tenant_id IS NULL OR tenant_id = '' ORDER BY created_at, id").fetchall()
        return [{"id": r[0], "name": r[1], "created_by": r[2], "created_at": str(r[3] or "")} for r in rows]
    finally:
        if own:
            conn.close()


def assign(project_id: str, tenant: str, *, by: str, reason: str, reassign: bool = False, conn=None) -> dict:
    """Give ``project_id`` the tenant ``tenant``, as admin ``by``, for ``reason``; audited in the same transaction.
    Raises :class:`Refused` (nothing written)."""
    from tools.audit.audit_logger import log_event

    project_id, tenant, reason = str(project_id or "").strip(), str(tenant or "").strip(), str(reason or "").strip()
    if not reason:
        raise Refused("a reason is required: say why this project is this tenant's")
    if not TENANT_RE.match(tenant):
        raise Refused(f"{tenant!r} is not a tenant id")
    own = conn is None
    conn = conn or _connection()
    try:
        admin = _admin(conn, str(by or "").strip())
        if not _known_tenant(conn, tenant):
            raise Refused(f"no person belongs to tenant {tenant!r}: assigning it would make the project no one's")
        row = conn.execute("SELECT id, tenant_id FROM projects WHERE id = %s", (project_id,)).fetchone()
        if row is None:
            raise Refused(f"no project {project_id}")
        before = str(row[1] or "").strip() or None
        if before == tenant:
            raise Refused(f"project {project_id} is already tenant {tenant}'s")
        if before is not None and not reassign:
            raise Refused(f"project {project_id} is tenant {before}'s: pass --reassign to move it")
        conn.execute("UPDATE projects SET tenant_id = %s WHERE id = %s", (tenant, project_id))
        details = {"project_id": project_id, "tenant_before": before, "tenant_after": tenant, "reason": reason,
                   "by": admin["id"], "tool": "tools/project/project_tenant.py", "card": "icx-sec-03"}
        # log_event commits the connection's transaction, the UPDATE with it; if it fails it rolls both back.
        audit_id = log_event("project_updated", admin["id"], f"project_tenant_assigned: {project_id} -> {tenant}",
                             project_id=project_id, details=details, conn=conn, raise_on_error=True)
        return {"status": "assigned", "audit_id": audit_id, **details}
    except Exception:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    finally:
        if own:
            conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Assign a project's tenant (admin only, audited)")
    ap.add_argument("--list-unassigned", action="store_true", help="projects that record no tenant")
    ap.add_argument("--assign", metavar="PROJECT_ID", help="the project to assign")
    ap.add_argument("--tenant", help="the tenant it is")
    ap.add_argument("--by", help="the admin assigning it (their dashboard user id or email)")
    ap.add_argument("--reason", default="", help="why this project is this tenant's (required)")
    ap.add_argument("--reassign", action="store_true", help="move a project that already has a tenant")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.list_unassigned:
        out: object = unassigned()
        code = 0
    elif a.assign:
        try:
            out, code = assign(a.assign, a.tenant or "", by=a.by or "", reason=a.reason, reassign=a.reassign), 0
        except Refused as exc:
            out, code = {"status": "refused", "error": str(exc)}, 2
    else:
        ap.error("--list-unassigned or --assign")
        return 2
    print(json.dumps(out, indent=2, default=str) if a.json or not isinstance(out, dict) else
          "\n".join(f"{k}: {v}" for k, v in out.items()))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
