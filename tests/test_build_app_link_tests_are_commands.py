# [TEMPLATE: CUI // SP-CTI]
"""The Link phase's "How to Test" blocks are commands, not placeholders (T2-06).

`goals/build_app.md` told the builder to validate every connection before building,
then gave three fenced blocks (Database, APIs, MCPs) that held only `#` comments --
"Make a simple GET request", "List available tools". Nothing in them could be run,
so "All green checkmarks" was a judgement call.

Pinned: each block under "### How to Test" in the Link phase contains at least one
line that is not a comment, any `tools/...py` it names exists, and the block is
followed by an `Expected:` line stating the result that counts as green. The
packaged copy under icdev/data/ is byte-identical.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOAL = ROOT / "goals" / "build_app.md"
PACKAGED = ROOT / "icdev" / "data" / "goals" / "build_app.md"


def _how_to_test_section() -> str:
    text = GOAL.read_text(encoding="utf-8")
    link = text[text.index("## L — Link"):]
    link = link[: link.index("\n## ", 1)]
    return link[link.index("### How to Test"): link.index("### Output")]


def _blocks(section: str):
    """[(label, code, text after the block up to the next label)]"""
    parts = re.split(r"\*\*(\w+):\*\*", section)[1:]
    out = []
    for label, body in zip(parts[0::2], parts[1::2]):
        m = re.search(r"```[a-z]*\n(.*?)```(.*)", body, re.DOTALL)
        assert m, f"{label}: no fenced block"
        out.append((label, m.group(1), m.group(2)))
    return out


def test_each_block_has_a_runnable_command():
    blocks = _blocks(_how_to_test_section())
    assert [b[0] for b in blocks] == ["Database", "APIs", "MCPs"]
    for label, code, _after in blocks:
        commands = [ln for ln in code.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        assert commands, f"{label}: the block is only comments"


def test_named_scripts_exist():
    for label, code, _after in _blocks(_how_to_test_section()):
        for path in re.findall(r"tools/[\w/]+\.py", code):
            assert (ROOT / path).is_file(), f"{label}: {path} does not exist"


def test_each_block_states_its_expected_result():
    for label, _code, after in _blocks(_how_to_test_section()):
        assert re.search(r"^Expected:", after.strip(), re.MULTILINE), f"{label}: no 'Expected:' line"


def test_packaged_copy_matches():
    assert PACKAGED.read_bytes() == GOAL.read_bytes()
