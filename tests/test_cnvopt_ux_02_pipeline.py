# [CUI // SP-CTI]
"""cnvopt-ux-02: diagram editing on the Pipeline Design Canvas.

Grouping boxes are drawing, not design: no analysis, validation or CI export
may count them, and moving things around is not a design change.
"""
import json
import shutil
import subprocess
from pathlib import Path

from tools.pipeline.blueprint import _without_layout, parse_graph_json
from tools.pipeline.constants import analysis_graph, is_container_node
from tools.pipeline.deploy_generator import generate_deploy_bundle
from tools.pipeline.export import export_pipeline
from tools.pipeline.premerge_runner import run_premerge

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "tools/dashboard/static/js"

PLAIN = {
    "nodes": [
        {"id": "ci", "type": "cicd-gitlab", "label": "GitLab CI", "x": 10, "y": 10, "config": {}},
        {"id": "dep", "type": "deploy-canary", "label": "Canary", "x": 300, "y": 10, "config": {}},
    ],
    "edges": [{"id": "e", "source": "ci", "target": "dep"}],
}
DRAWN = {
    "nodes": [
        {"id": "z", "type": "group-zone", "label": "Security scan zone", "x": 0, "y": 0,
         "width": 320, "height": 220, "config": {}},
        {"id": "b", "type": "boundary-box", "label": "Test & Scan", "x": 0, "y": 0, "config": {}},
        dict(PLAIN["nodes"][0], parent="z", x=40, y=60),
        PLAIN["nodes"][1],
    ],
    "edges": [
        dict(PLAIN["edges"][0], routing="orthogonal", srcSide="right", vertices=[{"x": 1, "y": 2}]),
        {"id": "g", "source": "z", "target": "dep"},
    ],
    "titleBlock": {"title": "Demo"},
}


def test_analysis_sees_no_containers_and_the_stored_graph_is_untouched():
    before = json.dumps(DRAWN)
    graph = analysis_graph(DRAWN)
    assert [n["id"] for n in graph["nodes"]] == ["ci", "dep"]
    assert [e["id"] for e in graph["edges"]] == ["e"]
    assert "titleBlock" not in graph and json.dumps(DRAWN) == before
    assert is_container_node({"type": "group-stage"}) and not is_container_node({"type": "boundary-govcloud"})


def test_request_handlers_read_the_analysis_graph_unless_they_draw():
    raw = json.dumps(DRAWN)
    assert len(parse_graph_json(raw)["nodes"]) == 2
    assert len(parse_graph_json(raw, keep_containers=True)["nodes"]) == 4


def test_drawing_changes_are_not_design_changes():
    assert _without_layout(json.dumps(DRAWN)) == _without_layout(json.dumps(PLAIN))
    reordered = dict(PLAIN, nodes=PLAIN["nodes"][::-1])
    assert _without_layout(reordered) == _without_layout(PLAIN)
    renamed = dict(PLAIN, nodes=[dict(PLAIN["nodes"][0], label="Other"), PLAIN["nodes"][1]])
    assert _without_layout(renamed) != _without_layout(PLAIN)


def test_code_exports_skip_containers_and_pictures_keep_them():
    for fmt in ("gitlab_ci", "github_actions", "jenkinsfile", "tekton", "azure_pipelines",
                "csv", "cloudformation", "bicep"):
        content = export_pipeline(DRAWN, "demo", fmt)["content"]
        assert "Security scan zone" not in content and "group-zone" not in content, fmt
    for fmt in ("svg", "drawio"):
        content = export_pipeline(DRAWN, "demo", fmt)["content"]
        assert "Security scan zone" in content and "320" in content, fmt
        assert content.index("Security scan zone") < content.index("GitLab CI"), fmt


def test_deploy_bundle_and_premerge_ignore_containers():
    bundle = generate_deploy_bundle(DRAWN, "demo", target_csp="aws")
    assert "group-zone" not in json.dumps(bundle, default=str)
    assert run_premerge(DRAWN) == run_premerge(PLAIN)


def _node(expr: str):
    script = (f"const I=require({json.dumps(str(STATIC / 'diagram-icons-pipeline.js'))});"
              f"process.stdout.write(JSON.stringify({expr}))")
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_every_palette_type_has_an_icon():
    from tools.pipeline.constants import PIPELINE_OBJECTS

    types = sorted({item["type"] for items in PIPELINE_OBJECTS.values() for item in items})
    names = _node(f"{json.dumps(types)}.map((t)=>I.glyphName(t))")
    generic = [t for t, n in zip(types, names) if n == "generic"]
    assert len(generic) < len(types) * 0.15, generic
    assert _node("['scm-gitlab','scan-trivy','sign-cosign','group-zone'].map((t)=>I.glyphName(t))") == [
        "branch", "scan", "sign", "zone"]
    assert "#123456" in _node("I.svg('cicd-gitlab','#123456')")
    assert "<script" not in _node("I.svg('x','\"><script>')")


def test_canvas_loads_the_shared_module_before_the_editor():
    html = (ROOT / "tools/dashboard/templates/pipeline/canvas.html").read_text(encoding="utf-8")
    core = html.index("js/pipeline-canvas-core.js")
    assert html.index("js/diagram-ux.js") < core and html.index("js/diagram-icons-pipeline.js") < core
    js = (STATIC / "pipeline-canvas-core.js").read_text(encoding="utf-8")
    assert "wheelZoom: false" in js and "ux.restore(data)" in js
