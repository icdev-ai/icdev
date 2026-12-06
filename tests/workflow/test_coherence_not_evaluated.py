# [TEMPLATE: CUI // SP-CTI]
"""A coherence gate that was NOT EVALUATED must not let the task pass (T1-04).

``_run_coherence`` is tri-state: True (passed), False (broke something), None (not
evaluated: timeout, checker error, unparseable output, or a main baseline that could
not be established). ``validate_working_tree`` blocked only on ``False``, so a
``None`` fell through to "All validation gates passed". The metric was stored as
NULL, which is honest, but the verdict was a pass -- the same laundering the
tri-state was introduced to stop (a timeout once counted as a pass in 24 of 25
verifications).

Now ``None`` is a blocking result with a clear reason. Because that is new blocking,
it ships behind ``ICDEV_COHERENCE_NOT_EVALUATED_MODE`` (ground rule 4):

* ``report`` (default): the task still passes, but ``metrics`` carries
  ``coherence_would_block=True`` and ``coherence_would_block_reason``, and a
  WARNING names it -- that is the survey signal, alongside the existing
  ``kanban_verifications.coherence_passed IS NULL`` rows.
* ``enforce``: the task fails with ``coherence NOT EVALUATED -- blocking: ...``.
"""
from __future__ import annotations

import logging

import pytest

from tools.workflow import validated_commit as vc

_NOT_EVALUATED = (None, "coherence NOT EVALUATED — exceeded 120s on tier 'fast'")


@pytest.fixture
def tree(tmp_path, monkeypatch):
    (tmp_path / "x.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(vc, "_run_codelens", lambda *a: (True, "ok", {}))
    monkeypatch.setattr(vc, "_run_pytest", lambda *a: (None, []))
    return tmp_path


def _validate(tree):
    return vc.validate_working_tree(
        str(tree), modified_files=["x.py"], run_e2e=False, run_companion=False,
    )


@pytest.mark.parametrize("reason", [
    "coherence NOT EVALUATED — exceeded 120s on tier 'fast'",
    "coherence NOT EVALUATED — unparseable checker output",
    "coherence NOT EVALUATED — error: FileNotFoundError",
    "coherence NOT EVALUATED — cwd failed but the main baseline could not be established",
])
def test_enforce_mode_blocks_a_not_evaluated_gate(tree, monkeypatch, reason):
    monkeypatch.setenv(vc.NOT_EVALUATED_MODE_ENV, "enforce")
    monkeypatch.setattr(vc, "_run_coherence", lambda *a, **k: (None, reason))
    ok, why, metrics = _validate(tree)
    assert ok is False
    assert "NOT EVALUATED" in why and "blocking" in why
    assert reason in why
    assert metrics["coherence_passed"] is None


def test_report_mode_passes_but_records_would_block(tree, monkeypatch, caplog):
    monkeypatch.delenv(vc.NOT_EVALUATED_MODE_ENV, raising=False)
    monkeypatch.setattr(vc, "_run_coherence", lambda *a, **k: _NOT_EVALUATED)
    with caplog.at_level(logging.WARNING, logger=vc.logger.name):
        ok, _why, metrics = _validate(tree)
    assert ok is True
    assert metrics["coherence_passed"] is None
    assert metrics["coherence_would_block"] is True
    assert "NOT EVALUATED" in metrics["coherence_would_block_reason"]
    assert any("WOULD HAVE BLOCKED" in r.getMessage() for r in caplog.records)


def test_evaluated_pass_does_not_record_would_block(tree, monkeypatch):
    monkeypatch.setenv(vc.NOT_EVALUATED_MODE_ENV, "enforce")
    monkeypatch.setattr(vc, "_run_coherence", lambda *a, **k: (True, "coherence passed"))
    ok, _why, metrics = _validate(tree)
    assert ok is True
    assert not metrics.get("coherence_would_block")


def test_false_still_blocks_in_both_modes(tree, monkeypatch):
    monkeypatch.setattr(vc, "_run_coherence", lambda *a, **k: (False, "coherence broken — NEW: x"))
    for mode in ("report", "enforce"):
        monkeypatch.setenv(vc.NOT_EVALUATED_MODE_ENV, mode)
        ok, why, _m = _validate(tree)
        assert ok is False and "NEW: x" in why
