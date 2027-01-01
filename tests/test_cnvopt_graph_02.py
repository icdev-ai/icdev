# [CUI // SP-CTI]
"""Security and Agentic AI canvases: lossless load/save, safe saves, complete deletes."""
import json
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
STATIC = ROOT / "tools/dashboard/static/js"
TEMPLATES = ROOT / "tools/dashboard/templates"


def _node(body: str):
    module = json.dumps(str(STATIC / "security-graph.js"))
    out = subprocess.run(
        [shutil.which("node") or "node", "-e",
         f"const S=require({module});process.stdout.write(JSON.stringify((()=>{{{body}}})()));"],
        capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


GRAPH = {
    "threats": [{"id": "t1"}],
    "nodes": [{"id": "db", "type": "asset-database", "label": "DB", "x": 1, "y": 2,
               "config": {"classification": "SECRET"}, "criticality": "high"}],
    "boundaries": [{"id": "b1", "type": "boundary-dmz", "label": "DMZ", "x": 0, "y": 0,
                    "width": 500, "height": 320, "config": {"description": "d"},
                    "contained_assets": ["db"]},
                   # the shipped templates store boundaries with no "type"
                   {"id": "b2", "boundary_type": "network", "label": "App", "x": 9, "y": 9,
                    "width": 150, "height": 150, "config": {}, "contained_assets": []}],
    "edges": [{"id": "e1", "source": "db", "target": "b1", "label": "q", "protocol": "TLS",
               "encrypted": 1, "authenticated": 1}],
}


def test_security_graph_round_trip_loses_nothing():
    got = _node(f"""
      const g={json.dumps(GRAPH)};
      const item=n=>({{id:n.id,type:n.type||'boundary-network',untyped:!n.type,label:n.label,x:n.x,y:n.y,width:n.width||110,
                       height:n.height||60,config:n.config,extraData:S.nodeExtra(n)}});
      return S.serialize(S.graphExtra(g), g.nodes.concat(g.boundaries).map(item),
        g.edges.map(e=>({{source:e.source,target:e.target,label:e.label,extraData:S.edgeExtra(e)}})));""")
    assert got == GRAPH


def test_security_canvas_saves_only_real_changes():
    js = (STATIC / "security-canvas.js").read_text(encoding="utf-8")
    html = (TEMPLATES / "security_canvas/canvas.html").read_text(encoding="utf-8")
    assert html.index("js/pdc-graph.js") < html.index("js/security-canvas.js")
    assert html.index("js/security-graph.js") < html.index("js/security-canvas.js")
    assert "PdcGraph.createSaver" in js and "saver.baseline()" in js
    # the same object set back onto a cell raises no change event, so never saves
    assert "cfg[key] = val" not in js
    # Delete / Ctrl+Z typed into a form field must not edit the graph
    assert "isContentEditable" in js


def test_agentic_canvas_flushes_edits_before_server_side_actions():
    html = (TEMPLATES / "agentic_ai_canvas/canvas.html").read_text(encoding="utf-8")
    assert "js/pdc-graph.js" in html and "PdcGraph.createSaver" in html
    for fn in ("assessDesign", "launchDesign", "insertSnippet", "saveVersion",
               "saveCheckpoint", "runSimulation", "runLint", "generateThreatModel"):
        body = html.split(f"function {fn}(", 1)[1].split("\nfunction ", 1)[0]
        assert "flushSave()" in body, fn


# ── Security canvas API ─────────────────────────────────────────────────────

@pytest.fixture()
def sdc(tmp_path, monkeypatch):
    from tools.security_canvas.db import init_db as db

    monkeypatch.setenv("ICDEV_SECURITY_ENABLED", "true")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "sdc.db")
    monkeypatch.setattr(db, "_SC_BACKEND", "sqlite")
    from tools.security_canvas.blueprint import create_security_blueprint

    app = Flask(__name__, template_folder=str(TEMPLATES))
    app.secret_key = "k"
    app.register_blueprint(create_security_blueprint(), url_prefix="/security")
    c = app.test_client()
    with c.session_transaction() as s:
        s["user_id"], s["role"] = "u", "admin"
    return c


def _graph(**over):
    node = {"id": "a", "type": "asset-server", "label": "A", "x": 0, "y": 0, "config": {}}
    return {"nodes": [{**node, **over}], "edges": [], "boundaries": []}


def test_layout_only_save_skips_reassessment(sdc):
    did = sdc.post("/security/api/designs", json={"graph_json": _graph()}).get_json()["id"]
    with patch("tools.security_canvas.agent.auto_assess") as assess:
        assert sdc.put(f"/security/api/designs/{did}",
                       json={"graph_json": _graph(x=300, y=40)}).status_code == 200
        sdc.put(f"/security/api/designs/{did}", json={"name": "renamed"})
        assert assess.call_count == 0
        sdc.put(f"/security/api/designs/{did}",
                json={"graph_json": _graph(x=300, label="B")})
        assert assess.call_count == 1
    stored = json.loads(sdc.get(f"/security/api/designs/{did}").get_json()["graph_json"])
    assert stored["nodes"][0]["x"] == 300


def test_a_design_with_a_version_can_be_deleted(sdc):
    did = sdc.post("/security/api/designs", json={"graph_json": _graph()}).get_json()["id"]
    assert sdc.post(f"/security/api/designs/{did}/versions", json={}).status_code == 200
    assert sdc.delete(f"/security/api/designs/{did}").status_code == 200
    assert sdc.get(f"/security/api/designs/{did}").status_code == 404


def test_security_child_lookups_are_indexed(sdc):
    from tools.security_canvas.db import init_db as db

    conn = db.get_connection()
    for table in ("sc_assets", "sc_threats", "sc_controls", "sc_trust_boundaries",
                  "sc_data_flows", "sc_assessments", "sc_remediation_plans"):
        plan = conn.execute(
            f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE design_id='x'").fetchall()
        assert "USING INDEX" in " ".join(r[-1] for r in plan), table
    conn.close()


# ── Agentic AI canvas API ───────────────────────────────────────────────────

@pytest.fixture()
def aadc(tmp_path, monkeypatch):
    from _aadc_canvas import pin_canvas_db

    import tools.agentic_ai_canvas.blueprint as bp

    db = pin_canvas_db(monkeypatch, tmp_path / "aadc.db")
    monkeypatch.setattr(bp, "_INIT_DONE", False)
    monkeypatch.setattr(bp, "_aadc_current_user", lambda: {"id": "u"})
    app = Flask(__name__, template_folder=str(TEMPLATES))
    app.secret_key = "k"
    app.register_blueprint(bp.aadc_bp)
    return app.test_client(), db, bp


def _new(client, **body):
    return client.post("/agentic-ai/api/designs", json=body).get_json()["id"]


def test_saving_without_a_description_keeps_it(aadc):
    client, _, _ = aadc
    did = _new(client, name="n", description="keep me", domain="dom")
    assert client.put(f"/agentic-ai/api/designs/{did}",
                      json={"graph": {"nodes": [], "edges": []}}).status_code == 200
    got = client.get(f"/agentic-ai/api/designs/{did}").get_json()
    assert (got["name"], got["description"], got["domain"]) == ("n", "keep me", "dom")


def test_a_design_with_links_and_estimates_can_be_deleted(aadc):
    client, db, _ = aadc
    a, b = _new(client), _new(client)
    conn = db.get_connection()
    conn.execute("INSERT INTO aadc_design_links (src_design_id, tgt_design_id) VALUES (%s,%s)", (b, a))
    conn.execute("INSERT INTO aadc_cost_estimates (design_id) VALUES (%s)", (a,))
    conn.commit()
    conn.close()
    assert client.delete(f"/agentic-ai/api/designs/{a}").status_code == 200
    assert client.get(f"/agentic-ai/api/designs/{a}").status_code == 404


def test_index_does_not_query_scores_per_design(aadc, monkeypatch):
    client, db, bp = aadc
    for _ in range(3):
        _new(client)
    seen = []
    real = bp._conn

    class Spy:
        def __init__(self):
            self._c = real()

        def execute(self, sql, *a):
            seen.append(sql)
            return self._c.execute(sql, *a)

        def close(self):
            self._c.close()

    monkeypatch.setattr(bp, "_conn", Spy)
    monkeypatch.setattr(bp, "render_template", lambda _t, designs: {"n": len(designs)})
    assert client.get("/agentic-ai/").get_json() == {"n": 3}
    assert len(seen) <= 2


def test_canvas_schema_creates_checkpoint_and_parallel_group_tables(aadc):
    """They existed only in migration 105, so a fresh canvas DB answered 500."""
    client, _, _ = aadc
    did = _new(client)
    assert client.get(f"/agentic-ai/api/designs/{did}/parallel-groups").get_json() == {"groups": []}
    assert client.get(f"/agentic-ai/api/designs/{did}/checkpoints").get_json() == {"checkpoints": []}


def test_snippet_sidebar_reads_the_wrapped_list(aadc):
    client, _, _ = aadc
    assert client.get("/agentic-ai/api/snippets").get_json()["snippets"]
    html = (TEMPLATES / "agentic_ai_canvas/canvas.html").read_text(encoding="utf-8")
    body = html.split("function loadSnippetsSidebar(", 1)[1].split("\nfunction ", 1)[0]
    assert ".snippets" in body
