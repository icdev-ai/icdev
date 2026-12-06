# [TEMPLATE: CUI // SP-CTI]
"""No GATING hook is neutralised, and every hook's role is documented (T1-05).

`.claude/settings.json` wraps every hook except PreToolUse in `|| true`. That is only
safe if none of those hooks is meant to gate. This pins it: the roles are documented in
docs/features/t1-05-hook-roles.md, a gating hook may never carry a shell neutraliser,
and each advisory hook exits 0 on malformed input -- so its wrapper can only ever
silence an interpreter that cannot start, never discard a refusal.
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


def _neutralised_gating(wired, roles):
    return [(e, c) for e, c in wired
            if roles.get(_script(c)) == "gating" and any(n in c for n in NEUTRALISERS)]


def test_no_gating_hook_is_neutralised():
    bad = _neutralised_gating(_wired(), _roles())
    assert not bad, f"a GATING hook is wrapped in a shell neutraliser: {bad}"


def test_the_guard_catches_a_neutralised_gating_hook():
    """The exa-bench-05 regression: `pre_tool_use.py || true` discarded every refusal."""
    wired = [("PreToolUse", "python $CLAUDE_PROJECT_DIR/.claude/hooks/pre_tool_use.py || true")]
    assert _neutralised_gating(wired, _roles()) == wired


def test_a_neutralised_hook_must_be_documented_advisory():
    roles = _roles()
    bad = [c for _e, c in _wired()
           if any(n in c for n in NEUTRALISERS) and roles.get(_script(c)) != "advisory"]
    assert not bad, f"neutralised hooks not documented as advisory: {bad}"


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
