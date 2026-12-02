# CUI // SP-CTI
"""Migration consolidation -- tools/mdc/, tools/migration/ and tools/govlift/ live in the Migration Canvas now.

docs/features/migration-consolidation.md is the map. These tests hold the parts of it a refactor could quietly undo:
the retired packages stay gone (no second home grows back), GovLift keeps its URLs and tables, there is one wave
planner, every step a Migration Canvas workflow names exists, and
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


# ── step 2: GovLift is part of the Migration Canvas ──────────────────────────


def test_govlift_lives_in_the_canvas_and_nothing_imports_the_old_package():
    for rel in ("tools/govlift", "icdev/tools/govlift"):
        assert not (ROOT / rel).exists(), f"{rel} came back -- its home is tools/migration_canvas/govlift/"
    out = subprocess.run(
        ["git", "grep", "-lE", r"""(tool"?: *"?|python |import |from |import_module\(["'])(icdev\.)?tools[/.]govlift[/. "']""",
         "--", "tools", "args", "tests", "icdev/tools", "icdev/data/args",
         ":!tools/db/migrations", ":!icdev/tools/db/migrations", ":!tests/test_migration_consolidation.py"],
        check=False, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
    )
    assert out.returncode in (0, 1), out.stderr
    assert out.stdout.split() == []


# The URLs are an external contract (bookmarks, e2e suites, operator scripts): the move keeps every one.
GOVLIFT_RULES = {
    "/govlift", "/govlift/workloads", "/govlift/waves", "/govlift/executor", "/govlift/stig", "/govlift/audit",
    "/govlift/workloads/<workload_id>", "/govlift/waves/<wave_id>", "/govlift/migrations/<migration_id>",
    "/govlift/stig/<check_id>", "/api/govlift/overview", "/api/govlift/workloads",
    "/api/govlift/workloads/<workload_id>/status", "/api/govlift/workloads/<workload_id>/assign-wave",
    "/api/govlift/waves", "/api/govlift/waves/<wave_id>/status", "/api/govlift/migrations",
    "/api/govlift/migrations/<mig_id>/start", "/api/govlift/migrations/<mig_id>/complete",
    "/api/govlift/migrations/<mig_id>/rollback", "/api/govlift/stig", "/api/govlift/stig/scan/<workload_id>",
    "/api/govlift/stig/<check_id>/status", "/api/govlift/audit", "/api/govlift/integrations",
    "/govlift/api/iqe-query",
}


def test_the_govlift_blueprint_from_the_canvas_serves_every_govlift_url():
    from flask import Flask

    from tools.migration_canvas.govlift.blueprint import create_govlift_blueprint

    app = Flask(__name__)
    app.register_blueprint(create_govlift_blueprint())
    rules = {r.rule for r in app.url_map.iter_rules() if r.endpoint.startswith("govlift.")}
    assert rules == GOVLIFT_RULES


# Never drop data: the move renames code, not tables.
GOVLIFT_TABLES = {
    "govlift_workloads", "govlift_waves", "govlift_migrations", "govlift_stig_checks", "govlift_audit_log",
    "govlift_integrations", "govlift_rollback_events", "govlift_compliance_artifacts", "govlift_ato_boundaries",
    "govlift_supply_chain_risks", "govlift_runbook_templates", "govlift_runbooks", "govlift_runbook_executions",
    "govlift_runbook_step_results", "govlift_marketplace_items",
}


def test_govlift_init_from_the_canvas_keeps_every_govlift_table(tmp_path, monkeypatch):
    import sqlite3

    db_path = tmp_path / "icdev.db"
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(db_path))
    from tools.migration_canvas.govlift.db.init_db import init_govlift_db

    init_govlift_db()
    conn = sqlite3.connect(str(db_path))
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert {t for t in tables if t.startswith("govlift_")} == GOVLIFT_TABLES


# ONE wave planner: the canvas's, dependency-aware. Anything else that decides wave membership is a second planner.
_PLANNER_FUNCS = {"auto_assign_waves", "plan_waves", "generate_waves"}


def test_there_is_one_wave_planner_and_it_is_the_canvas_one():
    import ast

    owners = set()
    for path in (ROOT / "tools").rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        if any(isinstance(n, ast.FunctionDef) and n.name in _PLANNER_FUNCS for n in tree.body):
            owners.add(path.relative_to(ROOT).as_posix())
    assert owners == {"tools/migration_canvas/wave_planner.py"}
