# [TEMPLATE: CUI // SP-CTI]
"""A scanner that fails, times out or prints nothing is an ERROR, not "no findings" (T1-08).

`tools/integrity/scanners.py::_invoke_scanner` turns a timeout into rc 124 with empty
stdout; `_run_adapter` then marked the scanner `success: False` -- and nothing read that
flag. Scoring counts only persisted findings, so a scanner that never ran contributed
zero points and the change scored ALLOW.

Now:
* each adapter result carries `status` (`ok` | `error`) and `files_scanned` -- the count
  the scanner itself reported, or `None` when it reports none (never a fabricated 0);
* `scan_all` lists `failed_scanners` and counts `files_staged`;
* the PR gate's result says `scan_complete`, and `--gate` treats an incomplete scan by
  ``ICDEV_SIPA_SCANNER_ERROR_MODE``: ``enforce`` exits ``GATE_INCOMPLETE`` (2), ``report``
  (default, ground rule 4) exits as before and prints "WOULD HAVE BLOCKED".
"""
from __future__ import annotations

import json
import sqlite3
import subprocess

import pytest

from tools.db.storage import StorageConnection
from tools.integrity import engine, pr_gates, scanners
from tools.integrity.db import init_db as init_db_mod

_PY = "def add(a, b):\n    return a + b\n"


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def conn():
    raw = sqlite3.connect(":memory:")
    raw.row_factory = sqlite3.Row
    init_db_mod.init_db(raw)
    yield StorageConnection(raw, "sqlite")
    raw.close()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_INTEGRITY_QUARANTINE_DIR", str(tmp_path / "quarantine"))
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(scanners, "_detect_signatures", lambda staged: None)
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    _git(r, "commit", "-q", "--allow-empty", "-m", "base")
    base = _git(r, "rev-parse", "HEAD")
    (r / "pkg").mkdir()
    (r / "pkg" / "adder.py").write_text(_PY, encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "add adder")
    return r, base


def _sast_times_out(monkeypatch):
    """Every scanner answers `{}` except the SAST subprocess, which times out."""
    def _invoke(cmd, timeout):
        if any("run_sast" in str(part) for part in cmd):
            return 124, "", f"scanner timed out after {timeout}s"
        return 0, "{}", ""
    monkeypatch.setattr(scanners, "_invoke_scanner", _invoke)


# ── the adapter result ──────────────────────────────────────────────────────

@pytest.mark.parametrize("rc,stdout,stderr", [
    (124, "", "scanner timed out after 300s"),
    (0, "", ""),
    (1, "Traceback (most recent call last):", "boom"),
])
def test_unparseable_or_timed_out_scanner_is_an_error(conn, tmp_path, monkeypatch, rc, stdout, stderr):
    monkeypatch.setattr(scanners, "_invoke_scanner", lambda cmd, timeout: (rc, stdout, stderr))
    res = scanners._run_adapter("sast", ["x"], scanners._normalize_sast, 1, tmp_path, conn)
    assert res["status"] == "error"
    assert res["success"] is False
    assert res["files_scanned"] is None


def test_reported_file_count_is_carried_and_absent_count_is_none(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(scanners, "_invoke_scanner",
                        lambda cmd, timeout: (0, json.dumps({"files_scanned": 3, "findings": []}), ""))
    res = scanners._run_adapter("secrets", ["x"], scanners._normalize_secrets, 1, tmp_path, conn)
    assert res["status"] == "ok" and res["files_scanned"] == 3
    monkeypatch.setattr(scanners, "_invoke_scanner", lambda cmd, timeout: (0, "{}", ""))
    res = scanners._run_adapter("sast", ["x"], scanners._normalize_sast, 1, tmp_path, conn)
    assert res["status"] == "ok" and res["files_scanned"] is None


# ── the PR gate ─────────────────────────────────────────────────────────────

def test_pr_gate_result_names_the_failed_scanner(repo, conn, monkeypatch):
    _sast_times_out(monkeypatch)
    root, base = repo
    result = pr_gates.assess_changed_files(base=base, conn=conn, repo_root=root)
    assert result["scan_complete"] is False
    assert "sast" in result["failed_scanners"]
    assert result["files_staged"] >= 1


def test_complete_scan_is_marked_complete(repo, conn, monkeypatch):
    monkeypatch.setattr(scanners, "_invoke_scanner", lambda cmd, timeout: (0, "{}", ""))
    root, base = repo
    result = pr_gates.assess_changed_files(base=base, conn=conn, repo_root=root)
    assert result["scan_complete"] is True and result["failed_scanners"] == []


def _gate(root, base, conn):
    with pytest.raises(SystemExit) as exc:
        pr_gates.main(["--base", base, "--repo-root", str(root), "--gate", "--json"], conn=conn)
    return exc.value.code


def test_enforce_mode_blocks_an_incomplete_scan(repo, conn, monkeypatch, capsys):
    monkeypatch.setenv("ICDEV_INTEGRITY_ENABLED", "true")
    monkeypatch.setenv(pr_gates.SCANNER_ERROR_MODE_ENV, "enforce")
    _sast_times_out(monkeypatch)
    root, base = repo
    assert _gate(root, base, conn) == pr_gates.GATE_INCOMPLETE == 2
    assert "sast" in capsys.readouterr().err


def test_report_mode_says_it_would_block(repo, conn, monkeypatch, capsys):
    monkeypatch.setenv("ICDEV_INTEGRITY_ENABLED", "true")
    monkeypatch.delenv(pr_gates.SCANNER_ERROR_MODE_ENV, raising=False)
    _sast_times_out(monkeypatch)
    root, base = repo
    assert _gate(root, base, conn) == engine.GATE_OK
    assert "WOULD HAVE BLOCKED" in capsys.readouterr().err
