# CUI // SP-CTI
"""Bandit MEDIUM+ findings are judged NEW against the merge base, report-only (item 7).

T1-10 armed bandit at HIGH (0 findings in tools/). MEDIUM holds ~1,384 pre-existing
findings, so the owner's decision is to flag only what a branch INTRODUCES, report-only
first. ``tools/ci/bandit_new_findings.py`` scans the changed files at HEAD and at the
merge base and matches findings by (test id, path, code line) -- not line number, which
moves with any edit above it.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tools.ci import bandit_new_findings as bnf



@pytest.fixture(autouse=True)
def fake_bandit(monkeypatch):
    """The CI test job does not install bandit (the security job runs the real
    one), so this stands in with bandit's JSON shape: one B608 per line that
    builds SQL. What is under test is the HEAD-vs-base matching, not bandit."""
    def scan(directory: Path):
        out = []
        for path in sorted(directory.rglob("*.py")):
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "FROM" in line and ("{" in line or "+" in line):
                    out.append({"test_id": "B608", "issue_severity": "MEDIUM", "issue_confidence": "LOW",
                                "issue_text": "SQL built from a string", "line_number": n,
                                "filename": "./" + path.relative_to(directory).as_posix(),
                                "code": f"{n} {line}\n"})
        return out
    monkeypatch.setattr(bnf, "_bandit", scan)

OLD = 'def q(conn, t):\n    return conn.execute(f"SELECT * FROM {t} WHERE a = 1")\n'
NEW = 'def r(conn, u):\n    return conn.execute("DELETE FROM x WHERE id = " + u)\n'


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture()
def repo(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "a.py").write_text(OLD, encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "checkout", "-q", "-b", "feat")
    return tmp_path


def _commit(repo, rel, text):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "change")


def test_an_old_finding_that_moved_is_not_new(repo):
    _commit(repo, "tools/a.py", "# a comment\n# another\n\n" + OLD)
    r = bnf.new_findings("main", root=repo)
    assert r["base_findings"] == r["head_findings"] >= 1
    assert r["new"] == []


def test_a_finding_the_branch_adds_is_new(repo):
    _commit(repo, "tools/a.py", OLD + NEW)
    (f,) = bnf.new_findings("main", root=repo)["new"]
    assert f["test_id"] == "B608" and f["path"] == "tools/a.py" and "DELETE FROM x" in f["code"]


def test_every_finding_in_an_added_file_is_new(repo):
    _commit(repo, "tools/b.py", OLD)
    assert [f["path"] for f in bnf.new_findings("main", root=repo)["new"]] == ["tools/b.py"]


def test_a_second_copy_of_an_old_pattern_is_new(repo):
    _commit(repo, "tools/a.py", OLD + "\n\n" + OLD.replace("def q", "def q2"))
    assert len(bnf.new_findings("main", root=repo)["new"]) == 1


def test_files_outside_tools_are_out_of_scope(repo):
    _commit(repo, "scripts/x.py", NEW)
    assert bnf.new_findings("main", root=repo)["files"] == []


def test_report_mode_exits_0_and_enforce_exits_1(repo, monkeypatch, capsys):
    _commit(repo, "tools/a.py", OLD + NEW)
    monkeypatch.setattr(bnf, "ROOT", repo)
    real = bnf.new_findings
    monkeypatch.setattr(bnf, "new_findings", lambda base: real(base, root=repo))
    assert bnf.main(["--base", "main", "--mode", "report"]) == 0
    assert "::warning" in capsys.readouterr().out
    assert bnf.main(["--base", "main", "--mode", "enforce"]) == 1
    assert "::error" in capsys.readouterr().out


def test_could_not_run_is_never_read_as_nothing_new(repo, monkeypatch):
    def boom(base):
        raise bnf.CouldNotRun("no merge base")
    monkeypatch.setattr(bnf, "new_findings", boom)
    assert bnf.main(["--base", "nope", "--mode", "report"]) == 0
    assert bnf.main(["--base", "nope", "--mode", "enforce"]) == 2


# ── review round 17: report mode can never fail CI ──────────────────────────

def test_a_non_utf8_tools_file_is_scanned_not_crashed_on(repo, monkeypatch):
    """A non-UTF-8 tools/*.py raised UnicodeDecodeError out of _git (text=True), which
    is not CouldNotRun: exit 1 even in report mode, failing Security Scan."""
    path = repo / "tools" / "latin1.py"
    path.write_bytes(b'# caf\xe9\ndef s(conn, t):\n    return conn.execute(f"SELECT * FROM {t}")\n')
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "latin-1")
    monkeypatch.setattr(bnf, "_bandit", lambda d: [])  # the fake reads UTF-8; the point is the git path
    r = bnf.new_findings("main", root=repo)
    assert r["files"] == ["tools/latin1.py"]


@pytest.mark.parametrize("exc", [UnicodeDecodeError("utf-8", b"\xe9", 0, 1, "bad"), KeyError("x"), OSError("disk")])
def test_any_unexpected_error_is_could_not_run(monkeypatch, capsys, exc):
    def boom(base):
        raise exc
    monkeypatch.setattr(bnf, "new_findings", boom)
    assert bnf.main(["--base", "main", "--mode", "report"]) == 0
    assert "could not run" in capsys.readouterr().out
    assert bnf.main(["--base", "main", "--mode", "enforce"]) == 2


def test_a_failure_while_reporting_is_also_never_a_report_mode_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(bnf, "new_findings", lambda base: {"merge_base": "x", "files": [], "new": [],
                                                           "head_findings": 0, "base_findings": 0})
    bad_out = str(tmp_path / "missing-dir" / "out.json")
    assert bnf.main(["--base", "main", "--mode", "report", "--out", bad_out]) == 0
    assert bnf.main(["--base", "main", "--mode", "enforce", "--out", bad_out]) == 2
