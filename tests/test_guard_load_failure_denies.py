# CUI // SP-CTI
"""A guard that cannot LOAD its own checks denies, in every fail-mode (R30f).

T1-06 made a check that RAISES while deciding fail per ``ICDEV_PRETOOLUSE_FAIL_MODE``
(``report``, the default, records it and allows the call). That rule was also applied
when the hook could not LOAD ``shared_checks.py`` at all -- and that is how every
generated child app ran open: tools/hooks shipped empty (R30e), the hook could not load
its implementation, and report mode allowed every call. A guard that cannot load is not
a guard: it now exits 2 whatever the mode, in the repo hook and the packaged one.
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
HOOKS = {
    "repo": ROOT / ".claude" / "hooks",
    "packaged": ROOT / "icdev" / "data" / "claude_bootstrap" / "claude" / "hooks",
}


def _scratch_child(tmp_path, which):
    """A project with the hooks installed and shared_checks.py DELETED."""
    dest = tmp_path / ".claude" / "hooks"
    shutil.copytree(HOOKS[which], dest)
    (dest / "shared_checks.py").unlink(missing_ok=True)
    assert not (tmp_path / "tools").exists()
    return dest / "pre_tool_use.py"


def _run(hook, cwd, command, mode):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ICDEV_")}
    if mode:
        env["ICDEV_PRETOOLUSE_FAIL_MODE"] = mode
    return subprocess.run([sys.executable, str(hook)],
                          input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
                          capture_output=True, text=True, cwd=cwd, env=env, timeout=60)


@pytest.mark.parametrize("which", sorted(HOOKS))
@pytest.mark.parametrize("mode", [None, "report", "enforce"], ids=["default", "report", "enforce"])
def test_an_unloadable_guard_denies_a_destructive_call(tmp_path, which, mode):
    hook = _scratch_child(tmp_path, which)
    p = _run(hook, tmp_path, "rm -rf " + "/", mode)
    assert p.returncode == 2, p.stderr
    assert "could not load its own checks" in p.stderr


@pytest.mark.parametrize("which", sorted(HOOKS))
def test_it_denies_every_call_until_it_can_load(tmp_path, which):
    hook = _scratch_child(tmp_path, which)
    assert _run(hook, tmp_path, "ls", "report").returncode == 2


def test_the_load_failure_is_recorded(tmp_path):
    hook = _scratch_child(tmp_path, "packaged")
    _run(hook, tmp_path, "ls", None)
    log = tmp_path / ".tmp" / "pretooluse_internal_errors.jsonl"
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert rows and rows[-1]["mode"] == "load_failure"


def test_a_loadable_guard_still_allows_a_benign_call(tmp_path):
    shutil.copytree(HOOKS["packaged"], tmp_path / ".claude" / "hooks")
    assert _run(tmp_path / ".claude" / "hooks" / "pre_tool_use.py", tmp_path, "ls", None).returncode == 0
