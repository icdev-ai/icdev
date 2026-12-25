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
            name = self.path.split("/")[-2]
            value = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["patches"].append((self.path, value))
            state["servers"][name]["listen"] = value
            self._send(200)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", state
    server.shutdown()


def test_show_finds_the_icdev_site_not_the_other_one(admin):
    url, _ = admin
    assert caddy_port.show(url, "127.0.0.1:5050") == {"server": "srv0", "listen": [":8800"], "ports": [8800]}


def test_set_patches_only_the_icdev_listen(admin):
    url, state = admin
    result = caddy_port.set_port(url, "127.0.0.1:5050", 8842)
    assert result["old_port"] == 8800 and result["new_port"] == 8842
    assert state["patches"] == [("/config/apps/http/servers/srv0/listen", [":8842"])]
    assert state["servers"]["other"]["listen"] == [":9000"]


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
