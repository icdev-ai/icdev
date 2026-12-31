# [CUI // SP-CTI]
"""ndx-fix-11: intent policies can be written and validated again."""
import pytest
from flask import Blueprint, Flask, g

from tools.network import blueprint_helpers
from tools.network.db import init_db
from tools.network.intent_validator import CONSTRAINT_TYPES
from tools.network.routes import intent_policies


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "nc.db")
    monkeypatch.setattr(intent_policies, "_audit", lambda *a, **k: None)
    init_db.init_db()
    conn = init_db.get_connection()
    conn.execute("INSERT INTO topologies (id, name, graph_json) VALUES ('t1', 'net', '{\"nodes\":[],\"edges\":[]}')")
    conn.commit()
    conn.close()
    app = Flask(__name__)
    app.testing = True
    bp = Blueprint("network_canvas", __name__)
    bp.before_request(blueprint_helpers.block_read_only_writes)
    intent_policies.register_intent_policies_routes(bp)
    app.register_blueprint(bp, url_prefix="/network")
    app.before_request(lambda: setattr(g, "current_user", {"id": "u-1", "role": "developer"}))
    return app.test_client()


def test_a_policy_is_written_validated_and_deleted(client):
    base = "/network/api/intent/t1"
    policy = client.post(f"{base}/policies", json={"name": "zones"}).get_json()["id"]
    added = client.post(f"{base}/policies/{policy}/constraints",
                        json={"constraint_type": next(iter(CONSTRAINT_TYPES))})

    result = client.post(f"{base}/policies/{policy}/validate")

    assert (added.status_code, result.status_code) == (201, 200)
    assert result.get_json()["total_constraints"] == 1
    assert client.delete(f"{base}/policies/{policy}").status_code == 200
    assert client.get(f"{base}/policies").get_json()["policies"] == []


def test_a_policy_cannot_be_renamed_to_nothing(client):
    policy = client.post("/network/api/intent/t1/policies", json={"name": "zones"}).get_json()["id"]

    response = client.put(f"/network/api/intent/t1/policies/{policy}", json={"name": " "})

    assert response.status_code == 400
