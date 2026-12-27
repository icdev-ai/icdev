# CUI // SP-CTI
"""The owner's security-decision roles can actually be assigned, and grant nothing else (R2g).

R2e (#2715) let only isso, issm, ciso, security_officer, compliance_officer or admin
make a security decision. But issm, security_officer and compliance_officer were not
in ``VALID_DASHBOARD_ROLES`` (nor the ``dashboard_users.role`` CHECK), and the admin
user-management API accepted only admin/pm/developer/isso/co -- so of the six, only
isso and admin could ever be held.

Now:
* the three are valid dashboard roles: the constant, ``init_icdev_db.py``'s CHECK, and
  a new migration that widens the PostgreSQL CHECK (literal, frozen role list);
* the admin API (still ``@require_role("admin")`` -- assignment stays an admin act;
  nobody is granted anything) accepts its five roles plus every role declared in
  ``args/security_decision_roles.yaml``, which also makes ciso assignable;
* the new roles get NO permissions beyond the security decisions unless explicitly
  declared: no ``require_role`` list, RBAC_MATRIX entry or role collection in the code
  names them, and the only declarations are ``compliance_officer`` in the
  ``default_roles`` of the aadc and bdc canvases (args/component_registry.yaml) --
  pinned here so a new grant is a visible diff.
"""
from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from flask import Flask, g

from tools.dashboard import auth as dash_auth

ROOT = Path(__file__).resolve().parents[1]
NEW_ROLES = {"issm", "security_officer", "compliance_officer"}
MIGRATION = ROOT / "tools" / "db" / "migrations" / "20261206210125_dashboard_users_security_decision_roles"


def test_every_decision_role_is_a_valid_dashboard_role():
    assert set(dash_auth.security_decision_roles()) <= set(dash_auth.VALID_DASHBOARD_ROLES)


def test_the_sqlite_create_table_check_admits_every_valid_role():
    sql = (ROOT / "tools" / "db" / "init_icdev_db.py").read_text(encoding="utf-8")
    block = sql[sql.index("CREATE TABLE IF NOT EXISTS dashboard_users"):]
    check = block[block.index("CHECK"):block.index(")", block.index("IN ("))]
    assert {r for r in dash_auth.VALID_DASHBOARD_ROLES if f"'{r}'" not in check} == set()


def _migration():
    spec = importlib.util.spec_from_file_location("r2g_up", MIGRATION / "up.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# test_the_new_migration_widens_to_exactly_the_valid_roles moved to
# tests/test_ndc_exception_chain.py (R28): 20261207010751 (ao) is now the newest
# role migration and is pinned EQUAL to the constant there; this R2g migration is
# pinned WITHIN it, still carrying its three roles.


@pytest.mark.parametrize("older", ["247_dashboard_users_role_check",
                                   "20260803204235_mvs_audit_03_shadowed_gaps"])
def test_every_older_role_migration_stays_within_the_constant(older):
    """Moved here from test_migration_247 / test_shadowed_migration_audit: a frozen
    migration cannot EQUAL a growing constant, but it must never name a role the
    constant does not have -- and the newest one (above) equals it."""
    spec = importlib.util.spec_from_file_location(
        "older_up", ROOT / "tools" / "db" / "migrations" / older / "up.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert set(mod._ROLES) <= set(dash_auth.VALID_DASHBOARD_ROLES)
    assert NEW_ROLES.isdisjoint(mod._ROLES)  # they predate R2g


def test_the_new_migration_never_swallows_a_failure():
    tree = ast.parse((MIGRATION / "up.py").read_text(encoding="utf-8"))
    broad = [h for h in ast.walk(tree) if isinstance(h, ast.ExceptHandler)
             and (h.type is None or getattr(h.type, "id", "") in ("Exception", "BaseException"))]
    assert broad == [], "a widen that fails must fail the migration (ground rule 5)"


class _PGConn:
    _backend = "postgresql"

    def __init__(self, current_def):
        self.current_def, self.sql = current_def, []

    def execute(self, sql, params=()):
        self.sql.append(sql)
        outer = self

        class _Cur:
            def fetchone(self):
                if "information_schema.tables" in sql:
                    return (1,)
                if "pg_get_constraintdef" in sql:
                    return {"def": outer.current_def}
                return None
        return _Cur()

    def commit(self):
        pass


def test_on_postgresql_the_check_is_rebuilt_with_the_new_roles():
    conn = _PGConn("CHECK ((role = ANY (ARRAY['admin'::text, 'isso'::text])))")
    result = _migration().up(conn)
    add = next(s for s in conn.sql if "ADD CONSTRAINT dashboard_users_role_check" in s)
    assert all(f"'{r}'" in add for r in NEW_ROLES) and result["status"] == "applied"


# ── assignment stays an admin act, through the existing path ────────────────

def _admin_client(role):
    from tools.dashboard.api import admin as admin_api
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        g.current_user = {"id": "u-admin", "role": role, "email": "a@x"}

    app.register_blueprint(admin_api.admin_api, name="admin_r2g_test")
    return app.test_client(), admin_api


@pytest.mark.parametrize("new_role", sorted(NEW_ROLES | {"ciso"}))
def test_an_admin_can_assign_each_decision_role(new_role):
    client, admin_api = _admin_client("admin")
    with patch.object(admin_api, "create_user", return_value={"id": "u1", "role": new_role}) as cu:
        resp = client.post("/admin/api/users", json={"email": "n@x", "display_name": "N", "role": new_role})
    assert resp.status_code in (200, 201), resp.get_data(as_text=True)
    assert cu.call_args.kwargs.get("role", cu.call_args.args[2] if len(cu.call_args.args) > 2 else None) == new_role


def test_a_non_admin_cannot_assign_one():
    client, admin_api = _admin_client("isso")
    with patch.object(admin_api, "create_user") as cu:
        resp = client.post("/admin/api/users", json={"email": "n@x", "display_name": "N", "role": "issm"})
    assert resp.status_code == 403 and not cu.called


def test_an_unknown_role_is_still_refused():
    client, admin_api = _admin_client("admin")
    with patch.object(admin_api, "create_user") as cu:
        resp = client.post("/admin/api/users", json={"email": "n@x", "display_name": "N", "role": "superuser"})
    assert resp.status_code == 400 and not cu.called


def test_the_admin_role_picker_offers_them():
    html = (ROOT / "tools" / "dashboard" / "templates" / "admin" / "users.html").read_text(encoding="utf-8")
    for r in NEW_ROLES | {"ciso"}:
        assert f'value="{r}"' in html, r


# ── and they grant nothing else unless it is declared ───────────────────────

#: Files that may name a new role in a collection, each with the reason it is not a
#: dashboard grant. Enumerated by name, so a new mention anywhere else is a reviewed edit.
ALLOWED_MENTIONS = {
    "tools/dashboard/auth.py": "VALID_DASHBOARD_ROLES itself",
    "tools/db/init_icdev_db.py": "the dashboard_users.role CHECK",
    "tools/ace/problem_classifier.py": "ACE agent personas, not user roles",
    "tools/docgen/domain_profiles.py": "document / agent personas, not user roles",
    "tools/govcon/talent_intelligence.py": "resume keyword matching",
    "tools/pulse/engine/sam_bridge.py": "SAM.gov keyword matching",
    "tools/saas/auth/oauth_auth.py": "SaaS platform roles (users table), a separate namespace",
    "tools/security/row_security.py": "PostgreSQL database roles in CREATE POLICY ... TO",
    "tools/compliance/ai_suspension.py": "aia-act-01 AUTHORITY_ROLES: issm (with ao/isso/admin) may "
                                         "suspend/resume ONE AI system -- a deliberate, scoped grant",
    "tools/compliance/ai_predeploy_gate.py": "AUTHORITY_ROLES (aia-eval-03): issm may grant a "
                                             "time-boxed, audited override of the AI pre-deployment gate",
}


def test_no_code_grants_the_new_roles_anything():
    """No require_role list, RBAC_MATRIX entry or role collection in tools/ or apps/
    names a new role outside ALLOWED_MENTIONS (every one of which is another namespace,
    with its reason). The Academy's ``role_filter`` values are learner personas held in
    strings, not collections. Granting a new role anything is an explicit, reviewed
    edit to this test."""
    offenders = []
    for top in ("tools", "apps"):
        for path in (ROOT / top).rglob("*.py"):
            rel = path.relative_to(ROOT).as_posix()
            if rel in ALLOWED_MENTIONS or "/migrations/" in rel:
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError, ValueError):
                continue
            for node in ast.walk(tree):
                elts = []
                if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
                    elts = node.elts
                elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "require_role":
                    elts = node.args
                for e in elts:
                    if isinstance(e, ast.Constant) and e.value in NEW_ROLES:
                        offenders.append(f"{rel}:{node.lineno} {e.value}")
    assert offenders == [], offenders


def test_rbac_matrix_names_none_of_them():
    assert all(not (NEW_ROLES & set(roles)) for roles in dash_auth.RBAC_MATRIX.values())


def test_the_only_declared_grants_are_pinned():
    reg = yaml.safe_load((ROOT / "args" / "component_registry.yaml").read_text(encoding="utf-8"))
    items = reg.get("components") if isinstance(reg, dict) and "components" in reg else reg
    if isinstance(items, dict):
        items = [{"key": k, **(v or {})} for k, v in items.items()]
    declared = {i.get("key"): sorted(NEW_ROLES & set(i.get("default_roles") or []))
                for i in items if isinstance(i, dict) and NEW_ROLES & set(i.get("default_roles") or [])}
    assert declared == {"aadc": ["compliance_officer"], "bdc": ["compliance_officer"]}


def test_the_admin_allow_list_reads_the_declared_decision_roles():
    src = (ROOT / "tools" / "dashboard" / "api" / "admin.py").read_text(encoding="utf-8")
    assert "security_decision_roles()" in src
    assert not re.search(r'role not in \("admin", "pm", "developer", "isso", "co"\)', src)
