# [TEMPLATE: CUI // SP-CTI]
"""A duplicate-code WARNING for /feature step 11b (T1-03 follow-up, owner item 3).

Step 11b once promised a duplicate-code warning; the check it named never existed
(T1-03), and the step now only says "grep tools/ first". ``tools/testing/duplicate_code.py``
is that warning: for each changed file, every function of at least
``--min-statements`` statements whose body is structurally identical (docstring and
positions ignored) to another function under ``tools/`` is reported. It never blocks:
the owner asked for a warning, so the exit code is 0 whatever it finds; 2 only when it
could not run (a file that does not exist or does not parse).

``icdev/tools/`` is the byte-identical packaged twin of ``tools/``, so it is not
indexed: every function would otherwise "duplicate" its own mirror.
"""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

from tools.testing import duplicate_code as dc

ROOT = Path(__file__).resolve().parents[2]

BODY = """
    total = 0
    for item in items:
        if item is None:
            continue
        total += item * 2
    log.append(total)
    return total
"""


def _write(path: Path, src: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(src), encoding="utf-8")
    return path


def _tree(tmp_path, files):
    for rel, src in files.items():
        _write(tmp_path / rel, src)
    return tmp_path


def test_a_copied_function_is_reported(tmp_path):
    root = _tree(tmp_path, {
        "tools/a.py": "def doubled(items, log):" + BODY,
        "tools/b.py": "def twice(items, log):\n    '''A copy.'''" + BODY,
    })
    found = dc.find_duplicates([root / "tools/b.py"], root=root)
    assert [(d["function"], d["duplicate_of"]["file"], d["duplicate_of"]["function"]) for d in found] == [
        ("twice", "tools/a.py", "doubled")]


def test_a_function_differing_in_one_statement_is_not(tmp_path):
    root = _tree(tmp_path, {
        "tools/a.py": "def doubled(items, log):" + BODY,
        "tools/b.py": "def tripled(items, log):" + BODY.replace("* 2", "* 3"),
    })
    assert dc.find_duplicates([root / "tools/b.py"], root=root) == []


def test_a_short_function_is_below_the_floor(tmp_path):
    root = _tree(tmp_path, {
        "tools/a.py": "def one(x):\n    return x + 1\n",
        "tools/b.py": "def uno(x):\n    return x + 1\n",
    })
    assert dc.find_duplicates([root / "tools/b.py"], root=root) == []


def test_a_copy_inside_the_same_file_is_reported(tmp_path):
    root = _tree(tmp_path, {
        "tools/a.py": "def first(items, log):" + BODY + "\n\ndef second(items, log):" + BODY,
    })
    found = dc.find_duplicates([root / "tools/a.py"], root=root)
    assert {(d["function"], d["duplicate_of"]["function"]) for d in found} == {
        ("first", "second"), ("second", "first")}


def test_the_packaged_twin_is_not_a_duplicate(tmp_path):
    src = "def doubled(items, log):" + BODY
    root = _tree(tmp_path, {"tools/a.py": src, "icdev/tools/a.py": src})
    assert dc.find_duplicates([root / "tools/a.py"], root=root) == []


def test_a_frozen_migration_is_not_indexed(tmp_path):
    """Migrations are self-contained snapshots by design; their boilerplate is not a
    copy anyone should import (the survey's one noisy class: 9 identical ``up()``)."""
    src = "def up(items, log):" + BODY
    root = _tree(tmp_path, {"tools/db/migrations/2026_a/up.py": src, "tools/x.py": src})
    assert dc.find_duplicates([root / "tools/x.py"], root=root) == []


def test_methods_are_compared_too(tmp_path):
    root = _tree(tmp_path, {
        "tools/a.py": "class A:\n    def run(self, items, log):" + textwrap.indent(BODY, "    "),
        "tools/b.py": "def run(self, items, log):" + BODY,
    })
    found = dc.find_duplicates([root / "tools/b.py"], root=root)
    assert [d["duplicate_of"]["function"] for d in found] == ["A.run"]


# ── the CLI step 11b runs: a warning, never a block ─────────────────────────

def _cli(*args):
    proc = subprocess.run([sys.executable, "tools/testing/duplicate_code.py", *args],
                          cwd=str(ROOT), capture_output=True, text=True, timeout=300, check=False)
    return proc.returncode, proc.stdout, proc.stderr


def test_the_cli_warns_and_exits_zero_on_a_duplicate(tmp_path):
    root = _tree(tmp_path, {
        "tools/a.py": "def doubled(items, log):" + BODY,
        "tools/b.py": "def twice(items, log):" + BODY,
    })
    rc, out, _ = _cli("--root", str(root), "--files", "tools/b.py", "--json")
    assert rc == 0
    report = json.loads(out)
    assert report["blocking"] is False and len(report["duplicates"]) == 1


def test_the_cli_could_not_run_on_a_broken_file(tmp_path):
    root = _tree(tmp_path, {"tools/bad.py": "def f(:\n"})
    rc, _, err = _cli("--root", str(root), "--files", "tools/bad.py")
    assert rc == 2 and "tools/bad.py" in err


def test_a_deleted_file_is_skipped_not_a_failed_run(tmp_path):
    """A PR's changed-file list includes deletions; one must not void the run (#2708 review)."""
    root = _tree(tmp_path, {
        "tools/a.py": "def doubled(items, log):" + BODY,
        "tools/b.py": "def twice(items, log):" + BODY,
    })
    rc, out, _ = _cli("--root", str(root), "--files", "tools/gone.py,tools/b.py", "--json")
    report = json.loads(out)
    assert rc == 0 and report["skipped"] == {"tools/gone.py": "missing"}
    assert len(report["duplicates"]) == 1


def test_a_changed_packaged_twin_is_skipped(tmp_path):
    """A PR that changes tools/X also changes icdev/tools/X (mirror parity). Checking the
    twin against tools/ would tell the agent to break parity on nearly every run: the
    review measured 275 of 338 recent twins warning (#2708)."""
    src = "def doubled(items, log):" + BODY
    root = _tree(tmp_path, {"tools/a.py": src, "icdev/tools/a.py": src})
    assert dc.find_duplicates([root / "icdev/tools/a.py"], root=root) == []
    rc, out, _ = _cli("--root", str(root), "--files", "icdev/tools/a.py", "--json")
    assert rc == 0 and json.loads(out)["skipped"] == {"icdev/tools/a.py": "packaged twin"}


DEEP = "x = " + " + ".join(["1"] * 200_000) + "\n"


def test_a_file_too_deep_to_parse_is_skipped_when_indexed(tmp_path):
    root = _tree(tmp_path, {
        "tools/deep.py": DEEP,
        "tools/a.py": "def doubled(items, log):" + BODY,
        "tools/b.py": "def twice(items, log):" + BODY,
    })
    assert len(dc.find_duplicates([root / "tools/b.py"], root=root)) == 1


def test_a_changed_file_too_deep_to_parse_could_not_run(tmp_path):
    root = _tree(tmp_path, {"tools/deep.py": DEEP})
    rc, _, err = _cli("--root", str(root), "--files", "tools/deep.py")
    assert rc == 2 and "tools/deep.py" in err


def test_step_11b_runs_the_warning():
    text = (ROOT / ".claude" / "commands" / "feature.md").read_text(encoding="utf-8")
    step = text.split("11b.", 1)[1].split("\n12.", 1)[0]
    assert "tools/testing/duplicate_code.py" in step
    assert "no automated duplicate-code" not in step
    assert "icdev/" in step.split("duplicate_code.py", 1)[1]  # the twin is skipped, and it says so



def test_step_11b_never_stops_on_the_warning_even_when_it_could_not_run():
    """It never blocks, including exit 2: the step reports a could-not-run and moves on
    (reviewer, #2708)."""
    text = (ROOT / ".claude" / "commands" / "feature.md").read_text(encoding="utf-8")
    dup = text.split("tools/testing/duplicate_code.py", 1)[1].split("(T1-03:", 1)[0]
    assert "Exit 2" in dup and "does not stop this step" in dup
