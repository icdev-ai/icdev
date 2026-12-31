"""ndx-ent-03: deletes that destroy shared work need the admin role."""
import pytest
from flask import Blueprint, Flask, g

from tools.network.routes import stencils, topology

DESTRUCTIVE = [
    "/network/api/topologies/clear-all",
    "/network/api/simulations/clear-all",
    "/network/api/stencils/libraries/lib-1",
]


class _Conn:
    def __init__(self, statements):
        self.statements = statements

    def execute(self, sql, *_args):
        self.statements.append(sql)
        return self

    def fetchone(self):
        return {"id": "lib-1", "n": 0}

    def fetchall(self):
        return []

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


@pytest.fixture()
def call(monkeypatch):
    statements = []
    monkeypatch.setattr(topology, "get_connection", lambda: _Conn(statements))
    monkeypatch.setattr("tools.network.db.init_db.get_connection", lambda: _Conn(statements))

    def _call(role, url):
        app = Flask(__name__)
        bp = Blueprint("network_canvas", __name__)
        topology.register_topology_routes(bp)
        stencils.register_stencil_routes(bp)
        app.register_blueprint(bp, url_prefix="/network")
        app.before_request(lambda: setattr(g, "current_user", {"id": "u1", "role": role}))
        return app.test_client().delete(url).status_code, statements

    return _call


@pytest.mark.parametrize("url", DESTRUCTIVE)
def test_non_admin_cannot_delete_shared_work(call, url):
    status, statements = call("developer", url)
    assert status == 403
    assert not any(s.lstrip().upper().startswith("DELETE") for s in statements)


@pytest.mark.parametrize("url", DESTRUCTIVE)
def test_admin_still_can(call, url):
    status, statements = call("admin", url)
    assert status == 200
    assert any(s.lstrip().upper().startswith("DELETE") for s in statements)
