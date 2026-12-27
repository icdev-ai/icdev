# CUI // SP-CTI
"""aia-fix-01: three AI-assurance surfaces that imported names that do not exist.

- /ops/llm: llmops_engine imported ModelMonitor / PromptRegistry / EvalRunner / LLMGateway
  classes. Each call raised, the error row ``[{"error": ...}]`` is truthy, and the card
  read "drift detected" and stayed degraded whatever the models did.
- the ACE eval suite path used parents[4] and resolved outside the repo, so
  ``load_suite()`` always found no file and returned [].
- govcon's AI source disclosure imported ``list_ai_inventory``, which does not exist,
  so it always emitted the TBD stub instead of the registered inventory.
"""
from __future__ import annotations

import importlib
import json

import pytest

eng = importlib.import_module("tools.ops_hub.llmops_engine")
model_monitor = importlib.import_module("tools.llm.model_monitor")


@pytest.fixture
def quiet_summary(monkeypatch):
    """Stub every summary input except drift, which each test sets."""
    for name, value in {
        "get_gateway_stats": {}, "get_cost_report": {}, "get_model_health": {},
        "get_langfuse_traces": [], "get_langfuse_cost_by_model": [],
        "get_langfuse_latency_p95": {}, "get_cost_anomalies": [],
        "get_reasoned_codegen_config": {}, "get_proxy_metrics": {},
    }.items():
        monkeypatch.setattr(eng, name, lambda *a, _v=value, **k: _v)
    return monkeypatch


def test_no_drift_events_on_a_monitored_model_reads_healthy(quiet_summary):
    quiet_summary.setattr(eng, "get_model_health", lambda: {"status": "ok", "models": {"m": {}}})
    quiet_summary.setattr(model_monitor, "get_drift_history", lambda **k: [])
    summary = eng.get_llmops_summary()
    assert summary["has_drift"] is False
    assert summary["drift_measured"] is True
    assert summary["status"] == "healthy"


def test_nothing_monitored_is_unknown_not_healthy(quiet_summary):
    quiet_summary.setattr(eng, "get_model_health", lambda: {"status": "ok", "models": {}})
    quiet_summary.setattr(model_monitor, "get_drift_history", lambda **k: [])
    summary = eng.get_llmops_summary()
    assert summary["models_monitored"] is False
    assert summary["status"] == "unknown"


def test_a_real_drift_event_reads_degraded(quiet_summary):
    event = {"model_id": "m", "function_name": "f", "drift_type": "quality", "severity": "warning"}
    quiet_summary.setattr(model_monitor, "get_drift_history", lambda **k: [event])
    summary = eng.get_llmops_summary()
    assert summary["has_drift"] is True
    assert summary["status"] == "degraded"


def test_drift_that_cannot_be_measured_is_unknown_not_degraded(quiet_summary):
    def boom(**k):
        raise RuntimeError("no database")
    quiet_summary.setattr(model_monitor, "get_drift_history", boom)
    summary = eng.get_llmops_summary()
    assert summary["has_drift"] is False
    assert summary["drift_measured"] is False
    assert summary["status"] == "unknown"


def test_eval_results_come_from_the_runners_json_reports(monkeypatch, tmp_path):
    runner = importlib.import_module("tools.llm.eval_runner")
    monkeypatch.setattr(runner, "load_runner_config", lambda: {"report_dir": str(tmp_path)})
    (tmp_path / "parity-20261227T000000.json").write_text(
        json.dumps({"name": "parity", "summary": {"total_runs": 4, "passed": 3}}), encoding="utf-8")
    results = eng.get_eval_results(limit=5)
    assert results == [{"file": "parity-20261227T000000.json", "total_runs": 4, "passed": 3}]


def test_the_ace_eval_suite_loads_from_the_repo():
    runner = importlib.import_module("tools.ace.eval_runner")
    names = {e["name"] for e in runner.load_suite()}
    assert "basic_done_signal" in names


def test_source_disclosure_lists_the_registered_inventory(monkeypatch):
    acc = importlib.import_module("tools.govcon.ai_clause_compliance")
    assert acc.list_ai_inventory is not None
    item = {"name": "triage-assistant", "purpose": "route tickets", "risk_level": "high_impact"}
    monkeypatch.setattr(acc, "list_ai_inventory", lambda project_id: {"total": 1, "items": [item]})
    artifact = acc._generate_source_disclosure_artifact("opp-1")
    assert artifact["content"]["ai_source_disclosure"]["components"] == [item]
