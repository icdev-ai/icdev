# CUI // SP-CTI
"""The security canvas's ISSO approval needs a decision role and the verified approver (R19).

``POST /security/api/isso-approve`` was a "simulation" that any signed-in user could
call. It approved under whatever ``approver`` the body named (default
``isso-demo@agency.gov``), on a defaulted step, and wrote a REAL ``sc_audit`` row. Now:
- it requires a role from ``args/security_decision_roles.yaml``;
- the approver is ``authenticated_user_id()``;
- ``step_run_id`` and ``reason`` are required;
- ``approve_demo`` refuses a missing or already-approved step instead of writing an
  audit row for it.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from flask import Flask, g

from tools.sdc import isso_gate
from tools.security_canvas import blueprint as sc

FORGED = "isso-demo@agency.gov"


def _client(user):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    app.register_blueprint(sc.create_security_blueprint(), url_prefix="/security", name="r19_sc")
    c = app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = (user or {}).get("id", "session-user")
    return c


def _post(user, body):
    with patch.object(isso_gate, "approve_demo", return_value={"ok": True}) as m:
        resp = _client(user).post("/security/api/isso-approve", json=body)
    return resp, m


BODY = {"step_run_id": "run-1", "reason": "reviewed", "approver": FORGED}


def test_a_non_decision_role_cannot_approve():
    resp, m = _post({"id": "bob", "role": "developer"}, BODY)
    assert resp.status_code == 403
    assert not m.called


def test_the_verified_user_is_the_approver():
    resp, m = _post({"id": "carol", "role": "isso"}, BODY)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert m.call_args.kwargs["approver"] == "carol"


@pytest.mark.parametrize("missing", ["step_run_id", "reason"])
def test_step_and_reason_are_required(missing):
    body = {k: v for k, v in BODY.items() if k != missing}
    resp, m = _post({"id": "carol", "role": "isso"}, body)
    assert resp.status_code == 400
    assert not m.called


def _conn(row):
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = row
    return conn


@pytest.mark.parametrize("row,why", [(None, "not found"), ({"approved_by": "x", "status": "completed"},
                                                         "already approved")])
def test_approve_demo_refuses_a_missing_or_decided_step(row, why):
    conn = _conn(row)
    with patch.object(isso_gate, "_canvas_conn", return_value=conn):
        result = isso_gate.approve_demo("run-1", approver="carol", reason="r")
    assert result["ok"] is False and result["refused"] is True and why in result["error"]
    assert not [c for c in conn.execute.call_args_list if "sc_audit" in c.args[0]]
    assert not conn.commit.called


def test_a_refusal_is_a_409():
    with patch.object(isso_gate, "approve_demo",
                      return_value={"ok": False, "refused": True, "error": "step run is already approved"}):
        resp = _client({"id": "carol", "role": "isso"}).post("/security/api/isso-approve", json=BODY)
    assert resp.status_code == 409


def test_a_concurrent_approval_loses_the_race_cleanly():
    """Review round 16: the check and the UPDATE were separate statements, so two
    approvals could both pass the check. The UPDATE now carries the condition; a
    0-row UPDATE (someone else approved first) is refused and writes no audit row."""
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = {"approved_by": None, "status": "pending"}
    conn.execute.return_value.rowcount = 0
    with patch.object(isso_gate, "_canvas_conn", return_value=conn):
        result = isso_gate.approve_demo("run-1", approver="carol", reason="r")
    assert result["refused"] is True
    update = [c for c in conn.execute.call_args_list if c.args[0].lstrip().startswith("UPDATE")]
    assert "approved_by IS NULL" in update[0].args[0]
    assert not [c for c in conn.execute.call_args_list if "sc_audit" in c.args[0]]
    assert not conn.commit.called


@pytest.mark.parametrize("body", [{"step_run_id": 7, "reason": "r"}, {"step_run_id": ["x"], "reason": "r"},
                                  {"step_run_id": "run-1", "reason": {"a": 1}}])
def test_a_non_string_field_is_a_400_not_a_500(body):
    resp, m = _post({"id": "carol", "role": "isso"}, body)
    assert resp.status_code == 400 and not m.called
