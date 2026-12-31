# [CUI // SP-CTI]
"""ndx-ent-04..06: version compare, version author and read-only roles."""
import json

import pytest
from flask import Flask, g

NODE = {"id": "s", "label": "app", "type": "box-subnet", "x": 0, "y": 0, "config": {"cidr": "10.0.1.0/24"}}
EDGE = {"id": "e", "source": "s", "target": "s", "protocol": "BGP"}
BEFORE = {"nodes": [NODE], "edges": [EDGE]}


class _Conn:
    def __init__(self, inserted):
        self.inserted = inserted

    def execute(self, sql, params=()):
        if sql.lstrip().startswith("INSERT INTO nc_versions"):
            self.inserted.append(params)
        return self

    def fetchone(self):
        return {"graph_json": json.dumps(BEFORE), "label": "v1", "phase": "as-is", 0: 0}

    def commit(self):
        pass

    def close(self):
        pass


@pytest.fixture()
def client(monkeypatch):
    from tools.network.blueprint import create_network_blueprint
    import tools.network.routes.crud as crud

    inserted = []
    monkeypatch.setattr(crud, "get_connection", lambda: _Conn(inserted))

    def _client(role):
        app = Flask(__name__)
        app.register_blueprint(create_network_blueprint(), url_prefix="/network")
        app.before_request_funcs.setdefault(None, []).append(
            lambda: setattr(g, "current_user", {"id": "u1", "email": "me@example.test", "role": role}))
        return app.test_client()

    _client.inserted = inserted
    return _client


def test_compare_reports_changes_but_not_moves():
    from tools.network.version_diff import diff_graphs

    moved = {"nodes": [dict(NODE, x=500, config=dict(NODE["config"], _width=900))], "edges": [EDGE]}
    assert diff_graphs(BEFORE, moved)["nodes_changed"] == 0

    edited = {"nodes": [dict(NODE, config={"cidr": "10.0.2.0/24"})], "edges": [dict(EDGE, protocol="OSPF")]}
    out = diff_graphs(BEFORE, edited)
    assert out["changed_nodes"] == [{"id": "s", "label": "app", "fields": ["config.cidr"]}]
    assert out["changed_edges"][0]["fields"] == ["protocol"]
    assert out["nodes_unchanged"] == 0


def test_version_author_is_the_signed_in_user(client):
    response = client("developer").post("/network/api/versions/t1", json={"created_by": "somebody else"})
    assert response.status_code == 201
    assert "me@example.test" in client.inserted[0]
    assert "somebody else" not in client.inserted[0]


@pytest.mark.parametrize("role", ["auditor", "cor"])
def test_read_only_roles_cannot_write(client, role):
    c = client(role)
    assert c.post("/network/api/versions/t1", json={}).status_code == 403
    assert c.post("/network/api/topologies", json={"name": "x"}).status_code == 403
    assert c.delete("/network/api/topologies/t1").status_code == 403
    assert not client.inserted


def test_read_only_roles_can_still_compare(client):
    response = client("auditor").post("/network/api/versions/t1/diff", json={"version_a": "1", "version_b": "2"})
    assert response.status_code == 200
    assert response.get_json()["nodes_changed"] == 0


def test_only_the_oversight_roles_are_read_only():
    from tools.network.blueprint_helpers import READ_ONLY_ROLES

    assert READ_ONLY_ROLES == {"auditor", "cor"}
