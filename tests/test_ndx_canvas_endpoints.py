# [CUI // SP-CTI]
"""ndx-fix-05: endpoints the network canvas calls in the background answer again."""
from pathlib import Path

from flask import Blueprint, Flask, g

from tools.network.db import init_db
from tools.network.routes import analytics, projects

ROOT = Path(__file__).resolve().parents[1]


def _client(register):
    app = Flask(__name__)
    bp = Blueprint("network_canvas", __name__)
    register(bp)
    app.register_blueprint(bp, url_prefix="/network")
    app.before_request(lambda: setattr(g, "current_user", {"id": "tester", "role": "admin"}))
    return app.test_client()


def _suggest(node_type, existing):
    return _client(analytics.register_analytics_routes).post(
        "/network/api/design-suggest",
        json={"node_type": node_type, "x": 200, "y": 200, "existing_nodes": existing},
    ).get_json()


def test_design_suggest_offers_nearby_connections():
    data = _suggest("router", [{"id": "sw1", "type": "switch-l3", "label": "Dist", "x": 300, "y": 250}])

    assert data["suggestions"]
    assert data["connection_suggestions"][0]["target_id"] == "sw1"


def test_design_suggest_warns_a_lone_firewall_about_its_ha_peer():
    warnings = _suggest("firewall", [{"id": "r1", "type": "router", "x": 300, "y": 200}])["warnings"]

    assert any("HA" in w["message"] or "peer" in w["message"].lower() for w in warnings)


def test_design_suggest_is_empty_for_an_unknown_type():
    data = _suggest("no-such-device", [])

    assert data["suggestions"] == [] and data["checklist"] == {}


class _Conn:
    def execute(self, sql, *_args):
        assert "nc_projects" in sql
        return self

    def fetchall(self):
        return [{"id": "p1", "name": "Branch refresh", "customer_name": None}]

    def close(self):
        pass


def test_projects_list_is_the_array_the_canvas_dropdown_reads(monkeypatch):
    monkeypatch.setattr(init_db, "get_connection", lambda: _Conn())

    data = _client(projects.register_projects_routes).get("/network/api/projects").get_json()

    assert [p["name"] for p in data] == ["Branch refresh"]


def test_canvas_asks_for_cloud_objects_under_the_network_prefix():
    html = (ROOT / "tools/dashboard/templates/network/canvas.html").read_text(encoding="utf-8")

    assert "fetch('/network/api/cloud-objects')" in html
    assert "/api/network/cloud-objects" not in html
