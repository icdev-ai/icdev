# [CUI // SP-CTI]
"""ndx-page-01: the diagram analysis page has a backend."""
import io
import json
from types import SimpleNamespace

import pytest
from flask import Blueprint, Flask, g

from tools.llm import router as llm_router
from tools.network import blueprint_helpers
from tools.network.blueprint import create_network_blueprint
from tools.network.db import init_db
from tools.network.diagram_analysis import generate_html_report
from tools.network.routes import diagram_uploads
from tools.simulation.parsers.drawio_parser import parse_drawio

DRAWIO = (b'<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
          b'<mxCell id="2" value="edge router" vertex="1" parent="1"><mxGeometry x="1" y="1" width="9" height="9" as="geometry"/></mxCell>'
          b"</root></mxGraphModel>")
BOMB = b'<?xml version="1.0"?><!DOCTYPE m [<!ENTITY a "aaaa">]><mxGraphModel><root><mxCell id="&a;"/></root></mxGraphModel>'
ANSWER = {
    "overview": [{"title": "One router", "detail": "d", "severity": '"><img src=x>'}],
    "inventory": [{"component": "edge router", "type": "router", "count": "<b>1</b>"}],
    "security": [{"title": "No firewall", "severity": "High", "references": [
        {"type": "x", "id": "1", "url": "javascript:alert(1)"}]}, "not an object"],
}


class _Router:
    answer = json.dumps(ANSWER)

    def invoke(self, function, request):
        return SimpleNamespace(content=self.answer, model_id="stub")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "nc.db")
    monkeypatch.setattr(diagram_uploads, "_audit", lambda *a, **k: None)
    monkeypatch.setattr(diagram_uploads, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(llm_router, "LLMRouter", _Router)
    init_db.init_db()
    app = Flask(__name__)
    app.testing = True
    bp = Blueprint("network_canvas", __name__)
    bp.before_request(blueprint_helpers.block_read_only_writes)
    diagram_uploads.register_diagram_uploads_routes(bp)
    app.register_blueprint(bp, url_prefix="/network")
    app.before_request(lambda: setattr(g, "current_user", {"id": "u-1", "role": "developer"}))
    return app.test_client()


def _upload(client, content, name="net.drawio"):
    return client.post("/network/api/diagram-upload", data={"file": (io.BytesIO(content), name)})


def test_an_upload_is_analysed_reported_exported_and_drawn(client):
    result = _upload(client, DRAWIO).get_json()
    base = f"/network/api/diagram-analysis/{result['analysis_id']}"

    report = client.get(f"{base}/report.html").get_data(as_text=True)
    export = client.post(f"{base}/export-drawio")
    canvas = client.post(f"{base}/open-in-canvas").get_json()

    assert "No firewall" in report and "javascript:alert" not in report.split("href=")[-1]
    assert "<img" not in report and 'href="javascript' not in report
    assert export.status_code == 200 and b"mxGraphModel" in export.data
    assert canvas["canvas_url"] == f"/network/canvas/{canvas['topology_id']}"


def test_model_output_is_normalised_before_it_reaches_the_page(client):
    tabs = _upload(client, DRAWIO).get_json()["tabs"]

    assert tabs["security"] == [{**ANSWER["security"][0], "severity": "high"}]
    assert "<" not in tabs["overview"][0]["severity"]
    assert "count" not in tabs["inventory"][0]


def test_an_empty_answer_is_reported_as_unavailable(client, monkeypatch):
    monkeypatch.setattr(_Router, "answer", "sorry")

    result = _upload(client, DRAWIO).get_json()

    assert result["degraded"] is True
    assert client.post(f"/network/api/diagram-analysis/{result['analysis_id']}/open-in-canvas").status_code == 409


@pytest.mark.parametrize("content,name", [(BOMB, "a.drawio"), (b"hello", "a.png"), (b"MZ", "a.exe"),
                                          (b"not a zip", "a.docx")])
def test_unsafe_or_unsupported_files_are_refused(client, content, name):
    assert _upload(client, content, name).status_code == 400


def test_the_report_names_its_source():
    assert "[source: a.png]" in generate_html_report({"tabs": {}}, {"filename": "a.png"})


def test_the_assembled_blueprint_serves_the_page_calls():
    app = Flask(__name__)
    app.register_blueprint(create_network_blueprint(), url_prefix="/network")
    served = {rule.rule for rule in app.url_map.iter_rules()}

    assert {"/network/api/diagram-upload", "/network/api/diagram-analysis/<analysis_id>/report.html",
            "/network/api/diagram-analysis/<analysis_id>/export-drawio",
            "/network/api/diagram-analysis/<analysis_id>/open-in-canvas"} <= served


def test_the_drawio_parser_reads_nodes_and_refuses_entities():
    nodes = parse_drawio(DRAWIO.decode())["nodes"]

    assert [n["label"] for n in nodes] == ["edge router"]
    assert not parse_drawio(BOMB.decode()).get("nodes")
