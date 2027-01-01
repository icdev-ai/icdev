# [CUI // SP-CTI]
"""Shared design canvas (Boundary, Data, Infra, Observability, Migration):
lossless load/save, no duplicate saves, partial updates, cheap layout saves."""
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "tools/dashboard/static/js"
TEMPLATES = ROOT / "tools/dashboard/templates"
CANVASES = ["boundary", "data", "infra", "observability", "migration"]

# ── design-canvas.js under node, with a minimal JointJS / DOM stand-in ───────

HARNESS = r"""
const fs=require('fs'), vm=require('vm');
class Cell{
  constructor(a){this.a=JSON.parse(JSON.stringify(a||{}));this.id=this.a.id;}
  set(k,v){if(typeof k==='object')Object.assign(this.a,k);else this.a[k]=v;return this;}
  get(k){return this.a[k];}
  attr(p,v){this.a.attrs.label.text=v;}
  remove(){graph.cells=graph.cells.filter(c=>c!==this);}
}
class Rect extends Cell{
  isElement(){return true;} isLink(){return false;}
  position(x,y){if(x===undefined)return {...this.a.position};this.a.position={x,y};}
  size(){return {...this.a.size};}
}
class Link extends Cell{
  isElement(){return false;} isLink(){return true;}
  labels(v){if(v===undefined)return this.a.labels||[];this.a.labels=v;}
}
let graph;
class Graph{
  constructor(){this.cells=[];graph=this;}
  addCell(c){this.cells.push(c);} getCells(){return this.cells;}
  getElements(){return this.cells.filter(c=>c.isElement());}
  getCell(id){return this.cells.find(c=>c.id===id);}
  getConnectedLinks(c){return this.cells.filter(l=>!l.isElement()&&(l.a.source.id===c.id||l.a.target.id===c.id));}
  on(){} toJSON(){return {cells:this.cells.map(c=>c.a)};}
}
const handlers={}, paperOn={};
class Paper{
  on(e,f){paperOn[e]=f;} translate(){return {tx:0,ty:0};} scale(){return {sx:1};}
  scaleContentToFit(){} findViewByModel(){return null;}
}
const els={}, el=id=>els[id]||(els[id]={id,style:{},classList:{add(){},remove(){}},
  addEventListener(){},innerHTML:'',textContent:'',value:'My design',
  querySelector:()=>null,querySelectorAll(){
    const n=(this.innerHTML.match(/class="dc-snippet-item"/g)||[]).length;
    this.items=Array.from({length:n},(_,i)=>({dataset:{index:String(i)},textContent:'s',
      addEventListener(_e,f){this.click=f;}}));
    return this.items;}});
const ctx={console:{log(){},warn(){}},setTimeout,clearTimeout,setInterval,clearInterval,
  requestAnimationFrame:()=>{},Math,JSON,
  joint:{dia:{Graph,Paper},shapes:{standard:{Rectangle:Rect,Link}}},
  document:{addEventListener:(e,f)=>{(handlers[e]=handlers[e]||[]).push(f);},
    getElementById:el,querySelector:s=>s.includes('-name')?el('x-name'):null,querySelectorAll:()=>[]},
};
ctx.window=ctx; ctx.history={replaceState(){}};
const window=ctx, document=ctx.document;  // the test bodies run outside the vm
const calls=[]; let respond=()=>({ok:true,status:200,body:{id:'d1'}});
ctx.fetch=async(url,o)=>{
  o=o||{}; const method=o.method||'GET';
  if(url.endsWith('/snippets'))return {ok:true,json:async()=>({snippets:SNIPPETS})};
  calls.push({url,method,body:o.body?JSON.parse(o.body):null});
  await new Promise(r=>setTimeout(r,5));
  const r=respond(url,method); return {ok:r.ok,status:r.status,json:async()=>r.body};
};
ctx.CANVAS_CONFIG={designId:DESIGN_ID,apiBase:'/x/api',graphJson:JSON.stringify(GRAPH)};
vm.createContext(ctx);
for(const f of ['pdc-graph.js','design-canvas.js'])
  vm.runInContext(fs.readFileSync(JSDIR+'/'+f,'utf8'),ctx);
handlers.DOMContentLoaded.forEach(f=>f());
const wait=()=>new Promise(r=>setTimeout(r,60));
(async()=>{ await wait(); const out=await (async()=>{BODY})(); process.stdout.write(JSON.stringify(out)); process.exit(0); })();
"""


def _run(body, graph=None, design_id="d1", snippets=None):
    src = (f"const JSDIR={json.dumps(str(JS))}, DESIGN_ID={json.dumps(design_id)}, "
           f"GRAPH={json.dumps(graph or {'nodes': [], 'edges': []})}, "
           f"SNIPPETS={json.dumps(snippets or [])};\n" + HARNESS.replace("BODY", body))
    out = subprocess.run([shutil.which("node") or "node", "-e", src],
                         capture_output=True, text=True, check=True, timeout=30)
    return json.loads(out.stdout)


GRAPH = {
    "nodes": [
        {"id": "b", "type": "bnd-ato", "label": "ATO", "x": 0, "y": 0,
         "width": 400, "height": 300, "contained_nodes": ["a"]},
        {"id": "a", "type": "sys-app", "label": "App", "x": 40, "y": 60,
         "properties": {"owner": "x", "parent_boundary": "b"}},
    ],
    "edges": [{"id": "e1", "source": "a", "target": "a", "label": "l", "type": "data_flow"}],
    "boundaries": [{"id": "z", "contained_nodes": ["a"]}],
}


def test_load_then_save_is_lossless():
    got = _run("""
      el('x-name').value='renamed'; window.canvasSave(); await wait();
      return calls[0].body.graph_json;""", graph=GRAPH)
    assert json.loads(got) == GRAPH


def test_unchanged_design_is_not_saved_again():
    assert _run("window.canvasSave(); await wait(); return calls.length;", graph=GRAPH) == 0


def test_repeated_saves_create_one_design():
    got = _run("""
      window.canvasSave(); window.canvasSave(); window.canvasAssess(); await wait(); await wait();
      return calls.filter(c=>c.method==='POST'&&c.url.endsWith('/designs')).length;""",
               design_id="new")
    assert got == 1


def test_update_leaves_classification_alone():
    got = _run("""el('x-name').value='n2'; window.canvasSave(); await wait();
                  return [calls[0].method, 'classification' in calls[0].body];""", graph=GRAPH)
    assert got == ["PUT", False]


def test_failed_save_is_reported_not_swallowed():
    got = _run("""
      respond=()=>({ok:false,status:413,body:{error:'Payload too large'}});
      el('x-name').value='n2'; window.canvasSave(); await wait();
      return el('dc-panel-body').innerHTML;""", graph=GRAPH)
    assert "Payload too large" in got


def test_snippet_click_adds_its_nodes_with_their_properties():
    snippet = {"name": "O'Brien <b>", "category": "c", "graph_json": json.dumps(GRAPH)}
    got = _run("""
      const panel=el('snippet-panel'); panel.items[0].click();
      el('x-name').value='n2'; window.canvasSave(); await wait();
      const g=JSON.parse(calls[0].body.graph_json);
      const app=g.nodes[0], bnd=g.nodes.find(n=>n.type==='bnd-ato'&&n.id!=='b')||app;
      const added=g.nodes.filter(n=>n.id!=='a'&&n.id!=='b');
      const a=added.find(n=>n.type==='sys-app'), b=added.find(n=>n.type==='bnd-ato');
      return {added:added.length, owner:a&&a.properties.owner,
              linked:!!a&&!!b&&a.properties.parent_boundary===b.id&&b.contained_nodes[0]===a.id,
              escaped:!panel.innerHTML.includes('<b>')};""",
               graph=GRAPH, snippets=[snippet])
    assert got == {"added": 2, "owner": "x", "linked": True, "escaped": True}


def test_node_labels_are_escaped_in_panel_and_drawio():
    graph = {"nodes": [{"id": "a", "type": "sys-app", "x": 1, "y": 1,
                        "label": '<img src=x onerror=1> "q" & co'}], "edges": []}
    got = _run("""
      paperOn['element:pointerdown']({model:graph.getCell('a')});
      let xml=''; ctx.Blob=class{constructor(p){xml=p.join('');}};
      ctx.URL={createObjectURL:()=>''}; document.createElement=()=>({click(){}});
      window.canvasExport('drawio');
      return [el('dc-panel-body').innerHTML.includes('<img'), xml.includes('<img'),
              xml.includes('&#38; co')];""", graph=graph)
    assert got == [False, False, True]


@pytest.mark.parametrize("canvas", CANVASES)
def test_templates_load_the_saver_first(canvas):
    html = (TEMPLATES / f"{canvas}_canvas/canvas.html").read_text(encoding="utf-8")
    assert "js/pdc-graph.js" in html
    assert html.index("js/pdc-graph.js") < html.index("js/design-canvas.js")


# ── server: partial updates and layout-only saves ────────────────────────────

SERVER = {
    # canvas: (url prefix, design table, security-agent hook)
    "boundary": ("/boundary", "boundary_designs", "on_bdc_design_saved"),
    "data": ("/data", "data_designs", "on_ddc_design_saved"),
    "infra": ("/infra", "infra_designs", "on_idc_design_saved"),
    "observability": ("/observability", "observability_designs", "on_odc_design_saved"),
    "migration": ("/migration-canvas", "migration_designs", "on_mdc_design_saved"),
}


def _blueprint(canvas):
    import importlib

    mod = importlib.import_module(f"tools.{canvas}_canvas.blueprint")
    if canvas == "infra":
        return mod.infra_bp
    factory = {"data": "create_data_canvas_blueprint", "boundary": "create_boundary_blueprint",
               "observability": "create_observability_blueprint",
               "migration": "create_migration_blueprint"}[canvas]
    return getattr(mod, factory)()


@pytest.fixture(params=CANVASES)
def server(request, tmp_path, monkeypatch):
    import importlib

    canvas = request.param
    db = importlib.import_module(f"tools.{canvas}_canvas.db.init_db")
    path = tmp_path / f"{canvas}.db"
    for env in ("ICDEV_BDC_ENABLED", "ICDEV_DDC_ENABLED", "ICDEV_IDC_ENABLED",
                "ICDEV_ODC_ENABLED", "ICDEV_MDC_ENABLED"):
        monkeypatch.setenv(env, "true")
    monkeypatch.setenv("BDC_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("OC_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("MC_DB_PATH", str(path))
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    prefix, table, hook = SERVER[canvas]
    app = Flask(__name__, template_folder=str(TEMPLATES))
    app.secret_key = "k"
    app.register_blueprint(_blueprint(canvas), url_prefix=prefix)
    client = app.test_client()
    with client.session_transaction() as s:
        s["user_id"], s["role"] = "u", "admin"
    return canvas, client, f"{prefix}/api/designs", table, hook, path


def _body(x=0, name="N", **over):
    graph = {"nodes": [{"id": "a", "type": "t", "label": "A", "x": x, "y": 0, **over}],
             "edges": []}
    return {"name": name, "graph_json": json.dumps(graph), "graph": graph}


def _row(path, table, design_id):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    row = dict(conn.execute(f"SELECT * FROM {table} WHERE id=?", (design_id,)).fetchone())
    conn.close()
    return row


def test_partial_update_keeps_the_other_fields(server):
    _, client, api, table, _, path = server
    new = {**_body(), "description": "keep me", "classification": "SECRET",
           "migration_type": "network"}
    design_id = client.post(api, json=new).get_json()["id"]
    assert client.put(f"{api}/{design_id}", json=_body(x=5)).status_code == 200
    row = _row(path, table, design_id)
    assert (row["description"], row["classification"]) == ("keep me", "SECRET")
    assert row.get("migration_type", "network") == "network"
    assert json.loads(row["graph_json"])["nodes"][0]["x"] == 5


def test_layout_only_save_skips_analysis_hooks(server):
    _, client, api, table, hook, path = server
    design_id = client.post(api, json=_body()).get_json()["id"]
    with patch(f"tools.security_canvas.agent.{hook}") as agent, \
            patch("tools.canvas.kg_builder.rebuild_canvas_kg") as kg, \
            patch("tools.knowledge_graph.canvas_ask.reindex_canvas_on_save"):
        assert client.put(f"{api}/{design_id}", json=_body(x=300)).status_code == 200
        assert (agent.call_count, kg.call_count) == (0, 0)
        client.put(f"{api}/{design_id}", json=_body(x=300, properties={"k": 1}))
        assert (agent.call_count, kg.call_count) == (1, 1)
        client.put(f"{api}/{design_id}", json=_body(x=300, properties={"k": 1}, name="N2"))
        assert agent.call_count == 2
    assert json.loads(_row(path, table, design_id)["graph_json"])["nodes"][0]["x"] == 300


def test_update_of_a_missing_design_is_404(server):
    _, client, api, *_ = server
    assert client.put(f"{api}/nope", json=_body()).status_code == 404


def test_assessment_lookups_are_indexed(server):
    canvas, *_, path = server
    table = {"boundary": "bd_versions", "data": "dd_assessments", "infra": "idc_assessments",
             "observability": "od_assessments", "migration": "mc_assessments"}[canvas]
    conn = sqlite3.connect(path)
    plan = conn.execute(f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE design_id='x'").fetchall()
    conn.close()
    assert "USING INDEX" in " ".join(r[-1] for r in plan)


# ── landing pages do not silently truncate ───────────────────────────────────


@pytest.mark.parametrize("server", ["data", "migration"], indirect=True)
def test_landing_page_counts_every_design_and_reaches_them(server):
    canvas, client, api, table, _, path = server
    conn = sqlite3.connect(path)
    for i in range(60):
        conn.execute(f"INSERT INTO {table} (id, name, graph_json, updated_at) VALUES (?,?,?,?)",
                     (f"id{i:02}", f"design-{i:02}", "{}", f"2026-01-01T00:00:{i:02}"))
    conn.commit()
    total = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    conn.close()
    seen = {}
    with patch("flask.templating._render", side_effect=lambda app, t, c: seen.update(c) or ""):
        client.get(api.replace("/api/designs", "/"))
    if canvas == "data":
        assert len(seen["designs"]) == total
    else:
        assert seen["design_total"] == total
        html = (TEMPLATES / "migration_canvas/index.html").read_text(encoding="utf-8")
        assert "has_next" in html and "?page=" in html


def test_design_diff_ignores_positions_only():
    from tools.canvas.design_diff import design_changed, graph_changed

    old = {"name": "N", "graph_json": '{"nodes":[{"id":"a","x":1,"y":1}],"edges":[]}'}
    moved = {**old, "graph_json": {"nodes": [{"id": "a", "x": 9, "y": 9}], "edges": []}}
    assert graph_changed(old["graph_json"], moved["graph_json"])
    assert not design_changed(old, moved)
    assert design_changed(old, {**old, "name": "M"})
    assert design_changed(old, {**old, "graph_json": "not json"})
