# CUI // SP-CTI
"""The SaaS SAML routes redirect only to same-site paths (R10b).

``tools/saas/auth/saml_routes.py`` redirected to ``?redirect=`` as given:
- ``/saml/slo`` and ``/saml/logout`` did so directly;
- ``/saml/login`` stored it in the session, and ``/saml/acs`` redirected there
  after sign-in.
These were open redirects (latent, behind SAML's readiness flag, but a phishing
primitive once enabled). Every sink now goes through ``tools.auth.blueprint.safe_next``
(R10), which keeps only a relative, same-site path.
"""
from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import patch

import pytest
from flask import Flask

from tools.saas.auth import saml_routes

ROOT = Path(__file__).resolve().parents[1]

HOSTILE = ["https://evil.example/phish", "//evil.example", "/\\evil.example", " /x", "javascript:alert(1)"]


def _client():
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    app.register_blueprint(saml_routes.saml_bp)
    return app.test_client()


@pytest.fixture(autouse=True)
def _quiet():
    with patch.object(saml_routes, "_log_saml_event"):
        yield


@pytest.mark.parametrize("path", ["/saml/logout", "/saml/slo"])
@pytest.mark.parametrize("target", HOSTILE)
def test_logout_never_leaves_the_site(path, target):
    r = _client().get(path, query_string={"redirect": target})
    assert r.status_code == 302
    assert r.headers["Location"] in ("/", "http://localhost/")


@pytest.mark.parametrize("path", ["/saml/logout", "/saml/slo"])
def test_a_same_site_path_is_kept(path):
    r = _client().get(path, query_string={"redirect": "/dashboard?tab=1"})
    assert r.headers["Location"].endswith("/dashboard?tab=1")


def test_every_redirect_goes_through_safe_next_or_a_fixed_target():
    """The login->ACS path needs a live IdP to exercise; pin the sinks instead:
    every redirect(...) argument is a literal, the IdP URL from the SAML request
    object, or safe_next(...)."""
    tree = ast.parse((ROOT / "tools" / "saas" / "auth" / "saml_routes.py").read_text(encoding="utf-8"))
    bad = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "redirect":
            arg = n.args[0]
            ok = (isinstance(arg, ast.Constant)
                  or (isinstance(arg, ast.Call) and getattr(arg.func, "id", "") == "safe_next")
                  or (isinstance(arg, ast.Subscript) and ast.unparse(arg) == "req['url']"))
            if not ok:
                bad.append((n.lineno, ast.unparse(arg)))
    assert bad == []


def test_login_stores_only_a_safe_target():
    src = (ROOT / "tools" / "saas" / "auth" / "saml_routes.py").read_text(encoding="utf-8")
    assert 'session["saml_redirect"] = redirect_url' in src
    assert 'redirect_url = safe_next(request.args.get("redirect", ""))' in src
