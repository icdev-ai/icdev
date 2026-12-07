# CUI // SP-CTI
"""The built-in ``admin``/``icdev`` login is dev-mode only (R3).

``tools/dashboard/api/auth.py::_dev_users`` returned ``{"admin": "icdev"}`` whenever
``ICDEV_DEV_USERS`` was unset, "so local Next.js dev works out of the box", and
``/api/v1/auth/token`` is mounted unconditionally. Confirmed against the real
``tools.dashboard.app`` (2026-12-06): with ``ICDEV_DEV_USERS`` unset, ``admin``/``icdev``
returned 200 with ``role=admin``, and that token read ``/api/v1/projects`` (200) -- an
admin token for a published password on every deployment that had not set the variable.

Operator decision (2026-12-06): the built-in login is honoured only when
``ICDEV_DEV_MODE`` is explicitly on. Otherwise only ``ICDEV_DEV_USERS``; with none, the
endpoint refuses (401) and logs why. Dev mode has ONE definition,
``tools.dashboard.api.auth.dev_mode_enabled``, shared with the HITL ``X-Dev-User`` header.
"""
from __future__ import annotations

import inspect
import logging

import pytest
from flask import Flask

from tools.dashboard.api import auth as api_auth


@pytest.fixture()
def client():
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test-secret")
    app.register_blueprint(api_auth.auth_api, url_prefix="/api/v1")
    api_auth.install_api_v1_auth_middleware(app)
    return app.test_client()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("ICDEV_DEV_USERS", raising=False)
    monkeypatch.delenv("ICDEV_DEV_MODE", raising=False)


def _login(client, user, password):
    return client.post("/api/v1/auth/token", json={"username": user, "password": password})


def test_no_dev_mode_and_no_dev_users_refuses_the_default(client, caplog):
    with caplog.at_level(logging.WARNING):
        resp = _login(client, "admin", "icdev")
    assert resp.status_code == 401
    assert "ICDEV_DEV_USERS" in caplog.text and "ICDEV_DEV_MODE" in caplog.text


@pytest.mark.parametrize("value", ["false", "0", "", "no", "off", "yes-please"])
def test_anything_but_an_explicit_on_is_not_dev_mode(client, monkeypatch, value):
    monkeypatch.setenv("ICDEV_DEV_MODE", value)
    assert api_auth.dev_mode_enabled() is False
    assert _login(client, "admin", "icdev").status_code == 401


@pytest.mark.parametrize("value", ["true", "1", "TRUE", " true "])
def test_dev_mode_on_keeps_the_built_in_login(client, monkeypatch, value):
    monkeypatch.setenv("ICDEV_DEV_MODE", value)
    resp = _login(client, "admin", "icdev")
    assert resp.status_code == 200 and resp.get_json()["user"]["role"] == "admin"


@pytest.mark.parametrize("dev_mode", ["", "true"])
def test_configured_dev_users_are_the_only_users(client, monkeypatch, dev_mode):
    monkeypatch.setenv("ICDEV_DEV_USERS", "bob:s3cret")
    monkeypatch.setenv("ICDEV_DEV_MODE", dev_mode)
    # Since R6 a configured dev user also needs its dashboard_users row (the JWT
    # subject is that row's id); bob has one, with role "user".
    monkeypatch.setattr("tools.dashboard.auth.get_user_by_email",
                        lambda email: {"id": "u-bob", "role": "user", "status": "active"}
                        if email == "bob" else None)
    ok = _login(client, "bob", "s3cret")
    assert ok.status_code == 200 and ok.get_json()["user"]["role"] == "user"
    assert _login(client, "admin", "icdev").status_code == 401
    assert _login(client, "bob", "wrong").status_code == 401


def test_the_hitl_dev_header_uses_the_same_definition():
    from tools.workflow_hitl import blueprint as wfb
    src = inspect.getsource(wfb)
    assert "dev_mode_enabled" in src
    assert 'os.getenv("ICDEV_DEV_MODE"' not in src
