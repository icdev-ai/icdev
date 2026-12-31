# [CUI // SP-CTI]
"""ndx-ent-01: the export route passes the canvas's icons into the draw.io file."""
import json

from flask import Blueprint, Flask, g

from tools.network.routes import topology


class _Conn:
    def execute(self, *_args):
        return self

    def fetchone(self):
        return {"id": "t1", "name": "net", "graph_json": json.dumps(
            {"nodes": [{"id": "a", "label": "edge", "type": "router", "x": 0, "y": 0}], "edges": []})}

    def close(self):
        pass


def test_drawio_export_route_draws_the_supplied_icon(monkeypatch):
    monkeypatch.setattr(topology, "get_connection", lambda: _Conn())
    app = Flask(__name__)
    bp = Blueprint("network_canvas", __name__)
    topology.register_topology_routes(bp)
    app.register_blueprint(bp, url_prefix="/network")
    app.before_request(lambda: setattr(g, "current_user", {"id": "tester", "role": "admin"}))
    client = app.test_client()
    icons = {"router": "<svg xmlns='http://www.w3.org/2000/svg'/>"}

    drawn = client.post("/network/api/export/t1", json={"format": "drawio", "icons": icons})
    plain = client.post("/network/api/export/t1", json={"format": "drawio", "icons": "not-a-dict"})

    assert "image=data:image/svg+xml," in drawn.get_json()["content"]
    assert "image=data:" not in plain.get_json()["content"]
