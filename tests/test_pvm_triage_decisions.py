# CUI // SP-CTI
"""PVM triage approve/defer: a decision role, the verified decider, pending only (R21).

``POST /api/nqe/triage-approve`` and ``/triage-defer`` took ``approved_by`` from the
body, with no role check: any caller approved or deferred a vulnerability (deferring
accepts the risk) under any name. ``/api/nqe/patch-plan`` stamped the plan's
``approved_by`` from the body too. Now:
- approve and defer require a role from ``args/security_decision_roles.yaml``;
- the decider is ``authenticated_user_id()``;
- only a ``pending`` entry is decided (404 if missing, 409 if decided);
- a patch plan is approved by the verified user only when they hold a decision
  role; anyone else's plan is unapproved.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from flask import Blueprint, Flask, g

from tools.network import vuln_triage_engine as engine
from tools.network.routes.pvm import register_pvm_routes

FORGED = "mallory@agency.gov"


def _client(user):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    bp = Blueprint("pvm_r21", __name__)
    register_pvm_routes(bp)
    app.register_blueprint(bp)
    return app.test_client()


@pytest.mark.parametrize("action,fn", [("approve", "approve_advisory"), ("defer", "defer_advisory")])
def test_a_non_decision_role_cannot_decide(action, fn):
    with patch.object(engine, fn) as m:
        r = _client({"id": "bob", "role": "developer"}).post(
            f"/api/nqe/triage-{action}", json={"advisory_id": 5, "approved_by": FORGED})
    assert r.status_code == 403
    assert not m.called


@pytest.mark.parametrize("action,fn", [("approve", "approve_advisory"), ("defer", "defer_advisory")])
def test_the_verified_user_decides(action, fn):
    with patch.object(engine, fn, return_value={"advisory_id": 5}) as m:
        r = _client({"id": "carol", "role": "isso"}).post(
            f"/api/nqe/triage-{action}", json={"advisory_id": 5, "approved_by": FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert m.call_args.args == (5, "carol")


@pytest.mark.parametrize("exc,status", [(LookupError("none"), 404), (ValueError("decided"), 409)])
def test_missing_or_decided_entries_are_refused(exc, status):
    with patch.object(engine, "approve_advisory", side_effect=exc):
        r = _client({"id": "carol", "role": "isso"}).post("/api/nqe/triage-approve", json={"advisory_id": 5})
    assert r.status_code == status


@pytest.mark.parametrize("status", ["approved", "deferred"])
@pytest.mark.parametrize("fn", ["approve_advisory", "defer_advisory"])
def test_the_engine_decides_only_a_pending_entry(fn, status):
    with patch.object(engine, "_require_pending", wraps=engine._require_pending), \
            patch.object(engine, "get_connection") as gc:
        gc.return_value.execute.return_value.fetchone.return_value = {"status": status}
        with pytest.raises(ValueError, match="only a pending entry"):
            getattr(engine, fn)(5, "carol")
    assert not [c for c in gc.return_value.execute.call_args_list if "UPDATE" in c.args[0]]


def test_the_engine_refuses_a_missing_entry():
    with patch.object(engine, "get_connection") as gc:
        gc.return_value.execute.return_value.fetchone.return_value = None
        with pytest.raises(LookupError):
            engine.approve_advisory(5, "carol")


@pytest.mark.parametrize("role,expected", [("isso", "carol"), ("developer", None)])
def test_a_patch_plan_is_approved_only_by_a_verified_decision_role(role, expected):
    with patch("tools.network.patch_planner.create_patch_plan", return_value={"ok": True}) as m:
        r = _client({"id": "carol", "role": role}).post("/api/nqe/patch-plan", json={"approved_by": FORGED})
    assert r.status_code == 200
    assert m.call_args.kwargs["approved_by"] == expected


@pytest.mark.parametrize("fn", ["approve_advisory", "defer_advisory"])
def test_a_concurrent_decision_loses_the_race_cleanly(fn):
    """Review round 16: the pending check and the UPDATE were separate statements.
    The UPDATE now carries `AND status='pending'`; a 0-row result (someone else
    decided first) raises before the audit row or the commit."""
    with patch.object(engine, "_require_pending"), patch.object(engine, "get_connection") as gc:
        conn = gc.return_value
        conn.execute.return_value.rowcount = 0
        with pytest.raises(ValueError, match="concurrently"):
            getattr(engine, fn)(5, "carol")
    update = [c for c in conn.execute.call_args_list if "UPDATE" in c.args[0]]
    assert "status='pending'" in update[0].args[0]
    assert not conn.commit.called
