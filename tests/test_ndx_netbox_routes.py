# [CUI // SP-CTI]
"""ndx-fix-08: NetBox sync works again, against a stand-in NetBox server."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from flask import Blueprint, Flask, g

from tools.network import blueprint_helpers
from tools.network.db import init_db
from tools.network.routes import netbox


class _NetBox(BaseHTTPRequestHandler):
    def do_GET(self):
        results = []
        if self.path.startswith("/api/dcim/devices/"):
            results = [{"id": 7, "name": "edge-1", "device_role": {"slug": "router"}, "role": {"slug": "router"}}]
        self._send({"results": results, "next": None, "netbox-version": "4.0"})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._send({"id": 99, "url": "http://netbox.invalid/99"})

    def _send(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _NetBox)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "nc.db")
    monkeypatch.setattr(netbox, "_audit", lambda *a, **k: None)
    init_db.init_db()
    conn = init_db.get_connection()
    conn.execute("INSERT INTO topologies (id, name, graph_json) VALUES ('t1', 'net', %s)",
                 (json.dumps({"nodes": [{"id": "a", "type": "router", "label": "new-router"}], "edges": []}),))
    conn.commit()
    conn.close()
    app = Flask(__name__)
    app.testing = True
    bp = Blueprint("network_canvas", __name__)
    bp.before_request(blueprint_helpers.block_read_only_writes)
    netbox.register_netbox_routes(bp)
    app.register_blueprint(bp, url_prefix="/network")
    user = {"id": "u-1", "role": "admin"}
    app.before_request(lambda: setattr(g, "current_user", user))
    test_client = app.test_client()
    test_client.user = user
    return test_client


def _configure(client, url):
    return client.post("/network/api/netbox/configure", json={"url": url, "token": "secret-token"})


def test_the_stored_token_is_never_sent_back(client, server):
    assert _configure(client, server).status_code == 200

    reply = client.get("/network/api/netbox/config")

    assert reply.get_json()["configured"] is True
    assert "secret-token" not in reply.get_data(as_text=True)


def test_import_adds_netbox_devices_and_keeps_drawn_ones(client, server):
    _configure(client, server)

    reply = client.post("/network/api/netbox/import/t1", json={"resource": "devices"})

    labels = [n["label"] for n in reply.get_json()["graph"]["nodes"]]
    assert "new-router" in labels and "edge-1" in labels


def test_push_sends_drawn_devices_and_records_their_netbox_id(client, server):
    _configure(client, server)

    reply = client.post("/network/api/netbox/push/t1", json={}).get_json()

    assert reply["pushed"][0]["netbox_id"] == 99


@pytest.mark.parametrize("path", ["/network/api/netbox/configure", "/network/api/netbox/push/t1"])
def test_only_an_admin_configures_or_pushes(client, path):
    client.user["role"] = "developer"

    assert client.post(path, json={"url": "http://x.invalid", "token": "t"}).status_code == 403


def test_only_web_addresses_are_accepted(client):
    assert _configure(client, "file:///etc/passwd").status_code == 400
