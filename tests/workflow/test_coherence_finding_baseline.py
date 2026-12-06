# [TEMPLATE: CUI // SP-CTI]
"""The coherence baseline compares FINDINGS, not check ids (T2-08).

`validated_commit._run_coherence` compared the checks failing in the worktree with the
checks failing on main by id. Once main failed check X, a branch could add any number
of new X violations and pass: "X was already red". The baseline now records, per
failing check, a stable key for every finding -- sha256 of (check id, the finding text
with line/column numbers removed) -- so a finding that only MOVED is not new, and a
finding main does not have IS new even inside a check main already fails.

Blocking on new findings in an already-failing check is new blocking, so it is behind
``ICDEV_COHERENCE_BASELINE_MODE`` (ground rule 4): ``enforce`` fails the gate; ``report``
(default) passes with "WOULD HAVE BLOCKED" in the reason. A check that is newly failing
blocks in both modes, as before.
"""
from __future__ import annotations

import json

import pytest

from tools.workflow import validated_commit as vc


def _report(*items):
    return {"checks": [
        {"check_id": "manifest", "status": "pass", "missing": [], "extra": []},
        {"check_id": "attribution_claims", "status": "fail", "message": "n claims",
         "missing": [], "extra": list(items)},
    ]}


A_AT_6 = "tools/x/bom.py:6: 'ported from TBM' — NOT in _ATTRIBUTION_REGISTRY."
A_AT_40 = "tools/x/bom.py:40: 'ported from TBM' — NOT in _ATTRIBUTION_REGISTRY."
B = "tools/y/new.py:3: 'based on FooLib' — NOT in _ATTRIBUTION_REGISTRY."


def test_a_moved_finding_keeps_its_key():
    assert vc._finding_keys(_report(A_AT_6)) == vc._finding_keys(_report(A_AT_40))


def test_a_different_finding_has_a_different_key():
    keys = vc._finding_keys(_report(A_AT_6, B))["attribution_claims"]
    assert len(keys) == 2


def _run(monkeypatch, tmp_path, cwd_items, main_items, mode):
    monkeypatch.setattr(vc, "_run_cancellable",
                        lambda cmd, cwd, timeout, cancel_event=None: (1, json.dumps(_report(*cwd_items)), "ok"))
    baseline = vc._finding_keys(_report(*main_items))
    monkeypatch.setattr(vc, "_main_baseline_failures", lambda tier, timeout: baseline)
    if mode:
        monkeypatch.setenv(vc.BASELINE_MODE_ENV, mode)
    else:
        monkeypatch.delenv(vc.BASELINE_MODE_ENV, raising=False)
    return vc._run_coherence(str(tmp_path), compare_to_main=True)


def test_enforce_blocks_a_new_finding_in_a_check_main_already_fails(monkeypatch, tmp_path):
    ok, reason = _run(monkeypatch, tmp_path, [A_AT_40, B], [A_AT_6], "enforce")
    assert ok is False
    assert "attribution_claims" in reason and "new.py" in reason


def test_report_mode_passes_but_says_it_would_block(monkeypatch, tmp_path):
    ok, reason = _run(monkeypatch, tmp_path, [A_AT_40, B], [A_AT_6], None)
    assert ok is True
    assert "WOULD HAVE BLOCKED" in reason and "new.py" in reason


@pytest.mark.parametrize("mode", ["enforce", None])
def test_only_moved_findings_pass_in_both_modes(monkeypatch, tmp_path, mode):
    ok, reason = _run(monkeypatch, tmp_path, [A_AT_40], [A_AT_6], mode)
    assert ok is True
    assert "WOULD HAVE BLOCKED" not in reason


@pytest.mark.parametrize("mode", ["enforce", None])
def test_a_newly_failing_check_still_blocks_in_both_modes(monkeypatch, tmp_path, mode):
    monkeypatch.setattr(vc, "_run_cancellable",
                        lambda cmd, cwd, timeout, cancel_event=None: (1, json.dumps(_report(B)), "ok"))
    monkeypatch.setattr(vc, "_main_baseline_failures", lambda tier, timeout: {})
    if mode:
        monkeypatch.setenv(vc.BASELINE_MODE_ENV, mode)
    ok, reason = vc._run_coherence(str(tmp_path), compare_to_main=True)
    assert ok is False and "NEW" in reason


def test_baseline_cache_round_trips_findings(monkeypatch, tmp_path):
    monkeypatch.setattr(vc, "BASE_DIR", tmp_path)
    monkeypatch.setattr(vc, "_main_head_sha", lambda: "abc123def4567890")
    runs = []

    def _fake(cmd, cwd, timeout, cancel_event=None):
        runs.append(cmd)
        return 1, json.dumps(_report(A_AT_6)), "ok"

    monkeypatch.setattr(vc, "_run_cancellable", _fake)
    first = vc._main_baseline_failures("fast", 30)
    second = vc._main_baseline_failures("fast", 30)
    assert first == second == vc._finding_keys(_report(A_AT_6))
    assert len(runs) == 1, "the second call must read the cache"


def test_the_nightly_sweep_prewarms_the_same_v2_cache(monkeypatch, tmp_path):
    """The sweep must write what the per-task gate reads, or the gate re-runs the
    full tier for every new main sha."""
    sweep = __import__("importlib").import_module("tools.genesis.reflexes.coherence_sweep")
    monkeypatch.setattr(vc, "BASE_DIR", tmp_path)
    monkeypatch.setattr(vc, "_main_head_sha", lambda: "abc123def4567890")
    monkeypatch.setattr(vc, "_run_cancellable",
                        lambda cmd, cwd, timeout, cancel_event=None: (1, json.dumps(_report(A_AT_6)), "ok"))
    result = sweep.run({}, None)
    assert result.get("baseline_refreshed"), result
    assert vc._main_baseline_failures("full", 30) == vc._finding_keys(_report(A_AT_6))
