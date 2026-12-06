# [TEMPLATE: CUI // SP-CTI]
"""An unknown ``--check`` id is an error, never a quiet pass (T1-03).

``_unknown_check`` returned ``status="warn"`` and ``--gate`` ignores warns, so a
typo'd or invented check id ran nothing and exited 0. ``.claude/commands/feature.md``
step 11b called ``--check no_placeholders,duplicate_code --gate``; neither check has
ever existed in this repository, so that "BLOCKING" step always passed.

Now an unknown id is refused before anything runs: the CLI exits 2 (usage error,
naming the unknown ids and pointing at ``--list-checks``), and ``run_checks``
raises ``ValueError``. Measured before arming: of 225 literal ``--check`` ids
referenced anywhere in the tree at d5d5a70aa, the only unknown ones were the two in
feature.md (and its packaged twin), which this change fixes; no Python caller passes
an explicit selection to ``run_checks``.
"""
from __future__ import annotations

import importlib
import re
import subprocess
import sys

import pytest

cc = importlib.import_module("tools.workflow.coherence_checker")


def test_cli_refuses_an_unknown_check_id(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["coherence_checker.py", "--check", "no_placeholders", "--gate"])
    with pytest.raises(SystemExit) as exc:
        cc.main()
    assert exc.value.code == 2
    assert "no_placeholders" in capsys.readouterr().err


def test_cli_refuses_a_list_containing_one_unknown_id(monkeypatch, capsys):
    known = next(iter(cc.CHECK_REGISTRY))
    monkeypatch.setattr(sys, "argv", ["coherence_checker.py", "--check", f"{known},duplicate_code", "--gate"])
    with pytest.raises(SystemExit) as exc:
        cc.main()
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "duplicate_code" in err and known not in err.split("unknown")[-1].split("\n")[0]


def test_run_checks_raises_on_an_unknown_id():
    with pytest.raises(ValueError, match="nope_not_a_check"):
        cc.run_checks(selected=["nope_not_a_check"])


def test_list_checks_prints_every_registered_id(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["coherence_checker.py", "--list-checks"])
    with pytest.raises(SystemExit) as exc:
        cc.main()
    assert exc.value.code == 0
    assert set(capsys.readouterr().out.split()) == set(cc.CHECK_REGISTRY)


def test_no_tracked_caller_names_an_unknown_check():
    """Every literal ``coherence_checker ... --check <ids>`` in the tree names real ids."""
    root = cc.PROJECT_ROOT
    out = subprocess.run(
        ["git", "grep", "-h", "-E", r"coherence_checker(\.py)? .*--check[ =][a-z_]"],
        cwd=str(root), capture_output=True, text=True, check=False,
    ).stdout
    unknown = set()
    for line in out.splitlines():
        line = line.split(" #", 1)[0]  # a shell comment is prose, not a caller
        for m in re.finditer(r"coherence_checker(?:\.py)? .*?--check[ =]+([a-z_][a-z0-9_,]*)", line):
            unknown |= {cid for cid in m.group(1).split(",") if cid and cid not in cc.CHECK_REGISTRY}
    assert not unknown, f"callers name check ids that do not exist: {sorted(unknown)}"
