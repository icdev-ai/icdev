# [TEMPLATE: CUI // SP-CTI]
"""No wired hook is neutralised, and every advisory hook says so (T1-05).

`.claude/settings.json` wrapped every hook except PreToolUse in `|| true`. A hook meant
to gate could therefore never block, and an advisory hook's crash was hidden. The roles
are documented in docs/features/t1-05-hook-roles.md; this pins that document to the
wiring and pins each advisory hook to exit 0 on malformed input, so dropping the
wrapper can never turn into an accidental block.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.json"
ROLES_DOC = ROOT / "docs" / "features" / "t1-05-hook-roles.md"
NEUTRALISERS = ("|| true", "||true", "|| exit 0", "; true", "|| :")


def _wired():
    """(event, command) for every hook command in settings.json."""
    hooks = json.loads(SETTINGS.read_text(encoding="utf-8")).get("hooks", {})
    return [
        (event, h.get("command", ""))
        for event, groups in hooks.items()
        for group in groups
        for h in group.get("hooks", [])
    ]


def _script(command: str) -> str:
    m = re.search(r"\.claude/hooks/([\w.]+\.py)", command)
    assert m, f"cannot find the hook script in {command!r}"
    return m.group(1)


def _roles():
    roles = {}
    for line in ROLES_DOC.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*`([\w.]+\.py)`\s*\|[^|]*\|\s*\**(gating|advisory)\**\s*\|", line)
        if m:
            roles[m.group(1)] = m.group(2)
    return roles


def test_no_wired_hook_is_neutralised():
    bad = [(e, c) for e, c in _wired() if any(n in c for n in NEUTRALISERS)]
    assert not bad, f"hooks wrapped in a shell neutraliser: {bad}"


def test_every_wired_hook_has_a_documented_role():
    roles = _roles()
    missing = sorted({_script(c) for _e, c in _wired()} - set(roles))
    assert not missing, f"wired hooks with no role in {ROLES_DOC.name}: {missing}"


def test_only_pre_tool_use_gates():
    assert {s for s, r in _roles().items() if r == "gating"} == {"pre_tool_use.py"}


ADVISORY_CALLS = sorted({
    (_script(c), tuple(c.split(_script(c), 1)[1].split()))
    for _e, c in _wired() if _roles().get(_script(c)) == "advisory"
})


@pytest.mark.parametrize("script,args", ADVISORY_CALLS)
def test_advisory_hook_exits_zero_on_malformed_input(script, args, tmp_path):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(ROOT), ICDEV_AUTO_COMMIT="false")
    proc = subprocess.run(
        [sys.executable, str(ROOT / ".claude" / "hooks" / script), *args],
        input="not json", capture_output=True, text=True, timeout=120,
        cwd=str(tmp_path), env=env,
    )
    assert proc.returncode == 0, f"{script} {args}: rc={proc.returncode}\n{proc.stderr[-800:]}"
