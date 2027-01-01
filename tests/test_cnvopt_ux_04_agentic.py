# [CUI // SP-CTI]
"""cnvopt-ux-04: drawing features of the Agentic AI canvas editor."""
import json
import re
import shutil
import subprocess
import xml.dom.minidom
from pathlib import Path

from tools.agentic_ai_canvas.agentic_engine import assess_design
from tools.agentic_ai_canvas.constants import AADC_OBJECTS

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "tools/dashboard/static/js"
TEMPLATE = ROOT / "tools/dashboard/templates/agentic_ai_canvas/canvas.html"

GRAPH = {
    "nodes": [
        {"id": "a", "type": "llm", "label": "<x-pwn>", "x": 100, "y": 100, "w": 140, "h": 50},
        {"id": "b", "type": "guardrail", "label": "G", "x": 400, "y": 300, "w": 140, "h": 50},
    ],
    "edges": [{"id": "e1", "source": "a", "target": "b", "label": "go"}],
    "containers": [
        {"id": "outer", "kind": "group", "label": "O", "x": 40, "y": 40, "w": 600, "h": 400},
        {"id": "inner", "kind": "trust", "label": "<x-pwn>", "x": 60, "y": 60, "w": 240, "h": 140},
    ],
}


def _node(expr: str, module: str = "agentic-diagram.js"):
    script = (f"const M=require({json.dumps(str(JS / module))});const G={json.dumps(GRAPH)};"
              f"process.stdout.write(JSON.stringify({expr}))")
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def _palette_types():
    found = []

    def walk(value):
        if isinstance(value, dict):
            if "type" in value:
                found.append(value["type"])
            value = list(value.values())
        if isinstance(value, list):
            for item in value:
                walk(item)

    walk(AADC_OBJECTS)
    return found


def test_every_palette_type_has_an_icon():
    types = _palette_types()
    assert len(types) > 60
    assert _node(f"{json.dumps(types)}.filter(t=>!M.hasGlyph(t))", "diagram-icons-agentic.js") == []
    uri = _node("M.svg('llm','\\\"><x>')", "diagram-icons-agentic.js")
    assert "<x>" not in uri
    xml.dom.minidom.parseString(uri)


def test_membership_is_geometric_and_nested():
    assert _node("M.membership(G.nodes,G.containers)") == {"a": "inner", "inner": "outer", "b": "outer"}


def test_paste_brings_container_contents_and_links():
    got = _node("M.copyPlan(G,['outer'],20,(n=>()=>'n'+(n++))(0))")
    assert len(got["containers"]) == 2 and len(got["nodes"]) == 2
    assert got["nodes"][0]["x"] == 120 and "parent" not in got["nodes"][0]
    ids = {n["id"] for n in got["nodes"]}
    assert {got["edges"][0]["source"], got["edges"][0]["target"]} == ids
    assert not ids & {"a", "b"}


def test_links_without_new_fields_keep_the_old_curve():
    assert _node("M.edgePath(G.edges[0],G.nodes[0],G.nodes[1]).d") == "M170,125 Q320,125 470,325"
    path = _node("M.edgePath({routing:'orthogonal',srcSide:'right',tgtSide:'left'},G.nodes[0],G.nodes[1]).d")
    points = [tuple(map(float, p.split(","))) for p in re.findall(r"[\d.]+,[\d.]+", path)]
    assert points[0] == (240, 125) and points[-1] == (400, 325)
    assert all(a[0] == b[0] or a[1] == b[1] for a, b in zip(points, points[1:]))


def test_auto_layout_keeps_contents_inside_their_container():
    at = _node("M.layoutPositions(G,null,'LR')")
    for child, parent in (("a", "inner"), ("inner", "outer"), ("b", "outer")):
        c, p = at[child], at[parent]
        assert p["x"] <= c["x"] and c["x"] + c["width"] <= p["x"] + p["width"]
        assert p["y"] <= c["y"] and c["y"] + c["height"] <= p["y"] + p["height"]


def test_svg_export_is_well_formed_escaped_and_titled():
    svg = _node("M.buildSvg(G,{titleBlock:{title:'<x-pwn>'}})")
    assert "<x-pwn>" not in svg and "Title: &lt;x-pwn&gt;" in svg
    xml.dom.minidom.parseString(svg)


def test_containers_do_not_change_server_analysis():
    plain = {k: GRAPH[k] for k in ("nodes", "edges")}
    first, second = (assess_design("d", g, {}) for g in (plain, GRAPH))
    for key in ("score", "nist_rmf_score", "owasp_score"):
        assert first[key] == second[key]
    assert len(json.loads(first["findings_json"])) == len(json.loads(second["findings_json"]))


def test_editor_scripts_parse_and_are_loaded():
    text = TEMPLATE.read_text(encoding="utf-8")
    for name in ("vendor/dagre.min.js", "diagram-ux.js", "diagram-icons-agentic.js", "agentic-diagram.js"):
        assert f"js/{name}" in text
    body = max(re.findall(r"<script>(.*?)</script>", text, re.DOTALL), key=len)
    body = re.sub(r"\{\{.*?\}\}", "0", body)
    subprocess.run([shutil.which("node") or "node", "--check", "-"], input=body, text=True, check=True)
