# CUI // SP-CTI
"""tokopt-llm-01: a bridge job must not pay for the Claude Code harness.

``claude -p`` with no isolation flags loads CLAUDE.md, every MCP tool schema and
the skill listing into each one-shot completion: 84,596 context tokens for a
one-word reply, against 1,394 isolated (measured 2027-01-02, Claude Code 2.1.358).
"""

import ast
from pathlib import Path

import pytest

from tools.llm.cli_bridge import subprocess_backend as backend


class _Store:
    def __init__(self, job):
        self.job = job
        self.completed = False

    def get_job(self, job_id):
        return self.job

    def complete_job(self, *args, **kwargs):
        self.completed = True

    def fail_job(self, *args, **kwargs):
        raise AssertionError(args)


def _argv(monkeypatch, job):
    seen = []

    def fake_run(args, **kwargs):
        seen.extend(args)
        return backend.ClaudeRun(ok=True, text="OK")

    monkeypatch.setattr(backend, "run_claude", fake_run)
    monkeypatch.setattr(backend, "_job_store", lambda: _Store(job))
    backend._run_job("job-1")
    return seen


def _value(argv, flag):
    return argv[argv.index(flag) + 1]


def test_text_job_runs_isolated(monkeypatch):
    argv = _argv(monkeypatch, {"prompt": "hello", "system_prompt": ""})
    assert _value(argv, "--tools") == ""
    assert _value(argv, "--setting-sources") == ""
    assert "--strict-mcp-config" in argv
    assert "--no-session-persistence" in argv
    assert _value(argv, "--system-prompt") == backend.DEFAULT_SYSTEM_PROMPT
    assert _value(argv, "-p") == "hello"


def test_system_prompt_is_sent_once_as_the_system_prompt(monkeypatch):
    argv = _argv(monkeypatch, {"prompt": "RULES\n\nhello", "system_prompt": "RULES"})
    assert _value(argv, "--system-prompt") == "RULES"
    assert _value(argv, "-p") == "hello"


@pytest.mark.parametrize("prompt", ["look\n\n[IMAGES FOR ANALYSIS]\nImage 1: /x.png"])
def test_image_job_keeps_hooks_and_only_the_read_tool(monkeypatch, prompt):
    argv = _argv(monkeypatch, {"prompt": prompt, "system_prompt": ""})
    # This path skips permissions, so the project's PreToolUse hook must stay loaded.
    assert "--dangerously-skip-permissions" in argv
    assert "--setting-sources" not in argv
    assert _value(argv, "--tools") == "Read"
    assert "--strict-mcp-config" in argv


ROOT = Path(__file__).resolve().parents[2]

#: Launch sites that ARE agent sessions: they work inside a repository and need
#: CLAUDE.md, tools and hooks. A completion does not belong here -- pass
#: ``completion_flags()`` instead. Adding a name needs the reason beside it.
AGENT_SESSIONS = {
    "tools/agent/agent_executor.py": "runs a prompt with caller-chosen tools",
    "tools/ci/modules/agent.py": "CI agent that edits the checkout",
    "tools/testing/e2e_runner.py": "drives a browser through MCP tools",
}


def _launches_claude(source: str) -> bool:
    """Is there an argv literal that starts ``claude`` non-interactively?"""
    if "claude" not in source.lower():
        return False
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.List) and node.elts):
            continue
        if not any(isinstance(e, ast.Constant) and e.value in ("-p", "--print")
                   for e in node.elts):
            continue
        head = ast.unparse(node.elts[0]).lower()
        # "claude", claude_path, cli_binary, or a bare flag list for run_claude.
        if "claude" in head or "cli_binary" in head or head in ("'-p'", "'--print'"):
            return True
    return False


def _sources():
    for path in sorted((ROOT / "tools").rglob("*.py")):
        yield path.relative_to(ROOT).as_posix(), path.read_text(
            encoding="utf-8", errors="replace")


def test_every_claude_launch_is_isolated_or_a_declared_agent_session():
    found = {rel for rel, source in _sources()
             if "completion_flags(" not in source and _launches_claude(source)}
    offenders = sorted(found - set(AGENT_SESSIONS))
    assert not offenders, (
        f"claude launched without completion_flags(): {offenders}. A completion "
        "loads the whole harness (about 60x the tokens) unless it passes "
        "tools.llm.cli_bridge.subprocess_backend.completion_flags()."
    )
    # An exemption for a file that no longer launches claude would silently
    # cover the next completion somebody writes in it.
    assert sorted(set(AGENT_SESSIONS) - found) == []


def test_the_guard_sees_an_unisolated_launch():
    assert _launches_claude('cmd = ["claude", "-p", prompt]')
    assert not _launches_claude('# claude\ncmd = ["git", "log", "-p"]')
