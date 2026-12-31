# [CUI // SP-CTI]
"""ndx box/edit/ent: containers, alignment helpers and high-fidelity draw.io."""
import io
import json
import shutil
import subprocess
import xml.dom.minidom
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from tools.network.export_import import import_drawio, to_drawio
from tools.network.visio_export import export_vsdx


def test_vsdx_shapes_have_geometry_and_connectors_reach_them():
    page = zipfile.ZipFile(io.BytesIO(export_vsdx("t", GRAPH))).read("visio/pages/page1.xml").decode("utf-8")
    ns = "{http://schemas.microsoft.com/office/visio/2012/main}"
    root = ET.fromstring(page)
    shapes = root.find(ns + "Shapes").findall(ns + "Shape")
    cells = [{c.get("N"): c.get("V") for c in s.findall(ns + "Cell")} for s in shapes]
    assert all(s.find(f"{ns}Section[@N='Geometry']") is not None for s in shapes)
    # containers come first, outermost first, at their real size
    assert [s.findtext(ns + "Text") for s in shapes[:3]] == ["VPC", "public", "web"]
    assert float(cells[0]["Width"]) == round(500 / 96, 3)
    assert cells[3]["BeginX"] != "0" and cells[3]["EndX"] != "1"
    assert len(root.find(ns + "Connects")) == 2

def test_vsdx_package_has_nothing_from_the_2003_format():
    twice = {"nodes": [dict(n, label="Subnet") for n in GRAPH["nodes"]], "edges": []}
    package = zipfile.ZipFile(io.BytesIO(export_vsdx('a <"&"> b', twice)))
    types = package.read("[Content_Types].xml").decode("utf-8")
    for name in package.namelist():
        xml.dom.minidom.parseString(package.read(name))
        if not name.endswith(".rels") and name != "[Content_Types].xml":
            assert f'PartName="/{name}"' in types, name
    assert b"DocumentProperties" not in package.read("visio/document.xml")
    assert b"NameU=" not in package.read("visio/pages/page1.xml")


ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "tools/dashboard/static/js"

GRAPH = {
    "nodes": [
        {"id": "h", "label": "web", "type": "server", "x": 160, "y": 180, "parent": "s", "config": {}},
        {"id": "v", "label": "VPC", "type": "box-vpc", "x": 100, "y": 100, "config": {"_width": 500, "_height": 320}},
        {"id": "s", "label": "public", "type": "box-subnet", "x": 130, "y": 150, "parent": "v", "config": {}},
    ],
    "edges": [{"id": "e", "source": "h", "target": "v", "config": {"routing": "orthogonal"}}],
}


def test_vsdx_property_rows_are_named_not_indexed():
    """Visio identifies Property rows by N alone, as in files it saves itself."""
    graph = {"nodes": [{"id": "r", "type": "router", "label": "R", "x": 0, "y": 0,
                        "config": {"vendor": "Cisco", "model": "ASR"}}], "edges": []}
    with zipfile.ZipFile(io.BytesIO(export_vsdx("t", graph))) as z:
        page = ET.fromstring(z.read("visio/pages/page1.xml"))
    ns = "{http://schemas.microsoft.com/office/visio/2012/main}"
    rows = [r for s in page.iter(ns + "Section") if s.get("N") == "Property" for r in s]
    assert rows
    assert all(r.get("N") and r.get("IX") is None for r in rows)


def _node(expr: str):
    script = (f"const I=require({json.dumps(str(JS / 'network-icons.js'))});"
              f"process.stdout.write(JSON.stringify({expr}))")
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_drawio_keeps_container_nesting_and_positions():
    xml_text = to_drawio(GRAPH, "t", {"server": "<svg xmlns='http://www.w3.org/2000/svg'/>"})
    xml.dom.minidom.parseString(xml_text)
    assert "container=1" in xml_text and "image=data:image/svg+xml," in xml_text
    assert "orthogonalEdgeStyle" in xml_text
    nodes = {n["id"]: n for n in import_drawio(xml_text)["nodes"]}
    assert nodes["s"]["parent"] == "v" and nodes["h"]["parent"] == "s"
    assert (nodes["s"]["x"], nodes["s"]["y"]) == (130, 150)
    assert nodes["v"]["config"] == {"_width": 500.0, "_height": 320.0}


def test_align_and_distribute():
    rects = json.dumps([{"id": "a", "x": 0, "y": 0, "w": 10, "h": 10},
                        {"id": "b", "x": 15, "y": 30, "w": 10, "h": 10},
                        {"id": "c", "x": 90, "y": 50, "w": 10, "h": 10}])
    assert _node(f"I.arrange({rects},'top').c") == {"x": 90, "y": 0}
    assert _node(f"I.arrange({rects},'distribute-h').b") == {"x": 45, "y": 30}


def test_guides_snap_only_within_tolerance():
    moving = json.dumps({"x": 103, "y": 400, "w": 10, "h": 10})
    others = json.dumps([{"x": 100, "y": 0, "w": 10, "h": 10}])
    assert _node(f"I.guides({moving},{others},6)") == {"dx": -3, "dy": 0, "x": 100, "y": None}


def test_favorites_and_recent():
    assert _node("I.toggleFavorite(I.toggleFavorite([],'router'),'router')") == []
    assert _node("I.pushRecent(['a','b'],'b',2)") == ["b", "a"]


def test_template_loads_the_ux_module_after_the_canvas():
    html = (ROOT / "tools/dashboard/templates/network/canvas.html").read_text(encoding="utf-8")
    assert html.index("js/network-canvas.js") < html.index("js/network-canvas-ux.js")
