# CUI // SP-CTI
"""The HITL workflow API never takes an identity from a cookie (R2).

``tools/workflow_hitl/blueprint.py::_get_current_user`` fell back to the raw value of
the ``session`` cookie ("TODO: validate session_token ... placeholder"). On the
``/api/v1/wf`` mount the legacy dashboard auth hook steps aside and the JWT middleware
sets ``g.user_id`` -- never ``g.current_user`` -- so EVERY authenticated JWT request
reached that fallback. Probed against the real ``tools.dashboard.app`` (2026-12-06):
``POST /api/v1/wf/templates`` with a valid JWT for ``alice`` and
``Cookie: session=mallory-chose-this`` returned 201, and the recorded creator was
``mallory-chose-this``. Any JWT holder could choose the identity written to the record.

Now the identity is ``g.current_user`` (dashboard session / API key), else the verified
JWT subject ``g.user_id``, else -- in ICDEV_DEV_MODE only -- the dev header. Never a
cookie. A write request with no identity is refused 401 by the blueprint itself, so the
guarantee does not depend on which app mounts it.

These tests use the REAL ``/api/v1`` JWT middleware and token minting, not a stand-in.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from flask import Flask

from tools.dashboard.api.auth import install_api_v1_auth_middleware, issue_access_token
from tools.workflow_hitl import blueprint as wfb

FORGED = "mallory-chose-this"


def _app(with_jwt_middleware: bool) -> Flask:
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test-secret")
    if with_jwt_middleware:
        install_api_v1_auth_middleware(app)
    app.register_blueprint(wfb.create_wf_blueprint(), url_prefix="/api/v1/wf")
    return app


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("ICDEV_HITL_ENABLED", "true")
    monkeypatch.setenv("ICDEV_DEV_MODE", "false")
    monkeypatch.setattr(wfb, "_hitl_enabled", lambda: True)


def _create_template(client, headers=None):
    with patch.object(wfb.template_manager, "create", return_value="wft-test") as create:
        resp = client.post("/api/v1/wf/templates", json={"name": "t"}, headers=headers or {})
    recorded = create.call_args.kwargs.get("created_by") if create.called else None
    return resp, recorded


def _bearer(sub: str, role: str = "user") -> dict:
    return {"Authorization": f"Bearer {issue_access_token(sub=sub, role=role)['token']}"}


# (i) a verified JWT subject is the identity; a forged cookie is ignored
def test_a_jwt_and_a_forged_cookie_record_the_jwt_subject():
    client = _app(with_jwt_middleware=True).test_client()
    client.set_cookie("session", FORGED)
    resp, recorded = _create_template(client, _bearer("alice", "isso"))
    assert resp.status_code == 201
    assert recorded == "alice"


# (ii) no credential at all is 401 -- from the middleware ...
def test_neither_jwt_nor_cookie_is_401():
    resp, recorded = _create_template(_app(with_jwt_middleware=True).test_client())
    assert resp.status_code == 401 and recorded is None


# ... and from the blueprint itself when nothing in front of it authenticates:
# a cookie alone must never become an identity, whoever mounts the blueprint.
def test_a_cookie_alone_is_never_an_identity_even_unmounted_behind_auth():
    client = _app(with_jwt_middleware=False).test_client()
    client.set_cookie("session", FORGED)
    resp, recorded = _create_template(client)
    assert resp.status_code == 401
    assert recorded is None


def test_the_dev_header_is_ignored_outside_dev_mode():
    client = _app(with_jwt_middleware=False).test_client()
    resp, recorded = _create_template(client, {"X-Dev-User": FORGED})
    assert resp.status_code == 401 and recorded is None


def test_the_dev_header_still_works_in_dev_mode(monkeypatch):
    """On a route with no role gate: a dev header names a user, never a role."""
    monkeypatch.setenv("ICDEV_DEV_MODE", "true")
    client = _app(with_jwt_middleware=False).test_client()
    with patch.object(wfb.template_manager, "fork") as fork, \
            patch.object(wfb, "WorkflowEngine") as engine:
        engine.return_value.create_instance.return_value = "wfi-1"
        made = client.post("/api/v1/wf/instances", json={}, headers={"X-Dev-User": "dev-alice"})
        gated = client.post("/api/v1/wf/templates/t1/fork", json={"name": "n"},
                            headers={"X-Dev-User": "dev-alice"})
    assert made.status_code == 201
    assert gated.status_code == 401 and not fork.called


def test_no_route_in_the_blueprint_reads_a_cookie():
    """Static pin: identity never comes from request.cookies anywhere in the module."""
    import inspect
    assert "request.cookies" not in inspect.getsource(wfb)
