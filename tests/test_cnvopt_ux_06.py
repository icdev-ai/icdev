# [CUI // SP-CTI]
"""cnvopt-ux-06: Workflow Studio saves sub-canvases whole; legacy AI/ML boundary nodes draw as boundaries."""
import importlib
import json
import shutil
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "tools/dashboard/static/js"
TEMPLATES = ROOT / "tools/dashboard/templates"


def _run(script: str):
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


WORKFLOW = """description: "Root flow"
category: "custom"
diagram: {"positions":{"one":[10,20],"two":[400,20]},"levels":{"one":{"positions":{"a":[70,80]},"groups":[{"id":"g1","type":"phase","label":"Inner","x":0,"y":0,"width":320,"height":220}],"levels":{"a":{"positions":{},"groups":[{"id":"g2","type":"group","label":"Deep","x":1,"y":2,"width":200,"height":100}]}}}}}
steps:
  - id: "one"
    name: "First"
    tool: "tools/a.py"
    sub_steps:
      - id: "a"
        name: "Sub A"
        tool: "tools/sub.py"
  - id: "two"
    name: "Second"
    tool: "tools/b.py"
    depends_on: ["one"]
"""

# Every DOM access answers with another stub, so the real module runs under node.
# Date.now is pinned, so the canvas ids are node-0-1, node-0-2, ... in load order.
_HARNESS = """
const fs=require('fs'), vm=require('vm');
const stub=(init)=>{const store=Object.assign({},init);return new Proxy(function(){},{
  get:(t,p)=>{if(p===Symbol.toPrimitive)return()=>'';if(p===Symbol.iterator)return[][Symbol.iterator].bind([]);
    if(p==='then')return undefined;if(!(p in store))store[p]=stub();return store[p];},
  set:(t,p,v)=>{store[p]=v;return true;},apply:()=>stub()});};
const els={};
const ctx={console,setTimeout:()=>0,requestAnimationFrame:()=>0,window:stub(),URLSearchParams,
  document:stub({getElementById:id=>els[id]||(els[id]=stub({value:''})),querySelectorAll:()=>[],
    addEventListener:()=>{}})};
ctx.globalThis=ctx; vm.createContext(ctx); vm.runInContext('Date.now=()=>0',ctx);
vm.runInContext(fs.readFileSync(FILE,'utf8')+';globalThis.__wf=StudioWF;',ctx);
const wf=ctx.__wf, yamlOut=()=>wf._exportToYAMLInternal();
const load=y=>{ctx.document.getElementById('wf-yaml-input').value=y;wf.doImportYAML();};
const drop=tool=>wf.handleDrop({preventDefault(){},clientX:0,clientY:0,dataTransfer:{getData:()=>
  JSON.stringify({toolId:tool,toolName:tool,toolPath:'tools/'+tool+'.py'})}});
"""


def _studio(body: str):
    head = f"const FILE={json.dumps(str(JS / 'workflow-studio.js'))},INPUT={json.dumps(WORKFLOW)};"
    return _run(head + _HARNESS + "load(INPUT);\n" + body)


def test_saving_inside_a_sub_canvas_saves_the_whole_workflow_and_its_containers():
    got = _studio("""
      const out={root:yamlOut()};
      wf.drillInto('node-0-1');
      out.inside=yamlOut(); out.name=wf.documentName(); out.count=wf.rootStepCount();
      wf.drillInto('node-0-3');
      out.deeper=yamlOut();
      wf.drillBackTo(0);
      out.back=yamlOut();
      load(out.back); out.reloaded=yamlOut();
      process.stdout.write(JSON.stringify(out));
    """)
    root = yaml.safe_load(got["root"])
    assert got["name"] == "Root flow" and got["count"] == 2
    for stage in ("inside", "deeper", "back", "reloaded"):
        doc = yaml.safe_load(got[stage])
        assert doc["description"] == "Root flow", stage
        assert [s["id"] for s in doc["steps"]] == ["one", "two"], stage
        assert doc["steps"][1]["depends_on"] == ["one"], stage
        level = doc["diagram"]["levels"]["one"]
        assert level["positions"]["a"] == [70, 80], stage
        assert level["groups"] == root["diagram"]["levels"]["one"]["groups"], stage
        assert level["levels"]["a"]["groups"][0]["label"] == "Deep", stage
        # Layout stays under the top-level key the runner ignores.
        assert set(doc) == {"description", "category", "diagram", "steps"}, stage
        assert not {"groups", "positions", "diagram", "subDiagram"} & set(
            list(doc["steps"][0]) + list(doc["steps"][0]["sub_steps"][0])), stage


def test_unsaved_work_in_a_sub_canvas_is_included_and_ids_stay_unique():
    got = _studio("""
      wf.drillInto('node-0-2');
      drop('lint'); drop('lint');
      const inside=yamlOut();
      wf.drillBack();
      process.stdout.write(JSON.stringify([inside,yamlOut()]));
    """)
    assert got[0] == got[1]
    subs = yaml.safe_load(got[0])["steps"][1]["sub_steps"]
    assert len(subs) == 2 and len({s["id"] for s in subs}) == 2


def test_loading_another_workflow_leaves_the_sub_canvas():
    got = _studio("""
      wf.drillInto('node-0-1');
      load('description: "Other"\\nsteps:\\n  - id: "z"\\n    name: "Z"\\n    tool: "tools/z.py"\\n');
      process.stdout.write(JSON.stringify([yamlOut(), wf.documentName()]));
    """)
    doc = yaml.safe_load(got[0])
    assert got[1] == "Other" and [s["id"] for s in doc["steps"]] == ["z"]


LEGACY = {
    "nodes": [
        {"id": "z", "type": "bnd-il-zone", "label": "IL4 zone", "x": 0, "y": 0},
        {"id": "m", "type": "model-llm", "label": "m", "x": 40, "y": 60},
    ],
    "edges": [],
}


def _store(body: str):
    return _run(f"const M=require({json.dumps(str(JS / 'diagram-ux-dom.js'))});"
                f"const g={json.dumps(LEGACY)};"
                "const s=M.graphStore(()=>g,{lists:['boundaries','groups'],"
                "isZoneNode:n=>String(n.type).startsWith('bnd-'),"
                "listFor:t=>String(t).startsWith('bnd-')?'boundaries':'groups'});"
                f"process.stdout.write(JSON.stringify((()=>{{{body}}})()))")


def test_legacy_boundary_nodes_draw_as_containers_without_moving_in_the_data():
    got = _store("""
      const shown={nodes:s.nodes().map(n=>n.id), groups:s.groups().map(n=>n.id)};
      s.groups()[0].width=320; s.groups()[0].height=220;   // what the editor adds to size the box
      return {shown, saved:g};
    """)
    assert got["shown"] == {"nodes": ["m"], "groups": ["z"]}
    saved = got["saved"]
    assert [n["id"] for n in saved["nodes"]] == ["z", "m"]
    assert "boundaries" not in saved
    engine = importlib.import_module("tools.aiml_canvas.aiml_engine")
    for il in ("IL4", "IL6"):
        assert engine.assess_graph(saved, {"il_level": il}) == engine.assess_graph(LEGACY, {"il_level": il})
    # Why they stay put: as a real boundary the same box would flip a finding.
    moved = {"nodes": LEGACY["nodes"][1:], "edges": [],
             "boundaries": [dict(LEGACY["nodes"][0], width=320, height=220)]}
    assert engine.assess_graph(moved, {"il_level": "IL4"}) != engine.assess_graph(LEGACY, {"il_level": "IL4"})


def test_deleting_a_legacy_boundary_removes_its_node():
    got = _store("s.removeGroups(['z']); return g.nodes.map(n=>n.id);")
    assert got == ["m"]


def test_aiml_editor_marks_legacy_boundaries_and_does_not_rearrange_them():
    text = (TEMPLATES / "aiml_canvas/canvas.html").read_text(encoding="utf-8")
    assert "isZoneNode: isLegacyBoundary" in text
    assert "not assessed as a zone" in text
    assert "if (!(graph.nodes||[]).some(isLegacyBoundary)) resolveGraphOverlaps(" in text


# Both scripts, as the page loads them: fetch is recorded, DOMContentLoaded is fired by hand.
_PAGE = """
const ready=[], calls=[];
ctx.DiagramUxDom={attach:()=>stub()};
ctx.window={location:{search:SEARCH}};
const doc=ctx.document;
doc.addEventListener=(name,fn)=>{if(name==='DOMContentLoaded')ready.push(fn);};
const STORED={description:'Stored',steps:[{id:'orig',name:'Orig',tool:'tools/a.py'}]};
ctx.fetch=async(url,o)=>{calls.push(((o&&o.method)||'GET')+' '+url);
  const body=url.endsWith('/composer')?STORED:{status:'ok',workflow_id:'w-new',name:'Stored',tools:[],steps:STORED.steps};
  return {ok:true,json:async()=>body};};
vm.runInContext(fs.readFileSync(EXEC,'utf8'),ctx);
const writes=()=>calls.filter(c=>/^(POST|PATCH)/.test(c));
const settle=()=>new Promise(r=>setImmediate(r));
"""


def _page(body: str, search: str = ""):
    head = (f"const FILE={json.dumps(str(JS / 'workflow-studio.js'))},"
            f"EXEC={json.dumps(str(JS / 'workflow-studio-exec.js'))},SEARCH={json.dumps(search)};")
    return _run(head + _HARNESS + _PAGE + f"(async()=>{{{body}}})();")


def test_new_import_and_template_do_not_save_over_the_loaded_workflow():
    got = _page("""
      const out={};
      for (const [how,replace] of [
        ['new', ()=>wf.createNew()],
        ['import', ()=>load('steps:\\n  - id: "imp"\\n    name: "Imp"\\n    tool: "tools/b.py"\\n')],
        ['template', ()=>wf.useTemplate('t')],
      ]) {
        await wf.loadWorkflow('w1');
        await replace(); await settle();
        const run=ctx.document.getElementById('wf-run-btn').style.display;
        calls.length=0; await wf.save(); await wf.save();
        out[how]=[run, writes()];
      }
      calls.length=0; await wf.loadWorkflow('w1'); await wf.save();
      out.loaded=writes();
      process.stdout.write(JSON.stringify(out));
    """)
    fresh = ["none", ["POST /api/studio/workflows", "PATCH /api/studio/workflows/w-new"]]
    assert got == {"new": fresh, "import": fresh, "template": fresh,
                   "loaded": ["PATCH /api/studio/workflows/w1"]}


def test_load_parameter_loads_once_and_keeps_the_id():
    got = _page("""
      ready.forEach(fn=>fn()); for(let i=0;i<5;i++) await settle();
      const loads=calls.filter(c=>c.endsWith('/composer')).length;
      calls.length=0; await wf.save();
      process.stdout.write(JSON.stringify([loads, writes()]));
    """, search="?load=w1")
    assert got == [1, ["PATCH /api/studio/workflows/w1"]]
