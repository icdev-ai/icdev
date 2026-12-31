# [CUI // SP-CTI]
"""ndx-fix-12: Nessus scans can be uploaded again, without trusting the XML."""
import io
import json
from pathlib import Path

import pytest
from flask import Blueprint, Flask, g

from tools.network import blueprint_helpers
from tools.network.db import init_db
from tools.network.routes import vuln_scans
from tools.network.vuln_overlay import parse_nessus_file

SCAN = b"""<NessusClientData_v2><Report name="weekly"><ReportHost name="10.0.0.1">
<HostProperties><tag name="host-ip">10.0.0.1</tag></HostProperties>
<ReportItem severity="4" pluginID="1" pluginName="old TLS" port="443" protocol="tcp"/>
</ReportHost></Report></NessusClientData_v2>"""
BOMB = b"""<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]>
<NessusClientData_v2><Report name="&a;"/></NessusClientData_v2>"""


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "nc.db")
    monkeypatch.setattr(vuln_scans, "_audit", lambda *a, **k: None)
    init_db.init_db()
    conn = init_db.get_connection()
    conn.execute("INSERT INTO topologies (id, name, graph_json) VALUES ('t1', 'net', '{\"nodes\":[],\"edges\":[]}')")
    conn.commit()
    conn.close()
    app = Flask(__name__)
    app.testing = True
    bp = Blueprint("network_canvas", __name__)
    bp.before_request(blueprint_helpers.block_read_only_writes)
    vuln_scans.register_vuln_scans_routes(bp)
    app.register_blueprint(bp, url_prefix="/network")
    app.before_request(lambda: setattr(g, "current_user", {"id": "u-1", "role": "developer"}))
    return app.test_client()


def _upload(client, content, topology="t1"):
    return client.post("/network/api/vuln/upload",
                       data={"topology_id": topology, "file": (io.BytesIO(content), "a.nessus")})


def test_a_scan_is_uploaded_listed_and_deleted(client):
    scan_id = _upload(client, SCAN).get_json()["scan_id"]

    assert client.get(f"/network/api/vuln/hosts/{scan_id}").get_json()[0]["cnt_critical"] == 1
    assert client.delete(f"/network/api/vuln/scans/{scan_id}").status_code == 200
    assert client.get(f"/network/api/vuln/hosts/{scan_id}").get_json() == []


def test_entity_declarations_are_refused(client):
    assert _upload(client, BOMB).status_code == 400


def test_an_unknown_topology_is_refused(client):
    assert _upload(client, SCAN, topology="nope").status_code == 404


def test_the_parser_reads_findings(tmp_path):
    path = tmp_path / "a.nessus"
    path.write_bytes(SCAN)

    host = parse_nessus_file(path)["hosts"][0]

    assert (host["ip"], host["counts"]["critical"]) == ("10.0.0.1", 1)


CANVAS = json.dumps({"nodes": [
    {"id": "core", "type": "router", "label": "Core", "config": {"ip": "10.0.0.1/24"}},
    {"id": "lan", "type": "cloud-subnet", "label": "LAN", "config": {"ip": "10.0.5.0/24"}},
    {"id": "files", "type": "server", "label": "files", "config": {"hostname": "nas01"}}], "edges": []})


def _scan_of(*hosts):
    conn = init_db.get_connection()
    conn.execute("UPDATE topologies SET graph_json=%s WHERE id='t1'", (CANVAS,))
    conn.commit()
    conn.close()
    body = "".join(
        f'<ReportHost name="{ip}"><HostProperties><tag name="host-ip">{ip}</tag>'
        f'<tag name="netbios-name">{name}</tag></HostProperties></ReportHost>' for ip, name in hosts)
    return f'<NessusClientData_v2><Report name="r">{body}</Report></NessusClientData_v2>'.encode()


def test_hosts_match_what_the_canvas_saves(client):
    content = _scan_of(("10.0.0.1", ""), ("10.0.0.9", ""), ("10.0.5.20", ""), ("192.0.2.1", "NAS01"))

    matches = _upload(client, content).get_json()["matches"]

    # 10.0.0.9 shares a subnet with the router's interface but is not the router.
    assert {m["ip"]: m["node_id"] for m in matches} == {
        "10.0.0.1": "core", "10.0.0.9": None, "10.0.5.20": "lan", "192.0.2.1": "files"}


def test_rematching_drops_a_link_the_design_no_longer_has(client):
    scan_id = _upload(client, _scan_of(("10.0.0.1", ""))).get_json()["scan_id"]
    conn = init_db.get_connection()
    conn.execute("UPDATE topologies SET graph_json='{\"nodes\":[],\"edges\":[]}' WHERE id='t1'")
    conn.commit()
    conn.close()

    assert client.post(f"/network/api/vuln/rematch/{scan_id}", json={}).get_json()["matched"] == 0
    assert client.get(f"/network/api/vuln/hosts/{scan_id}").get_json()[0]["node_id"] is None


def test_the_page_and_the_canvas_overlay_are_served(client):
    served = {rule.rule for rule in client.application.url_map.iter_rules()}
    root = Path(__file__).resolve().parents[1] / "tools/dashboard"

    assert "/network/vuln-scans" in served
    assert "innerHTML" not in (root / "templates/network/vuln_scans.html").read_text(encoding="utf-8")
    assert "applyScanOverlay(scanId, id)" in (root / "static/js/network-canvas.js").read_text(encoding="utf-8")
