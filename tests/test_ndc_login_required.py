# CUI // SP-CTI
"""nc_login_required is a real gate, not a no-op (defence in depth).

It was ``return f(*args, **kwargs)``: every NDC route that carried it relied on the
dashboard's auth hook sitting in front of the blueprint. Registered anywhere else -- a
test app, another host, a hook that steps aside for a path -- the route ran for anyone.
It now requires a verified user (``authenticated_user_id()``: the session/API-key user
in ``g.current_user`` or the verified JWT subject in ``g.user_id``) and fails closed.
"""
from __future__ import annotations

import pytest
from flask import Blueprint, Flask, g

from tools.network.blueprint_helpers import nc_login_required


def _app(user=None, jwt_sub=None):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    bp = Blueprint("nclr", __name__)

    @app.before_request
    def _identity():  # stands in for whatever verified the caller -- or nothing at all
        if user is not None:
            g.current_user = user
        if jwt_sub is not None:
            g.user_id = jwt_sub

    @bp.route("/api/thing", methods=["GET", "POST"])
    @nc_login_required
    def thing():
        return {"ok": True}

    @bp.route("/page")
    @nc_login_required
    def page():
        return "page"
    app.register_blueprint(bp)
    return app.test_client()


@pytest.mark.parametrize("method", ["get", "post"])
def test_no_dashboard_auth_in_front_means_no_access(method):
    r = getattr(_app(), method)("/api/thing", json={})
    assert r.status_code == 401


def test_a_page_redirects_to_login():
    r = _app().get("/page")
    assert r.status_code in (302, 303) and "/login" in r.headers["Location"]


def test_a_session_claim_alone_is_not_an_identity():
    client = _app()
    with client.session_transaction() as s:
        s["user_id"] = "mallory"  # a cookie is a claim; only the auth layer's verdict counts
    assert client.get("/api/thing").status_code == 401


@pytest.mark.parametrize("kw", [{"user": {"id": "carol", "role": "isso"}}, {"jwt_sub": "carol"}])
def test_a_verified_user_or_jwt_subject_gets_through(kw):
    assert _app(**kw).get("/api/thing").get_json() == {"ok": True}
