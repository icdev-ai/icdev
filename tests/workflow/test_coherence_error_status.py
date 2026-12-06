# [TEMPLATE: CUI // SP-CTI]
"""A check that could not run reports ``error``, never ``warn`` (T1-02).

Before this, ``_run_one_check`` turned any raise into ``status="warn"``, a timed-out
check was ``warn``, and a check whose own scanner could not be imported returned
``warn``. ``--gate`` ignores warns, so a crashed check read as green: "did not run"
and "ran and found a minor issue" were the same word.

Now those three are ``error``, a status of their own, counted in
``errored_checks``. Making ``error`` BLOCK is new blocking, so it ships behind
``ICDEV_COHERENCE_ERROR_MODE`` (ground rule 4):

* ``report`` (default): ``overall_pass`` keeps its old meaning (no ``fail``), so
  the many callers that block on it are unchanged; ``--gate`` prints a "WOULD HAVE
  BLOCKED" line naming the errored checks and exits as before.
* ``enforce``: an error makes ``overall_pass`` false, and ``--gate`` exits
  ``EXIT_ERROR`` (3) when the only problems are errors -- distinct from 1 (fail).
"""
from __future__ import annotations

import importlib
import json
import sys

import pytest

cc = importlib.import_module("tools.workflow.coherence_checker")


def _boom(changed_files=None):
    raise RuntimeError("scanner exploded")


def _ok():
    return cc.CoherenceCheck("fine", "fine", "pass", [], [], [], [], "ok")


def _bad():
    return cc.CoherenceCheck("bad", "bad", "fail", [], [], [], [], "violation")


@pytest.fixture
def registry(monkeypatch):
    # setitem on the module's own dict is shim-proof (tools.* and icdev.tools.*
    # are one module object in a checkout, but this does not depend on it).
    monkeypatch.setitem(cc.CHECK_REGISTRY, "boom", _boom)
    monkeypatch.setitem(cc.CHECK_REGISTRY, "fine", _ok)
    monkeypatch.setitem(cc.CHECK_REGISTRY, "bad", _bad)
    monkeypatch.setenv("ICDEV_COHERENCE_WORKERS", "1")
    return cc.CHECK_REGISTRY


# ── The status ──────────────────────────────────────────────────────────────

def test_a_check_that_raises_is_error_not_warn(registry):
    result = cc._run_one_check("boom", None)
    assert result.status == "error"
    assert "RuntimeError" in result.message and "scanner exploded" in result.message


def test_a_timed_out_check_is_error_not_warn():
    result = cc._timed_out_check("slow", 30.0)
    assert result.status == "error"
    assert "timed out" in result.message


def test_an_unimportable_scanner_is_error_not_warn(monkeypatch):
    # A None entry in sys.modules makes the import raise ImportError.
    monkeypatch.setitem(sys.modules, "tools.ci.pin_census", None)
    result = cc.check_pin_census()
    assert result.status == "error", result.message
    assert "could not be imported" in result.message


def test_report_counts_errors_separately(registry, monkeypatch):
    monkeypatch.delenv(cc.ERROR_MODE_ENV, raising=False)
    report = cc.run_checks(selected=["boom", "fine"])
    assert report.errored_checks == 1
    assert report.warned_checks == 0
    assert report.to_dict()["errored_checks"] == 1


def test_human_format_renders_an_error(registry):
    report = cc.run_checks(selected=["boom"])
    assert "boom" in cc._format_human(report)


# ── Report mode: measured, not yet blocking ─────────────────────────────────

def test_report_mode_keeps_overall_pass_and_says_it_would_block(registry, monkeypatch, capsys):
    monkeypatch.delenv(cc.ERROR_MODE_ENV, raising=False)
    report = cc.run_checks(selected=["boom", "fine"])
    assert report.overall_pass is True
    monkeypatch.setattr(sys, "argv", ["coherence_checker.py", "--check", "boom,fine", "--gate"])
    with pytest.raises(SystemExit) as exc:
        cc.main()
    assert exc.value.code == 0
    err = capsys.readouterr().err
    assert "WOULD HAVE BLOCKED" in err and "boom" in err


# ── Enforce mode: an error blocks, with its own exit code ──────────────────

def test_enforce_mode_error_fails_overall_and_exits_3(registry, monkeypatch, capsys):
    monkeypatch.setenv(cc.ERROR_MODE_ENV, "enforce")
    report = cc.run_checks(selected=["boom", "fine"])
    assert report.overall_pass is False
    monkeypatch.setattr(sys, "argv", ["coherence_checker.py", "--check", "boom,fine", "--gate"])
    with pytest.raises(SystemExit) as exc:
        cc.main()
    assert exc.value.code == cc.EXIT_ERROR == 3
    payload = json.loads(capsys.readouterr().out)
    assert payload["errored_checks"] == 1


def test_enforce_mode_fail_still_exits_1(registry, monkeypatch, capsys):
    monkeypatch.setenv(cc.ERROR_MODE_ENV, "enforce")
    monkeypatch.setattr(sys, "argv", ["coherence_checker.py", "--check", "boom,bad", "--gate"])
    with pytest.raises(SystemExit) as exc:
        cc.main()
    assert exc.value.code == 1
