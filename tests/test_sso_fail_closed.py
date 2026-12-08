# CUI // SP-CTI
"""Enterprise SSO (tools/auth) refuses unverified logins and open redirects (R10).

``tools/auth/blueprint.py`` is MOUNTED by tools/dashboard/app.py at /auth/saml:
* ``POST /<provider>/acs`` -> ``saml.process_acs_response`` checked NO signature: it read
  NameID from whatever XML was posted, ``session["sso_name_id"]`` was set, an
  ``sso_sessions`` row written, and the browser redirected to the posted ``RelayState``
  -- any URL (an open redirect);
* ``GET /oidc/<provider>/callback`` -> ``oidc.exchange_oidc_code`` decoded the id_token
  (falling back to the access_token) WITHOUT verifying it, never compared ``state`` with
  the session (login CSRF), and checked no iss/aud/exp/nonce.
Inert today (behind login; nothing reads ``sso_name_id``), so it fails closed before
anything does: ``SAML_ACS_READY`` / ``OIDC_CALLBACK_READY`` are False and every ACS and
callback is refused before parsing, writing, or calling the IdP; redirect targets are
same-site relative paths only. This file also extends R9a's mount guard for the SaaS
``saml_bp`` to ``getattr(m, "saml_bp")`` and ``__import__``.
"""
from __future__ import annotations

import ast
import base64
from pathlib import Path
from unittest.mock import patch

import pytest
from flask import Flask

from tools.auth import blueprint as sso_bp
from tools.auth import oidc, saml

ROOT = Path(__file__).resolve().parents[1]

FORGED = base64.b64encode(
    b'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" '
    b'xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"><saml:Assertion><saml:Subject>'
    b'<saml:NameID>victim@agency.mil</saml:NameID></saml:Subject></saml:Assertion>'
    b'</samlp:Response>').decode()


@pytest.fixture()
def app():
    a = Flask(__name__)
    a.config.update(TESTING=True, SECRET_KEY="k")
    a.register_blueprint(sso_bp.bp)
    return a


def test_the_readiness_flags_are_off():
    assert saml.SAML_ACS_READY is False and oidc.OIDC_CALLBACK_READY is False


def test_a_forged_acs_post_is_refused_and_leaves_no_trace(app):
    client = app.test_client()
    with patch.object(sso_bp, "_persist_sso_session") as persist:
        resp = client.post("/auth/saml/p1/acs",
                           data={"SAMLResponse": FORGED, "RelayState": "https://evil.example/x"})
    assert resp.status_code == 400
    assert not persist.called
    assert "evil.example" not in (resp.headers.get("Location") or "")
    with client.session_transaction() as sess:
        assert "sso_name_id" not in sess


def test_process_acs_response_refuses_before_parsing():
    with pytest.raises(ValueError, match="R10"):
        saml.process_acs_response(FORGED)


def test_an_oidc_callback_is_refused_before_any_network_call(app):
    with patch.object(oidc, "_get_or_register") as reg:
        resp = app.test_client().get("/auth/saml/oidc/p1/callback?code=abc&state=xyz")
    assert resp.status_code == 400
    assert not reg.called, "the callback contacted the IdP before refusing"
    with app.test_client().session_transaction() as sess:
        assert "sso_name_id" not in sess


@pytest.mark.parametrize("target,expected", [
    ("/dashboard", "/dashboard"), ("/a/b?x=1#f", "/a/b?x=1#f"),
    ("https://evil.example/x", "/"), ("//evil.example", "/"), ("/\\evil.example", "/"),
    ("\\\\evil.example", "/"), ("javascript:alert(1)", "/"), ("", "/"), (None, "/"),
    ("evil.example", "/"), (" https://evil.example", "/"),
])
def test_safe_next_keeps_only_same_site_relative_paths(target, expected):
    assert sso_bp.safe_next(target) == expected


def test_saml_login_never_carries_an_offsite_next(app):
    with patch("tools.auth.saml.initiate_saml_login", return_value="https://idp.example/sso") as init:
        app.test_client().get("/auth/saml/p1/login?next=https://evil.example")
    assert init.call_args.kwargs["relay_state"] == "/"


# ── R9a's SaaS saml_bp mount guard, extended (reviewer round 11) ─────────────

def _saml_bp_mounts(tree) -> list:
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("saml_routes"):
            hits.append(node.lineno)
        elif isinstance(node, ast.Import) and any(a.name.endswith("saml_routes") for a in node.names):
            hits.append(node.lineno)
        elif isinstance(node, (ast.Name,)) and node.id == "saml_bp":
            hits.append(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr == "saml_bp":
            hits.append(node.lineno)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id in ("getattr", "__import__") or
              isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == "import_module"):
            if any(isinstance(a, ast.Constant) and isinstance(a.value, str)
                   and ("saml_bp" in a.value or a.value.endswith("saml_routes")) for a in node.args):
                hits.append(node.lineno)
    return hits


@pytest.mark.parametrize("snippet", [
    "from tools.saas.auth.saml_routes import saml_bp\n",
    "import tools.saas.auth.saml_routes as m\n",
    'm = __import__("tools.saas.auth.saml_routes")\n',
    'import importlib\nm = importlib.import_module("tools.saas.auth.saml_routes")\n',
    'app.register_blueprint(getattr(m, "saml_bp"))\n',
])
def test_the_guard_catches_every_way_to_reach_saml_bp(snippet):
    assert _saml_bp_mounts(ast.parse(snippet)), snippet


def test_nothing_reaches_the_saas_saml_bp_while_verification_is_not_ready():
    from tools.saas.auth import saml_auth
    mounts = []
    for top in ("tools", "apps"):
        for path in (ROOT / top).rglob("*.py"):
            rel = path.relative_to(ROOT).as_posix()
            if rel.endswith("saas/auth/saml_routes.py"):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError, ValueError):
                continue
            mounts += [f"{rel}:{n}" for n in _saml_bp_mounts(tree)]
    assert saml_auth.SAML_VERIFICATION_READY or mounts == [], mounts


# ── the parser, behind the flag (coverage moved from tests/test_ecr_sso.py) ──
# These run the parsing code with SAML_ACS_READY forced on, so it stays covered for
# when verification lands; they say nothing about whether a response is trusted.

def _response(name_id, attrs):
    from xml.etree import ElementTree as ET  # nosec B405 # builds XML, never parses
    s, p = "urn:oasis:names:tc:SAML:2.0:assertion", "urn:oasis:names:tc:SAML:2.0:protocol"
    root = ET.Element(f"{{{p}}}Response")
    assertion = ET.SubElement(root, f"{{{s}}}Assertion")
    ET.SubElement(ET.SubElement(assertion, f"{{{s}}}Subject"), f"{{{s}}}NameID").text = name_id
    stmt = ET.SubElement(assertion, f"{{{s}}}AttributeStatement")
    for name, values in attrs.items():
        a = ET.SubElement(stmt, f"{{{s}}}Attribute", attrib={"Name": name})
        for v in values:
            ET.SubElement(a, f"{{{s}}}AttributeValue").text = v
    return base64.b64encode(ET.tostring(root, encoding="utf-8", xml_declaration=True)).decode()


def test_the_parser_reads_nameid_and_multi_valued_attributes(monkeypatch):
    monkeypatch.setattr(saml, "SAML_ACS_READY", True)
    result = saml.process_acs_response(
        _response("role-user@example.com", {"role": ["admin", "analyst"], "groups": ["icdev-users"]}),
        relay_state="/dashboard")
    assert result["name_id"] == "role-user@example.com"
    assert result["attributes"] == {"role": ["admin", "analyst"], "groups": ["icdev-users"]}
    assert result["relay_state"] == "/dashboard"


def test_the_parser_rejects_invalid_base64(monkeypatch):
    monkeypatch.setattr(saml, "SAML_ACS_READY", True)
    with pytest.raises(ValueError, match="base64"):
        saml.process_acs_response("NOT_BASE64!!!", relay_state="/")
