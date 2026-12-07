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


# ── review round 16 ─────────────────────────────────────────────────────────

def test_a_decided_gate_is_not_decided_again_in_memory():
    """Approve then reject both returned True, the second overwriting the first."""
    import threading

    from tools.studio import workflow_runner as wr
    ev = threading.Event()
    with wr._approval_lock:
        wr._approval_events["s-race"] = ev
    try:
        assert wr._approve_step_local("s-race", actor="carol") is True
        assert wr._reject_step_local("s-race", reason="no", actor="dave") is False
        assert wr._approval_results["s-race"] == "approved"
    finally:
        with wr._approval_lock:
            wr._approval_events.pop("s-race", None)
            wr._approval_results.pop("s-race", None)
            wr._approval_reasons.pop("s-race", None)


def _wf_client(user, monkeypatch):
    monkeypatch.setenv("ICDEV_HITL_ENABLED", "true")
    from tools.workflow_hitl.blueprint import create_wf_blueprint
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    app.register_blueprint(create_wf_blueprint(), url_prefix="/api/v1/wf", name="r25_wf")
    return app.test_client()


def test_completing_an_external_step_without_a_token_needs_an_approval_role(monkeypatch):
    """/external/<id>/complete releases a Studio gate through gate_bridge; with no
    webhook token it was open to any signed-in caller."""
    with patch("tools.workflow_hitl.blueprint.external_steps") as m:
        r = _wf_client({"id": "bob", "role": "developer"}, monkeypatch).post("/api/v1/wf/external/x1/complete")
        assert r.status_code == 403 and not m.mark_complete.called
        m.mark_complete.return_value = True
        r = _wf_client({"id": "carol", "role": "reviewer"}, monkeypatch).post("/api/v1/wf/external/x1/complete")
    assert r.status_code == 200
    assert m.mark_complete.call_args.kwargs["completed_by"] == "carol"


def test_a_valid_webhook_token_still_completes(monkeypatch):
    with patch("tools.workflow_hitl.blueprint.external_steps") as m:
        m.verify_webhook_token.return_value = True
        m.mark_complete.return_value = True
        # a signed-in caller WITHOUT an approval role: the token is the authority
        r = _wf_client({"id": "svc", "role": "developer"}, monkeypatch).post("/api/v1/wf/external/x1/complete?token=t")
    assert r.status_code == 200 and m.mark_complete.call_args.kwargs["completed_by"] == "webhook"


@pytest.mark.parametrize("role,status,code", [
    ("developer", "failed", 403), ("reviewer", "completed", 409), ("reviewer", "sent", 409),
])
def test_retry_needs_a_role_and_a_failed_step(monkeypatch, role, status, code):
    from unittest.mock import MagicMock
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = {"id": "x1", "status": status}
    with patch("tools.workflow_hitl.blueprint.get_connection", return_value=conn), \
            patch("tools.workflow_hitl.external_steps.send") as send:
        r = _wf_client({"id": "carol", "role": role}, monkeypatch).post("/api/v1/wf/external/x1/retry")
    assert r.status_code == code and not send.called


# ── the webhook secret has no default (reviewer, round 17) ──────────────────

@pytest.mark.parametrize("value", [None, "", "   "])
def test_no_webhook_secret_means_no_webhook_release(monkeypatch, value):
    """external_steps fell back to WF_WEBHOOK_SECRET="icdev-wf-secret" and nothing
    set it: any signed-in user could compute the HMAC and release a Studio gate."""
    from tools.workflow_hitl import external_steps as es
    import hashlib
    import hmac
    if value is None:
        monkeypatch.delenv("WF_WEBHOOK_SECRET", raising=False)
    else:
        monkeypatch.setenv("WF_WEBHOOK_SECRET", value)
    guess = hmac.new(b"icdev-wf-secret", b"wfes-abc", hashlib.sha256).hexdigest()
    assert es._generate_webhook_token("wfes-abc") is None
    assert es.verify_webhook_token(guess, "wfes-abc") is False
    assert es.verify_webhook_token("", "wfes-abc") is False


def test_a_configured_secret_still_verifies(monkeypatch):
    from tools.workflow_hitl import external_steps as es
    monkeypatch.setenv("WF_WEBHOOK_SECRET", "s3cret-from-the-vault")
    token = es._generate_webhook_token("wfes-abc")
    assert es.verify_webhook_token(token, "wfes-abc") is True
    assert es.verify_webhook_token(token, "wfes-other") is False
