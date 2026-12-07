# CUI // SP-CTI
"""Guard overrides are per-check, justified, expiring and logged; no global off (item 5).

T1-06 parts 2-3, owner decision:
* ``ICDEV_PRETOOLUSE_ENFORCE`` is REMOVED from all four harnesses (the Claude Code
  hook, the other-harness bridge ``harness_guard``, the shell shim that uses it, and
  the OS write sandbox) and from ``agents/guard_parity``: ``=0`` used to stand EVERY
  check down at once.
* a per-check ``ICDEV_<CHECK>_GUARD=0`` is honoured only with
  ``ICDEV_GUARD_OVERRIDE_REASON`` and an unexpired ``ICDEV_GUARD_OVERRIDE_EXPIRES``
  (YYYY-MM-DD); an expired override is refused; every use is logged.
The one implementation is ``tools/hooks/guard_overrides.py``.
"""
from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta, timezone
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.hooks import guard_overrides as go

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / ".claude" / "hooks" / "pre_tool_use.py"
SWITCH = "ICDEV_DANGEROUS_RM_GUARD"
DANGER = {"tool_name": "Bash", "tool_input": {"command": "rm -rf " + "/"}}
TODAY = datetime.now(timezone.utc).date()  # the module judges expiry in UTC
SOON = (TODAY + timedelta(days=7)).isoformat()
JUSTIFIED = {"ICDEV_GUARD_OVERRIDE_REASON": "incident 42: cleaning a scratch volume",
             "ICDEV_GUARD_OVERRIDE_EXPIRES": SOON}


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    for k in list(os.environ):
        if k.startswith("ICDEV_GUARD_OVERRIDE") or k in (SWITCH, "ICDEV_PRETOOLUSE_ENFORCE"):
            monkeypatch.delenv(k, raising=False)
    go._REPORTED.clear()


# ── the rule ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("env,honoured", [
    ({}, False),                                               # switch not set
    ({SWITCH: "0"}, False),                                    # bare
    ({SWITCH: "0", "ICDEV_GUARD_OVERRIDE_REASON": "x"}, False),  # no expiry
    ({SWITCH: "0", "ICDEV_GUARD_OVERRIDE_EXPIRES": SOON}, False),  # no reason
    ({SWITCH: "0", "ICDEV_GUARD_OVERRIDE_REASON": "   ", "ICDEV_GUARD_OVERRIDE_EXPIRES": SOON}, False),
    ({SWITCH: "0", "ICDEV_GUARD_OVERRIDE_REASON": "x", "ICDEV_GUARD_OVERRIDE_EXPIRES": "2020-01-01"}, False),  # expired
    ({SWITCH: "0", "ICDEV_GUARD_OVERRIDE_REASON": "x", "ICDEV_GUARD_OVERRIDE_EXPIRES": "someday"}, False),
    ({SWITCH: "0", **JUSTIFIED}, True),
    ({SWITCH: "off", **JUSTIFIED}, True),
], ids=["unset", "bare", "no_expiry", "no_reason", "blank_reason", "expired", "bad_date",
        "justified", "justified_off"])
def test_only_a_justified_unexpired_override_is_honoured(monkeypatch, tmp_path, env, honoured):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert go.guard_override_active(SWITCH, root=tmp_path) is honoured


def test_every_use_is_logged_honoured_or_refused(monkeypatch, tmp_path):
    monkeypatch.setenv(SWITCH, "0")
    go.guard_override_active(SWITCH, root=tmp_path)            # refused (no reason)
    for k, v in JUSTIFIED.items():
        monkeypatch.setenv(k, v)
    go.guard_override_active(SWITCH, root=tmp_path)            # honoured
    rows = [json.loads(x) for x in (tmp_path / go.GUARD_OVERRIDE_LOG).read_text().splitlines()]
    assert [r["honoured"] for r in rows] == [False, True]
    assert rows[1]["reason"] == JUSTIFIED["ICDEV_GUARD_OVERRIDE_REASON"]
    assert rows[1]["expires"] == SOON and rows[0]["refused_because"]


# ── the Claude Code hook, end to end ────────────────────────────────────────

def _hook(env):
    e = {k: v for k, v in os.environ.items()
         if not k.startswith("ICDEV_GUARD_OVERRIDE") and k not in (SWITCH, "ICDEV_PRETOOLUSE_ENFORCE")}
    e.update(env)
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(DANGER), capture_output=True,
                          text=True, env=e, timeout=60).returncode


@pytest.mark.parametrize("env,code", [
    ({"ICDEV_PRETOOLUSE_ENFORCE": "0"}, 2),        # the removed global switch is ignored
    ({SWITCH: "0"}, 2),                             # bare per-check switch refused
    ({SWITCH: "0", "ICDEV_GUARD_OVERRIDE_REASON": "x", "ICDEV_GUARD_OVERRIDE_EXPIRES": "2020-01-01"}, 2),
    ({SWITCH: "0", **JUSTIFIED}, 0),                # justified: this one check stands down
], ids=["global_switch_removed", "bare", "expired", "justified"])
def test_the_hook_honours_only_justified_per_check_overrides(env, code):
    assert _hook(env) == code


# ── the other harnesses ─────────────────────────────────────────────────────

def test_the_harness_bridge_ignores_the_removed_switch_and_bare_overrides(monkeypatch):
    from tools.hooks import harness_guard as hg
    monkeypatch.setenv("ICDEV_PRETOOLUSE_ENFORCE", "0")
    monkeypatch.setenv(SWITCH, "0")
    verdict = hg.decide("opencode", "bash", {"command": DANGER["tool_input"]["command"]})
    assert verdict["allowed"] is False and verdict["advisory"] is False
    assert "check_dangerous_rm" not in hg.disabled_checks()
    for k, v in JUSTIFIED.items():
        monkeypatch.setenv(k, v)
    assert "check_dangerous_rm" in hg.disabled_checks()


def test_the_write_sandbox_ignores_the_removed_switch(monkeypatch):
    from tools.hooks import write_sandbox as ws
    monkeypatch.setenv("ICDEV_PRETOOLUSE_ENFORCE", "0")
    assert ws.mode() == ws.ENFORCE


def test_guard_parity_no_longer_reads_the_removed_switch(monkeypatch, tmp_path):
    from tools.agents import guard_parity as gp
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"hooks": {"PreToolUse": [
        {"matcher": "", "hooks": [{"command": "python .claude/hooks/pre_tool_use.py"}]}]}}))
    monkeypatch.setenv("ICDEV_PRETOOLUSE_ENFORCE", "0")
    assert gp.claude_settings_verdict(settings).guarded


@pytest.mark.parametrize("rel", [
    ".claude/hooks/pre_tool_use.py", "icdev/data/claude_bootstrap/claude/hooks/pre_tool_use.py",
    "tools/hooks/harness_guard.py", "tools/hooks/write_sandbox.py", "tools/hooks/guard_shell.py",
    "tools/hooks/shared_checks.py", "tools/agents/guard_parity.py",
])
def test_no_guard_code_reads_the_removed_switch(rel):
    """Not in code: no string constant, so nothing can read it again by accident."""
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    consts = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    docstrings = {ast.get_docstring(n) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))}
    assert not [c for c in consts if c == "ICDEV_PRETOOLUSE_ENFORCE" and c not in docstrings]


def test_the_override_module_ships_beside_the_packaged_hooks():
    """shared_checks loads guard_overrides.py BY PATH from beside itself, so a project
    scaffolded by `icdev init` (no tools/ tree) must receive it -- byte-identical."""
    packaged = ROOT / "icdev" / "data" / "claude_bootstrap" / "claude" / "hooks" / "guard_overrides.py"
    assert packaged.read_bytes() == (ROOT / "tools" / "hooks" / "guard_overrides.py").read_bytes()


# ── review round 16: an override is temporary ───────────────────────────────

@pytest.mark.parametrize("days,honoured", [(0, True), (30, True), (31, False), (3650, False)])
def test_the_expiry_is_at_most_30_days_ahead(monkeypatch, tmp_path, days, honoured):
    monkeypatch.setenv(SWITCH, "0")
    monkeypatch.setenv("ICDEV_GUARD_OVERRIDE_REASON", "r")
    monkeypatch.setenv("ICDEV_GUARD_OVERRIDE_EXPIRES", (TODAY + timedelta(days=days)).isoformat())
    assert go.guard_override_active(SWITCH, root=tmp_path) is honoured
