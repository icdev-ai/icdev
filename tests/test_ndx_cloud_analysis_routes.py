# [CUI // SP-CTI]
"""ndx-fix-10: cloud analysis and bandwidth simulation answer again."""
import json

import pytest
from flask import Blueprint, Flask, g

from tools.network import blueprint_helpers
from tools.network.bandwidth_sim import generate_report_html
from tools.network.db import init_db
from tools.network.routes import cloud_analysis

NAME = "<img src=x onerror=alert(1)>"
GRAPH = {"nodes": [{"id": "a", "type": "router", "label": NAME}, {"id": "b", "type": "cloud", "label": "dx"}],
         "edges": [{"id": "e1", "source": "a", "target": "b"}]}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "nc.db")
    monkeypatch.setattr(cloud_analysis, "_audit", lambda *a, **k: None)
    init_db.init_db()
    conn = init_db.get_connection()
    conn.execute("INSERT INTO topologies (id, name, graph_json) VALUES ('t1', ?, ?)", (NAME, json.dumps(GRAPH)))
    conn.commit()
    conn.close()
    app = Flask(__name__)
    app.testing = True
    bp = Blueprint("network_canvas", __name__)
    bp.before_request(blueprint_helpers.block_read_only_writes)
    cloud_analysis.register_cloud_analysis_routes(bp)
    app.register_blueprint(bp, url_prefix="/network")
    app.before_request(lambda: setattr(g, "current_user", {"id": "u-1", "role": "developer"}))
    return app.test_client()


def test_a_simulation_is_stored_and_its_report_escapes_names(client):
    sim = client.post("/network/api/topologies/t1/bandwidth-sim", json={}).get_json()

    report = client.get(f"/network/api/bandwidth-sim/{sim['sim_id']}/report")

    assert report.status_code == 200
    assert NAME not in report.get_data(as_text=True)
    assert "&lt;img" in report.get_data(as_text=True)


@pytest.mark.parametrize("path", ["cloud-analysis", "resiliency", "connectivity-patterns", "antipatterns"])
def test_topology_analyses_answer(client, path):
    assert client.post(f"/network/api/topologies/t1/{path}", json={}).status_code == 200


def test_a_cost_that_is_not_a_number_is_refused(client):
    response = client.post("/network/api/cloud/egress-compare", json={"monthly_gb": "lots"})

    assert response.status_code == 400


def test_the_report_escapes_link_names():
    link = {"edge_id": "e1", "label": NAME, "source_label": NAME, "target_label": "dx", "link_bw_label": "1G",
            "current_util_pct": 1, "peak_util_pct": 2, "status": "ok"}

    html = generate_report_html({"links": [link]}, topology_name=NAME)

    assert NAME not in html
