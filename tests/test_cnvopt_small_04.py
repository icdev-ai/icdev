# [CUI // SP-CTI]
"""cnvopt-small-04: AISG Visual Agent Builder."""
from __future__ import annotations

import importlib
import json
import shutil
import sqlite3
import subprocess
import types
from pathlib import Path

import pytest
from flask import Flask, g

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "tools/dashboard/static/js/aisg-builder.js"
TEMPLATE = ROOT / "tools/dashboard/templates/aisg/builder.html"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    monkeypatch.setenv("ICDEV_DATABASE_URL", "")
    return path


@pytest.fixture()
def vab():
    return importlib.import_module("tools.aisg.visual_agent_builder")


@pytest.fixture()
def client(db, monkeypatch):
    blueprint = importlib.import_module("tools.aisg.blueprint")
    monkeypatch.setattr(blueprint, "_schema_ready", True, raising=False)
    app = Flask(__name__)

    @app.before_request
    def _user():
        g.current_user = {"id": "u1", "role": "admin"}

    app.register_blueprint(blueprint.bp)
    return app.test_client()


def _rows(path: Path):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT id, name, canvas_json FROM aisg_agent_designs").fetchall()
    finally:
        conn.close()


NODES = [{"id": "llm_call-1", "tool_name": "llm_call", "inputs": ["query"], "outputs": ["answer"]}]


def _save(client, **extra):
    body = {"name": "P", "canvas_json": json.dumps(NODES), "trust_tier": "advisor"}
    body.update(extra)
    return client.post("/api/ai-builder/save", json=body)


def test_failed_insert_is_reported_not_saved(client):
    resp = _save(client, trust_tier="nonsense")  # violates the CHECK constraint
    assert resp.status_code >= 400
    assert resp.get_json().get("error")
    assert "design_id" not in resp.get_json()


def test_invalid_canvas_is_rejected(client):
    resp = _save(client, canvas_json="not json")
    assert resp.status_code == 400


def test_save_list_reopen_and_resave_updates_one_row(client, db):
    first = _save(client)
    assert first.status_code == 200, first.get_json()
    design_id = first.get_json()["design_id"]

    changed = [dict(NODES[0], inputs=["query", "context"])]
    again = _save(client, design_id=design_id, name="P2", canvas_json=json.dumps(changed))
    assert again.get_json()["design_id"] == design_id
    assert len(_rows(db)) == 1

    listed = client.get("/api/ai-builder/designs").get_json()["designs"]
    assert [(d["id"], d["name"]) for d in listed] == [(design_id, "P2")]

    got = client.get(f"/api/ai-builder/designs/{design_id}").get_json()
    assert got["name"] == "P2" and got["canvas"]["nodes"][0]["inputs"] == ["query", "context"]


def test_resave_of_a_missing_design_is_an_error(client):
    assert _save(client, design_id="nope").status_code == 404
    assert client.get("/api/ai-builder/designs/nope").status_code == 404


def test_goal_generates_from_a_canvas_with_containers(db, vab, monkeypatch, tmp_path):
    monkeypatch.setattr(vab, "_GOALS_DIR", tmp_path / "goals")
    canvas = {"nodes": [{"id": "b", "tool_name": "second"},
                        {"id": "a", "tool_name": "first", "next_node_id": "b"}],
              "groups": [{"id": "g", "type": "group", "x": 0, "y": 0, "width": 10, "height": 10}]}
    design_id = vab.save_design("G", json.dumps(canvas))
    md = vab.generate_goal(design_id)
    assert md.index("Step 1: first") < md.index("Step 2: second")


def _node(body: str):
    script = (f"const M=require({json.dumps(str(JS))});"
              f"process.stdout.write(JSON.stringify((()=>{{{body}}})()))")
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_connectors_are_next_node_id_with_one_successor():
    got = _node("""
      const doc={nodes:[{id:'a'},{id:'b'},{id:'c',next_node_id:'gone'}]};
      const s=M.store(()=>doc);
      s.connect('a','b'); const one=s.edges().map(e=>[e.source,e.target]);
      s.connect('a','c'); const replaced=s.edges().map(e=>[e.source,e.target]);
      s.removeEdge(s.edges()[0]); const deleted=s.edges().length;
      s.connect('a','b'); s.removeNodes(['b']);
      return {one, replaced, deleted, a:doc.nodes[0].next_node_id===undefined, ids:doc.nodes.map(n=>n.id)};
    """)
    assert got == {"one": [["a", "b"]], "replaced": [["a", "c"]], "deleted": 0, "a": True, "ids": ["a", "c"]}


def test_pasted_nodes_connect_to_each_other_not_to_the_originals():
    got = _node("""
      const doc={nodes:[{id:'a',next_node_id:'b'},{id:'b'}]};
      const s=M.store(()=>doc);
      s.insert([{id:'x',next_node_id:'b'},{id:'y',next_node_id:'a'}],[{source:'x',target:'y',raw:{}}]);
      return doc.nodes.map(n=>[n.id,n.next_node_id||null]);
    """)
    assert got == [["a", "b"], ["b", None], ["x", "y"], ["y", None]]


def test_field_lists_and_canvas_shape():
    got = _node("""
      return {list:M.parseList(' context, query ,, '),
        plain:M.serialize({nodes:[{id:'a'}],groups:[]}),
        rich:M.serialize({nodes:[],groups:[{id:'g'}]}),
        a:M.parseCanvas([{id:'a'}]).nodes.length, b:M.parseCanvas({nodes:[{id:'a'}],groups:[{id:'g'}]}).groups.length};
    """)
    assert got["list"] == ["context", "query"]
    assert json.loads(got["plain"]) == [{"id": "a"}]  # the shape older designs use
    assert json.loads(got["rich"]) == {"nodes": [], "groups": [{"id": "g"}]}
    assert (got["a"], got["b"]) == (1, 1)


def test_page_uses_the_shared_kit_and_never_writes_labels_as_html():
    html = TEMPLATE.read_text(encoding="utf-8")
    for script in ("diagram-ux.js", "diagram-ux-dom.js", "aisg-builder.js"):
        assert script in html
    js = JS.read_text(encoding="utf-8")
    assert "innerHTML" not in js and "innerHTML" not in html


def test_page_styles_use_a_block_the_base_template_defines():
    base = (ROOT / "tools/dashboard/templates/base.html").read_text(encoding="utf-8")
    html = TEMPLATE.read_text(encoding="utf-8")
    blocks = [line.split("{% block ")[1].split()[0] for line in html.splitlines() if "{% block " in line]
    assert [b for b in blocks if f"{{% block {b} %}}" not in base] == []


def test_designs_work_under_a_security_context_on_a_migrated_sqlite(db, vab, monkeypatch, tmp_path):
    """Migration 100 made the table without the column the read predicate filters on."""
    migrations = ROOT / "tools/db/migrations"
    chain = tmp_path / "migrations"
    chain.mkdir()
    shutil.copy(migrations / "100_aisg_agent_designs.sql", chain)
    for later in migrations.glob("*aisg_agent_designs_row_label*"):
        shutil.copytree(later, chain / later.name)
    runner = importlib.import_module("tools.db.migration_runner").MigrationRunner(
        db_path=db, migrations_dir=chain, engine="sqlite")
    assert all(r["success"] for r in runner.migrate_up())

    monkeypatch.setattr(vab, "_GOALS_DIR", tmp_path / "goals")
    with Flask(__name__).test_request_context():
        g.security_context = types.SimpleNamespace(
            tenant_id=None, classification="CUI", compartments=frozenset(), user_id="u1")
        design_id = vab.save_design("m", json.dumps(NODES))
        assert [d["id"] for d in vab.list_designs()] == [design_id]
        assert vab.get_design(design_id)["canvas"]["nodes"] == NODES
        assert vab.save_design("m2", json.dumps(NODES), design_id=design_id) == design_id
        assert "Step 1: llm_call" in vab.generate_goal(design_id)
