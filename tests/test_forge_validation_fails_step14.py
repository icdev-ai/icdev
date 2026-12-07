# CUI // SP-CTI
"""A failing FORGE validation fails step 14 and stops generation -- report-only first (item 8).

``step_14_gotcha_validation`` logged the failed checks and returned
``overall_pass: False`` inside a step the run loop recorded as "success", so a child
app that failed FORGE validation was generated to completion and reported done.

Owner decision: a failing validation fails step 14 and stops generation. It ships
report-only (ground rule 4) because, measured, a DEFAULT generated app fails three
checks today:
- ``ICDEV_FORGE_STEP14_MODE=enforce`` raises ``ForgeValidationFailed``;
- ``report`` (the default) puts ``forge_validation_failed`` in the step and at the top
  of the run result, and generation continues.
"""
from __future__ import annotations

import importlib
import json

import pytest

cag = importlib.import_module("tools.builder.child_app_generator")


class _Report:
    def __init__(self, overall_pass, checks):
        self._d = {"overall_pass": overall_pass, "score": 0.5, "passed_checks": 1,
                   "failed_checks": sum(c["status"] == "fail" for c in checks), "warned_checks": 0,
                   "total_checks": len(checks), "checks": checks, "layer_summary": {}}

    def to_dict(self):
        return self._d


FAILING = _Report(False, [{"check_id": "goals_layer", "status": "fail", "message": "no goals", "fix_suggestion": "add"}])


def _with_validator(monkeypatch, report):
    monkeypatch.setattr(cag, "_import_sister", lambda mod, fn: (lambda root: report))


@pytest.fixture()
def enforce(monkeypatch):
    monkeypatch.setenv(cag.FORGE_STEP14_MODE_ENV, "enforce")


@pytest.fixture()
def report(monkeypatch):
    monkeypatch.delenv(cag.FORGE_STEP14_MODE_ENV, raising=False)


def test_enforce_raises_after_writing_the_report(tmp_path, monkeypatch, enforce):
    _with_validator(monkeypatch, FAILING)
    with pytest.raises(cag.ForgeValidationFailed, match="goals_layer"):
        cag.step_14_gotcha_validation(tmp_path, {})
    saved = json.loads((tmp_path / "data" / "gotcha_validation.json").read_text(encoding="utf-8"))
    assert saved["overall_pass"] is False


def test_report_mode_says_it_failed_instead_of_success(tmp_path, monkeypatch, report):
    _with_validator(monkeypatch, FAILING)
    out = cag.step_14_gotcha_validation(tmp_path, {})
    assert out["overall_pass"] is False
    assert out["forge_validation_failed"] is True and "goals_layer" in out["forge_failure"]


def test_a_passing_validation_returns_clean(tmp_path, monkeypatch, enforce):
    _with_validator(monkeypatch, _Report(True, [{"check_id": "goals_layer", "status": "pass"}]))
    out = cag.step_14_gotcha_validation(tmp_path, {})
    assert out["overall_pass"] is True and "forge_validation_failed" not in out


def test_the_fallback_also_fails_on_missing_layers(tmp_path, monkeypatch, enforce):
    monkeypatch.setattr(cag, "_import_sister", lambda mod, fn: None)
    (tmp_path / "goals").mkdir()
    with pytest.raises(cag.ForgeValidationFailed, match="missing"):
        cag.step_14_gotcha_validation(tmp_path, {})


def _run(tmp_path, monkeypatch):
    later = ["step_15_syntax_validation", "step_16_db_execution", "step_17_agent_card_validation"]
    earlier = [n for n in dir(cag) if (n.startswith("step_") and n < "step_14") or n in
               ("_copy_license_files", "_generate_readme", "step_09c_claude_code_config")]
    ran = []
    for fn in earlier + later:
        monkeypatch.setattr(cag, fn, lambda *a, _fn=fn, **k: ran.append(_fn) or {})
    _with_validator(monkeypatch, FAILING)
    return cag.generate_child_app({"app_name": "demo"}, str(tmp_path), "demo", legacy=True), ran, later


def test_enforce_stops_generation_at_step_14(tmp_path, monkeypatch, enforce):
    res, ran, later = _run(tmp_path, monkeypatch)
    assert res["status"] == "failed"
    assert res["steps"]["14_gotcha_validation"]["status"] == "error"
    assert not set(later) & set(ran)
    assert {"15_syntax_validation", "16_db_execution", "17_agent_card_validation"} <= set(res["not_run_steps"])


def test_report_mode_continues_but_says_so_at_the_top(tmp_path, monkeypatch, report):
    res, ran, later = _run(tmp_path, monkeypatch)
    assert set(later) <= set(ran)
    assert "goals_layer" in res["forge_validation_failed"]


def test_it_ships_report_only(report):
    assert cag._forge_step14_enforced() is False
