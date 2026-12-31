# [CUI // SP-CTI]
"""ndx-fix-07: the project routes the network pages call exist again, with today's permission rules."""
import pytest
from flask import Blueprint, Flask, g

from tools.network import blueprint_helpers
from tools.network.blueprint import create_network_blueprint
from tools.network.db import init_db
from tools.network.routes import project_workspace, projects


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "nc.db")
    monkeypatch.setattr(project_workspace, "_audit", lambda *a, **k: None)
    monkeypatch.setattr(blueprint_helpers, "_audit", lambda *a, **k: None)
    init_db.init_db()
    app = Flask(__name__)
    app.testing = True
    bp = Blueprint("network_canvas", __name__)
    bp.before_request(blueprint_helpers.block_read_only_writes)
    project_workspace.register_project_workspace_routes(bp)
    projects.register_projects_routes(bp)
    app.register_blueprint(bp, url_prefix="/network")
    user = {"id": "u-1", "role": "admin"}
    app.before_request(lambda: setattr(g, "current_user", user))
    test_client = app.test_client()
    test_client.user = user
    return test_client


def _project(client, name="Branch refresh"):
    return client.post("/network/api/projects", json={"name": name}).get_json()["id"]


def _rows(sql, *params):
    conn = init_db.get_connection()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def test_a_project_can_be_created_listed_and_deleted_with_its_records(client):
    pid = _project(client)
    client.post(f"/network/api/projects/{pid}/risks", json={"title": "single carrier"})
    client.post(f"/network/api/projects/{pid}/case-workflow", json={})
    assert pid in [p["id"] for p in client.get("/network/api/projects").get_json()]

    assert client.delete(f"/network/api/projects/{pid}").status_code == 200

    assert pid not in [p["id"] for p in client.get("/network/api/projects").get_json()]
    assert _rows("SELECT id FROM nc_risks WHERE project_id=%s", pid) == []
    assert _rows("SELECT id FROM nc_case_workflows WHERE project_id=%s", pid) == []


@pytest.mark.parametrize("role", ["developer", "auditor"])
def test_only_an_admin_deletes_a_project(client, role):
    pid = _project(client)
    client.user["role"] = role

    assert client.delete(f"/network/api/projects/{pid}").status_code == 403


def test_a_board_decision_needs_a_security_decision_role(client):
    client.user["role"] = "developer"

    assert client.post("/network/api/reviews/r1/decide", json={"decision": "approved"}).status_code == 403


def test_a_note_is_signed_by_the_signed_in_user(client):
    pid = _project(client)
    client.user["email"] = "ui@example.invalid"

    client.post(f"/network/api/projects/{pid}/notes", json={"body": "hi", "author": "someone-else"})

    assert _rows("SELECT author FROM nc_project_notes WHERE project_id=%s", pid)[0][0] == "ui@example.invalid"


def test_blank_number_fields_are_left_to_the_column_default(client):
    pid = _project(client)

    made = client.post(f"/network/api/projects/{pid}/lab-tests", json={"test_name": "failover"})
    bad = client.post(f"/network/api/projects/{pid}/alternatives/criteria", json={"name": "c", "weight_pct": "x"})
    client.post(f"/network/api/projects/{pid}/alternatives/criteria", json={"name": "cost", "weight_pct": ""})
    option = client.post(f"/network/api/projects/{pid}/alternatives/options",
                         json={"option_name": "a", "scores": {"cost": {"score": 4}}})

    assert made.status_code == 201
    assert bad.status_code == 400
    assert option.status_code == 201


def test_the_html_business_case_escapes_project_text(client):
    pid = _project(client, "<script>alert(1)</script>")

    out = client.post(f"/network/api/projects/{pid}/business-case/export", json={"format": "html"})

    content = out.get_json()["content"]
    assert "&lt;script&gt;" in content and "<script>" not in content


def test_the_assembled_blueprint_serves_the_project_routes():
    app = Flask(__name__)
    app.register_blueprint(create_network_blueprint(), url_prefix="/network")
    served = {(r.rule, m) for r in app.url_map.iter_rules() for m in r.methods}

    assert ("/network/api/projects", "POST") in served
    assert ("/network/api/projects/<pid>/reviews", "GET") in served
