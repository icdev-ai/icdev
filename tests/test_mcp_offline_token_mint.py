# CUI // SP-CTI
"""The MCP offline token carries only the authenticated caller's identity and powers (R14b).

``POST /mcp/v1/oauth/token`` minted an HMAC bearer token with:
- ``role = getattr(g, "user_role", data.get("role"))``, i.e. the body's role whenever
  the middleware left none on ``g``;
- ``email`` and ``tenant_id`` the same way;
- any ``scopes`` and any ``ttl_seconds`` the body asked for.
Now the role, email and tenant come from ``g`` only (no role, no token). The scopes
must lie within the caller's own (``g.api_key_scopes``, or the default pair for an
unrestricted credential), and the TTL is bounded.
"""
from __future__ import annotations

import base64
import json

import pytest
from flask import Flask, g

from tools.saas import mcp_http


def _client(**gattrs):
    app = Flask(__name__)
    app.config["TESTING"] = True

    @app.before_request
    def _hook():
        for k, v in gattrs.items():
            setattr(g, k, v)

    app.register_blueprint(mcp_http.mcp_bp)
    return app.test_client()


def _claims(token):
    body = token[len("hmac_"):].split(".")[0]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setenv("ICDEV_MCP_OAUTH_SECRET", "test-secret-for-r14b")


def _mint(client, body):
    return client.post("/mcp/v1/oauth/token", json=body)


def test_the_body_cannot_choose_the_role_email_or_tenant():
    c = _client(user_id="u1", user_role="developer", tenant_id="t-real", user_email="u1@agency")
    r = _mint(c, {"role": "admin", "email": "boss@agency", "tenant_id": "t-other"})
    assert r.status_code == 200, r.get_data(as_text=True)
    claims = _claims(r.get_json()["token"])
    assert (claims["role"], claims["email"], claims["tenant_id"]) == ("developer", "u1@agency", "t-real")


def test_no_role_on_g_means_no_token_even_if_the_body_names_one():
    r = _mint(_client(user_id="u1"), {"role": "admin"})
    assert r.status_code == 403


def test_anonymous_gets_nothing():
    assert _mint(_client(), {}).status_code == 401


def test_an_unrestricted_caller_gets_the_default_pair_and_no_more():
    c = _client(user_id="u1", user_role="developer", api_key_scopes=[])
    assert _claims(_mint(c, {}).get_json()["token"])["scopes"] == ["mcp:read", "mcp:write"]
    assert _mint(c, {"scopes": ["mcp:admin"]}).status_code == 403
    assert _mint(c, {"scopes": ["mcp:execute"]}).status_code == 403


def test_scopes_are_capped_at_the_callers_own():
    c = _client(user_id="u1", user_role="developer", api_key_scopes=["mcp:read"])
    assert _mint(c, {"scopes": ["mcp:write"]}).status_code == 403
    r = _mint(c, {"scopes": ["mcp:read"]})
    assert r.status_code == 200 and _claims(r.get_json()["token"])["scopes"] == ["mcp:read"]
    assert _claims(_mint(c, {}).get_json()["token"])["scopes"] == ["mcp:read"]


def test_write_implies_read():
    c = _client(user_id="u1", user_role="developer", api_key_scopes=["mcp:write"])
    assert _mint(c, {"scopes": ["mcp:read", "mcp:write"]}).status_code == 200


@pytest.mark.parametrize("ttl,status", [(30, 400), (8 * 3600 + 1, 400), ("soon", 400), (60, 200), (8 * 3600, 200)])
def test_the_ttl_is_bounded(ttl, status):
    c = _client(user_id="u1", user_role="developer")
    r = _mint(c, {"ttl_seconds": ttl})
    assert r.status_code == status
    if status == 200:
        claims = _claims(r.get_json()["token"])
        assert claims["exp"] - claims["iat"] == ttl
