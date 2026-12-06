# [TEMPLATE: CUI // SP-CTI]
"""The dashboard refuses to start without CSRF protection (T2-15).

`tools/dashboard/app.py::create_app` wrapped `register_csrf(app)` in
`try/except Exception` and only logged a warning. If the import or the registration
failed, the dashboard served cookie-authenticated mutating APIs with no CSRF guard,
and the only trace was one log line. CSRF enforcement is a stated default
(ICDEV_CSRF_ENFORCE), so failing to install it must fail the app, not degrade it.
"""
from __future__ import annotations

import importlib

import pytest

csrf = importlib.import_module("tools.security.csrf")
app_mod = importlib.import_module("tools.dashboard.app")


def test_a_csrf_registration_failure_stops_the_app(monkeypatch):
    def _boom(app):
        raise RuntimeError("csrf registration exploded")

    monkeypatch.setattr(csrf, "register_csrf", _boom)
    with pytest.raises(RuntimeError, match="csrf registration exploded"):
        app_mod.create_app(testing=True)


def test_a_normal_app_has_the_csrf_guard_installed():
    app = app_mod.create_app(testing=True)
    hooks = [f for fs in app.before_request_funcs.values() for f in fs]
    assert csrf.csrf_protect in hooks
