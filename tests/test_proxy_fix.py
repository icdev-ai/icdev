# CUI // SP-CTI
"""The dashboard is correct behind a reverse proxy on any public port (rpx-app-01).

The proxy in front of ICDEV changes its PUBLIC port often. Without ProxyFix the app
saw only the proxy hop: ``request.host``/``scheme``/``remote_addr`` described
127.0.0.1:5050, so external URLs leaked the internal port, audit rows logged the
proxy's address, and ``_is_same_origin_browser`` (tools/dashboard/api/auth.py)
compared the browser's ``Origin`` with the proxy's ``Host``, returned False and
silently skipped CSRF. ``ICDEV_TRUSTED_PROXY_HOPS`` opts in; 0 changes nothing.
"""
from __future__ import annotations

import importlib

import pytest
from flask import jsonify, request, url_for

app_mod = importlib.import_module("tools.dashboard.app")
api_auth = importlib.import_module("tools.dashboard.api.auth")
dash_auth = importlib.import_module("tools.dashboard.auth")
trusted_proxy = importlib.import_module("tools.security.trusted_proxy")

# What Caddy sends when the proxy REWRITES Host to the upstream (the worst case):
# only the X-Forwarded-* headers still name the browser's view of the world.
BEHIND_PROXY = {
    "Host": "127.0.0.1:5050",
    "X-Forwarded-For": "10.20.30.40",
    "X-Forwarded-Proto": "https",
    "X-Forwarded-Host": "icdev.internal:8823",
    "X-Forwarded-Port": "8823",
    "Origin": "https://icdev.internal:8823",
}


def _client(monkeypatch, hops: str | None):
    if hops is None:
        monkeypatch.delenv("ICDEV_TRUSTED_PROXY_HOPS", raising=False)
    else:
        monkeypatch.setenv("ICDEV_TRUSTED_PROXY_HOPS", hops)
    # The echo route is public so the test exercises the proxy hop, not login.
    monkeypatch.setattr(dash_auth, "PUBLIC_ENDPOINTS", set(dash_auth.PUBLIC_ENDPOINTS) | {"_rpx_echo"})
    app = app_mod.create_app(testing=True)

    @app.route("/_rpx_echo")
    def _rpx_echo():
        return jsonify(
            host=request.host,
            scheme=request.scheme,
            remote_addr=request.remote_addr,
            external=url_for("_rpx_echo", _external=True),
            same_origin=api_auth._is_same_origin_browser(request),
            cac_peer_trusted=trusted_proxy.from_trusted_proxy(request),
        )

    return app.test_client()


def _echo(client, headers):
    resp = client.get("/_rpx_echo", headers=headers, environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert resp.status_code == 200
    return resp.get_json()


@pytest.mark.parametrize("hops", [None, "0", "not-a-number"])
def test_without_opt_in_forwarded_headers_are_ignored(monkeypatch, hops):
    body = _echo(_client(monkeypatch, hops), BEHIND_PROXY)
    assert body["host"] == "127.0.0.1:5050"
    assert body["remote_addr"] == "127.0.0.1"
    assert body["scheme"] == "http"


def test_one_trusted_hop_restores_the_browsers_view(monkeypatch):
    body = _echo(_client(monkeypatch, "1"), BEHIND_PROXY)
    assert body["host"] == "icdev.internal:8823"
    assert body["scheme"] == "https"
    assert body["remote_addr"] == "10.20.30.40"
    assert body["external"] == "https://icdev.internal:8823/_rpx_echo"
    assert ":5050" not in body["external"]


def test_a_new_public_port_needs_no_restart(monkeypatch):
    client = _client(monkeypatch, "1")
    for port in ("8823", "9417"):
        headers = dict(BEHIND_PROXY, **{
            "X-Forwarded-Host": f"icdev.internal:{port}",
            "X-Forwarded-Port": port,
            "Origin": f"https://icdev.internal:{port}",
        })
        assert _echo(client, headers)["external"] == f"https://icdev.internal:{port}/_rpx_echo"


def test_csrf_stays_enforced_behind_a_host_rewriting_proxy(monkeypatch):
    # Same-origin browser write -> recognised, so CSRF is enforced on it.
    assert _echo(_client(monkeypatch, "1"), BEHIND_PROXY)["same_origin"] is True


def test_a_cross_origin_request_is_not_mistaken_for_same_origin(monkeypatch):
    headers = dict(BEHIND_PROXY, Origin="https://evil.example:8823")
    assert _echo(_client(monkeypatch, "1"), headers)["same_origin"] is False


def test_the_cac_peer_check_still_sees_the_socket_peer_not_the_forwarded_client(monkeypatch):
    # tools/security/trusted_proxy.py believes client-cert headers only from a trusted
    # PEER. ProxyFix rewrites remote_addr to the forwarded client; the check must not.
    import ipaddress

    monkeypatch.setattr(trusted_proxy, "trusted_proxies", lambda path=None: (ipaddress.ip_network("127.0.0.1/32"),))
    monkeypatch.setenv(trusted_proxy.PROXY_SECRET_ENV, "s3cret")
    client = _client(monkeypatch, "1")
    headers = dict(BEHIND_PROXY, **{trusted_proxy.PROXY_SECRET_HEADER: "s3cret"})
    assert _echo(client, headers)["cac_peer_trusted"] is True  # peer 127.0.0.1 = the proxy


def test_a_forged_forwarded_for_cannot_make_a_direct_client_a_trusted_proxy(monkeypatch):
    import ipaddress

    monkeypatch.setattr(trusted_proxy, "trusted_proxies", lambda path=None: (ipaddress.ip_network("127.0.0.1/32"),))
    monkeypatch.setenv(trusted_proxy.PROXY_SECRET_ENV, "s3cret")
    client = _client(monkeypatch, "1")
    headers = dict(BEHIND_PROXY, **{"X-Forwarded-For": "127.0.0.1", trusted_proxy.PROXY_SECRET_HEADER: "s3cret"})
    resp = client.get("/_rpx_echo", headers=headers, environ_base={"REMOTE_ADDR": "10.9.9.9"})
    assert resp.get_json()["remote_addr"] == "127.0.0.1"  # ProxyFix believed the header...
    assert resp.get_json()["cac_peer_trusted"] is False   # ...the CAC check did not
