# CUI // SP-CTI
"""Studio HITL gates: a workflow-approval role and the verified decider (R25).

``POST /api/studio/workflows/runs/<run>/steps/<step>/approve`` and ``/reject`` took
``actor`` from the body (default ``approver``; the UI sent ``dashboard`` or ``DBA``),
with no role check, so any signed-in user released a human gate under any name. The
same gate is mirrored into workflow_hitl's reviewer inbox (``gate_bridge``), where it
needs ``_WF_APPROVAL_ROLES``. Now the Studio routes need those roles too, the decider is
``authenticated_user_id()``, and a rejection needs a reason.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from flask import Flask, g

from tools.workflow_hitl.blueprint import _WF_APPROVAL_ROLES

FORGED = "DBA"
BASE = "/api/studio/workflows/runs/r1/steps/s1"


def _client(user):
    from tools.dashboard.api import studio

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    app.register_blueprint(studio.studio_api)
    return app.test_client()


@pytest.mark.parametrize("action,fn", [("approve", "approve_step"), ("reject", "reject_step")])
def test_a_non_approver_role_cannot_decide(action, fn):
    with patch(f"tools.studio.workflow_runner.{fn}") as m:
        r = _client({"id": "bob", "role": "developer"}).post(f"{BASE}/{action}",
                                                             json={"actor": FORGED, "reason": "r"})
    assert r.status_code == 403
    assert not m.called


def test_anonymous_cannot_decide():
    with patch("tools.studio.workflow_runner.approve_step") as m:
        r = _client(None).post(f"{BASE}/approve", json={"actor": FORGED})
    assert r.status_code == 401 and not m.called


@pytest.mark.parametrize("role", _WF_APPROVAL_ROLES)
def test_the_verified_approver_is_recorded(role):
    with patch("tools.studio.workflow_runner.approve_step", return_value=True) as m:
        r = _client({"id": "carol", "role": role}).post(f"{BASE}/approve", json={"actor": FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert m.call_args.kwargs["actor"] == "carol"


def test_a_rejection_needs_a_reason_and_names_the_verified_rejecter():
    client = _client({"id": "carol", "role": "reviewer"})
    with patch("tools.studio.workflow_runner.reject_step", return_value=True) as m:
        assert client.post(f"{BASE}/reject", json={"actor": FORGED}).status_code == 400
        assert not m.called
        r = client.post(f"{BASE}/reject", json={"actor": FORGED, "reason": "wrong target"})
    assert r.status_code == 200
    assert m.call_args.kwargs == {"reason": "wrong target", "actor": "carol"}
