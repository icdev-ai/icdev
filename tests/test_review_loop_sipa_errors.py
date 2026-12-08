# [TEMPLATE: CUI // SP-CTI]
"""The review loop's SIPA gate never reads "could not assess" as a pass (T1-07).

`tools/quality/review_loop.py::gate_sipa` returned `passed=True, skipped=True` when
SIPA could not be imported, and again when the assessment raised -- a database
outage, a crashed scanner, anything. A result with no verdict defaulted to `allow`.
The gate a reviewer relied on was green whenever it was broken.

Now each of those is `error=True, passed=False`, and a gate that could not assess is
never counted as passed. (Having no changed .py files is not that: it is an ordinary
skip, shaped like every other gate's.) Blocking on an error is new, so it is behind ``ICDEV_SIPA_GATE_ERROR_MODE``
(ground rule 4): ``enforce`` makes the errored gate blocking; ``report`` (default)
keeps it out of the blocking score -- but still not passed -- and says it would block.
"""
from __future__ import annotations

import importlib
import sys
import types

import pytest

rl = importlib.import_module("tools.quality.review_loop")
CFG = {"blocking": True, "block_on": ["quarantine"]}


def _fake_pr_gates(monkeypatch, assess):
    fake = types.ModuleType("tools.integrity.pr_gates")
    fake.assess_changed_files = assess
    monkeypatch.setitem(sys.modules, "tools.integrity.pr_gates", fake)


def _raise(exc):
    def _assess(**_kw):
        raise exc
    return _assess


def _gate(base="origin/main"):
    return rl.gate_sipa(["x.py"], CFG, autofix=False, repo_root=rl.ROOT, base=base)


def _unimportable(monkeypatch):
    monkeypatch.setitem(sys.modules, "tools.integrity.pr_gates", None)  # import -> ImportError


def _db_outage(monkeypatch):
    _fake_pr_gates(monkeypatch, _raise(ConnectionError("database is unreachable")))


def _scanner_crash(monkeypatch):
    _fake_pr_gates(monkeypatch, _raise(RuntimeError("scanner crashed")))


def _no_verdict(monkeypatch):
    _fake_pr_gates(monkeypatch, lambda **_kw: {"risk_score": 0.0, "findings": []})


PATHS = {
    "import_failure": _unimportable,
    "db_outage": _db_outage,
    "scanner_crash": _scanner_crash,
    "no_verdict": _no_verdict,
}


@pytest.mark.parametrize("path", sorted(PATHS))
def test_every_could_not_assess_path_is_an_error_and_never_passed(monkeypatch, path):
    monkeypatch.delenv(rl.SIPA_ERROR_MODE_ENV, raising=False)
    PATHS[path](monkeypatch)
    res = _gate()
    assert res.error is True, res.detail
    assert res.passed is False
    assert res.skipped is False


@pytest.mark.parametrize("path", sorted(PATHS))
def test_enforce_mode_blocks_on_error(monkeypatch, path):
    monkeypatch.setenv(rl.SIPA_ERROR_MODE_ENV, "enforce")
    PATHS[path](monkeypatch)
    res = _gate()
    assert res.blocking is True
    green, _score = rl.ReviewLoop._score([res])
    assert green is False


@pytest.mark.parametrize("path", sorted(PATHS))
def test_report_mode_does_not_block_and_says_it_would(monkeypatch, path):
    monkeypatch.delenv(rl.SIPA_ERROR_MODE_ENV, raising=False)
    PATHS[path](monkeypatch)
    res = _gate()
    assert res.blocking is False
    assert "WOULD HAVE BLOCKED" in res.detail


def test_no_changed_files_is_a_skip_shaped_like_every_other_gate_skip():
    """Nothing to assess is not an error. Review of #2682: it used to be
    ``passed=False, blocking=False`` while every other gate's no-files skip is
    ``passed=True, skipped=True`` with its configured blocking flag."""
    res = rl.gate_sipa([], CFG, autofix=False, repo_root=rl.ROOT, base="origin/main")
    ruff = rl.gate_ruff([], {}, autofix=False, repo_root=rl.ROOT)
    assert (res.skipped, res.passed, res.error) == (ruff.skipped, ruff.passed, ruff.error) == (True, True, False)
    assert res.blocking is bool(CFG.get("blocking", True))


def test_a_real_verdict_is_unchanged(monkeypatch):
    _fake_pr_gates(monkeypatch, lambda **_kw: {"verdict": "allow", "risk_score": 3.0, "findings": []})
    res = _gate()
    assert res.passed is True and res.error is False
