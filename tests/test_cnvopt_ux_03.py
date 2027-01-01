# [CUI // SP-CTI]
"""cnvopt-ux-03: drawing connectors, and four defects in the shared diagram module."""
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "tools/dashboard/static/js"
MODULE = JS / "diagram-ux.js"


def _node(expr: str, module: Path = MODULE):
    script = (f"const U=require({json.dumps(str(module))});"
              f"process.stdout.write(JSON.stringify({expr}))")
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def _js(name: str) -> str:
    return (JS / name).read_text(encoding="utf-8")


def test_a_pasted_link_carries_its_bend_points_with_it():
    nodes = "[{id:'a',x:0,y:0},{id:'b',x:100,y:0}]"
    edges = "[{source:'a',target:'b',vertices:[{x:50,y:40}]}]"
    got = _node(f"(()=>{{let n=0;const e={edges};"
                f"return [U.planPaste({nodes},e,['a','b'],30,()=>'n'+(++n)).edges[0].vertices,e[0].vertices];}})()")
    assert got == [[{"x": 80, "y": 70}], [{"x": 50, "y": 40}]]   # the copy moved, the original did not
    assert "c.set('vertices', offsetPoints(c.get('vertices'), 30 * pastes))" in _js("diagram-ux.js")


def test_default_connector_asks_for_the_editors_own_router_back():
    assert _node("U.linkSpec({routing:''})") == {"reset": True}
    assert _node("U.linkSpec({})") == {}
    assert "reset" not in _node("U.linkSpec({routing:'orthogonal'})")


def test_restacking_moves_everything_above_the_containers_without_reordering():
    assert _node("U.liftAbove([], [-5, 0, 7])") == 0        # no container, nothing to clear
    assert _node("U.liftAbove([-1000], [-999, 0, 3])") == 0  # already clear, z <= 0 included
    assert _node("U.liftAbove([-1000,-990], [-999, -2, 4])") == 10
    assert _node("U.liftAbove([-1000], [-1001, 5])") == 2


def test_a_half_drawn_connector_is_never_serialized():
    cells = ("[{type:'standard.Link',id:'done',source:{id:'a'},target:{id:'b'}},"
             "{type:'standard.Link',id:'drawing',source:{id:'a'},target:{x:1,y:2}}]")
    got = _node(f"U.serialize({cells}).edges", JS / "pdc-graph.js")
    assert [e["id"] for e in got] == ["done"]
    assert "cell.isLink() && cell.get('source')?.id && cell.get('target')?.id" in _js("design-canvas.js")
    assert "!(c.get('source')?.id && c.get('target')?.id))) return;" in _js("design-canvas.js")


def test_each_editor_enables_drawing():
    for name in ("security-canvas.js", "design-canvas.js", "pipeline-canvas-core.js"):
        assert "connect: true," in _js(name), name


def test_the_module_guards_what_can_be_connected_and_releases_a_focused_field():
    src = _js("diagram-ux.js")
    assert "to.model.isElement() && from !== to" in src
    assert "paper.on('cell:pointerdown blank:pointerdown'" in src
    assert "activeElement?.blur" not in _js("design-canvas.js")   # the shared one replaced it


def test_packaged_copies_match():
    for name in ("diagram-ux.js", "design-canvas.js", "security-canvas.js",
                 "pipeline-canvas-core.js", "pdc-graph.js"):
        assert (ROOT / "icdev/tools/dashboard/static/js" / name).read_bytes() == (JS / name).read_bytes(), name
