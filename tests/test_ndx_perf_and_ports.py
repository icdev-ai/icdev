"""ndx-perf-01 / ndx-port-01: batched diagram load and per-side link attachment."""
import io
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from tools.network.export_import import to_drawio
from tools.network.visio_export import export_vsdx

JS = Path(__file__).resolve().parents[1] / "tools/dashboard/static/js/network-canvas.js"
GRAPH = {
    "nodes": [{"id": "a", "type": "router", "label": "A", "x": 0, "y": 0},
              {"id": "b", "type": "router", "label": "B", "x": 400, "y": 300}],
    "edges": [{"id": "e", "source": "a", "target": "b", "config": {"srcSide": "bottom", "tgtSide": "left"}}],
}


def test_loading_a_diagram_renders_once():
    src = JS.read_text(encoding="utf-8")
    body = src[src.index("function loadGraphJSON("):src.index("function _buildGraph(")]
    assert body.index("paper.freeze()") < body.index("_buildGraph(data)") < body.index("paper.unfreeze()")
    assert "finally" in body


def test_drawio_keeps_the_chosen_sides():
    xml = to_drawio(GRAPH, "t")
    assert "exitX=0.5;exitY=1;" in xml and "entryX=0;entryY=0.5;" in xml


def test_vsdx_connector_starts_and_ends_on_the_chosen_sides():
    with zipfile.ZipFile(io.BytesIO(export_vsdx("t", GRAPH))) as z:
        page = ET.fromstring(z.read("visio/pages/page1.xml"))
    ns = "{http://schemas.microsoft.com/office/visio/2012/main}"
    shapes = [{c.get("N"): c.get("V") for c in s.findall(ns + "Cell")} for s in page.find(ns + "Shapes")]
    a, b, line = shapes
    assert abs(float(line["BeginX"]) - float(a["PinX"])) < 0.01 # bottom: centred horizontally
    assert float(line["BeginY"]) < float(a["PinY"])   # Visio's y axis points up
    assert abs(float(line["EndY"]) - float(b["PinY"])) < 0.01 # left: centred vertically
    assert float(line["EndX"]) < float(b["PinX"])


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_layout_fits_containers_around_their_contents():
    js = JS.parent
    script = f"""
const dagre = require({json.dumps(str(js / "vendor/dagre.min.js"))});
const icons = require({json.dumps(str(js / "network-icons.js"))});
const item = (id, parent) => ({{id, parent, width: 110, height: 70}});
const items = [item('vpc', null), item('subnet', 'vpc'), item('a', 'subnet'), item('b', 'subnet'),
  item('lone', 'vpc'), item('edge', null)];
console.log(JSON.stringify(icons.layoutPlan(items, [{{source: 'edge', target: 'a'}}], dagre, 'TB')));
"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
    plan = json.loads(out)

    def inside(child, parent):
        c, p = plan[child], plan[parent]
        return (p["x"] < c["x"] and c["x"] + c["width"] < p["x"] + p["width"]
                and p["y"] + 50 < c["y"] and c["y"] + c["height"] < p["y"] + p["height"])

    def apart(one, two):
        a, b = plan[one], plan[two]
        return (a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"]
                or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"])

    assert inside("subnet", "vpc") and inside("lone", "vpc")
    assert inside("a", "subnet") and inside("b", "subnet")
    assert apart("a", "b") and apart("subnet", "lone") and apart("edge", "vpc")
