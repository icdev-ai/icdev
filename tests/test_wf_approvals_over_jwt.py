# CUI // SP-CTI
"""HITL governance-gate mutations work over a verified JWT, by role (R2 point iii).

``@require_role`` reads only ``g.current_user``, which the legacy dashboard hook sets on
``/api/*``. On ``/api/v1/*`` that hook steps aside and the JWT middleware sets
``g.user_id`` / ``g.user_role`` instead, so ``/api/v1/wf/instances/<id>/approve``
(and kickback, escalate, cancel) answered 401 to EVERY JWT caller: unusable, though
not spoofable. Making them honour the JWT role was held until R3 removed the default
``admin``/``icdev`` credential (#2711), because trusting the role claim then would have
handed governance approvals to a published password.

``require_role(..., jwt=True)`` now accepts the role claim of a JWT the ``/api/v1``
middleware verified. It is opt-in: ``require_role`` guards 280 routes, and making every
one of them JWT-aware would silently change access across all of ``/api/v1``. Without
``jwt=True`` a JWT caller is still 401, which the last test pins.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from flask import Flask

from tools.dashboard.api.auth import install_api_v1_auth_middleware, issue_access_token
from tools.workflow_hitl import blueprint as wfb

ROUTES = ["approve", "kickback", "escalate", "cancel"]


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("ICDEV_DEV_MODE", "false")
    monkeypatch.setattr(wfb, "_hitl_enabled", lambda: True)
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    install_api_v1_auth_middleware(app)
    app.register_blueprint(wfb.create_wf_blueprint(), url_prefix="/api/v1/wf")
    return app.test_client()


def _post(client, route, role=None, sub="alice"):
    headers = {}
    if role:
        headers["Authorization"] = f"Bearer {issue_access_token(sub=sub, role=role)['token']}"
    engine = MagicMock()
    engine.get_status.return_value = {"approvals": [{"id": "ap1", "status": "pending"}]}
    with patch.object(wfb, "WorkflowEngine", return_value=engine), \
            patch.object(wfb.feedback_mod, "submit_feedback", return_value="fb1") as fb:
        resp = client.post(f"/api/v1/wf/instances/wfi-1/{route}", json={"kickback_reason": "x",
                                                                         "reason": "x"},
                           headers=headers)
    return resp, fb


@pytest.mark.parametrize("route", ["approve", "kickback"])
def test_a_role_holder_decides_over_jwt_and_is_recorded(client, route):
    resp, fb = _post(client, route, role="isso")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert fb.call_args.kwargs["submitted_by"] == "alice"


@pytest.mark.parametrize("route", ROUTES)
def test_a_role_holder_is_not_refused_by_the_role_gate(client, route):
    resp, _ = _post(client, route, role="isso")
    assert resp.status_code not in (401, 403), (route, resp.status_code)


@pytest.mark.parametrize("route", ROUTES)
def test_a_jwt_without_the_role_is_403(client, route):
    resp, fb = _post(client, route, role="user")
    assert resp.status_code == 403 and not fb.called


@pytest.mark.parametrize("route", ROUTES)
def test_no_token_is_401(client, route):
    resp, fb = _post(client, route, role=None)
    assert resp.status_code == 401 and not fb.called


def test_require_role_without_jwt_opt_in_still_refuses_a_jwt():
    """The opt-in is the whole point: other role-gated /api/v1 routes are unchanged."""
    from tools.dashboard.auth import require_role

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    install_api_v1_auth_middleware(app)

    @app.route("/api/v1/plain", methods=["POST"])
    @require_role("isso")
    def plain():
        return "ok"

    token = issue_access_token(sub="alice", role="isso")["token"]
    resp = app.test_client().post("/api/v1/plain", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401
