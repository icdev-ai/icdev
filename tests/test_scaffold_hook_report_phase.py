# CUI // SP-CTI
"""Item 4: the scaffold template's PreToolUse ``|| true`` -- the report-only phase.

The template a project gets from ``icdev init`` wraps the hook as ``… pre_tool_use.py ||
true``. The wrapper was kept because the packaged hook used to exit 1 on every call in a
project with no ``tools/`` tree; exa-bench-10 ships its implementation beside it. The
owner's decision is a report-only phase before the wrapper goes:
- this pins that the packaged hook now runs, and refuses correctly, in such a project;
- every refusal is recorded in ``.tmp/pretooluse_refusals.jsonl`` even while ``|| true``
  discards the exit status, so the would-have-blocked rate can be surveyed;
- the wrapper stays until the owner arms it.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "icdev" / "data" / "claude_bootstrap" / "claude"
DANGER = {"tool_name": "Bash", "tool_input": {"command": "rm -rf " + "/"}}
BENIGN = {"tool_name": "Bash", "tool_input": {"command": "ls -la"}}


@pytest.fixture()
def project(tmp_path):
    """A project the way `icdev init` lays one out: .claude/hooks, no tools/."""
    shutil.copytree(BOOT / "hooks", tmp_path / ".claude" / "hooks")
    assert not (tmp_path / "tools").exists()
    return tmp_path


def _env():
    return {k: v for k, v in os.environ.items() if not k.startswith("ICDEV_")}


def _run_hook(project, payload, wrapped=False):
    hook = project / ".claude" / "hooks" / "pre_tool_use.py"
    if wrapped:  # exactly the template's command line
        cmd = ["bash", "-c", f'"{sys.executable}" "{hook}" || true']
    else:
        cmd = [sys.executable, str(hook)]
    return subprocess.run(cmd, input=json.dumps(payload), capture_output=True, text=True,
                          cwd=project, env=_env(), timeout=60)


def _refusals(project):
    log = project / ".tmp" / "pretooluse_refusals.jsonl"
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def test_the_packaged_hook_runs_and_refuses_without_a_tools_tree(project):
    p = _run_hook(project, DANGER)
    assert p.returncode == 2, p.stderr
    assert "BLOCKED" in p.stderr and "Traceback" not in p.stderr
    assert not (project / ".tmp" / "pretooluse_internal_errors.jsonl").exists()


def test_a_benign_call_passes_and_records_nothing(project):
    assert _run_hook(project, BENIGN).returncode == 0
    assert _refusals(project) == []


def test_under_the_template_wrapper_the_refusal_is_recorded_not_enforced(project):
    p = _run_hook(project, DANGER, wrapped=True)
    assert p.returncode == 0  # the report-only phase: || true discards the 2
    (rec,) = _refusals(project)
    assert rec["check"] == "dangerous_rm" and rec["tool_name"] == "Bash"
    assert rec["input_sha256"] and "rm -rf" in rec["input_excerpt"]


def test_the_template_still_carries_the_wrapper_until_the_owner_arms_it():
    template = (BOOT / "settings.json.template").read_text(encoding="utf-8")
    assert "pre_tool_use.py || true" in template
    from tools.installer import prebuild_bootstrap as pb
    assert "report-only" in pb._settings_template_text.__doc__.lower()
