# [CUI // SP-CTI]
"""cnvopt-ux-07: bend points on agentic canvas links, and containers in the exports."""
import csv
import io
import json
import shutil
import subprocess
import xml.dom.minidom
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "tools/dashboard/static/js/agentic-diagram.js"
TEMPLATE = ROOT / "tools/dashboard/templates/agentic_ai_canvas/canvas.html"

GRAPH = {
    "nodes": [
        {"id": "a", "type": "llm", "label": "=1+1", "x": 100, "y": 100, "w": 140, "h": 50},
        {"id": "b", "type": "guardrail", "label": '<x-pwn a="1">', "x": 400, "y": 300, "w": 140, "h": 50},
    ],
    "edges": [{"id": "e1", "source": "a", "target": "b", "label": "@go", "routing": "orthogonal",
               "vertices": [{"x": 320, "y": 40}, {"x": 700, "y": 500}]}],
    "containers": [{"id": "box", "kind": "trust", "label": "+<zone>&", "x": 60, "y": 60, "w": 240, "h": 140}],
}


def _node(expr: str, graph=GRAPH):
    script = (f"const M=require({json.dumps(str(MODULE))});const G={json.dumps(graph)};"
              f"process.stdout.write(JSON.stringify({expr}))")
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.parametrize("routing", ["orthogonal", None])
def test_link_passes_through_its_bend_points(routing):
    got = _node(f"M.edgePath(Object.assign({{}},G.edges[0],{{routing:{json.dumps(routing)}}}),G.nodes[0],G.nodes[1])")
    points = [tuple(map(float, p.split(","))) for p in got["d"][1:].split(" L")]
    assert (320, 40) in points and (700, 500) in points
    assert len(got["segments"]) == 3
    if routing:
        assert all(a[0] == b[0] or a[1] == b[1] for a, b in zip(points, points[1:]))


def test_link_without_bend_points_is_unchanged():
    got = _node("M.edgePath({vertices:[]},G.nodes[0],G.nodes[1]).d")
    assert got == "M170,125 Q320,125 470,325"


def test_bend_points_move_only_with_both_ends():
    assert _node("(E=>(M.shiftBends(E,G.edges,new Set(['a','b']),10,5),E[0].vertices[0]))"
                 "(JSON.parse(JSON.stringify(G.edges)))") == {"x": 330, "y": 45}
    assert _node("(E=>(M.shiftBends(E,G.edges,new Set(['a']),10,5),E[0].vertices[0]))"
                 "(JSON.parse(JSON.stringify(G.edges)))") == {"x": 320, "y": 40}


def test_svg_export_draws_and_frames_the_bend_points():
    svg = _node("M.buildSvg(G,{})")
    assert "700,500" in svg
    root = xml.dom.minidom.parseString(svg).documentElement
    assert int(root.getAttribute("width")) >= 730


def test_drawio_export_nests_containers_and_keeps_bend_points():
    doc = xml.dom.minidom.parseString(_node("M.buildDrawio(G)"))
    cells = {c.getAttribute("value"): c for c in doc.getElementsByTagName("mxCell")}
    box, inside = cells["+<zone>&"], cells["=1+1"]
    assert inside.getAttribute("parent") == box.getAttribute("id")
    geometry = inside.getElementsByTagName("mxGeometry")[0]
    assert (geometry.getAttribute("x"), geometry.getAttribute("y")) == ("40", "40")
    link = cells["@go"]
    assert link.getAttribute("source") == inside.getAttribute("id")
    assert [p.getAttribute("x") for p in link.getElementsByTagName("mxPoint")] == ["320", "700"]
    assert '<x-pwn a="1">' in cells


def test_csv_export_lists_containers_links_and_blocks_formulas():
    text = _node("M.buildCsv(G)")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert [r["record"] for r in rows] == ["node", "node", "container", "link"]
    assert rows[0]["label"] == "'=1+1" and rows[2]["label"] == "'+<zone>&" and rows[3]["label"] == "'@go"
    assert rows[0]["parent"] == "box" and rows[3]["bend_points"] == "320 40; 700 500"
    assert _node("M.buildCsv({nodes:[{id:'-x',label:'\\t=1',x:-5,y:0}]})").split("\r\n")[1].startswith(
        '"\'-x","\'\t=1","","-5"')


def test_pdf_export_escapes_values_and_takes_containers(monkeypatch):
    import reportlab.rl_config

    from tools.agentic_ai_canvas.export_pdf import generate_pdf

    monkeypatch.setattr(reportlab.rl_config, "pageCompression", 0)
    hostile = [dict(GRAPH["containers"][0], label="</para><nope> zonemark")]
    pdf = generate_pdf("d", GRAPH["nodes"], GRAPH["edges"], containers=hostile)
    assert pdf.startswith(b"%PDF")
    for expected in (b"(Containers)", b"zonemark", b"320", b"Bend points"):
        assert expected in pdf


def test_editor_uses_the_shared_export_builders():
    text = TEMPLATE.read_text(encoding="utf-8")
    for wanted in ("AgenticDiagram.buildDrawio(graph)", "AgenticDiagram.buildCsv(graph)",
                   "containers: graph.containers || []", "AgenticDiagram.shiftBends("):
        assert wanted in text
