# [CUI // SP-CTI]
"""ndx-page-02: the advisory wizard has a backend, and its verdicts are honest."""
import io
import json
from pathlib import Path

import pytest
from flask import Blueprint, Flask, g

from tools.network import blueprint_helpers
from tools.network.advisory_impact import find_impacted, reboot_impact, version_status
from tools.network.blueprint import create_network_blueprint
from tools.network.db import init_db
from tools.network.routes import advisory_wizard

ROOT = Path(__file__).resolve().parent.parent
CISCO = {"vendor": "cisco", "model": "C9300", "sw_version": "17.3.1"}


def _node(node_id, config=None, kind="router"):
    return {"id": node_id, "label": node_id, "type": kind, "config": config or {}}


# core is the only path to leaf; edge-a has a redundant twin in edge-b.
GRAPH = json.dumps({
    "nodes": [_node("core", CISCO), _node("edge-a", CISCO), _node("edge-b"), _node("leaf"), _node("lonely", CISCO),
              _node("vpc", kind="box-vpc")],
    "edges": [{"source": s, "target": t} for s, t in
              (("core", "leaf"), ("core", "edge-a"), ("core", "edge-b"), ("edge-a", "edge-b"))],
})


@pytest.mark.parametrize("node,verdict", [("core", "FAIL"), ("edge-a", "PASS"), ("leaf", "PASS"),
                                          ("lonely", "WARN"), ("gone", "WARN")])
def test_the_reboot_rule(node, verdict):
    assert reboot_impact(GRAPH, node)["verdict"] == verdict


@pytest.mark.parametrize("version,specs,status", [
    ("17.3.1", ["< 17.9"], "affected"), ("17.9.4", ["< 17.9"], "clear"), ("10.0.2", [">= 10.0, < 10.1.3"], "affected"),
    ("", ["< 17.9"], "unknown"), ("17.3.1", ["all 17.x trains"], "unknown"), ("17.3.1", [], "affected")])
def test_versions_that_cannot_be_compared_are_not_called_clear(version, specs, status):
    assert version_status(version, specs) == status


def test_devices_with_nothing_recorded_are_counted_as_unchecked():
    found = find_impacted([{"id": "t1", "name": "net", "graph_json": GRAPH}], "cisco", [], ["< 17.9"])

    assert sorted(d["hostname"] for d in found["devices"]) == ["core", "edge-a", "lonely"]
    assert (found["total"], found["unchecked"]) == (5, 2)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "nc.db")
    monkeypatch.setattr(advisory_wizard, "_audit", lambda *a, **k: None)
    init_db.init_db()
    conn = init_db.get_connection()
    conn.execute("INSERT INTO topologies (id, name, graph_json) VALUES ('t1', 'net', %s)", (GRAPH,))
    conn.commit()
    conn.close()
    app = Flask(__name__)
    app.testing = True
    bp = Blueprint("network_canvas", __name__)
    bp.before_request(blueprint_helpers.block_read_only_writes)
    advisory_wizard.register_advisory_wizard_routes(bp)
    app.register_blueprint(bp, url_prefix="/network")
    user = {"id": "u-1", "role": "developer", "email": "dev@example.invalid"}
    app.before_request(lambda: setattr(g, "current_user", user))
    test_client = app.test_client()
    test_client.user = user
    return test_client


def _assess(client):
    return client.post("/network/api/advisory/assess",
                       json={"cve_id": "CVE-2026-1", "vendor": "cisco", "severity": "High"}).get_json()


def test_assess_check_and_approve(client):
    assessed = _assess(client)
    advisory_id = assessed["advisory_id"]
    results = client.post("/network/api/advisory/twin-simulate", json={"advisory_id": advisory_id}).get_json()
    plan = {"advisory_id": advisory_id,
            "plan": [{"device": d["hostname"], "action": "patch"} for d in assessed["impacted_devices"]]}

    assert {r["hostname"]: r["ndc_verdict"] for r in results["results"]} == {
        "core": "FAIL", "edge-a": "PASS", "lonely": "WARN"}
    assert client.post("/network/api/advisory/approve", json=plan).status_code == 403
    client.user["role"] = "isso"
    assert client.post("/network/api/advisory/approve", json=plan).status_code == 409  # not acknowledged
    approved = client.post("/network/api/advisory/approve", json={**plan, "acknowledged": True})
    assert approved.get_json() == {"work_items_created": 3}
    stored = client.get(f"/network/api/advisory/{advisory_id}/assessment").get_json()
    assert (stored["hitl_status"], stored["impacted_count"]) == ("approved", 3)


def test_an_unreadable_upload_asks_for_manual_entry(client, monkeypatch):
    monkeypatch.setattr(advisory_wizard, "extract_advisory", lambda path, fmt: {"cve_ids": []})

    response = client.post("/network/api/advisory/upload", data={"file": (io.BytesIO(b"x"), "a.eml")})

    assert response.status_code == 422


def test_extracted_fields_fill_the_form(client, monkeypatch):
    monkeypatch.setattr(advisory_wizard, "extract_advisory",
                        lambda path, fmt: {"cve_ids": ["CVE-2026-9"], "vendor": "cisco", "severity": "critical"})

    body = client.post("/network/api/advisory/upload", data={"file": (io.BytesIO(b"x"), "a.pdf")}).get_json()

    assert (body["cve_id"], body["severity"]) == ("CVE-2026-9", "Critical")


def test_the_page_invents_no_results():
    page = (ROOT / "tools/dashboard/templates/network/advisory.html").read_text(encoding="utf-8")

    assert "_mockBlastRadius" not in page and "_mockPolicyViolations" not in page


def test_the_assembled_blueprint_serves_the_page_calls():
    app = Flask(__name__)
    app.register_blueprint(create_network_blueprint(), url_prefix="/network")
    served = {rule.rule for rule in app.url_map.iter_rules()}

    assert {"/network/advisory", "/network/api/advisory/upload", "/network/api/advisory/assess",
            "/network/api/advisory/twin-simulate", "/network/api/advisory/approve",
            "/network/advisory-history/<advisory_id>/assessment"} <= served


@pytest.mark.parametrize("stored", [json.dumps(GRAPH), '"not a graph"', "[1, 2]", '{"nodes": [], "edges": ["x"]}'])
def test_odd_stored_graphs_do_not_break_the_assessment(stored):
    found = find_impacted([{"id": "t", "name": "n", "graph_json": stored}], "cisco", [], [])

    assert found["total"] in (0, 5)
