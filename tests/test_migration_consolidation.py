# CUI // SP-CTI
"""Migration consolidation -- tools/mdc/ and tools/migration/ live in the Migration Canvas now.

docs/features/migration-consolidation.md is the map. These tests hold the parts of it a refactor could quietly undo:
the retired packages stay gone (no second home grows back), every step a Migration Canvas workflow names exists, and
each moved step accepts the argv the Studio runner actually builds -- the four tools/migration/ steps rejected
``--run-id`` (argparse exit 2), so the ``mdc`` bridge workflow could never run one.
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]

RETIRED = ("tools/mdc", "tools/migration", "icdev/tools/mdc", "icdev/tools/migration")


def _bridge_steps() -> list[dict]:
    from tools.studio.canvas_bridge import get_canvas_workflow_template

    return get_canvas_workflow_template("mdc")["steps"]


def _template_steps() -> list[dict]:
    data = yaml.safe_load((ROOT / "args/workflow_templates/mdc_workflow.yaml").read_text(encoding="utf-8"))
    return data["steps"]


def test_the_retired_packages_are_gone_and_nothing_names_them():
    for rel in RETIRED:
        assert not (ROOT / rel).exists(), f"{rel} came back -- its home is tools/migration_canvas/workflow/"
    # A caller that still RUNS or IMPORTS a retired path fails at run time, not import time: a workflow step
    # (``tool: tools/mdc/x.py`` / ``"tool": "tools/migration/x.py"``), a subprocess (``python tools/...``) or an
    # import. Prose that records where a file came from ("was tools/mdc/...") is history, not a caller.
    out = subprocess.run(
        ["git", "grep", "-lE", r"""(tool"?: *"?|python |import |from )tools[/.](mdc|migration)[/. ]""",
         "--", "tools", "args", "tests", "icdev/tools", "icdev/data/args",
         ":!tools/db/migrations", ":!icdev/tools/db/migrations", ":!tests/test_migration_consolidation.py"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
    )
    assert out.returncode in (0, 1), out.stderr
    assert out.stdout.split() == []


@pytest.mark.parametrize("source", ["bridge", "template"])
def test_every_mdc_workflow_tool_step_exists_in_the_canvas(source):
    steps = _bridge_steps() if source == "bridge" else _template_steps()
    tools = [s["tool"] for s in steps if s.get("node_type", "tool") == "tool" and s.get("tool")]
    assert tools
    for tool in tools:
        assert (ROOT / tool).is_file(), f"{source} step names {tool}, which does not exist"
    first = tools[0]
    assert first == "tools/migration_canvas/workflow/discovery.py"


_MOVED_RUN_STEPS = ("discovery", "wave_export", "runbook_export", "validation")


@pytest.mark.parametrize("name", _MOVED_RUN_STEPS)
def test_a_moved_step_accepts_the_argv_the_studio_runner_builds(name, monkeypatch, capsys):
    from tools.studio.workflow_runner import _build_command

    mod = importlib.import_module(f"tools.migration_canvas.workflow.{name}")
    step = next(s for s in _bridge_steps() if s["tool"].endswith(f"/{name}.py"))
    argv = _build_command(step, "proj-1", "run-1")
    assert "--run-id" in argv                                   # what the runner sends

    seen = {}

    def fake_run(project_id="default"):
        seen["project_id"] = project_id
        return {"status": "success", "artifacts": []}

    monkeypatch.setattr(mod, "run", fake_run)
    monkeypatch.setattr(sys, "argv", [argv[1], *argv[2:]])
    with pytest.raises(SystemExit) as exc:
        mod.main()
    assert exc.value.code == 0
    assert seen == {"project_id": "proj-1"}
    assert json.loads(capsys.readouterr().out)["status"] == "success"


def test_readiness_moved_with_its_no_evidence_rule():
    from tools.migration_canvas.workflow import readiness

    assert readiness._DEFAULT_CHECKS["landing_zone_vpc"] is None   # NOT ASSESSED, never met (PR #2628)


def test_the_migration_intel_assistant_scope_is_its_own_package_not_the_retired_one():
    from tools.dashboard.assistant_config import scope_for_path

    scope = scope_for_path("/migration-intel/goals")
    assert scope == "tools/migration_intelligence/"
    assert (ROOT / scope).is_dir()
