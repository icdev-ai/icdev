# [CUI // SP-CTI]
"""cnvopt-sec-01: SSRF in personal RAG, missing role checks, stored XSS, logged API key."""
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from flask import Flask, g, request, session

ROOT = Path(__file__).resolve().parents[1]
DASH = ROOT / "tools/dashboard"

# ── 1. SSRF ──────────────────────────────────────────────────────────────────

PUBLIC_IP = "93.184.216.34"
DNS = {"public.test": [PUBLIC_IP], "inside.test": ["10.0.0.5"],
       "mixed.test": [PUBLIC_IP, "127.0.0.1"], "cgnat.test": ["100.100.100.200"]}


@pytest.fixture()
def web(monkeypatch):
    """A local server standing in for the public host; DNS and the socket are faked."""
    hits, dialled = [], []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            if self.path.startswith("/to?"):
                self.send_response(302)
                self.send_header("Location", self.path[4:])
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<p>hello</p>")

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real_connect, real_dns = socket.create_connection, socket.getaddrinfo

    def dns(host, port, *a, **k):
        if host in DNS:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in DNS[host]]
        return real_dns(host, port, *a, **k)

    def connect(address, *a, **k):
        dialled.append(address[0])
        assert address[0] == PUBLIC_IP, f"dialled {address[0]}"
        return real_connect(("127.0.0.1", srv.server_port), *a, **k)

    monkeypatch.setattr(socket, "getaddrinfo", dns)
    monkeypatch.setattr(socket, "create_connection", connect)
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {})
    yield hits, dialled
    srv.shutdown()
    srv.server_close()


def _fetch(url):
    """Run the background worker inline; return (indexed text, error)."""
    from tools.second_brain import personal_rag as rag

    got = {"text": None, "error": None}

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(rag, "_index_item", lambda i, u, c, t, tn: got.update(text=c))
        mp.setattr(rag, "_mark_error", lambda i, m: got.update(error=m))
        before = set(threading.enumerate())
        rag._trigger_ingest("i1", "u1", url, "default")
        for worker in set(threading.enumerate()) - before:
            if "_work" in worker.name:
                worker.join(20)
    return got


def test_file_url_is_not_read(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET", encoding="utf-8")
    got = _fetch(secret.as_uri())
    assert got["text"] is None and "refused" in got["error"]


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://169.254.169.254/latest/meta-data/", "http://[::1]/",
    "http://[::ffff:127.0.0.1]/", "http://inside.test/", "https://mixed.test/",
    "http://cgnat.test/", "ftp://public.test/x", "data:text/plain,hi",
])
def test_non_public_targets_are_refused(web, url):
    got = _fetch(url)
    assert got["text"] is None and "refused" in got["error"]
    assert web[1] == []


def test_public_http_is_still_fetched(web):
    got = _fetch("http://public.test/page")
    assert got == {"text": "hello", "error": None}
    assert web[1] == [PUBLIC_IP]


@pytest.mark.parametrize("target", [
    "http://127.0.0.1/x", "http://inside.test/x", "file:///etc/hostname",
])
def test_every_redirect_is_checked(web, target):
    got = _fetch("http://public.test/to?" + target)
    assert got["text"] is None
    assert "refused" in got["error"] or "not allowed" in got["error"]  # urllib's own, for file:
    assert web[0] == ["/to?" + target]


def test_a_name_that_rebinds_after_the_check_is_not_dialled(web, monkeypatch):
    answers = iter([PUBLIC_IP, "127.0.0.1"])
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(answers), p))])
    got = _fetch("http://rebind.test/")
    assert got["text"] is None and "refused" in got["error"]
    assert web[1] == []


def test_egress_guard_default_stays_https_only(web):
    from tools.http.egress_guard import egress_guard

    assert egress_guard("http://public.test/", {})[:2] == (False, "scheme_not_https")


# ── 2. Role checks ───────────────────────────────────────────────────────────


def _app():
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _auth():
        role = request.headers.get("X-Test-Role")
        if role:
            g.current_user = {"id": "u1", "role": role}
            session["user_id"] = "u1"

    return app


class _Conn(MagicMock):
    """Records SQL; every query answers empty."""

    def __init__(self, log=None, **kw):
        super().__init__(**kw)
        if log is not None:
            cur = MagicMock(rowcount=0)
            cur.fetchall.return_value = [("d1",)]
            self.execute.side_effect = lambda sql, *a: (log.append(sql), cur)[1]
            self.__enter__.return_value = self

    def _get_child_mock(self, **kw):
        return MagicMock(**kw)


HITL_WRITES = [
    ("post", "/templates"), ("put", "/templates/t1"), ("post", "/templates/t1/fork"),
    ("post", "/teams"), ("post", "/teams/t1/members"), ("delete", "/teams/t1/members/u2"),
    ("post", "/teams/t1/assignments"),
]


@pytest.fixture()
def hitl(monkeypatch):
    from tools.workflow_hitl import blueprint as wfb

    monkeypatch.setenv("ICDEV_DEV_MODE", "false")
    monkeypatch.setattr(wfb, "_hitl_enabled", lambda: True)
    tm, team = MagicMock(), MagicMock()
    tm.get.return_value = {"is_system": False}
    tm.create.return_value = tm.fork.return_value = "t1"
    team.get_team.return_value = {"id": "t1"}
    team.create_team.return_value = team.add_member.return_value = team.assign_team.return_value = "x"
    monkeypatch.setattr(wfb, "template_manager", tm)
    monkeypatch.setattr(wfb, "team_manager", team)
    app = _app()
    app.register_blueprint(wfb.create_wf_blueprint(), url_prefix="/api/wf")
    return app.test_client(), tm, team


BODY = {"name": "n", "user_id": "u2", "role_label": "approver", "scope_type": "p", "scope_id": "1"}
MUTATORS = ("create", "update", "fork", "create_team", "add_member", "remove_member", "assign_team")


@pytest.mark.parametrize("method,path", HITL_WRITES)
def test_hitl_governance_writes_need_an_approver_role(hitl, method, path):
    client, tm, team = hitl
    call = getattr(client, method)
    assert call("/api/wf" + path, json=BODY).status_code == 401
    # a role claimed in the body or a header of the caller's choosing is not identity
    denied = call("/api/wf" + path, json={**BODY, "role": "admin"},
                  headers={"X-Test-Role": "developer", "X-Role": "admin"})
    assert denied.status_code == 403
    assert not [c for c in tm.mock_calls + team.mock_calls if c[0] in MUTATORS]
    assert call("/api/wf" + path, json=BODY,
                headers={"X-Test-Role": "isso"}).status_code in (200, 201)


def _wfc(monkeypatch, log):
    import tools.db.storage as storage
    from tools.workflow_canvas import blueprint as bp

    # No first-request init: a module it imports under the fake storage would keep the fake.
    monkeypatch.setattr(bp, "_INIT_DONE", True)
    app = _app()
    app.register_blueprint(bp.create_wfc_blueprint())
    monkeypatch.setattr(storage, "get_connection", lambda *a, **k: _Conn(log))
    return app.test_client()


@pytest.mark.parametrize("path", ["/api/workflows/cleanup-processify", "/api/workflows/ensure-roles"])
def test_workflow_canvas_bulk_actions_need_a_role(monkeypatch, path):
    log = []
    client = _wfc(monkeypatch, log)
    url = "/workflow-canvas" + path
    assert client.post(url, json={}).status_code == 401
    assert client.post(url, json={}, headers={"X-Test-Role": "developer"}).status_code == 403
    assert not [s for s in log if "UPDATE kanban_tasks" in s]
    assert client.post(url, json={}, headers={"X-Test-Role": "pm"}).status_code == 200


def _canvas(name, monkeypatch, log):
    import importlib

    # Import BEFORE patching: a blueprint first imported under the fake would keep it.
    mod = importlib.import_module(f"tools.{name}_canvas.blueprint")
    db = importlib.import_module(f"tools.{name}_canvas.db.init_db")
    monkeypatch.setattr(db, "get_connection", lambda *a, **k: _Conn(log))
    if name in ("qdc", "infra"):
        bp, prefix = getattr(mod, f"{name}_bp"), None
    else:
        factory = {"boundary": "create_boundary_blueprint", "data": "create_data_canvas_blueprint",
                   "observability": "create_observability_blueprint",
                   "migration": "create_migration_blueprint"}[name]
        if name == "data":
            monkeypatch.setattr(mod, "get_connection", lambda *a, **k: _Conn(log))
        bp, prefix = getattr(mod, factory)(), "/" + name
    app = _app()
    app.register_blueprint(bp, url_prefix=prefix)
    rule = next(r.rule for r in app.url_map.iter_rules()
                if r.rule.endswith("/api/designs") and "DELETE" in r.methods)
    return app.test_client(), rule


@pytest.mark.parametrize("name", ["qdc", "boundary", "data", "infra", "observability", "migration"])
def test_delete_all_designs_is_admin_only(name, monkeypatch):
    monkeypatch.delenv("ICDEV_AUTH_BYPASS", raising=False)
    log = []
    client, url = _canvas(name, monkeypatch, log)
    assert client.delete(url).status_code == 401
    for role in ("developer", "isso"):
        assert client.delete(url, headers={"X-Test-Role": role}).status_code == 403
    assert not [s for s in log if "DELETE FROM" in s.upper()]
    assert client.delete(url, headers={"X-Test-Role": "admin"}).status_code == 200
    assert [s for s in log if "DELETE FROM" in s.upper()]


# ── 3. Stored XSS ────────────────────────────────────────────────────────────

# Runs page scripts under node with a DOM stub that records every HTML sink.
HARNESS = r"""
const vm=require('vm');
const sinks=[], made={};
const any=()=>{const f=function(){};return new Proxy(f,{
  get:(t,k)=>k===Symbol.toPrimitive?()=>'':k==='then'?undefined:k==='length'?0:
    (k in t&&k!=='name')?t[k]:(t[k]=any()),
  apply:()=>any(),construct:()=>any()});};
function el(id){
  const store={id,style:{},dataset:{},value:'x',children:[],textContent:'',checked:false,disabled:false,
    classList:{add(){},remove(){},toggle(){return false;},contains(){return false;}},
    addEventListener(){},appendChild(c){return c;},removeChild(){},prepend(){},insertBefore(){},remove(){},click(){},
    querySelector(){return el('q');},querySelectorAll(){return [];},closest(){return null;},
    scrollIntoView(){},setAttribute(){},getBoundingClientRect:()=>({left:0,top:0}),
    insertAdjacentHTML(_p,h){sinks.push(String(h));},nextElementSibling:null};
  store.parentElement={appendChild(){},insertBefore(){},querySelector(){return el('q');}};
  let html='';
  Object.defineProperty(store,'innerHTML',{get:()=>html,set(v){html=String(v);sinks.push(html);}});
  return store;
}
const doc={body:null,addEventListener(e,f){if(e==='DOMContentLoaded')ready.push(f);},
  getElementById:id=>made[id]||(made[id]=el(id)),querySelector:s=>made[s]||(made[s]=el(s)),
  querySelectorAll:()=>[],createElement:()=>el('new')};
const ready=[];doc.body=el('body');
const ctx={document:doc,console:{log(){},warn(){},error(){}},setTimeout:f=>{setImmediate(f);return 0;},
  clearTimeout(){},setInterval:()=>0,clearInterval(){},requestAnimationFrame(){},
  alert(){},confirm:()=>true,prompt:()=>'x',URL,URLSearchParams,Blob,location:{href:'',reload(){}},
  history:{replaceState(){}},joint:any(),DiagramUx:any(),SecurityIcons:any(),SecurityGraph:any(),PdcGraph:any(),CanvasSave:any(),
  Chart:any(),SC_BASE:'/security',BASE:'/security',API_BASE:'/x'};
ctx.window=ctx; ctx.addEventListener=()=>{};
ctx.fetch=async url=>({ok:true,status:200,json:async()=>JSON.parse(JSON.stringify(reply(url)))});
let REPLIES=[];
const reply=url=>{const hit=REPLIES.find(r=>url.includes(r[0]));return hit?hit[1]:{};};
const tick=async()=>{for(let i=0;i<30;i++)await new Promise(r=>setImmediate(r));};
(async()=>{
  const job=JSON.parse(require('fs').readFileSync(0,'utf8'));
  REPLIES=job.replies; Object.assign(ctx,job.globals||{});
  vm.createContext(ctx);
  for(const src of job.sources){vm.runInContext(src,ctx);}
  for(const f of ready)f();
  await tick();
  for(const c of job.calls){await vm.runInContext(c,ctx);await tick();}
  process.stdout.write(JSON.stringify(sinks));
})().catch(e=>{process.stderr.write(String(e&&e.stack||e));process.exit(1);});
"""

X = "\"'><x-pwn a='1'>"          # breaks out of text and of either attribute quote
JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.S)


def _run(sources, calls=(), replies=(), globals_=None):
    node = shutil.which("node")
    assert node, "node is required to run the page scripts"
    job = {"sources": sources, "calls": list(calls), "replies": list(replies), "globals": globals_}
    proc = subprocess.run([node, "-e", HARNESS], input=json.dumps(job), capture_output=True,
                          text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _assert_escaped(sinks, at_least=1):
    shown = [s for s in sinks if "x-pwn" in s]
    assert len(shown) >= at_least, f"payload reached {len(shown)} sink(s): {sinks}"
    raw = [s[max(0, s.find('<x-pwn') - 120):s.find('<x-pwn') + 40] for s in shown if "<x-pwn" in s]
    assert not raw, raw


def _js(name):
    return (DASH / "static/js" / name).read_text(encoding="utf-8")


def _scripts(template, subs=()):
    text = (DASH / "templates" / template).read_text(encoding="utf-8")
    out = []
    for body in re.findall(r"<script>(.*?)</script>", text, re.S):
        for old, new in subs:
            assert old in body or old in text
            body = body.replace(old, new)
        out.append(JINJA.sub("0", body))
    return out


F = {"rule_id": X, "severity": X, "title": X, "description": X, "detail": X, "affected_entity": X}


def test_security_canvas_js_escapes_everything():
    threat = {"category": X, "title": X, "description": X, "affected": X, "nist_control": X}
    replies = [
        ("/assess", {"posture_grade": X, "risk_score": 1, "findings": [F]}),
        ("/export/stride", {"gaps": [{"title": X, "description": X}], "suggested_controls": [
            {"threat_title": X, "recommended_controls": [X], "rationale": X}]}),
        ("/stride", {"total": 1, "by_category": {X: X}, "threats": [threat]}),
        ("/snippets", [{"name": X, "category": X, "description": X,
                        "graph_json": {"nodes": [{"label": X}]}}]),
        ("/nist-coverage", {"overall_coverage_pct": 1, "families": {X: {
            "name": X, "status": X, "coverage_pct": 1, "controls_present": [X]}}}),
        ("/attack-paths", {"attack_paths": [{"risk_score": 1, "risk_level": X, "mitigations": [X],
                                             "hops": [{"node_label": X}], "entry": {"label": X},
                                             "target": {"label": X}}]}),
        ("/auto-fix", {"total_fixes": 1, "nodes_added": [{"label": X, "type": X}]}),
        ("/mitre-coverage", {"tactics": {"k": {"tactic_id": X, "name": X}},
                             "critical_undetected": [X]}),
        ("/compliance-crosswalk", {"crosswalk_matrix": [
            {"nist": X, "fedramp": X, "cmmc": X, "description": X}]}),
        ("/llm-threats", {"error": X, "threats": [threat]}),
    ]
    calls = ["withSavedDesign=f=>f('d1');loadDesign=()=>{};"] + [f"{n}()" for n in (
        "runStrideAnalysis", "runAssessment", "showGaps", "openSnippetsPanel", "showNistOverlay",
        "showAttackPaths", "applyAutoFix", "showMitreCoverage", "showComplianceCrosswalk",
        "llmThreats")]
    sinks = _run([_js("security-canvas.js")], calls, replies, {"DESIGN_ID": "new"})
    _assert_escaped(sinks, at_least=10)
    # the drop button's handler is an attribute: an apostrophe in the graph must not end it
    assert not [s for s in sinks if "onclick='dropSnippet(" in s]


def test_agentic_canvas_js_escapes_everything():
    assess = {"atlas_threats": [{"node_id": "n1", "tactic": X}],
              "findings": [{"node_id": "n1", "title": X, "passed": False}]}
    replies = [("/assessments", [assess]),
               ("/risks", [{"id": X, "title": X, "description": X, "severity": "HIGH"}])]
    # a paper stub with one node, and every overlay element able to fire its own events
    prelude = """
      window.handlers=[];
      const make=document.createElement;
      document.createElement=()=>{const e=make();e.addEventListener=(_n,f)=>handlers.push(f);return e;};
      window.aadcPaper={el:document.body,model:{getCell:()=>({}),getCells:()=>[]},
        findViewByModel:()=>({getBBox:()=>({x:0,y:0,width:1,height:1})})};
    """
    sinks = _run([prelude, _js("agentic-canvas.js")], ["handlers.slice().forEach(f=>f({}))"],
                 replies, {"CANVAS_CONFIG": {"designId": "d1", "apiBase": "/x"}})
    _assert_escaped(sinks, at_least=3)
    assert not [s for s in sinks if "aadcMitigateRisk('" in s]


def test_design_canvas_js_escapes_everything():
    replies = [
        ("/assess", {"score": 10, "grade": X, "total_findings": X, "findings": [F]}),
        ("/vsdx", {"error": X}),
        ("/governance", {"score": X, "grade": X, "passed_checks": X, "total_checks": X,
                         "maturity": {"level": 1, "label": X, "description": X},
                         "categories": {X: {"pct": X, "passed": X, "total": X}},
                         "checks": [{"pillar": X, "title": X, "status": X, "framework": X,
                                     "passed": False, "detail": X}],
                         "recommendations": [{"severity": X, "title": X, "recommendation": X,
                                              "pillar": X, "id": X}]}),
    ]
    sinks = _run([_js("design-canvas.js")],
                 ["canvasAssess()", "canvasGovernance()", "canvasExport('visio')"], replies,
                 {"CANVAS_CONFIG": {"designId": "d1", "apiBase": "/x", "graphJson": "{}"}})
    _assert_escaped(sinks, at_least=3)


def test_design_canvas_presence_bar_escapes_names():
    body = _js("design-canvas.js")
    assert 'title="${p.name}"' not in body and "${initials}</span>" not in body


def test_migration_canvas_js_escapes_everything():
    ready = {"overall": X, "summary": X}
    replies = [
        ("/assess", {"score": X, "grade": X, "cat1_count": X, "cat2_count": X, "cat3_count": X,
                     "readiness": ready, "findings": [F]}),
        ("/gaps", {"total": X, "gaps": [{"type": X, "description": X, "recommendation": X}]}),
        ("/readiness", {**ready, "completeness": X, "compliance": X, "risk_mitigation": X,
                        "planning": X}),
        ("/stats", {"total_nodes": X, "total_edges": X, "sources": X, "targets": X, "patterns": X,
                    "controls": X, "strategy_distribution": {X: X}}),
        ("/oracle/", {"count": X, "error": X, "predictions": [
            {"title": X, "description": X, "severity": X, "confidence": 1,
             "recommendations": [X]}]}),
    ]
    text = _js("migration-canvas.js")
    names = ["canvasAssess", "canvasGaps", "canvasReadiness", "canvasStats"]
    oracle = re.search(r"function (\w+)\(\)\s*\{(?:(?!\nfunction ).)*?oracle/migration", text, re.S)
    sinks = _run([text], [f"{n}()" for n in names + [oracle.group(1)]], replies,
                 {"CANVAS_CONFIG": {"designId": "d1", "apiBase": "/x"}})
    _assert_escaped(sinks, at_least=5)


def test_quality_canvas_panels_escape_everything():
    replies = [
        ("/governance", {"score": X, "grade": X, "maturity": {"level": X, "label": X,
                                                             "description": X},
                         "categories": {X: {"pct": X}}, "recommendations": [{"title": X}]}),
        ("/gaps", {"status": "ok", "gaps": [{"severity": X, "rule_id": X, "title": X}]}),
        ("/uqs", {"status": "ok", "uqs_score": 1, "dimensions": {X: 1}}),
    ]
    script = max(_scripts("qdc_canvas/canvas.html"), key=len)
    assert "canvasGovernance" in script
    sinks = _run([script, "DESIGN_ID='d1';"],
                 ["canvasGovernance()", "canvasGaps()", "showUQS()"], replies)
    _assert_escaped(sinks, at_least=3)
    assert "qdcEsc(f.severity)" in script


NDC = {"topology_id": X, "design_id": X, "posture_grade": X, "cat1_count": 1, "last_assessed": X}
PAGE_CASES = {
    "posture": (["posture.html"], (), [
        ("zig", {"ok": True, "aggregate": {"maturity_level": X}, "fy2027": {},
                 "pillar_scores": [{"name": X, "full_name": X, "maturity_level": X,
                                    "color": X}]}),
        ("posture", {"ndc_assessments": [NDC], "pipeline_assessments": [
            {"pipeline_id": X, "last_assessed": X}],
            "designs": [{"id": X, "name": X, "grade": X, "last_assessed": X}]})], 1),
    "compare": (["compare.html"], (), [
        ("/compare", {"grade_a": X, "grade_b": X, "name_a": X, "name_b": X, "summary": X,
                      "nodes_only_in_a": [{"label": X}], "nodes_only_in_b": [{"label": X}],
                      "findings_only_in_a": [X], "findings_only_in_b": [X]}),
        ("/api/designs", [{"id": X, "name": X}])], 2),
    "templates": (["templates.html"], (), [
        ("/api/templates", [{"id": "t1", "name": X, "description": X,
                             "graph_json": {"nodes": [{"label": X, "type": X}]}}])], 1),
    "index": (["index.html"], (), [
        ("insider-risk/scan", {"skipped": X}),
        ("insider-risk", {"enabled": True, "findings": [
            {"account_id": X, "risk_band": X, "risk_score": X, "rules_fired": [X]}]})], 1),
    "ai_accountability": (["ai_accountability.html"], (), [
        ("/appeals", {"appeals": [{k: X for k in (
            "id", "appellant", "ai_system", "appeal_status", "resolution", "created_at")}]}),
        ("/incidents", {"incidents": [{k: X for k in (
            "id", "incident_type", "ai_system", "severity", "status", "description",
            "created_at")}]}),
        ("/overdue", {"overdue": [{k: X for k in (
            "ai_system", "frequency", "next_due", "last_completed")}]}),
        ("/audit", {"gaps": [{"check_id": X, "title": X, "severity": X, "frameworks": [X],
                              "action": X}]})], 4),
    "ai_transparency": (["ai_transparency.html"], (), [
        ("/stats", {"telemetry_breakdown": [{"provider": X, "model_id": X}],
                    "telemetry_functions": [{"function": X, "c": 1}],
                    "designs": [{"name": X, "domain": X, "classification": X, "created_at": X}],
                    "agentic_designs": [{"name": X, "domain": X, "classification": X}]}),
        ("/frameworks", {"frameworks": [{"name": X, "total": X}]}),
        ("/inventory", {"items": [{k: X for k in (
            "name", "risk_level", "deployment_status", "responsible_official",
            "last_assessed")}]}),
        ("/model-cards", {"cards": [{"model_name": X, "version": X, "created_at": X}]}),
        ("/gaps", {"gaps": [{k: X for k in ("priority", "area", "gap", "framework",
                                            "action")}]})], 4),
    "prod_audit": (["prod_audit.html"], (), [
        ("/latest", {"report_json": {"checks": [{k: X for k in (
            "category", "check_id", "name", "status", "message")}]}}),
        ("/history", {"audits": [{"created_at": X}]}),
        ("/remediation-log", {"remediations": [{k: X for k in (
            "created_at", "check_id", "check_name", "category", "tier", "status", "fix_strategy",
            "verification_status")}]}),
        ("/run", {"error": X}), ("/remediate", {"error": X})], 3),
    "assessment": (["assessment.html"], [
        ("{{ assessment.findings_json|json_script_safe if assessment.findings_json else '[]' }}",
         json.dumps([F])),
        ("{{ assessment.recommendations_json|json_script_safe if assessment.recommendations_json"
         " else '[]' }}", json.dumps([X]))], [], 1),
    "remediation": (["remediation.html"], [
        ("{{ p.remediation_steps|json_script_safe if p.remediation_steps else '[]' }}",
         json.dumps([{"name": X, "actions": [{"rule_id": X, "severity": X,
                                              "remediation_step": X, "effort_hours": X}]}]))],
        [], 1),
    "sbd": (["sbd.html"], (), [
        ("/domains", [{"domain": X, "score": 1}]),
        ("/assessments", {"assessments": [{"domain": X, "requirement_id": X, "status": X,
                                           "assessor": X, "evidence": X, "assessed_at": X}]}),
        ("/exceptions", [{"domain": X, "requirement_id": X, "days_since": 1}])], 3),
    "stig_manager": (["stig_manager.html"], (), [
        ("/coverage", {"targets": [], "coverage": [{"target_type": X, "CAT1": {
            "coverage": X, "total": X, "not_a_finding": X}}]}),
        ("/benchmarks", {"benchmarks": [{"stig_id": X, "total": X, "coverage": X}]}),
        ("/findings", {"total": 1, "per_page": 25, "findings": [
            {"id": 1, "severity": X, "status": X, "stig_id": X, "title": X}]})], 2),
    "attackpath": (["attackpath.html"], (), [
        ("/attack-ttp-coverage", {"ok": True, "tactics": {X: [X]}}),
        ("/api/attackpath", {"paths": [{"src": X, "goal": X, "hops": X, "path": [X]}],
                             "snapshots": [{"component_id": X, "created_at": X, "node_count": X,
                                            "edge_count": X,
                                            "nodes": [{"label": X, "node_type": X}],
                                            "edges": [{"source": X, "target": X,
                                                       "risk_score": X}]}]})], 2),
    "demo": (["demo.html"], (), [
        ("", {"status": "pass", "audience": X, "scenarios_passed": X, "scenarios_total": X,
              "elapsed_ms": X, "results": {
                  "sA": {"status": "pass", "cat1_open": X, "posture_grade": X,
                         "attack_path_details": [{"hops": X}]},
                  "sB": {"status": "pass", "steps_completed": X, "workflow_steps": [
                      {"step_name": X, "status": X}]},
                  "sC": {"status": "pass", "posture_grade": X, "attack_paths_blocked": X}}})], 1),
    "timeline": (["_compliance_timeline.html"], (), [
        ("", {"ok": True, "snapshots": [
            {"snapshot_label": label, "cat1_count": X, "risk_score": 1, "posture_grade": X,
             "controls_implemented": X, "controls_total": X, "summary": X, "notes": X}
            for label in ("before", "after")]})], 1),
}
PAGE_CALLS = {
    "compare": ["document.getElementById('design-a').value='a';"
                "document.getElementById('design-b').value='b';runComparison()"],
    "templates": ["previewTemplate('t1')"],
    "index": ["runInsiderScan()"],
    "ai_accountability": ["runAccountabilityAudit()"],
    "prod_audit": ["runAudit()", "runRemediation(true)"],
    "demo": ["runDemo(null)"],
    "sbd": ["document.getElementById('filter-domain').value='';"
            "document.getElementById('filter-status').value='';filterAssessments()"],
}
PAGE_GLOBALS = {"timelineDesignId": "d1", "API_URL": "/demo"}


@pytest.mark.parametrize("page", list(PAGE_CASES))
def test_security_canvas_pages_escape_data(page):
    files, subs, replies, at_least = PAGE_CASES[page]
    sources = [s for f in files for s in _scripts("security_canvas/" + f, subs)]
    _assert_escaped(_run(sources, PAGE_CALLS.get(page, []), replies, PAGE_GLOBALS),
                    at_least=at_least)


@pytest.mark.parametrize("template,needle", [
    ("ask.html", "' + (n.label || '—') + '"),
    ("sops.html", "${s.description}"), ("sops.html", "${sop.title}"),
    ("sops.html", "${sop.description}</div>"), ("sops.html", "${desc}</textarea>"),
    ("sops.html", 'value="${party}"'),
    ("twin.html", "<span>${data.label}</span>"), ("twin.html", "${steps || p.description"),
    ("zig/portfolio.html", "${t.name}</span>"),
])
def test_remaining_template_sinks_are_escaped(template, needle):
    assert needle not in (DASH / "templates/security_canvas" / template).read_text(encoding="utf-8")


@pytest.mark.parametrize("template,row,call", [
    ("security_canvas/index.html", "d", "deleteDesign("),
    ("security_canvas/sops.html", "sop", "deleteSop("),
])
def test_a_design_name_cannot_break_out_of_onclick(template, row, call):
    """Autoescaping is undone by the HTML parser before an on* handler is compiled."""
    import html

    import jinja2

    text = (DASH / "templates" / template).read_text(encoding="utf-8")
    button = next(b for b in re.findall(r"<button [^>]*>", text) if call in b)
    evil = "x\\');alert(1);//"
    out = jinja2.Environment(autoescape=True).from_string(button).render(
        **{row: {"id": "i1", "name": evil, "title": evil}})
    handler = html.unescape(re.search(r'onclick="([^"]*)"', out).group(1))
    assert "alert(1)" not in handler, handler


# ── 4. The auto-generated API key is not logged ──────────────────────────────


def _provision(tmp_path, monkeypatch, env_text=None):
    from tools.dashboard import auth

    (tmp_path / "data").mkdir()
    env = tmp_path / ".env"
    if env_text is not None:
        env.write_text(env_text, encoding="utf-8")
    monkeypatch.setenv("ICDEV_DASHBOARD_API_KEY", "")
    monkeypatch.setattr(auth, "DB_PATH", str(tmp_path / "data/icdev.db"))
    monkeypatch.setattr(auth, "_get_db", MagicMock)
    monkeypatch.setattr(auth, "_dashboard_users_table_exists", lambda c: True)
    monkeypatch.setattr(auth, "create_api_key_for_user",
                        lambda *a, **k: {"raw_key": "icdev_dash_SECRET123"})
    auth._auto_provision_env_key()
    return env, tmp_path / "data/.dashboard_api_key"


@pytest.mark.parametrize("env_text", [None, "A=1\n", "# ICDEV_DASHBOARD_API_KEY=\n"])
def test_the_key_is_saved_to_env_and_never_printed(tmp_path, monkeypatch, capsys, caplog, env_text):
    env, _ = _provision(tmp_path, monkeypatch, env_text)
    out = capsys.readouterr()
    assert "SECRET123" not in out.out + out.err + caplog.text
    assert "\nICDEV_DASHBOARD_API_KEY=icdev_dash_SECRET123\n" in "\n" + env.read_text("utf-8")
    assert str(env) in out.out
    if env_text is None:
        assert os.name == "nt" or env.stat().st_mode & 0o077 == 0


def test_an_unwritable_env_leaves_the_key_in_a_private_file(tmp_path, monkeypatch, capsys):
    (tmp_path / ".env").mkdir()  # not writable as a file, whoever runs the test
    _, fallback = _provision(tmp_path, monkeypatch)
    out = capsys.readouterr().out
    assert "SECRET123" not in out and str(fallback) in out
    assert fallback.read_text(encoding="utf-8").strip() == "icdev_dash_SECRET123"
    assert os.name == "nt" or fallback.stat().st_mode & 0o077 == 0
