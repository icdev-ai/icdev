# [CUI // SP-CTI]
"""ndx-fix-12: Nessus scans can be uploaded again, without trusting the XML."""
import io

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
