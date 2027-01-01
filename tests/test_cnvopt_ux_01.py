# [CUI // SP-CTI]
"""cnvopt-ux-01: the canvas-agnostic diagram editing module, under node."""
import json
import shutil
import subprocess
import xml.dom.minidom
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "tools/dashboard/static/js/diagram-ux.js"


def _node(expr: str):
    script = (f"const U=require({json.dumps(str(MODULE))});"
              f"process.stdout.write(JSON.stringify({expr}))")
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_align_and_distribute():
    rects = json.dumps([{"id": "a", "x": 0, "y": 0, "w": 10, "h": 10},
                        {"id": "b", "x": 20, "y": 40, "w": 10, "h": 10},
                        {"id": "c", "x": 90, "y": 5, "w": 10, "h": 10}])
    assert _node(f"U.arrange({rects},'left').c") == {"x": 0, "y": 5}
    assert _node(f"U.arrange({rects},'distribute-h').b") == {"x": 45, "y": 40}
    assert _node(f"U.arrange({rects}.slice(0,1),'left')") == {}


def test_guides_snap_edges_to_edges_only():
    other = "[{x:100,y:100,w:50,h:50}]"
    assert _node(f"U.guides({{x:103,y:300,w:50,h:50}},{other})") == {"dx": -3, "dy": 0, "x": 100, "y": None}
    assert _node(f"U.guides({{x:300,y:140,w:20,h:20}},{other}).y") is None


def test_layout_sizes_containers_round_their_contents_with_and_without_dagre():
    items = "[{id:'z'},{id:'a',parent:'z',width:100,height:60},{id:'b',parent:'z',width:100,height:60}]"
    dagre = json.dumps(str(ROOT / "tools/dashboard/static/js/vendor/dagre.min.js"))
    for lib in ("null", f"require({dagre})"):
        plan = _node(f"U.layoutPlan({items},[{{source:'a',target:'b'}}],{lib},'TB')")
        box = plan["z"]
        for child in (plan["a"], plan["b"]):
            assert box["x"] < child["x"] and child["x"] + child["width"] < box["x"] + box["width"]
            assert box["y"] < child["y"] and child["y"] + child["height"] < box["y"] + box["height"]
        assert plan["a"] != plan["b"]


def test_paste_takes_contents_and_internal_links_with_new_ids():
    nodes = "[{id:'z',x:0,y:0},{id:'a',parent:'z',x:5,y:5},{id:'out',x:9,y:9}]"
    edges = "[{id:'e',source:'z',target:'a'},{id:'f',source:'a',target:'out'}]"
    got = _node(f"(()=>{{let n=0;return U.planPaste({nodes},{edges},['z'],30,()=>'n'+(++n));}})()")
    assert got["nodes"] == [{"id": "n1", "x": 30, "y": 30}, {"id": "n2", "parent": "n1", "x": 35, "y": 35}]
    assert got["edges"] == [{"id": "n3", "source": "n1", "target": "n2"}]


def test_zoom_keeps_the_point_under_the_cursor():
    view = _node("U.zoomAt({s:1,tx:10,ty:20},210,120,2,0.1,4)")
    assert view == {"s": 2, "tx": -190, "ty": -80}
    assert _node("U.zoomAt({s:3,tx:0,ty:0},0,0,10,0.1,4).s") == 4


def test_smallest_container_and_palette_helpers():
    boxes = "[{id:'big',x:0,y:0,w:500,h:500},{id:'small',x:0,y:0,w:100,h:100}]"
    assert _node(f"U.smallestContainer({{id:'n',x:10,y:10,w:20,h:20}},{boxes})") == "small"
    assert _node(f"U.smallestContainer({{id:'n',x:900,y:10,w:20,h:20}},{boxes})") is None
    assert _node("U.matchPalette('fire net','ctrl-firewall','Network firewall')") is True
    assert _node("U.matchPalette('fire db','ctrl-firewall','Firewall')") is False
    assert _node("U.pushRecent(['a','b','c'],'c',2)") == ["c", "a"]
    assert _node("U.toggleFavorite(U.toggleFavorite([],'a'),'a')") == []


def test_link_spec_pins_sides_and_picks_the_side_aware_router():
    spec = _node("U.linkSpec({routing:'orthogonal',srcSide:'right',tgtSide:''})")
    assert spec["router"]["name"] == "rightAngle"
    assert spec["source"]["anchor"] == {"name": "right"} and spec["target"] == {}
    assert _node("U.linkSpec({routing:'orthogonal'}).router.name") == "orthogonal"
    assert _node("U.linkSpec({routing:'straight'}).router") is None
    assert _node("U.linkSpec({})") == {}


def test_stored_fields_are_added_without_replacing_the_editor_payload():
    data = ("{nodes:[{id:'a',type:'t',parent:'gone'}],boundaries:[{id:'z'}],"
            "edges:[{source:'a',target:'z',label:'x'},{source:'a',target:'z'}]}")
    states = ("{nodes:{a:{parent:'z',width:10,height:20},z:{parent:null,width:90,height:80}},"
              "links:[{id:'1',source:'a',target:'z',vertices:[],routing:'curved'},"
              "{id:'2',source:'a',target:'z',srcSide:'top',vertices:[{x:1,y:2}]}]}")
    got = _node(f"U.mergeFields({data},{states},{{title:'T'}},['nodes','boundaries'])")
    assert got["nodes"] == [{"id": "a", "type": "t", "parent": "z", "width": 10, "height": 20}]
    assert got["boundaries"] == [{"id": "z", "width": 90, "height": 80}]
    assert got["edges"] == [
        {"source": "a", "target": "z", "label": "x", "routing": "curved"},
        {"source": "a", "target": "z", "srcSide": "top", "vertices": [{"x": 1, "y": 2}]},
    ]
    assert got["titleBlock"] == {"title": "T"}
    assert "titleBlock" not in _node("U.mergeFields({titleBlock:{}},{nodes:{},links:[]},null)")


def test_model_svg_is_well_formed_escaped_and_draws_containers_first():
    nodes = ("[{id:'a',label:'<web> & \"x\"',x:40,y:60,parent:'z'},"
             "{id:'b',label:'db',x:300,y:60},{id:'z',label:'Zone',x:10,y:10,width:200,height:150}]")
    svg = _node(f"U.modelToSvg({nodes},[{{source:'a',target:'b',routing:'orthogonal'}}],"
                "{titleBlock:{title:'Plan'}})")
    doc = xml.dom.minidom.parseString(svg)
    labels = [t.firstChild.nodeValue for t in doc.getElementsByTagName("text")]
    assert labels[0] == "Zone" and '<web> & "x"' in labels and "Title: Plan" in labels
    assert "H" in doc.getElementsByTagName("path")[1].getAttribute("d")


def test_packaged_copy_matches():
    mirror = ROOT / "icdev/tools/dashboard/static/js/diagram-ux.js"
    assert mirror.read_bytes() == MODULE.read_bytes()
