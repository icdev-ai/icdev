# [CUI // SP-CTI]
"""cnvopt-ux-02: diagram-ux.js wired into the design-canvas.js editors."""
import importlib
import json
import shutil
import subprocess
import xml.dom.minidom
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "tools/dashboard/static/js"
CANVASES = ("infra", "data", "boundary", "observability", "migration")


def _node(module: str, expr: str):
    # design-canvas.js is a browser script: stub the two globals it touches on load.
    script = ("global.window={};global.document={addEventListener(){}};"
              f"const M=require({json.dumps(str(JS / module))});"
              f"process.stdout.write(JSON.stringify({expr}))")
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def _palette_types():
    types = []

    def walk(value):
        if isinstance(value, dict):
            if "type" in value:
                types.append(value["type"])
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    for name in CANVASES:
        module = importlib.import_module(f"tools.{name}_canvas.constants")
        walk(getattr(module, f"{name.upper()}_OBJECTS"))
    return types


def test_every_palette_type_has_its_own_icon_family():
    types = _palette_types()
    assert len(types) > 300
    got = _node("diagram-icons-design.js",
                f"{json.dumps(types)}.map(t=>[t,M.glyphName(t),!!M.GLYPHS[M.glyphName(t)],M.dataUri(t)])")
    for node_type, glyph, drawn, uri in got:
        assert drawn, (node_type, glyph)
        # "group" is the container glyph and the fallback: only containers may use it.
        assert (glyph == "group") == node_type.startswith(("bnd-", "wave-"))
        xml.dom.minidom.parseString(unquote(uri.split(",", 1)[1]))


def test_nesting_reads_parent_parent_boundary_and_contained_nodes():
    nodes = json.dumps([
        {"id": "big", "type": "bnd-ato", "width": 900, "height": 900, "contained_nodes": ["a", "small"]},
        {"id": "small", "type": "boundary-dmz", "contained_nodes": ["a", "big"]},
        {"id": "a", "type": "sys-internal"},
        {"id": "b", "type": "sys-internal", "properties": {"parent_boundary": "big"}},
        {"id": "c", "type": "sys-internal", "parent": "small"},
        {"id": "d", "type": "sys-internal", "parent": "a"},
    ])
    got = _node("design-canvas.js", f"M.nestingOf({nodes})")
    # smallest listing boundary wins, the cycle big<->small is cut, a non-boundary is not a parent
    assert got == {"big": "small", "a": "small", "b": "big", "c": "small"}


def test_membership_is_rewritten_only_for_moved_nodes():
    nodes = [
        {"id": "z", "type": "bnd-ato", "contained_nodes": ["a", "keep"]},
        {"id": "y", "type": "bnd-dmz"},
        {"id": "a", "type": "sys-internal", "properties": {"parent_boundary": "z", "k": 1}},
        {"id": "keep", "type": "sys-internal"},
    ]
    assert _node("design-canvas.js", f"M.syncMembership({json.dumps(nodes)},{{}})") == nodes
    got = {n["id"]: n for n in _node("design-canvas.js", f"M.syncMembership({json.dumps(nodes)},{{a:'y'}})")}
    assert got["z"]["contained_nodes"] == ["keep"]
    assert got["y"]["contained_nodes"] == ["a"]
    assert got["a"]["properties"] == {"parent_boundary": "y", "k": 1}
    out = _node("design-canvas.js", f"M.syncMembership({json.dumps(nodes)},{{a:null}})")
    assert out[2]["properties"] == {"k": 1}


def test_templates_load_the_modules_before_the_editor_and_mirrors_match():
    scripts = ["vendor/dagre.min.js", "diagram-ux.js", "diagram-icons-design.js", "design-canvas.js"]
    files = [JS / "design-canvas.js", JS / "diagram-icons-design.js"]
    for name in CANVASES:
        template = ROOT / f"tools/dashboard/templates/{name}_canvas/canvas.html"
        html = template.read_text(encoding="utf-8")
        positions = [html.index(f"/static/js/{s}\"") for s in scripts]
        assert positions == sorted(positions), name
        files.append(template)
    for path in files:
        assert (ROOT / "icdev" / path.relative_to(ROOT)).read_bytes() == path.read_bytes(), path
