# [TEMPLATE: CUI // SP-CTI]
"""The PreToolUse guard fails CLOSED when it breaks, not open (T1-06).

`.claude/hooks/pre_tool_use.py::main` ended in `except json.JSONDecodeError:
sys.exit(0)` and `except Exception: sys.exit(0)`: any internal error ALLOWED the call.
And if its implementation (`shared_checks.py`) failed to load, the module died at
import with exit 1 -- which Claude Code treats as a non-blocking error, so the call
went ahead then too. This hook is the only control that sees a call inside a
`--dangerously-skip-permissions` session (D394), so "the guard broke" must not read
as "the guard allowed it".

All three paths now go through one handler that writes a JSONL record and then, by
``ICDEV_PRETOOLUSE_FAIL_MODE``:

* ``enforce``: refuses the call (exit 2) with the reason;
* ``report`` (default, ground rule 4): prints "WOULD HAVE DENIED" and allows (exit 0),
  so the fire rate can be read from the log before arming.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / ".claude" / "hooks" / "pre_tool_use.py"


def _load():
    spec = importlib.util.spec_from_file_location("icdev_hook_fail_closed", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def hook(monkeypatch, tmp_path):
    mod = _load()
    monkeypatch.setattr(mod, "INTERNAL_ERROR_LOG", tmp_path / "errors.jsonl")
    return mod


def _run_main(mod, monkeypatch, stdin: str) -> int:
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    monkeypatch.setattr(sys, "argv", ["pre_tool_use.py"])
    with pytest.raises(SystemExit) as exc:
        mod.main()
    return exc.value.code


def _records(mod):
    return [json.loads(line) for line in mod.INTERNAL_ERROR_LOG.read_text(encoding="utf-8").splitlines()]


# ── malformed input ─────────────────────────────────────────────────────────

def test_malformed_input_is_denied_in_enforce_mode(hook, monkeypatch, capsys):
    monkeypatch.setenv(hook.FAIL_MODE_ENV, "enforce")
    assert _run_main(hook, monkeypatch, "not json") == 2
    assert "failed internally" in capsys.readouterr().err
    assert _records(hook)[0]["mode"] == "enforce"


def test_malformed_input_would_deny_in_report_mode(hook, monkeypatch, capsys):
    monkeypatch.delenv(hook.FAIL_MODE_ENV, raising=False)
    assert _run_main(hook, monkeypatch, "not json") == 0
    assert "WOULD HAVE DENIED" in capsys.readouterr().err
    rec = _records(hook)[0]
    assert rec["mode"] == "report" and "malformed" in rec["reason"]


# ── a check that raises ─────────────────────────────────────────────────────

def _boom(*_a, **_k):
    raise RuntimeError("check exploded")


def test_a_check_that_raises_is_denied_in_enforce_mode(hook, monkeypatch, capsys):
    monkeypatch.setenv(hook.FAIL_MODE_ENV, "enforce")
    monkeypatch.setattr(hook, "check_git_danger", _boom)
    call = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}})
    assert _run_main(hook, monkeypatch, call) == 2
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "check exploded" in err
    assert _records(hook)[0]["tool_name"] == "Bash"


def test_a_check_that_raises_would_deny_in_report_mode(hook, monkeypatch, capsys):
    monkeypatch.delenv(hook.FAIL_MODE_ENV, raising=False)
    monkeypatch.setattr(hook, "check_git_danger", _boom)
    call = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}})
    assert _run_main(hook, monkeypatch, call) == 0
    assert "WOULD HAVE DENIED" in capsys.readouterr().err


def test_a_clean_call_writes_no_error_record(hook, monkeypatch):
    monkeypatch.setenv(hook.FAIL_MODE_ENV, "enforce")
    call = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "README.md"}})
    assert _run_main(hook, monkeypatch, call) == 0
    assert not hook.INTERNAL_ERROR_LOG.exists()


# ── the implementation cannot load ──────────────────────────────────────────

def _orphan_hook(tmp_path: Path) -> Path:
    """A copy of the hook with neither tools/hooks/ nor a packaged shared_checks.py."""
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy2(HOOK, hooks / "pre_tool_use.py")
    return hooks / "pre_tool_use.py"


# R30f (owner decision): a guard that cannot LOAD its checks denies in EVERY mode --
# report mode used to allow it, which is how every generated child ran open.
@pytest.mark.parametrize("mode,expected", [("enforce", 2), ("report", 2)])
def test_unloadable_implementation_is_routed_through_the_handler(tmp_path, mode, expected):
    path = _orphan_hook(tmp_path)
    env = dict(os.environ, ICDEV_PRETOOLUSE_FAIL_MODE=mode)
    proc = subprocess.run(
        [sys.executable, str(path)], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}),
        capture_output=True, text=True, timeout=60, cwd=str(tmp_path), env=env,
    )
    assert proc.returncode == expected, proc.stderr[-600:]
    assert "shared_checks.py" in proc.stderr
    log = tmp_path / ".tmp" / "pretooluse_internal_errors.jsonl"
    assert log.exists() and "FileNotFoundError" in log.read_text(encoding="utf-8")


# ── R30f follow-up: it loads, but is missing part of the interface ──────────

@pytest.mark.parametrize("mode", ["enforce", "report"])
@pytest.mark.parametrize("missing", ["is_dangerous_rm_command", "check_git_danger"])
def test_an_incomplete_implementation_is_denied_in_every_mode(tmp_path, mode, missing):
    """Reviewer, round 17: a shared_checks.py that LOADS but lacks a function the hook
    binds raised AttributeError outside the try -- exit 1, which lets the call
    through even in enforce. One the hook looks up at call time (check_git_danger)
    went through the report-mode handler and was allowed. Both are now a
    guard that cannot run: exit 2, whatever the mode."""
    path = _orphan_hook(tmp_path)
    src = (ROOT / "tools" / "hooks" / "shared_checks.py").read_text(encoding="utf-8")
    (path.parent / "shared_checks.py").write_text(src + f"\ndel {missing}\n", encoding="utf-8")
    # shared_checks.py loads its sibling guard_overrides.py (item 5, #2732): ship it, so
    # the ONLY thing wrong with this implementation is the deleted name.
    shutil.copy2(ROOT / "tools" / "hooks" / "guard_overrides.py", path.parent / "guard_overrides.py")
    env = dict(os.environ, ICDEV_PRETOOLUSE_FAIL_MODE=mode)
    proc = subprocess.run(
        [sys.executable, str(path)], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}),
        capture_output=True, text=True, timeout=60, cwd=str(tmp_path), env=env,
    )
    assert proc.returncode == 2, proc.stderr[-600:]
    assert missing in proc.stderr


def test_the_required_list_covers_every_name_the_hook_reads():
    import re
    text = HOOK.read_text(encoding="utf-8")
    used = set(re.findall(r"shared_checks\.([A-Za-z_]+)", text)) - {"py"}
    assert used <= set(_load()._REQUIRED_SHARED_CHECKS), used - set(_load()._REQUIRED_SHARED_CHECKS)
