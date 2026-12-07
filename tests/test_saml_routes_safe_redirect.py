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


def _redirect_names(tree):
    """Every local name bound to flask's redirect: `from flask import redirect [as x]`,
    plus `flask.redirect` / `<alias>.redirect` attribute calls (review round 16)."""
    names, modules = set(), {"flask"}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module in ("flask", "werkzeug.utils"):
            names |= {a.asname or a.name for a in n.names if a.name == "redirect"}
        if isinstance(n, ast.Import):
            modules |= {a.asname or a.name for a in n.names if a.name == "flask"}
    return names, modules


def _is_redirect(call, names, modules):
    f = call.func
    if isinstance(f, ast.Name):
        return f.id in names
    return isinstance(f, ast.Attribute) and f.attr == "redirect" and isinstance(f.value, ast.Name) \
        and f.value.id in modules


def _unsafe_redirects(src):
    tree = ast.parse(src)
    names, modules = _redirect_names(tree)
    bad = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and _is_redirect(n, names, modules):
            arg = n.args[0] if n.args else next((k.value for k in n.keywords if k.arg == "location"), None)
            ok = arg is not None and (
                isinstance(arg, ast.Constant)
                or (isinstance(arg, ast.Call) and getattr(arg.func, "id", "") == "safe_next")
                or (isinstance(arg, ast.Subscript) and ast.unparse(arg) == "req['url']"))
            if not ok:
                bad.append((n.lineno, ast.unparse(arg) if arg is not None else "?"))
    return bad


def test_every_redirect_goes_through_safe_next_or_a_fixed_target():
    """The login->ACS path needs a live IdP to exercise; pin the sinks instead:
    every redirect(...) argument -- under any alias, or as flask.redirect -- is a
    literal, the IdP URL from the SAML request object, or safe_next(...)."""
    assert _unsafe_redirects((ROOT / "tools" / "saas" / "auth" / "saml_routes.py").read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("src", [
    "from flask import redirect as go\ndef f(u):\n    return go(u)\n",
    "import flask\ndef f(u):\n    return flask.redirect(u)\n",
    "import flask as fl\ndef f(u):\n    return fl.redirect(u)\n",
    "from flask import redirect\ndef f(u):\n    return redirect(location=u)\n",
])
def test_the_pin_sees_aliases_and_attribute_calls(src):
    assert _unsafe_redirects(src) != []


def test_login_stores_only_a_safe_target():
    src = (ROOT / "tools" / "saas" / "auth" / "saml_routes.py").read_text(encoding="utf-8")
    assert 'session["saml_redirect"] = redirect_url' in src
    assert 'redirect_url = safe_next(request.args.get("redirect", ""))' in src
