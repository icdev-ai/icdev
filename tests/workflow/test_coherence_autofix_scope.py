# [TEMPLATE: CUI // SP-CTI]
"""`coherence_checker --fix` stays inside the change and never writes outside it (T2-12).

Three of the four "auto" fixers reached beyond the change:
* `_autofix_imports` ran `ruff --fix` over the whole `tools/` tree (and swallowed every
  error with `except Exception: pass`);
* `_autofix_append_only` rewrote `APPEND_ONLY_TABLES` in `.claude/hooks/pre_tool_use.py`
  with a regex -- a security hook edited by a linter;
* `_autofix_manifest` appended placeholder "Auto-registered" rows to tools/manifest.md
  for tools the change did not touch (14 unrelated rows, once, from one test run; and
  `tests/test_coherence_sweep_timeout.py` still did it on every run).
`run_checks(autofix=True)` is also called from product code (self_heal_analyzer,
marketplace install_manager), so this was not only a developer-run risk.

Now: the imports fixer runs ruff only on the changed `.py` files (and not at all
without a changed-file scope), reports a ruff failure instead of swallowing it; the
hook and manifest fixers are gone (their checks are `skip` tier).
"""
from __future__ import annotations

import hashlib
import importlib
import subprocess

import pytest

cc = importlib.import_module("tools.workflow.coherence_checker")
ROOT = cc.PROJECT_ROOT


def _check(check_id="import_usage"):
    return cc.CoherenceCheck(check_id, check_id, "fail", [], [], ["x"], [], "unused import")


@pytest.fixture
def ruff_calls(monkeypatch):
    calls = []

    def _fake(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(cc.subprocess, "run", _fake)
    return calls


def test_ruff_fix_touches_only_the_changed_python_files(ruff_calls):
    changed = [ROOT / "tools" / "workflow" / "coherence_checker.py", ROOT / "README.md"]
    fixes = cc._autofix_imports(_check(), changed)
    assert len(ruff_calls) == 1
    cmd = ruff_calls[0]
    assert str(ROOT / "tools") not in cmd, "must never fix the whole tools/ tree"
    assert str(changed[0]) in cmd and str(changed[1]) not in cmd
    assert fixes


def test_no_changed_file_scope_means_no_fix(ruff_calls):
    assert cc._autofix_imports(_check(), None) == []
    assert cc._autofix_imports(_check(), []) == []
    assert ruff_calls == []


def test_a_ruff_failure_is_reported_not_swallowed(monkeypatch):
    def _boom(cmd, **kw):
        raise FileNotFoundError("ruff")
    monkeypatch.setattr(cc.subprocess, "run", _boom)
    fixes = cc._autofix_imports(_check(), [ROOT / "tools" / "workflow" / "coherence_checker.py"])
    assert fixes and "could not run" in fixes[0]


def test_hook_and_manifest_fixers_are_gone():
    assert set(cc._AUTOFIX_HANDLERS) == {"import_usage", "ruff_lint"}
    assert cc._FIX_REGISTRY["append_only"] != "auto"
    assert cc._FIX_REGISTRY["manifest"] != "auto"
    assert not hasattr(cc, "_autofix_append_only") and not hasattr(cc, "_autofix_manifest")


def _digest(rel):
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()


def test_autofix_run_leaves_the_hook_and_the_manifest_untouched():
    watched = [".claude/hooks/pre_tool_use.py", "tools/manifest.md"]
    before = {p: _digest(p) for p in watched}
    cc.run_checks(selected=["append_only", "manifest"], autofix=True)
    assert {p: _digest(p) for p in watched} == before
