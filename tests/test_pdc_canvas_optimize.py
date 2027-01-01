# [CUI // SP-CTI]
"""DevOps canvas: lossless load/save, no redundant saves, cheap layout-only saves."""
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "tools/dashboard/static/js/pdc-graph.js"


def _node(body: str):
    script = (f"const P=require({json.dumps(str(MODULE))});"
              f"(async()=>{{{body}}})().then(r=>process.stdout.write(JSON.stringify(r)));")
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


GRAPH = {
    "nodes": [{"id": "a", "label": "A", "type": "scan-sast", "x": 1, "y": 2,
               "config": {"tool": "basic"}, "stage": "test"}],
    "edges": [{"id": "e1", "source": "a", "target": "a", "label": "l", "edge_type": "data_flow"}],
}


def test_round_trip_keeps_config_extras_and_edge_type():
    got = _node(f"""
      const g={json.dumps(GRAPH)};
      const cells=g.nodes.map(n=>({{type:'standard.Rectangle',id:n.id,nodeType:n.type,
          position:{{x:n.x,y:n.y}},attrs:{{label:{{text:n.label}}}},...P.nodeProps(n)}}))
        .concat(g.edges.map(e=>({{type:'standard.Link',id:e.id,source:{{id:e.source}},
          target:{{id:e.target}},labels:[{{attrs:{{text:{{text:e.label}}}}}}],...P.edgeProps(e)}})));
      return P.serialize(cells);""")
    assert got == GRAPH


def test_canvas_wires_the_module_and_keeps_stored_ids():
    js = (ROOT / "tools/dashboard/static/js/pipeline-canvas-core.js").read_text(encoding="utf-8")
    html = (ROOT / "tools/dashboard/templates/pipeline/canvas.html").read_text(encoding="utf-8")
    assert html.index("js/pdc-graph.js") < html.index("js/pipeline-canvas-core.js")
    assert "PdcGraph.nodeProps" in js and "PdcGraph.edgeProps" in js
    assert "'ld' + Date.now()" not in js


def test_saver_skips_unchanged_and_never_overlaps():
    got = _node("""
      let body='v0', sent=[], live=0, peak=0;
      const s=P.createSaver({snapshot:()=>body, send:async b=>{
        live++; peak=Math.max(peak,live); await new Promise(r=>setTimeout(r,10)); sent.push(b); live--; }});
      s.baseline();
      await s.save();                       // nothing changed
      const idle=sent.length;
      body='v1'; const first=s.save();
      body='v2'; const second=s.save(); const third=s.save();
      const dirtyMidFlight=s.isDirty();
      await Promise.all([first,second,third]);
      return {idle, sent, peak, dirtyMidFlight, dirty:s.isDirty()};""")
    assert got == {"idle": 0, "sent": ["v1", "v2"], "peak": 1,
                   "dirtyMidFlight": True, "dirty": False}


def test_saver_stays_dirty_after_a_failed_send():
    got = _node("""
      let body='v0';
      const s=P.createSaver({snapshot:()=>body, send:async()=>{throw new Error('413')}});
      s.baseline(); body='v1';
      let err=''; await s.save().catch(e=>{err=e.message});
      return {err, dirty:s.isDirty()};""")
    assert got == {"err": "413", "dirty": True}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from tools.pipeline.db import init_db as db

    monkeypatch.setenv("ICDEV_PDC_ENABLED", "true")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "pdc.db")
    monkeypatch.setattr(db, "_PC_BACKEND", "sqlite")
    from tools.pipeline.blueprint import create_pipeline_blueprint

    app = Flask(__name__, template_folder=str(ROOT / "tools/dashboard/templates"))
    app.secret_key = "k"
    app.register_blueprint(create_pipeline_blueprint(), url_prefix="/devops")
    c = app.test_client()
    with c.session_transaction() as s:
        s["user_id"], s["role"] = "u", "admin"
    return c


def _graph(**over):
    node = {"id": "a", "type": "scan-sast", "label": "A", "x": 0, "y": 0, "config": {}}
    return json.dumps({"nodes": [{**node, **over}], "edges": []})


def test_layout_only_save_skips_analysis_hooks(client):
    pid = client.post("/devops/api/pipelines", json={"graph_json": _graph()}).get_json()["id"]
    with patch("tools.pipeline.twin.take_snapshot") as snap:
        assert client.put(f"/devops/api/pipelines/{pid}",
                          json={"graph_json": _graph(x=300, y=40)}).status_code == 200
        assert snap.call_count == 0
        client.put(f"/devops/api/pipelines/{pid}",
                   json={"graph_json": _graph(x=300, config={"tool": "x"})})
        assert snap.call_count == 1
    stored = client.get(f"/devops/api/pipelines/{pid}").get_json()["graph_json"]
    assert json.loads(stored)["nodes"][0]["x"] == 300


def test_pipeline_child_lookups_are_indexed(client, tmp_path):
    conn = sqlite3.connect(tmp_path / "pdc.db")
    for table in ("pc_compliance_findings", "pc_compliance_checks", "pc_versions",
                  "pc_boundaries", "pc_change_requests"):
        plan = conn.execute(
            f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE pipeline_id='x'").fetchall()
        assert "USING INDEX" in " ".join(r[-1] for r in plan), table
    conn.close()


def test_landing_page_counts_every_pipeline_and_clear_all_pages():
    src = (ROOT / "tools/pipeline/blueprint.py").read_text(encoding="utf-8")
    html = (ROOT / "tools/dashboard/templates/pipeline/index.html").read_text(encoding="utf-8")
    assert "SELECT COUNT(*) FROM pipelines" in src
    assert "{{ pipeline_total }}" in html
    assert "/devops/api/pipelines?limit=200" in html


def test_failed_reindex_releases_the_knowledge_graph_connection(client, monkeypatch):
    from unittest.mock import MagicMock

    from tools.knowledge_graph import canvas_indexer

    conn = MagicMock()
    conn.cursor.return_value.execute.side_effect = sqlite3.OperationalError("no such table")
    monkeypatch.setattr(canvas_indexer, "get_connection", lambda *a, **k: conn)
    with pytest.raises(sqlite3.OperationalError):
        canvas_indexer.index_canvas("pdc")
    conn.rollback.assert_called_once()
    conn.close.assert_called_once()
