# CUI // SP-CTI
"""NDC security exceptions: a strict ISSO -> ISSM -> AO chain, each level by its own role (R28).

``POST /network/api/exception/<id>/approve`` took the approval LEVEL and the approver
from the body, with no role, order or status check. Any signed-in user could approve a
security exception at AO level under any name. Owner decision (Q1 = b):
- a dedicated ``ao`` role, assignable by an admin only and granted to nobody, with no
  power beyond the AO level;
- admin does NOT stand in for any level;
- each level acts only on the status the previous one left, by a person who approved
  no earlier level.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from flask import Blueprint, Flask, g

from tools.dashboard import auth as dash_auth
from tools.network import exception_registry as reg

ROOT = Path(__file__).resolve().parents[1]
FORGED = "mallory"


# ── the store: order, distinct people ───────────────────────────────────────

def _store(row):
    state = dict(row)
    conn = MagicMock()

    def execute(sql, params=()):
        res = MagicMock()
        if sql.lstrip().startswith("UPDATE"):
            if state.get("status") != params[5]:  # the WHERE status=... clause
                res.rowcount = 0
                return res
            res.rowcount = 1
            col_by = sql.split("SET")[1].split(",")[1].split("=")[0].strip()
            state[col_by] = params[0]
            state["status"] = params[2]
        res.fetchone.return_value = dict(state) if state.get("id") else None
        return res

    conn.execute.side_effect = execute
    return conn, state


def _approve(state_row, level, approver):
    conn, state = _store(state_row)
    with patch.object(reg, "get_connection", return_value=conn):
        reg.approve_exception(1, level, approver)
    return state


def test_the_chain_runs_in_order_by_three_people():
    row = {"id": 1, "status": "pending"}
    row = _approve(row, "isso", "ivy")
    assert row["status"] == "isso-approved"
    row = _approve(row, "issm", "sam")
    assert row["status"] == "issm-approved"
    row = _approve(row, "ao", "ada")
    assert row["status"] == "fully-approved"
    assert (row["isso_approved_by"], row["issm_approved_by"], row["ao_approved_by"]) == ("ivy", "sam", "ada")


@pytest.mark.parametrize("status,level", [
    ("pending", "issm"), ("pending", "ao"), ("isso-approved", "ao"),
    ("isso-approved", "isso"), ("fully-approved", "ao"),
])
def test_out_of_order_is_refused(status, level):
    conn, state = _store({"id": 1, "status": status})
    with patch.object(reg, "get_connection", return_value=conn), pytest.raises(ValueError, match="only a"):
        reg.approve_exception(1, level, "someone")
    assert state["status"] == status


def test_one_person_cannot_approve_two_levels():
    conn, state = _store({"id": 1, "status": "isso-approved", "isso_approved_by": "ivy"})
    with patch.object(reg, "get_connection", return_value=conn), pytest.raises(ValueError, match="different person"):
        reg.approve_exception(1, "issm", "ivy")
    assert state["status"] == "isso-approved"


def test_a_missing_exception_is_a_lookup_error():
    conn, _ = _store({})
    with patch.object(reg, "get_connection", return_value=conn), pytest.raises(LookupError):
        reg.approve_exception(1, "isso", "ivy")


@pytest.mark.parametrize("role,level", [("isso", "isso"), ("issm", "issm"), ("ao", "ao"),
                                        ("admin", None), ("ciso", None), ("developer", None)])
def test_the_level_is_the_roles_and_admin_stands_in_for_none(role, level):
    assert reg.level_for_role(role) == level


def test_the_route_is_gated_on_the_chain_roles_only():
    assert set(reg.EXCEPTION_CHAIN_ROLES) == {"isso", "issm", "ao"}


# ── the route ───────────────────────────────────────────────────────────────

def _client(user):
    from tools.network.routes import misc

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    bp = Blueprint("ndc_r28", __name__)
    misc.register_misc_routes(bp)
    app.register_blueprint(bp)
    c = app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = (user or {}).get("id", "x")
    return c


URL = "/api/exception/7/approve"


@pytest.mark.parametrize("role,level", [("isso", "isso"), ("issm", "issm"), ("ao", "ao")])
def test_the_verified_user_approves_their_roles_level(role, level):
    with patch.object(reg, "approve_exception", return_value={"id": 7}) as m:
        r = _client({"id": "carol", "role": role}).post(URL, json={"approver": FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert m.call_args.args == ("7", level, "carol")


@pytest.mark.parametrize("role,status", [("admin", 403), ("ciso", 403), ("developer", 403)])
def test_roles_without_a_level_cannot_approve(role, status):
    with patch.object(reg, "approve_exception") as m:
        r = _client({"id": "carol", "role": role}).post(URL, json={"level": "ao", "approver": FORGED})
    assert r.status_code == status and not m.called


def test_the_body_cannot_choose_another_level():
    with patch.object(reg, "approve_exception") as m:
        r = _client({"id": "carol", "role": "isso"}).post(URL, json={"level": "ao"})
    assert r.status_code == 403 and not m.called


@pytest.mark.parametrize("exc,status", [(LookupError("x"), 404), (ValueError("order"), 409)])
def test_store_refusals_map_to_http(exc, status):
    with patch.object(reg, "approve_exception", side_effect=exc):
        r = _client({"id": "carol", "role": "issm"}).post(URL, json={})
    assert r.status_code == status


# ── the ao role ─────────────────────────────────────────────────────────────

def test_ao_is_a_valid_admin_assignable_role_and_not_a_general_decision_role():
    from tools.dashboard.api import admin
    assert "ao" in dash_auth.VALID_DASHBOARD_ROLES
    assert "ao" in admin._ASSIGNABLE_ROLES
    # every security_decision_roles() gate (SOPs, POA&M, ...) would accept it
    assert "ao" not in dash_auth.security_decision_roles()
    sql = (ROOT / "tools" / "db" / "init_icdev_db.py").read_text(encoding="utf-8")
    block = sql[sql.index("CREATE TABLE IF NOT EXISTS dashboard_users"):]
    assert "'ao'" in block[:block.index("status TEXT")]


def test_the_newest_role_migration_equals_the_constant():
    spec = importlib.util.spec_from_file_location(
        "r28_up", ROOT / "tools" / "db" / "migrations" / "20261207010751_dashboard_users_ao_role" / "up.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert set(mod._ROLES) == set(dash_auth.VALID_DASHBOARD_ROLES)


def test_the_r2g_role_migration_stays_within_the_constant():
    """Moved from tests/test_decision_roles_assignable.py: R2g's migration is no
    longer the newest, so it is pinned WITHIN the constant, with its three roles."""
    spec = importlib.util.spec_from_file_location(
        "r2g_up", ROOT / "tools" / "db" / "migrations"
        / "20261206210125_dashboard_users_security_decision_roles" / "up.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert set(mod._ROLES) <= set(dash_auth.VALID_DASHBOARD_ROLES)
    assert {"issm", "security_officer", "compliance_officer"} <= set(mod._ROLES)
    assert "ao" not in mod._ROLES


def test_ao_is_granted_nothing_else():
    """No require_role list or RBAC matrix entry outside the exception chain names ao."""
    import ast
    hits = []
    for p in (ROOT / "tools").rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        if '"ao"' not in text and "'ao'" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Constant) and node.value == "ao":
                hits.append(p.relative_to(ROOT).as_posix())
    allowed = {"tools/dashboard/auth.py", "tools/network/exception_registry.py",
               "tools/dashboard/api/admin.py",
               "tools/db/migrations/20261207010751_dashboard_users_ao_role/up.py",
               # aia-act-01: the AO may suspend/resume an AI system (AUTHORITY_ROLES).
               # One grant, scoped to that act; reviewed in the PR that adds it.
               "tools/compliance/ai_suspension.py",
               # not a role: "ao" is that module's id prefix (_gen_id("ao"))
               "tools/autonomy/trust_engine.py",
               # aia-eval-03: AUTHORITY_ROLES -- the AO may grant a time-boxed,
               # audited override of the AI pre-deployment gate for a use case
               "tools/compliance/ai_predeploy_gate.py"}
    assert set(hits) - allowed == set(), sorted(set(hits) - allowed)


def test_two_concurrent_approvals_at_one_level_cannot_both_succeed(tmp_path):
    """Review round 16 reproduced two concurrent ISSM approvals both succeeding:
    each read `isso-approved`, then each wrote. The UPDATE now carries the
    required status, so the loser matches no row and is refused."""
    import sqlite3

    from tools.db.storage import StorageConnection
    db = tmp_path / "nc.db"
    raw = sqlite3.connect(db)
    # The schema of record's shape (schema drift census).
    raw.execute("""CREATE TABLE nc_exceptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, advisory_id INTEGER, remediation_action_id INTEGER,
        device_name TEXT NOT NULL, exception_type TEXT NOT NULL, justification TEXT NOT NULL,
        compensating_controls TEXT, risk_acceptance_level TEXT NOT NULL DEFAULT 'medium',
        expiry_date TEXT, filed_by TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        device_id TEXT, risk_level TEXT DEFAULT 'medium',
        isso_approved INTEGER DEFAULT 0, isso_approved_by TEXT, isso_approved_at TEXT,
        issm_approved INTEGER DEFAULT 0, issm_approved_by TEXT, issm_approved_at TEXT,
        ao_approved INTEGER DEFAULT 0, ao_approved_by TEXT, ao_approved_at TEXT,
        status TEXT DEFAULT 'pending', updated_at TEXT)""")
    raw.execute("INSERT INTO nc_exceptions (id, device_name, exception_type, justification, status, "
                "isso_approved_by) VALUES (1, 'rtr-1', 'risk-acceptance', 'legacy', 'isso-approved', 'ivy')")
    raw.commit()
    raw.close()

    class StaleRead:
        """The loser's view: it read `isso-approved` before the winner wrote."""
        def __init__(self):
            c = sqlite3.connect(db)
            c.row_factory = sqlite3.Row
            self._c = StorageConnection(c, "sqlite")
            self._first = True

        def execute(self, sql, params=()):
            if self._first and sql.lstrip().startswith("SELECT"):
                self._first = False
                row = self._c.execute(sql, params).fetchone()
                winner = sqlite3.connect(db)  # the winner commits between our read and our write
                winner.execute("UPDATE nc_exceptions SET status='issm-approved', issm_approved_by='sam' WHERE id=1")
                winner.commit()
                winner.close()
                return type("R", (), {"fetchone": lambda _self: row})()
            return self._c.execute(sql, params)

        def __getattr__(self, name):
            return getattr(self._c, name)

    with patch.object(reg, "get_connection", StaleRead), pytest.raises(ValueError, match="concurrently"):
        reg.approve_exception(1, "issm", "pat")
    check = sqlite3.connect(db)
    assert check.execute("SELECT status, issm_approved_by FROM nc_exceptions").fetchone() == ("issm-approved", "sam")
    check.close()
