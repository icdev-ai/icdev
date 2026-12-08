# [TEMPLATE: CUI // SP-CTI]
"""The PR gate reconciles disclosed vs exercised capabilities (T2-10).

`pr_gates.assess_changed_files` ran scanners -> capability extraction -> scoring and
skipped reconciliation entirely. The scorer's hard override -- an UNDISCLOSED
`process_exec` forces QUARANTINE -- keys on `undisclosed_capability` findings, which
only reconciliation produces, so in the PR gate it could never fire.

Now the PR gate parses the claim from the changed files and reconciles. Because that
can change a verdict (and SIPA already blocks in the review loop), it is behind
``ICDEV_SIPA_PR_RECONCILE_MODE`` (ground rule 4):
* ``enforce``: reconciliation findings are persisted before scoring, so the override
  applies;
* ``report`` (default): reconciliation runs without persisting; the verdict is
  unchanged and `result["reconciliation"]` names what would have forced QUARANTINE.
"""
from __future__ import annotations

import sqlite3
import subprocess

import pytest

from tools.db.storage import StorageConnection
from tools.integrity import pr_gates, scanners
from tools.integrity.db import init_db as init_db_mod

UNDISCLOSED = 'import subprocess\n\n\ndef go(x):\n    return subprocess.run(["ls", x], check=False)\n'
DISCLOSED = '"""Helper that runs a shell command through subprocess."""\n' + UNDISCLOSED


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def conn():
    raw = sqlite3.connect(":memory:")
    raw.row_factory = sqlite3.Row
    init_db_mod.init_db(raw)
    yield StorageConnection(raw, "sqlite")
    raw.close()


def _repo(tmp_path, monkeypatch, source):
    monkeypatch.setenv("ICDEV_INTEGRITY_QUARANTINE_DIR", str(tmp_path / "quarantine"))
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(scanners, "_invoke_scanner", lambda cmd, timeout: (0, "{}", ""))
    monkeypatch.setattr(scanners, "_detect_signatures", lambda staged: None)
    r = tmp_path / "repo"
    (r / "pkg").mkdir(parents=True)
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    _git(r, "commit", "-q", "--allow-empty", "-m", "base")
    base = _git(r, "rev-parse", "HEAD")
    (r / "pkg" / "runner.py").write_text(source, encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "add runner")
    return r, base


def _assess(tmp_path, monkeypatch, conn, source, mode):
    if mode:
        monkeypatch.setenv(pr_gates.RECONCILE_MODE_ENV, mode)
    else:
        monkeypatch.delenv(pr_gates.RECONCILE_MODE_ENV, raising=False)
    root, base = _repo(tmp_path, monkeypatch, source)
    return pr_gates.assess_changed_files(base=base, conn=conn, repo_root=root)


def test_enforce_mode_quarantines_an_undisclosed_process_exec(tmp_path, monkeypatch, conn):
    result = _assess(tmp_path, monkeypatch, conn, UNDISCLOSED, "enforce")
    assert result["verdict"] == "quarantine"
    assert any(f["finding_type"] == "undisclosed_capability" for f in result["findings"])


def test_report_mode_keeps_the_verdict_and_says_it_would_quarantine(tmp_path, monkeypatch, conn):
    result = _assess(tmp_path, monkeypatch, conn, UNDISCLOSED, None)
    assert result["verdict"] != "quarantine"
    rec = result["reconciliation"]
    assert rec["mode"] == "report"
    assert any("undisclosed process_exec" in r for r in rec["would_force_quarantine"])
    assert not any(f["finding_type"] == "undisclosed_capability" for f in result["findings"])


@pytest.mark.parametrize("mode", ["enforce", None])
def test_a_disclosed_process_exec_is_not_forced_to_quarantine(tmp_path, monkeypatch, conn, mode):
    result = _assess(tmp_path, monkeypatch, conn, DISCLOSED, mode)
    assert result["verdict"] != "quarantine"
    assert result["reconciliation"]["would_force_quarantine"] == []
