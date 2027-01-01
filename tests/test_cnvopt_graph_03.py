# [CUI // SP-CTI]
"""Quality, AI/ML, Workflow and Mission canvases: saves persist, links resolve.

Page scripts are executed under node against a minimal DOM stub, with the
server's real responses, so a client/server contract mismatch fails here.
"""
import json
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from flask import Flask, g
from jinja2 import ChoiceLoader, DictLoader, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "tools/dashboard/templates"
PDC_GRAPH = ROOT / "tools/dashboard/static/js/pdc-graph.js"

_BASE = ("<html><body>{% block extra_css %}{% endblock %}{% block global_banner %}{% endblock %}"
         "{% block content %}{% endblock %}</body></html>")

# Every element is a cheap stub remembering whatever the script sets on it.
_DOM = r"""
const els={}, sent=[], store={};
const el=id=>els[id]||(els[id]={id,value:'',textContent:'',innerHTML:'',checked:false,style:{},dataset:{},
  classList:{add(){},remove(){},toggle(){},contains(){return false}},
  addEventListener(){},appendChild(){},setAttribute(){},getAttribute(){return ''},
  querySelector(){return null},querySelectorAll(){return []},remove(){},click(){}});
globalThis.window=globalThis;
globalThis.addEventListener=()=>{};
globalThis.document={getElementById:el,querySelectorAll:()=>[],querySelector:()=>null,addEventListener(){},
  createElement:()=>el('new'+Math.random()),createElementNS:()=>el('ns'+Math.random())};
globalThis.alert=()=>{};globalThis.confirm=()=>true;globalThis.setInterval=()=>0;
globalThis.requestAnimationFrame=()=>0;globalThis.open=u=>sent.push({url:u,method:'GET'});
globalThis.location={href:''};globalThis.history={replaceState(){}};window.history=globalThis.history;
globalThis.sessionStorage={getItem:k=>store[k]??null,setItem:(k,v)=>{store[k]=v},removeItem:k=>{delete store[k]}};
let reply=()=>({});
globalThis.fetch=async(url,o={})=>{sent.push({url,method:o.method||'GET',body:o.body});
  await new Promise(r=>setTimeout(r,5));const d=reply(url,o);
  return {ok:true,status:200,json:async()=>d,blob:async()=>new Blob([JSON.stringify(d)])};};
globalThis.URL.createObjectURL=()=>'blob:x';globalThis.URL.revokeObjectURL=()=>{};
const tick=()=>new Promise(r=>setTimeout(r,60));
"""


def _run_page(html: str, marker: str, body: str, before: str = ""):
    """Run the page script containing ``marker``, then ``body``; return its JSON."""
    script = next(s for s in re.findall(r"<script>(.*?)</script>", html, re.DOTALL) if marker in s)
    islands = dict(re.findall(r'<script type="application/json" id="([^"]+)">(.*?)</script>', html, re.DOTALL))
    src = (_DOM + f"globalThis.PdcGraph=require({json.dumps(str(PDC_GRAPH))});\n"
           + "".join(f"el({json.dumps(k)}).textContent={json.dumps(v)};\n" for k, v in islands.items())
           + before + "\nrequire('vm').runInThisContext(" + json.dumps(script) + ");\n"
           + f"(async()=>{{{body}}})().then(r=>{{process.stdout.write(JSON.stringify(r));process.exit(0)}});")
    out = subprocess.run([shutil.which("node") or "node", "-"], input=src, check=False,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


def _app(*blueprints):
    app = Flask(__name__, static_folder=str(ROOT / "tools/dashboard/static"))
    app.secret_key = "k"
    app.jinja_loader = ChoiceLoader([
        DictLoader({"base.html": _BASE, "includes/iqe_query_widget.html": "",
                    "includes/workflow_trigger_btn.html": ""}),
        FileSystemLoader(str(TEMPLATES))])
    for bp in blueprints:
        app.register_blueprint(bp, url_prefix=getattr(bp, "_prefix", None) or bp.url_prefix)
    app.before_request(lambda: setattr(g, "current_user", {"id": "u", "role": "admin"}))
    c = app.test_client()
    with c.session_transaction() as s:
        s["user_id"], s["role"] = "u", "admin"
    return c


# ── Quality canvas ──────────────────────────────────────────────────────────

@pytest.fixture()
def qdc(tmp_path, monkeypatch):
    from tools.qdc_canvas import blueprint as bp
    from tools.qdc_canvas.db import init_db as db

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "qdc.db")
    monkeypatch.setattr(db, "_QDC_BACKEND", "sqlite")
    db.init_db()
    return _app(bp.qdc_bp)


def _qdc_new(c):
    did = c.get("/quality/canvas/new").headers["Location"].rsplit("/", 1)[-1]
    return did, c.get(f"/quality/canvas/{did}").get_data(as_text=True)


GRAPH = {"nodes": [{"id": "a", "type": "gate-sast", "label": "SAST", "x": 10, "y": 10}], "edges": []}


def test_qdc_save_button_persists_the_graph(qdc):
    did, html = _qdc_new(qdc)
    got = _run_page(html, "canvasSave", f"""
        renderGraphNodes({json.dumps(GRAPH)});
        reply=()=>({{ok:true}}); canvasSave(); await tick();
        return {{body:JSON.parse(sent[0].body), status:el('canvas-status').textContent}};""")
    assert got["status"] == "Saved"
    assert qdc.put(f"/quality/api/designs/{did}", json=got["body"]).status_code == 200
    stored = qdc.get(f"/quality/api/designs/{did}").get_json()["graph_json"]
    assert json.loads(stored)["nodes"][0]["id"] == "a"


def test_qdc_assess_and_gates_panels_show_server_data(qdc):
    did, html = _qdc_new(qdc)
    assessed = qdc.post(f"/quality/api/designs/{did}/assess").get_json()
    assessed["uqs"]["uqs_score"] = 73.5
    gates = qdc.get(f"/quality/api/designs/{did}/gates").get_json()
    gates["gates"] = [{"gate_id": "gate-sast", "status": "pass", "sa11_control": "SA-11(1)"}]
    got = _run_page(html, "canvasSave", f"""
        reply=()=>({json.dumps(assessed)}); canvasAssess(); await tick();
        const a=el('dc-panel-body').innerHTML;
        reply=()=>({json.dumps(gates)}); showGates(); await tick();
        return {{a, g:el('dc-panel-body').innerHTML}};""")
    assert "73.5" in got["a"] and "undefined" not in got["a"]
    assert assessed["assessment"]["findings"][0]["title"] in got["a"]
    assert "gate-sast" in got["g"] and "undefined" not in got["g"]


def test_qdc_export_calls_a_route_that_exists(qdc):
    _did, html = _qdc_new(qdc)
    formats = re.findall(r"canvasExport\('(\w+)'\)", html)
    assert formats
    urls = _run_page(html, "canvasSave", f"""
        for(const f of {json.dumps(formats)}){{ canvasExport(f); await tick(); }}
        return sent.map(s=>[s.url,s.method]);""")
    assert len(urls) == len(formats)
    for url, method in urls:
        assert qdc.open(url, method=method).status_code == 200, (method, url)


def test_qdc_snippet_adds_to_the_canvas_instead_of_replacing_it(qdc):
    _, html = _qdc_new(qdc)
    snippet = {"status": "ok", "snippet": {"name": "s", "graph_json": json.dumps(
        {"nodes": [{"id": "a", "label": "B"}, {"id": "b", "label": "C"}],
         "edges": [{"source": "a", "target": "b"}]})}}
    got = _run_page(html, "canvasSave", f"""
        renderGraphNodes({json.dumps(GRAPH)});
        reply=()=>({json.dumps(snippet)}); applySnippet('s'); await tick();
        const after=JSON.parse(JSON.stringify(window._canvasData));
        canvasUndo(); return {{after, undone:window._canvasData.nodes.length}};""")
    nodes, edge = got["after"]["nodes"], got["after"]["edges"][0]
    ids = [n["id"] for n in nodes]
    assert len(ids) == len(set(ids)) == 3 and ids[0] == "a"
    assert edge["source"] == ids[1] and edge["target"] == ids[2]
    assert got["undone"] == 1


def test_qdc_library_links_resolve_and_list_their_rows(qdc):
    landing = qdc.get("/quality/").get_data(as_text=True)
    links = sorted(set(re.findall(r'href="(/quality/canvas/[a-z]+)"', landing)) - {"/quality/canvas/new"})
    assert len(links) >= 4
    for url in links:
        assert qdc.get(url).status_code == 200, url
    assert "/quality/canvas/new?template=" in qdc.get("/quality/templates").get_data(as_text=True)
    assert "<table" in qdc.get("/quality/sops").get_data(as_text=True)
    assert "executeRunbook" in qdc.get("/quality/runbooks").get_data(as_text=True)


def test_qdc_landing_counts_designs(qdc):
    _qdc_new(qdc)
    _qdc_new(qdc)
    html = qdc.get("/quality/").get_data(as_text=True)
    assert re.search(r">2</div>\s*<div class=\"stat-label\"[^>]*>Total Designs", html)


def test_qdc_design_with_a_version_can_be_deleted(qdc):
    did, _ = _qdc_new(qdc)
    other, _ = _qdc_new(qdc)
    assert qdc.post(f"/quality/api/versions/{did}", json={}).status_code == 200
    assert qdc.post(f"/quality/api/versions/{other}", json={}).status_code == 200
    assert qdc.delete(f"/quality/api/designs/{did}").status_code == 200
    assert qdc.delete("/quality/api/designs").status_code == 200


def test_qdc_child_lookups_are_indexed(qdc, tmp_path):
    conn = sqlite3.connect(tmp_path / "qdc.db")
    for table in ("qdc_assessments", "qdc_audit", "qdc_cross_canvas_links"):
        plan = conn.execute(f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE design_id='x'").fetchall()
        assert "USING INDEX" in " ".join(r[-1] for r in plan), table
    conn.close()


# ── AI/ML canvas ────────────────────────────────────────────────────────────

@pytest.fixture()
def aiml(tmp_path, monkeypatch):
    from tools.aiml_canvas.db import init_db as db

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "aiml.db")
    monkeypatch.setattr(db, "_AIMC_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    from tools.aiml_canvas.blueprint import create_aiml_blueprint

    bp = create_aiml_blueprint()
    bp._prefix = "/ai-ml"
    return _app(bp)


AI_GRAPH = {"nodes": [{"id": "m", "type": "model-llm", "label": "M", "x": 1, "y": 2},
                      {"id": "d", "type": "deploy-ollama", "label": "D", "x": 300, "y": 2}],
            "edges": [{"id": "e", "source": "m", "target": "d"}], "boundaries": []}


def _ai_new(c, **extra):
    r = c.post("/ai-ml/api/designs", json={"name": "n", **extra})
    assert r.status_code == 201
    return r.get_json()["id"]


def test_aiml_first_save_keeps_the_graph(aiml):
    did = _ai_new(aiml, graph=AI_GRAPH)
    assert aiml.get(f"/ai-ml/api/designs/{did}").get_json()["graph"] == AI_GRAPH


def test_aiml_two_designs_may_share_node_ids(aiml):
    for _ in range(2):
        did = _ai_new(aiml)
        assert aiml.put(f"/ai-ml/api/designs/{did}", json={"graph": AI_GRAPH}).status_code == 200


def test_aiml_unchanged_save_adds_no_version_and_no_graph_keeps_graph(aiml):
    did = _ai_new(aiml)
    url = f"/ai-ml/api/designs/{did}"
    for _ in range(3):
        aiml.put(url, json={"graph": AI_GRAPH})
    assert len(aiml.get(url + "/versions").get_json()) == 1
    aiml.put(url, json={"name": "renamed"})
    got = aiml.get(url).get_json()
    assert got["name"] == "renamed" and got["graph"] == AI_GRAPH


def test_aiml_assessments_menu_link_shows_the_assessment(aiml):
    did = _ai_new(aiml, graph=AI_GRAPH)
    aiml.post(f"/ai-ml/api/designs/{did}/assess")
    r = aiml.get(f"/ai-ml/assessments/{did}")
    assert r.status_code == 200 and "Findings" in r.get_data(as_text=True)


def test_aiml_client_saves_once_and_only_when_changed(aiml):
    html = aiml.get("/ai-ml/canvas/new").get_data(as_text=True)
    assert "js/pdc-graph.js" in html
    got = _run_page(html, "function saveDesign", """
        reply=()=>({id:'x1'});
        addNode('model-llm','M','i','#000',1,1);
        saveDesign(); saveDesign(); await tick();
        const first=sent.map(s=>s.method);
        autoSave(); await tick();
        const idle=sent.length;
        addNode('model-llm','N','i','#000',200,1); autoSave(); await tick();
        return {first, idle, later:sent.map(s=>s.method)};""")
    assert got == {"first": ["POST"], "idle": 1, "later": ["POST", "PUT"]}


def test_aiml_snippet_insert_saves_the_canvas_first(aiml):
    did = _ai_new(aiml)
    html = aiml.get(f"/ai-ml/canvas/{did}").get_data(as_text=True)
    urls = _run_page(html, "function saveDesign", """
        addNode('model-llm','M','i','#000',1,1);
        reply=()=>({graph:graph}); insertSnippet('s1'); await tick();
        return sent.map(s=>s.method+' '+s.url);""")
    assert urls == [f"PUT /ai-ml/api/designs/{did}", f"POST /ai-ml/api/snippets/s1/insert/{did}"]


# ── Workflow & Forms ────────────────────────────────────────────────────────

@pytest.fixture()
def wfc(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_DB_PATH", str(tmp_path / "wfc.db"))
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.delenv("ICDEV_WFC_ENABLED", raising=False)
    from tools.studio.init_db import init_studio_tables
    from tools.workflow_canvas import blueprint as bp

    init_studio_tables()
    monkeypatch.setattr(bp, "_INIT_DONE", False)
    return _app(bp.create_wfc_blueprint())


def _form(c, **extra):
    r = c.post("/workflow-canvas/api/forms", json={"name": "F", "fields": [], **extra})
    return r.get_json()["form_id"]


def test_library_template_prefills_the_builder(wfc):
    html = wfc.get("/workflow-canvas/forms/new").get_data(as_text=True)
    tpl = {"id": "t", "name": "Lib Template", "fields": [{"type": "text", "label": "Q1"}]}
    got = _run_page(html, "function saveForm", "return {fields, name:el('form-name-input').value};",
                    before=f"sessionStorage.setItem('wfc_prefill_template',{json.dumps(json.dumps(tpl))});")
    assert [f["label"] for f in got["fields"]] == ["Q1"] and got["name"] == "Lib Template"


def test_double_click_save_creates_one_form(wfc):
    html = wfc.get("/workflow-canvas/forms/new").get_data(as_text=True)
    n = _run_page(html, "function saveForm", """
        el('form-name-input').value='F'; reply=()=>({status:'ok',form_id:'f1'});
        saveForm(); saveForm(); await tick(); return sent.length;""")
    assert n == 1


def test_partial_branding_save_keeps_the_other_fields(wfc):
    url = "/workflow-canvas/api/branding/workflow/w1"
    wfc.post(url, json={"logo_data": "LOGO", "secondary_color": "#123456", "show_classification": 0})
    wfc.post(url, json={"org_name": "Acme"})
    got = wfc.get(url).get_json()
    assert (got["org_name"], got["logo_data"], got["secondary_color"], got["show_classification"]) == (
        "Acme", "LOGO", "#123456", 0)


def test_form_with_submissions_can_be_deleted(wfc):
    fid = _form(wfc)
    assert wfc.post(f"/workflow-canvas/api/forms/{fid}/submit", json={"data": {}}).status_code == 200
    r = wfc.delete(f"/workflow-canvas/api/forms/{fid}")
    assert r.status_code == 409 and "submission" in r.get_json()["error"]
    assert wfc.get(f"/workflow-canvas/forms/{fid}").status_code == 200
    assert wfc.delete(f"/workflow-canvas/api/forms/{_form(wfc)}").get_json()["status"] == "ok"


def test_canvas_start_up_creates_the_studio_tables(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_DB_PATH", str(tmp_path / "fresh.db"))
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.delenv("ICDEV_WFC_ENABLED", raising=False)
    from tools.workflow_canvas import blueprint as bp

    monkeypatch.setattr(bp, "_INIT_DONE", False)
    c = _app(bp.create_wfc_blueprint())
    assert c.get("/workflow-canvas/forms").status_code == 200


def test_workflow_total_is_not_capped_by_the_page_limit(wfc):
    from tools.db.storage import get_connection

    conn = get_connection()
    for i in range(101):
        conn.execute("INSERT INTO studio_workflows (workflow_id, name, template_yaml) VALUES (%s,%s,%s)",
                     (f"w{i}", "w", "steps: []"))
    conn.commit()
    conn.close()
    assert ">101<" in wfc.get("/workflow-canvas/").get_data(as_text=True).replace("\n", "").replace(" ", "")


def test_studio_child_lookups_are_indexed(wfc, tmp_path):
    conn = sqlite3.connect(tmp_path / "wfc.db")
    for table, col in (("studio_form_submissions", "form_id"), ("studio_workflow_runs", "workflow_id")):
        plan = conn.execute(f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE {col}='x'").fetchall()
        assert "USING INDEX" in " ".join(r[-1] for r in plan), table
    conn.close()


# ── Mission Control ─────────────────────────────────────────────────────────

def test_orchestrate_reports_the_workflow_it_ran(monkeypatch):
    from tools.agent import team_orchestrator as to
    from tools.mission_canvas.orchestrator import run_mission_team

    wf = to.Workflow(id="wf-1", name="n")
    wf.subtasks["s"] = to.Subtask(id="s", agent_id="a", skill_id="k", description="d")
    wf.status = "completed"
    monkeypatch.setattr(to.TeamOrchestrator, "__init__", lambda self, *a, **k: None)
    monkeypatch.setattr(to.TeamOrchestrator, "decompose_task", lambda self, **k: wf)
    monkeypatch.setattr(to.TeamOrchestrator, "execute_workflow", lambda self, w: w)
    got = run_mission_team("m1", "objective")
    assert got["status"] == "completed" and got["workflow_id"] == "wf-1"
    json.dumps(got)  # the route returns this
