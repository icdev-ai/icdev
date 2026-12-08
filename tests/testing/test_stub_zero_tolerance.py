# [TEMPLATE: CUI // SP-CTI]
"""Zero-tolerance placeholders for /feature step 11b, report-only first (T1-03 follow-up).

Step 11b once promised "zero-tolerance placeholder blocking"; the check it named never
existed (T1-03). ``stub_detector --gate`` blocks only when more than half of a file is
stubs. The owner asked for the stricter check, report-only first (ground rule 4).

The existing stub patterns could not carry it. Surveyed 2026-12-06 on the 370 non-test
``tools/`` modules main touched in 30 days: zero-tolerance over ``stubs_found`` would
fire on 7 files, 13 sites, and none was a placeholder -- TODOs inside strings a code
generator emits, Protocol ``...`` methods, abstract-base ``raise NotImplementedError``
methods, and a real refusal of an unsupported scheme. So zero-tolerance reads its own,
narrower list (``find_placeholders``): a real ``# TODO:``/``# FIXME:`` comment token, or
a function whose whole body is ``pass`` (undocumented), ``...`` or
``raise NotImplementedError`` -- except the abstract/Protocol idioms.

``ICDEV_STUB_ZERO_TOLERANCE_MODE``: ``report`` (default) prints "WOULD HAVE BLOCKED"
and leaves the exit code alone; ``enforce`` fails the gate. Arming is the owner's.
"""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tools.testing import stub_detector as sd

ROOT = Path(__file__).resolve().parents[2]
ENV = "ICDEV_STUB_ZERO_TOLERANCE_MODE"


def _kinds(src: str):
    return [p["kind"] for p in sd.find_placeholders(textwrap.dedent(src))]


# ── what is a placeholder ───────────────────────────────────────────────────

@pytest.mark.parametrize("src,kind", [
    ("def f():\n    pass\n", "pass-only function"),
    ("def f():\n    ...\n", "ellipsis-only function"),
    ("def f():\n    raise NotImplementedError\n", "NotImplementedError function"),
    ('def f():\n    """Does f."""\n    raise NotImplementedError("later")\n', "NotImplementedError function"),
    ("async def f():\n    ...\n", "ellipsis-only function"),
    ("x = 1  # TODO: compute x\n", "TODO comment"),
    ("x = 1  # FIXME: wrong\n", "FIXME comment"),
    # a tool pragma is not documentation
    ("def _record(**_kw): pass  # type: ignore[assignment]\n", "pass-only function"),
])
def test_a_placeholder_is_found(src, kind):
    assert _kinds(src) == [kind]


@pytest.mark.parametrize("src", [
    # a TODO a generator writes into its OUTPUT is content, not a placeholder here
    'lines.append("        # TODO: Implement field-by-field mapping")\n',
    'TEMPLATE = """\ndef f():\n    # TODO: fill in\n    pass\n"""\n',
    # Protocol / abstract-base idioms
    "class S(Protocol):\n    def sign(self, m: bytes) -> bytes: ...\n",
    "class Base:\n    def collect(self) -> dict:\n        raise NotImplementedError\n",
    "class Base(ABC):\n    @abstractmethod\n    def run(self):\n        pass\n",
    "@overload\ndef f(x: int) -> int: ...\n",
    # a documented no-op is a decision, not a placeholder
    'def on_event(self):\n    """Default hook: nothing to do."""\n    pass\n',
    "def cleanup(self):\n    # Redis TTL handles expiry -- no-op\n    pass\n",
    "def _bare_link(self, href):\n    pass  # handled in handle_endtag\n",
    # a refusal inside real logic is behaviour
    'def fetch(s):\n    if s == "unc":\n        return s\n    raise NotImplementedError(f"{s} not supported")\n',
    "def f():\n    return 1\n",
])
def test_an_idiom_or_real_code_is_not_a_placeholder(src):
    assert _kinds(src) == []


def test_a_file_that_does_not_parse_still_reports_comments():
    assert _kinds("def f(:\n    pass  # TODO: fix\n") == ["TODO comment"]


# ── the gate, through the CLI step 11b runs ─────────────────────────────────

def _gate(tmp_path, src, mode=None):
    f = tmp_path / "mod.py"
    f.write_text(textwrap.dedent(src), encoding="utf-8")
    env = {k: v for k, v in __import__("os").environ.items() if k != ENV}
    if mode:
        env[ENV] = mode
    proc = subprocess.run(
        [sys.executable, "tools/testing/stub_detector.py", "--file", str(f), "--gate"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120, env=env, check=False,
    )
    return proc.returncode, (json.loads(proc.stdout) if proc.stdout.strip() else None), proc.stderr


# Ten real functions and one placeholder: under the 50% rule, so the gate passes today.
ONE_IN_ELEVEN = "".join(f"def g{i}():\n    return {i}\n\n" for i in range(10)) + "def todo():\n    pass\n"


@pytest.mark.parametrize("mode", [None, "report"])
def test_report_mode_names_the_placeholder_and_keeps_the_exit_code(tmp_path, mode):
    rc, gate, err = _gate(tmp_path, ONE_IN_ELEVEN, mode)
    assert rc == 0 and gate["passed"] is True
    zt = gate["zero_tolerance"]
    assert zt["mode"] == "report" and zt["would_block"] is True
    assert [p["kind"] for p in zt["placeholders"]] == ["pass-only function"]
    assert "WOULD HAVE BLOCKED" in err


def test_enforce_mode_fails_on_one_placeholder(tmp_path):
    rc, gate, _ = _gate(tmp_path, ONE_IN_ELEVEN, "enforce")
    assert rc == 1 and gate["passed"] is False
    assert any("zero tolerance" in b for b in gate["blocking_failures"])


def test_a_clean_file_would_not_block(tmp_path):
    rc, gate, err = _gate(tmp_path, "def f():\n    return 1\n", "enforce")
    assert rc == 0 and gate["zero_tolerance"]["would_block"] is False
    assert "WOULD HAVE BLOCKED" not in err


def test_an_unknown_mode_is_refused(tmp_path):
    rc, _, err = _gate(tmp_path, "def f():\n    return 1\n", "strict")
    assert rc == 2 and ENV in err


@pytest.mark.parametrize("blank", [" ", "\t", "  \n"])
def test_a_blank_mode_falls_back_to_report(tmp_path, blank):
    """Whitespace is "unset", not an unknown mode (reviewer, after #2707)."""
    rc, gate, err = _gate(tmp_path, ONE_IN_ELEVEN, blank)
    assert rc == 0 and gate["zero_tolerance"]["mode"] == "report"
    assert "WOULD HAVE BLOCKED" in err


def test_the_fifty_percent_rule_is_unchanged(tmp_path):
    rc, gate, _ = _gate(tmp_path, "def a():\n    pass\n\ndef b():\n    pass\n", "report")
    assert rc == 1 and any(">50% stubs" in b for b in gate["blocking_failures"])


def test_directory_mode_aggregates_placeholders(tmp_path):
    (tmp_path / "a.py").write_text(ONE_IN_ELEVEN, encoding="utf-8")
    (tmp_path / "b.py").write_text("x = 1  # TODO: real value\n", encoding="utf-8")
    results = sd.verify_directory(tmp_path, max_level=sd.LEVEL_SUBSTANTIVE)
    gate = sd.evaluate_gate(results, zero_tolerance_mode="report")
    assert gate["passed"] is True
    assert sorted(p["kind"] for p in gate["zero_tolerance"]["placeholders"]) == [
        "TODO comment", "pass-only function"]


# ── step 11b says so ────────────────────────────────────────────────────────

def test_step_11b_documents_the_report_only_zero_tolerance():
    text = (ROOT / ".claude" / "commands" / "feature.md").read_text(encoding="utf-8")
    step = text.split("11b.", 1)[1].split("\n12.", 1)[0]
    assert ENV in step and "WOULD HAVE BLOCKED" in step


def test_feature_md_has_its_packaged_twin():
    twin = ROOT / "icdev" / "data" / "claude_bootstrap" / "claude" / "commands" / "feature.md"
    assert twin.read_bytes() == (ROOT / ".claude" / "commands" / "feature.md").read_bytes()
