# [CUI // SP-CTI]
"""cnvopt-ux-02: the Security canvas wired to the shared diagram editing module."""
import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "tools/dashboard/static/js"
TEMPLATE = ROOT / "tools/dashboard/templates/security_canvas/canvas.html"
MIRRORED = [
    "tools/dashboard/static/js/security-canvas.js",
    "tools/dashboard/static/js/diagram-icons-security.js",
    "tools/dashboard/templates/security_canvas/canvas.html",
]


def _node(expr: str):
    script = (f"const I=require({json.dumps(str(JS / 'diagram-icons-security.js'))});"
              f"const U=require({json.dumps(str(JS / 'diagram-ux.js'))});"
              f"const S=require({json.dumps(str(JS / 'security-graph.js'))});"
              f"process.stdout.write(JSON.stringify({expr}))")
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def _node_types():
    source = (JS / "security-canvas.js").read_text(encoding="utf-8")
    constants = (ROOT / "tools/security_canvas/constants.py").read_text(encoding="utf-8")
    found = re.findall(r"['\"]((?:asset|ctrl|threat|boundary)-[a-z-]+)['\"]",
                       source + constants + TEMPLATE.read_text(encoding="utf-8"))
    return sorted({t for t in found if not t.endswith("-")})


def test_every_node_type_has_its_own_drawn_icon():
    types = _node_types()
    assert len(types) > 34
    names = _node(f"{json.dumps(types)}.map(t=>I.glyphName(t))")
    assert [t for t, n in zip(types, names) if n == "generic"] == []
    assert all(_node(f"{json.dumps(names)}.map(n=>!!I.GLYPHS[n])"))


def test_an_icon_never_carries_the_type_name_into_its_markup():
    markup = _node("I.svg('asset-\"><script>')")
    assert "<script" not in markup


def test_nesting_routing_and_title_block_survive_serialization():
    data = ("S.serialize({},[{id:'b',type:'boundary-dmz',x:0,y:0,width:400,height:300},"
            "{id:'n',type:'asset-server',x:1,y:2},{id:'m',type:'asset-api',x:3,y:4}],"
            "[{source:'n',target:'m',label:'f'}])")
    states = ("{nodes:{n:{parent:'b'}},links:[{id:'l',source:'n',target:'m',routing:'orthogonal',"
              "srcSide:'right',vertices:[{x:5,y:6}]}]}")
    got = _node(f"U.mergeFields({data},{states},{{title:'t'}},['nodes','boundaries'])")
    assert got["nodes"][0]["parent"] == "b" and "parent" not in got["nodes"][1]
    assert got["edges"][0]["routing"] == "orthogonal"
    assert got["edges"][0]["vertices"] == [{"x": 5, "y": 6}]
    assert got["boundaries"][0]["width"] == 400
    assert got["titleBlock"] == {"title": "t"}


def test_editor_is_wired_to_the_shared_module():
    html = TEMPLATE.read_text(encoding="utf-8")
    order = [html.index(f"js/{name}") for name in (
        "vendor/dagre.min.js", "diagram-ux.js", "diagram-icons-security.js", "security-canvas.js")]
    assert order == sorted(order)
    assert 'id="tb-diagram"' in html and "filterPalette" not in html
    source = (JS / "security-canvas.js").read_text(encoding="utf-8")
    assert "DiagramUx.mount(" in source and "wheelZoom: false" in source
    assert "ux.release(c)" in source  # deleting a boundary keeps its contents
    assert "function scEsc(" in source


def test_packaged_copies_match():
    for rel in MIRRORED:
        assert (ROOT / rel).read_bytes() == (ROOT / "icdev" / rel).read_bytes(), rel
