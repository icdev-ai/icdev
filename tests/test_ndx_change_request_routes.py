# [CUI // SP-CTI]
"""ndx-fix-09: change requests work again, and approving one is a decision."""
import pytest
from flask import Blueprint, Flask, g

from tools.network import blueprint_helpers
from tools.network.db import init_db
from tools.network.routes import change_requests


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "nc.db")
    monkeypatch.setattr(change_requests, "_audit", lambda *a, **k: None)
    init_db.init_db()
    conn = init_db.get_connection()
    conn.execute("INSERT INTO topologies (id, name, graph_json) VALUES ('t1', 'net', '{}')")
    conn.commit()
    conn.close()
    app = Flask(__name__)
    app.testing = True
    bp = Blueprint("network_canvas", __name__)
    bp.before_request(blueprint_helpers.block_read_only_writes)
    change_requests.register_change_requests_routes(bp)
    app.register_blueprint(bp, url_prefix="/network")
    user = {"id": "u-1", "role": "developer", "email": "dev@example.invalid"}
    app.before_request(lambda: setattr(g, "current_user", user))
    test_client = app.test_client()
    test_client.user = user
    return test_client


def _draft(client):
    return client.post("/network/api/change-request/t1/create", json={"title": "Add firewall"}).get_json()["id"]


def _status(client, cr_id, status):
    return client.put(f"/network/api/change-request/{cr_id}/status",
                      json={"status": status, "submitter_name": "someone-else"})


def test_a_change_is_marked_up_submitted_and_documented(client):
    cr_id = _draft(client)
    client.post(f"/network/api/change-request/{cr_id}/markup",
                json={"action_type": "add", "entity_id": "fw1", "entity_type": "node", "justification": "segment"})

    assert _status(client, cr_id, "submitted").status_code == 200
    document = client.post(f"/network/api/change-request/{cr_id}/generate")

    assert document.status_code == 200
    listed = client.get("/network/api/change-request/t1/list").get_json()["change_requests"]
    assert listed[0]["submitter_name"] == "dev@example.invalid"


def test_approving_needs_a_security_decision_role(client):
    cr_id = _draft(client)

    assert _status(client, cr_id, "approved").status_code == 403

    client.user["role"] = "isso"
    assert _status(client, cr_id, "approved").status_code == 200
