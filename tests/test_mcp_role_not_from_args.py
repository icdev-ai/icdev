# CUI // SP-CTI
"""The MCP RBAC gate takes the caller's role from authentication, never the call (R14).

``tools/mcp/gap_handlers.py::_mcp_authz_gate`` (deny-by-default RBAC for the
state-changing DSOC tools ``dsoc_rtbh_trigger`` / ``dsoc_flowspec_activate``) read the
role from ``args["mcp_role"]`` or ``args["role"]`` -- the call's OWN arguments. The
caller asserted its own role: ``{"mcp_role": "admin"}`` passed. Over the SaaS HTTP
transport that also overrode the authenticated ``g.user_role`` whenever the outer
gate was in monitor mode.

Now ``_authenticated_mcp_role()``:
* inside an HTTP request (SaaS MCP): ``g.user_role``, set by the auth middleware --
  never the server's environment, never the arguments;
* outside a request (stdio): ``ICDEV_MCP_ROLE``, set by the operator in the server's
  launch profile;
* nothing else. No role -> denied, as before. The two tools no longer advertise an
  ``mcp_role`` input.
"""
from __future__ import annotations

import pytest
from flask import Flask, g

from tools.mcp import gap_handlers as gh

TOOLS = ["dsoc_rtbh_trigger", "dsoc_flowspec_activate"]


class _FakeAuthorizer:
    seen: list = []

    def authorize(self, role, tool):
        _FakeAuthorizer.seen.append(role)
        return {"allowed": role == "admin", "reason": f"role {role!r}"}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("ICDEV_MCP_AUTHZ_BYPASS", raising=False)
    monkeypatch.delenv(gh.MCP_ROLE_ENV, raising=False)
    monkeypatch.setattr("tools.security.mcp_tool_authorizer.MCPToolAuthorizer", _FakeAuthorizer)
    _FakeAuthorizer.seen = []


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("key", ["mcp_role", "role"])
def test_a_role_in_the_call_arguments_is_ignored(tool, key):
    denied = gh._mcp_authz_gate(tool, {key: "admin"})
    assert denied is not None and denied["authorized"] is False
    assert "admin" not in _FakeAuthorizer.seen


def test_stdio_takes_the_role_from_the_server_profile(monkeypatch):
    monkeypatch.setenv(gh.MCP_ROLE_ENV, "admin")
    assert gh._mcp_authz_gate("dsoc_rtbh_trigger", {}) is None
    assert _FakeAuthorizer.seen == ["admin"]


def test_the_profile_role_wins_over_a_claimed_one(monkeypatch):
    monkeypatch.setenv(gh.MCP_ROLE_ENV, "viewer")
    denied = gh._mcp_authz_gate("dsoc_rtbh_trigger", {"mcp_role": "admin"})
    assert denied is not None and _FakeAuthorizer.seen == ["viewer"]


def test_over_http_the_authenticated_role_is_used_not_the_env_or_args(monkeypatch):
    monkeypatch.setenv(gh.MCP_ROLE_ENV, "admin")
    app = Flask(__name__)
    with app.test_request_context("/mcp"):
        g.user_role = "developer"
        denied = gh._mcp_authz_gate("dsoc_rtbh_trigger", {"mcp_role": "admin"})
    assert denied is not None and _FakeAuthorizer.seen == ["developer"]


def test_over_http_without_an_authenticated_role_it_is_denied(monkeypatch):
    monkeypatch.setenv(gh.MCP_ROLE_ENV, "admin")
    app = Flask(__name__)
    with app.test_request_context("/mcp"):
        denied = gh._mcp_authz_gate("dsoc_rtbh_trigger", {"mcp_role": "admin"})
    assert denied is not None and _FakeAuthorizer.seen == []


def test_the_tools_no_longer_advertise_a_role_input():
    from tools.mcp import tool_registry
    import inspect
    src = inspect.getsource(tool_registry)
    for tool in TOOLS:
        block = src[src.index(f'"{tool}"'):][:1500]
        assert '"mcp_role"' not in block, tool
