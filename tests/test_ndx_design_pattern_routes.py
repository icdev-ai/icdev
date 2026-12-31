# [CUI // SP-CTI]
"""ndx-fix-13: the design pattern library works, and built-ins stay as shipped."""
from pathlib import Path

import pytest
from flask import Blueprint, Flask, g

from tools.network import blueprint_helpers
from tools.network.blueprint import create_network_blueprint
from tools.network.db import init_db
from tools.network.routes import design_patterns


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "nc.db")
    monkeypatch.setattr(design_patterns, "_audit", lambda *a, **k: None)
    init_db.init_db()
    conn = init_db.get_connection()
    conn.execute("INSERT INTO nc_design_patterns (id, name, category, graph_json, is_builtin, created_at) "
                 "VALUES ('b1', 'shipped', 'dmz', '{}', 1, '2026-01-01')")
    conn.commit()
    conn.close()
    app = Flask(__name__)
    app.testing = True
    bp = Blueprint("network_canvas", __name__)
    bp.before_request(blueprint_helpers.block_read_only_writes)
    design_patterns.register_design_patterns_routes(bp)
    app.register_blueprint(bp, url_prefix="/network")
    user = {"id": "u-1", "role": "developer", "email": "dev@example.invalid"}
    app.before_request(lambda: setattr(g, "current_user", user))
    return app.test_client()


def test_a_pattern_is_saved_under_the_signed_in_user(client):
    created = client.post("/network/api/design-patterns", json={"name": "mine", "created_by": "someone-else"})

    pattern = client.get(f"/network/api/design-patterns/{created.get_json()['id']}").get_json()

    assert pattern["created_by"] == "dev@example.invalid"


def test_a_built_in_pattern_cannot_be_changed_or_deleted(client):
    assert client.put("/network/api/design-patterns/b1", json={"name": "x"}).status_code == 403
    assert client.delete("/network/api/design-patterns/b1").status_code == 403


def test_the_page_escapes_what_users_typed():
    page = Path(__file__).resolve().parent.parent / "tools/dashboard/templates/network/design_patterns.html"

    assert "${p.name}" not in page.read_text(encoding="utf-8")


def test_the_assembled_blueprint_serves_the_restored_routes():
    app = Flask(__name__)
    app.register_blueprint(create_network_blueprint(), url_prefix="/network")
    served = {rule.rule for rule in app.url_map.iter_rules()}

    assert {"/network/api/netbox/config", "/network/api/design-patterns", "/network/api/vuln/upload",
            "/network/api/intent/<topo_id>/policies", "/network/api/cloud/equivalence"} <= served
