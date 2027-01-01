# [CUI // SP-CTI]
"""cnvopt-ux-05: drawing features on the <div> + SVG editors (Quality, AI/ML, Workflow Studio)."""
import importlib
import json
import shutil
import subprocess
import xml.dom.minidom
from pathlib import Path
from urllib.parse import unquote

import yaml

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "tools/dashboard/static/js"
TEMPLATES = ROOT / "tools/dashboard/templates"


def _run(script: str):
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def _module(name: str, body: str):
    return _run(f"const M=require({json.dumps(str(JS / name))});"
                f"process.stdout.write(JSON.stringify((()=>{{{body}}})()))")


def _types(value):
    if isinstance(value, dict):
        if "type" in value:
            yield value["type"]
        for item in value.values():
            yield from _types(item)
    elif isinstance(value, list):
        for item in value:
            yield from _types(item)


def test_every_palette_type_has_a_well_formed_icon():
    for module, source, attr in (
            ("diagram-icons-quality.js", "tools.qdc_canvas.constants", "QDC_OBJECTS"),
            ("diagram-icons-aiml.js", "tools.aiml_canvas.constants", "AIMC_NODE_PALETTE")):
        types = list(_types(getattr(importlib.import_module(source), attr)))
        assert types, attr
        got = _module(module, f"return {json.dumps(types)}.map(t=>[t,!!M.GLYPHS[M.glyphName(t)],M.dataUri(t,'#123456')])")
        for node_type, drawn, uri in got:
            assert drawn, (module, node_type)
            xml.dom.minidom.parseString(unquote(uri.split(",", 1)[1]))
    uri = _module("diagram-icons-workflow.js", "return M.dataUri('human','#123456')")
    xml.dom.minidom.parseString(unquote(uri.split(",", 1)[1]))


def test_containers_are_stored_apart_from_nodes_and_absent_lists_stay_absent():
    got = _module("diagram-ux-dom.js", """
      const g={nodes:[{id:'a',x:0,y:0}],edges:[]};
      const store=M.graphStore(()=>g,{lists:['boundaries','groups'],
        listFor:t=>String(t).startsWith('bnd-')?'boundaries':'groups'});
      store.setRoute({raw:{}},'orthogonal');
      const untouched=Object.keys(g).sort();
      store.addGroup({id:'z',type:'bnd-trust'}); store.addGroup({id:'y',type:'group'});
      store.connect('a','a');
      return {untouched, nodes:g.nodes.length, b:g.boundaries.map(x=>x.id), gr:g.groups.map(x=>x.id), e:g.edges.length};
    """)
    assert got == {"untouched": ["edges", "nodes"], "nodes": 1, "b": ["z"], "gr": ["y"], "e": 1}


def test_membership_is_geometric_and_moves_with_the_container():
    got = _module("diagram-ux-dom.js", """
      const boxes=[{id:'big',x:0,y:0,w:500,h:500},{id:'small',x:10,y:10,w:200,h:200}];
      const p=M.parentsOf([{id:'n',x:20,y:20,w:50,h:50},{id:'out',x:900,y:0,w:50,h:50}].concat(boxes),boxes);
      return {p, all:M.withMembers(['big'],p).sort()};
    """)
    assert got["p"] == {"n": "small", "out": None, "big": None, "small": "big"}
    assert got["all"] == ["big", "n", "small"]


def test_svg_export_is_well_formed_and_escapes_labels():
    svg = _module("diagram-ux-dom.js", """
      return M.buildSvg({nodes:[{id:'a',label:'<script>x</script>',x:0,y:0,w:100,h:40},
                                {id:'b',label:'b',x:300,y:0,w:100,h:40}],
        groups:[{id:'g',label:'"<g>"',x:-20,y:-20,width:200,height:120}],
        edges:[{source:'a',target:'b',label:'<e>',routing:'orthogonal'},{source:'a',target:'gone'}],
        titleBlock:{title:'<t>',classification:'CUI'}});
    """)
    xml.dom.minidom.parseString(svg)
    assert "<script>" not in svg
    assert "&lt;e&gt;" in svg
    assert "CUI" in svg


def test_aiml_assessment_ignores_generic_containers():
    engine = importlib.import_module("tools.aiml_canvas.aiml_engine")
    graph = {"nodes": [{"id": "m", "type": "mdl-llm", "label": "m", "x": 50, "y": 50}], "edges": []}
    grouped = dict(graph, groups=[{"id": "g", "type": "group", "label": "G", "x": 0, "y": 0,
                                   "width": 400, "height": 300}])
    design = {"il_level": "IL4"}
    assert engine.assess_graph(grouped, design) == engine.assess_graph(graph, design)


STUDIO_YAML = """description: "Round trip"
category: "custom"
owner: "team-a"
diagram: {"positions":{"one":[10,20],"two":[400,20]},"groups":[{"id":"g1","type":"phase","label":"P","x":0,"y":0,"width":320,"height":220}],"routes":[["one","two","orthogonal"]]}
steps:
  - id: "one"
    name: "First \\"quoted\\" <b>"
    tool: "tools/a.py"
    args: {"k": "v", "n": 2}
    timeout: 900
    required: false
    retries: 3
  - id: "two"
    name: "Second"
    tool: "tools/b.py"
    depends_on: ["one"]
"""

# Every DOM access answers with another stub, so the real module runs under node.
_STUDIO_HARNESS = """
const fs=require('fs'), vm=require('vm');
const stub=(init)=>{const store=Object.assign({},init);return new Proxy(function(){},{
  get:(t,p)=>{if(p===Symbol.toPrimitive)return()=>'';if(p===Symbol.iterator)return[][Symbol.iterator].bind([]);
    if(p==='then')return undefined;if(!(p in store))store[p]=stub();return store[p];},
  set:(t,p,v)=>{store[p]=v;return true;},apply:()=>stub()});};
const els={};
const ctx={console,setTimeout:()=>0,requestAnimationFrame:()=>0,window:stub(),URLSearchParams,
  document:stub({getElementById:id=>els[id]||(els[id]=stub({value:''})),querySelectorAll:()=>[],addEventListener:()=>{}})};
ctx.globalThis=ctx; vm.createContext(ctx);
vm.runInContext(fs.readFileSync(FILE,'utf8')+';globalThis.__wf=StudioWF;',ctx);
const round=y=>{ctx.document.getElementById('wf-yaml-input').value=y;ctx.__wf.doImportYAML();
  return ctx.__wf._exportToYAMLInternal();};
const first=round(INPUT);
process.stdout.write(JSON.stringify([first,round(first)]));
"""


def test_studio_round_trip_keeps_steps_and_adds_only_an_ignored_diagram_key():
    script = (f"const FILE={json.dumps(str(JS / 'workflow-studio.js'))},INPUT={json.dumps(STUDIO_YAML)};"
              + _STUDIO_HARNESS)
    first, second = _run(script)
    assert first == second
    before, after = yaml.safe_load(STUDIO_YAML), yaml.safe_load(first)
    assert [s["id"] for s in after["steps"]] == ["one", "two"]
    for old, new in zip(before["steps"], after["steps"]):
        for key, value in old.items():
            assert new[key] == value, key
    assert after["diagram"] == before["diagram"]
    assert after["owner"] == "team-a"


def test_editors_load_the_kit_in_dependency_order():
    for template, icons in (("qdc_canvas/canvas.html", "diagram-icons-quality.js"),
                            ("aiml_canvas/canvas.html", "diagram-icons-aiml.js"),
                            ("studio/workflow_studio.html", "diagram-icons-workflow.js")):
        text = (TEMPLATES / template).read_text(encoding="utf-8")
        assert text.index("diagram-ux.js") < text.index("diagram-ux-dom.js"), template
        assert icons in text, template
        assert "dagre" in text, template
        mirror = ROOT / "icdev/tools/dashboard/templates" / template
        assert mirror.read_text(encoding="utf-8") == text, template
