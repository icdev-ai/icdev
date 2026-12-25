# CUI // SP-CTI
"""SSO redirect URIs follow the public URL the browser used (rpx-auth-01).

``tools/auth/oidc.py`` froze ``ICDEV_BASE_URL`` (default http://localhost:5050) at
IMPORT, so behind a proxy whose public port changes, every change needed a new
value and a restart. It also built ``/auth/oidc/<id>/callback``, a path no route
serves: the blueprint is mounted at ``/auth/saml`` (tools/auth/blueprint.py).
"""
from __future__ import annotations

import pytest
from flask import Flask

from tools.auth import blueprint as sso_bp
import tools.auth.oidc as oidc
import tools.auth.saml as saml
from tools.auth.public_url import public_base_url


@pytest.fixture()
def app():
    a = Flask(__name__)
    a.register_blueprint(sso_bp.bp)
    return a


def test_an_explicit_base_url_still_wins(app, monkeypatch):
    monkeypatch.setenv("ICDEV_BASE_URL", "https://icdev.example.mil/")
    with app.test_request_context("/", base_url="http://icdev.internal:8823"):
        assert public_base_url() == "https://icdev.example.mil"


def test_without_one_the_request_decides(app, monkeypatch):
    monkeypatch.delenv("ICDEV_BASE_URL", raising=False)
    with app.test_request_context("/", base_url="https://icdev.internal:8823"):
        assert public_base_url() == "https://icdev.internal:8823"


def test_outside_a_request_the_old_default_holds(monkeypatch):
    monkeypatch.delenv("ICDEV_BASE_URL", raising=False)
    assert public_base_url() == "http://localhost:5050"


def test_the_oidc_callback_follows_the_public_port_without_a_reimport(app, monkeypatch):
    monkeypatch.delenv("ICDEV_BASE_URL", raising=False)
    for port in ("8823", "9417"):
        with app.test_request_context("/", base_url=f"https://icdev.internal:{port}"):
            assert oidc._callback_url("p1") == (
                f"https://icdev.internal:{port}/auth/saml/oidc/p1/callback")


def test_the_oidc_callback_is_a_route_the_dashboard_serves(app):
    with app.test_request_context("/", base_url="http://icdev.internal:8823"):
        path = oidc._callback_url("p1").removeprefix("http://icdev.internal:8823")
    adapter = app.url_map.bind("icdev.internal")
    endpoint, args = adapter.match(path, method="GET")
    assert endpoint == "auth_saml.oidc_callback" and args == {"provider_id": "p1"}


def test_the_saml_acs_follows_the_public_port(app, monkeypatch):
    monkeypatch.delenv("ICDEV_BASE_URL", raising=False)
    with app.test_request_context("/", base_url="https://icdev.internal:9417"):
        assert saml._base_url() == "https://icdev.internal:9417"
