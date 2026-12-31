# [CUI // SP-CTI]
"""ndx-fix-01/02: imported stencils drop as icons; exports are valid XML."""
import json
import shutil
import subprocess
import xml.dom.minidom
from pathlib import Path

from tools.network.export_import import import_drawio, to_drawio, to_svg, to_vdx

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "tools/dashboard/static/js/network-icons.js"

GRAPH = {
    "nodes": [
        {"id": "a", "label": 'R&D <core> "1"', "type": "router", "x": 0, "y": 0},
        {"id": "b", "label": "fw", "type": "firewall", "x": 200, "y": 0},
    ],
    "edges": [{"id": "e", "source": "a", "target": "b", "label": "A&B"}],
}


def _node(expr: str):
    script = f"const I=require({json.dumps(str(ICONS))});process.stdout.write(JSON.stringify({expr}))"
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_stencil_payload_is_unpacked():
    payload = json.dumps({"type": "stencil:abc", "label": "ASR 9000", "is_stencil": True})
    assert _node(f"I.parseDrop({json.dumps(payload)})") == {"type": "stencil:abc", "label": "ASR 9000"}
    assert _node("I.parseDrop('router')") == {"type": "router", "label": ""}
    assert _node("I.parseDrop('{broken')") is None
    assert _node("I.stencilShapeId('stencil:abc')") == "abc"
    assert _node("I.stencilShapeId('router')") == ""


def test_canvas_uses_the_parser_and_loads_it_first():
    js = (ROOT / "tools/dashboard/static/js/network-canvas.js").read_text(encoding="utf-8")
    html = (ROOT / "tools/dashboard/templates/network/canvas.html").read_text(encoding="utf-8")
    assert "NetIcons.parseDrop(" in js
    assert "selector: 'stencilImage'" in js
    assert html.index("js/network-icons.js") < html.index("js/network-canvas.js")


def test_exports_parse_with_hostile_labels():
    for export in (to_drawio, to_svg, to_vdx):
        xml.dom.minidom.parseString(export(GRAPH, 'net <"&">'))


def test_svg_style_is_valid_css():
    assert "{{" not in to_svg(GRAPH, "t")


def test_drawio_round_trip_keeps_label_and_type():
    nodes = import_drawio(to_drawio(GRAPH, "t"))["nodes"]
    assert [(n["label"], n["type"]) for n in nodes] == [(n["label"], n["type"]) for n in GRAPH["nodes"]]
