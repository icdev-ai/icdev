# CUI // SP-CTI
"""POA&M decisions record the AUTHENTICATED reviewer, never a client header (R2b).

``tools/dashboard/api/poam.py`` took the reviewer/actor as
``session.get("user") or request.headers.get("X-User") or "anonymous"`` at four sites
(the decision, attach_plan, file_github_issue and import-from-simulation). Nothing in
the codebase ever sets ``session["user"]`` -- the dashboard login stores
``session["user_id"]`` -- so the client header ALWAYS won: any authenticated caller
could record a POA&M decision (approved / accepted_risk / declined) under any name.

Now the identity is ``tools.dashboard.auth.authenticated_user_id()``: the user the auth
layer verified (``g.current_user`` on ``/api/poam``, the JWT subject ``g.user_id`` on
``/api/v1/poam``), never a header, cookie or body field. A write with no verified
identity is refused 401 instead of being recorded as "anonymous".
"""
from __future__ import annotations

import inspect
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask, g

from tools.dashboard.api import poam
from tools.dashboard.api.auth import install_api_v1_auth_middleware, issue_access_token

TARGET = {"finding_hash": "fh1", "canvas_source": "c", "rule_id": "r", "severity": "high",
          "title": "t", "affected_entity": "e"}
FORGED = "mallory-chose-this"


def _decide(client, path, headers=None):
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    with patch.object(poam, "aggregate_findings", return_value=[TARGET]), \
            patch.object(poam, "_get_db", return_value=conn), \
            patch.object(poam, "_audit_decision") as audit:
        resp = client.post(path, json={"decision": "approved"}, headers=headers or {})
    recorded = audit.call_args.args[3] if audit.called else None
    return resp, recorded


def _jwt_app():
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    install_api_v1_auth_middleware(app)
    app.register_blueprint(poam.poam_api, url_prefix="/api/v1/poam", name="poam_v1_test")
    return app


def _session_app(user_id):
    """Stand-in for the legacy dashboard hook: it sets g.current_user."""
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user_id:
            g.current_user = {"id": user_id, "role": "admin"}

    app.register_blueprint(poam.poam_api, name="poam_legacy_test")
    return app


def test_a_jwt_and_a_forged_header_record_the_jwt_subject():
    # isso: since R2e only a security-decision role may decide (tests/test_security_decision_roles.py)
    token = issue_access_token(sub="alice", role="isso")["token"]
    resp, recorded = _decide(_jwt_app().test_client(), "/api/v1/poam/fh1/decision",
                             {"Authorization": f"Bearer {token}", "X-User": FORGED})
    assert resp.status_code == 200
    assert recorded == "alice" and resp.get_json()["decision_by"] == "alice"


def test_a_session_user_and_a_forged_header_record_the_session_user():
    resp, recorded = _decide(_session_app("bob").test_client(), "/api/poam/fh1/decision",
                             {"X-User": FORGED})
    assert resp.status_code == 200 and recorded == "bob"


def test_no_verified_identity_is_401_not_anonymous():
    resp, recorded = _decide(_session_app(None).test_client(), "/api/poam/fh1/decision",
                             {"X-User": FORGED})
    assert resp.status_code == 401 and recorded is None


def test_no_site_reads_an_identity_header_or_the_unset_session_key():
    src = inspect.getsource(poam)
    assert 'headers.get("X-User")' not in src
    assert 'session.get("user")' not in src


@pytest.mark.parametrize("attrs,expected", [
    ({"current_user": {"id": "u1"}}, "u1"),
    ({"user_id": "jwt-sub"}, "jwt-sub"),
    ({"current_user": {"id": "u1"}, "user_id": "jwt-sub"}, "u1"),
    ({}, None),
])
def test_authenticated_user_id(attrs, expected):
    from tools.dashboard.auth import authenticated_user_id
    app = Flask(__name__)
    with app.test_request_context(headers={"X-User": FORGED}):
        for k, v in attrs.items():
            setattr(g, k, v)
        assert authenticated_user_id() == expected
