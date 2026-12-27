# CUI // SP-CTI
"""caddy_port.py moves ONLY the ICDEV site's public port, live (rpx-ops-01).

Driven against a stub of Caddy's admin API that holds the JSON config the
Caddyfile adapter produces for deploy/proxy/caddy/Caddyfile plus an unrelated
site, so "the right server" is a real choice.
"""
from __future__ import annotations

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tools.proxy import caddy_port

SERVERS = {
    "other": {"listen": [":9000"], "routes": [{"handle": [
        {"handler": "reverse_proxy", "upstreams": [{"dial": "127.0.0.1:3000"}]}]}]},
    "srv0": {"listen": [":8800"], "routes": [{"handle": [{"handler": "subroute", "routes": [{"handle": [
        {"handler": "reverse_proxy", "flush_interval": -1, "upstreams": [{"dial": "127.0.0.1:5050"}]}]}]}]}]},
}


ENTRY = {"listen": [":9443"], "routes": [{"match": [{"host": ["icdev.internal", "localhost"]}], "handle": [
    {"handler": "subroute", "routes": [{"handle": [{"handler": "static_response", "status_code": 307, "headers": {
        "Location": ["https://{http.request.host}:8800{http.request.uri}"]}}]}]}]}]}


@pytest.fixture(autouse=True)
def _url_file(tmp_path, monkeypatch):
    path = tmp_path / "front_url"
    monkeypatch.setenv("ICDEV_FRONT_URL_FILE", str(path))
    return path


@pytest.fixture()
def admin():
    state = {"servers": copy.deepcopy(SERVERS), "patches": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body=b""):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            assert self.path == "/config/apps/http/servers"
            self._send(200, json.dumps(state["servers"]).encode())

        def do_PATCH(self):
            # rpx-ops-03: one PATCH of every server, so the port and the entry redirect move together
            assert self.path == "/config/apps/http/servers"
            value = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["patches"].append((self.path, value))
            state["servers"] = value
            self._send(200)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", state
    server.shutdown()


def test_show_finds_the_icdev_site_not_the_other_one(admin):
    url, _ = admin
    shown = caddy_port.show(url, "127.0.0.1:5050")
    assert (shown["server"], shown["listen"], shown["ports"]) == ("srv0", [":8800"], [8800])
    assert shown["url"] == "http://localhost:8800"  # no site name: plain http


def test_set_patches_only_the_icdev_listen(admin):
    url, state = admin
    result = caddy_port.set_port(url, "127.0.0.1:5050", 8842)
    assert result["old_port"] == 8800 and result["new_port"] == 8842
    assert len(state["patches"]) == 1 and state["servers"]["srv0"]["listen"] == [":8842"]
    assert state["servers"]["other"] == SERVERS["other"]  # an unrelated site is left exactly alone


def test_rotate_lands_on_a_different_port_in_range(admin, monkeypatch):
    url, _ = admin
    monkeypatch.setattr(caddy_port, "port_is_free", lambda port, host="0.0.0.0": True)  # nosec B104
    result = caddy_port.rotate(url, "127.0.0.1:5050", 8800, 8802)
    assert result["new_port"] in (8801, 8802)


def test_pick_port_skips_ports_already_taken():
    taken = {8801}
    assert caddy_port.pick_port(8800, 8800, 8802, is_free=lambda p: p not in taken) == 8802
    with pytest.raises(LookupError):
        caddy_port.pick_port(8800, 8800, 8801, is_free=lambda p: False)


def test_an_unknown_upstream_is_refused_not_guessed(admin):
    url, state = admin
    assert caddy_port.main(["--set", "8842", "--admin", url, "--upstream", "127.0.0.1:9999"]) == 1
    assert state["patches"] == []


def test_an_unreachable_admin_api_exits_2():
    assert caddy_port.main(["--show", "--admin", "http://127.0.0.1:9"]) == 2


# --- rpx-ops-03: people and tools never need to know the current port ------------


def _with_entry_and_tls(state):
    state["servers"]["entry"] = copy.deepcopy(ENTRY)
    state["servers"]["srv0"]["routes"][0]["match"] = [{"host": ["icdev.internal", "localhost"]}]


def test_the_entry_point_is_retargeted_in_the_same_change_as_the_port(admin, _url_file):
    url, state = admin
    _with_entry_and_tls(state)
    result = caddy_port.set_port(url, "127.0.0.1:5050", 8842)
    assert len(state["patches"]) == 1  # one atomic change, never a window naming a closed port
    loc = state["servers"]["entry"]["routes"][0]["handle"][0]["routes"][0]["handle"][0]["headers"]["Location"]
    assert loc == ["https://{http.request.host}:8842{http.request.uri}"]
    assert state["servers"]["entry"]["listen"] == [":9443"]  # the entry point itself never moves
    assert result["retargeted"] == 1 and result["entry_points"][0]["redirects_to"] == [8842]


def test_every_change_publishes_the_current_url_for_tools(admin, _url_file):
    url, state = admin
    _with_entry_and_tls(state)
    caddy_port.set_port(url, "127.0.0.1:5050", 8842)
    assert _url_file.read_text(encoding="utf-8") == "https://icdev.internal:8842\n"
    shown = caddy_port.show(url, "127.0.0.1:5050")
    assert shown["url"] == "https://icdev.internal:8842"
    assert shown["entry_points"] == [{"server": "entry", "ports": [9443], "redirects_to": [8842]}]


def test_a_named_site_with_automatic_https_off_is_plain_http():
    server = {"automatic_https": {"disable": True}, "routes": [{"match": [{"host": ["icdev.internal"]}]}]}
    assert caddy_port.public_url(server, 8800) == "http://icdev.internal:8800"
