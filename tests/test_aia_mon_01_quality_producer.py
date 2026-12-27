# CUI // SP-CTI
"""aia-mon-01: something now produces the model quality scores the drift detector reads.

model_monitor.record_quality_score had no caller, so detect_drift never had data. Now
golden-set eval reports and a sampled share of production citation-grounding scores
are recorded, keyed by (model, function), best-effort and counted.
"""
from __future__ import annotations

import importlib
import json
import random
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
qp = importlib.import_module("tools.llm.quality_producer")
mon = importlib.import_module("tools.llm.model_monitor")
ev = importlib.import_module("tools.compliance.ai_evidence")
mm = importlib.import_module("tools.compliance.ai_mission_metrics")


def _ddl(table: str) -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    return re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(mon._SCHEMA_QUALITY + mon._SCHEMA_DRIFT)  # the monitor's own shipped DDL
    conn.close()
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    monkeypatch.setattr(qp, "_config", {"enabled": True, "production_sample_rate": 0.05, "eval_enabled": True})
    monkeypatch.setattr(qp, "_counts", dict.fromkeys(qp._COUNTER_KEYS, 0))
    qp._served.set(None)
    return path


def _scores(path):
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM model_quality_scores ORDER BY created_at")]
    finally:
        conn.close()


def _report(tmp_path, runs):
    path = tmp_path / "eval.json"
    path.write_text(json.dumps({"name": "golden", "runs": runs}), encoding="utf-8")
    return path


def test_an_eval_report_produces_one_score_per_model_with_the_right_keys(db, tmp_path):
    report = _report(tmp_path, [
        {"prompt_id": "a", "model": "sonnet", "model_id": "claude-x", "ok": True, "passed": True,
         "duration_ms": 100, "input_tokens": 10, "output_tokens": 20},
        {"prompt_id": "b", "model": "sonnet", "model_id": "claude-x", "ok": True, "passed": False,
         "duration_ms": 300, "input_tokens": 10, "output_tokens": 40},
        {"prompt_id": "a", "model": "qwen-local", "model_id": "", "ok": True, "passed": True, "duration_ms": 50},
    ])
    rows = qp.record_eval_report("p1", "triage", "accuracy", report, measurement_id="m-1")
    assert len(rows) == 2
    got = {r["model_id"]: r for r in _scores(db)}
    assert set(got) == {"claude-x", "qwen-local"}  # provider model id, else the logical name the eval asked for
    x = got["claude-x"]
    assert x["function_name"] == "eval:p1/triage/accuracy"
    assert x["quality_score"] == 0.5 and x["evaluator"] == qp.EVALUATOR_EVAL
    assert x["response_time_ms"] == 200 and x["token_count"] == 40
    meta = json.loads(x["metadata_json"])
    assert meta["use_case"] == "triage" and meta["measurement_id"] == "m-1" and meta["logical_model"] == "sonnet"
    assert got["qwen-local"]["quality_score"] == 1.0
    assert qp.stats(with_db=False)["process"]["eval_recorded"] == 2


def test_ai_evidence_feeds_each_eval_measurement_to_the_producer(db, tmp_path, monkeypatch):
    conn = sqlite3.connect(str(db))
    mig = next((REPO_ROOT / "tools/db/migrations").glob("*_ai_mission_measurements")) / "up.sql"
    conn.executescript(mig.read_text(encoding="utf-8") + _ddl("ai_use_case_inventory"))
    conn.close()
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "t.yaml").write_text(yaml.safe_dump({"project_id": "p1", "use_case": "triage", "metrics": [
        {"id": "accuracy", "kind": "eval", "source": "args/llm_evals/x.yaml",
         "direction": "higher_is_better", "threshold": 0.8}]}), encoding="utf-8")
    monkeypatch.setattr(mm, "metrics_dir", lambda: specs)
    monkeypatch.setattr(ev, "_report_dir", lambda p, u: tmp_path / "reports")
    report = _report(tmp_path, [{"model": "m", "model_id": "mid", "ok": True, "passed": True}] * 3)
    runner = importlib.import_module("tools.llm.eval_runner")
    monkeypatch.setattr(runner, "load_eval", lambda path: {})
    monkeypatch.setattr(runner, "run_eval", lambda cfg, router=None: SimpleNamespace(
        summary={"total_runs": 3, "passed": 3, "failed": 0, "pass_rate": 1.0}))
    monkeypatch.setattr(runner, "write_report", lambda r, d: {"json": report})
    monkeypatch.setattr(importlib.import_module("tools.compliance.cato_monitor"), "collect_evidence",
                        lambda *a, **k: {})

    ev.measure_use_case("p1", "triage", db_path=db)
    (row,) = _scores(db)
    assert (row["model_id"], row["function_name"], row["quality_score"]) == ("mid", "eval:p1/triage/accuracy", 1.0)


def test_production_scores_are_recorded_at_the_configured_sample_rate(db):
    rate, n = 0.05, 2000
    rng, ref = random.Random(7), random.Random(7)
    expected = sum(1 for _ in range(n) if ref.random() < rate)
    for _ in range(n):
        qp.note_response("docmod_redline", SimpleNamespace(model_id="claude-x", duration_ms=120,
                                                           input_tokens=5, output_tokens=7))
        qp.record_grounding_score("docmod_redline", 0.8, surface="test", rng=rng)
    rows = _scores(db)
    assert len(rows) == expected and 60 <= expected <= 140  # ~5% of 2000, exactly what the seeded RNG drew
    r = rows[0]
    assert (r["model_id"], r["function_name"], r["evaluator"]) == ("claude-x", "docmod_redline", qp.EVALUATOR_GROUNDING)
    assert r["response_time_ms"] == 120 and r["token_count"] == 12
    counts = qp.stats(with_db=False)["process"]
    assert counts["production_recorded"] == expected and counts["production_sampled_out"] == n - expected
    assert qp.stats()["recorded"][qp.EVALUATOR_GROUNDING] == expected


def test_a_score_without_a_noted_model_is_skipped_not_guessed(db, monkeypatch):
    monkeypatch.setitem(qp._config, "production_sample_rate", 1.0)
    qp.note_response("other_function", SimpleNamespace(model_id="claude-x"))
    assert qp.record_grounding_score("docmod_redline", 0.9, surface="test") is None
    # the note is consumed: the next call cannot inherit it either
    assert qp.record_grounding_score("other_function", 0.9, surface="test") is None
    assert _scores(db) == []
    assert qp.stats(with_db=False)["process"]["skipped_no_model"] == 2


def test_failures_inside_the_producer_never_reach_the_caller(db, monkeypatch, tmp_path):
    monkeypatch.setitem(qp._config, "production_sample_rate", 1.0)

    def boom(*a, **k):
        raise RuntimeError("database is down")
    monkeypatch.setattr(mon, "record_quality_score", boom)
    qp.note_response("f", SimpleNamespace(model_id="m"))
    assert qp.record_grounding_score("f", 0.5, surface="test") is None
    assert qp.record_eval_report("p", "u", "m", _report(tmp_path, [{"model": "m", "passed": True}])) == []
    assert qp.record_eval_report("p", "u", "m", tmp_path / "missing.json") == []
    qp.note_response("f", object())  # a response with no attributes at all
    assert qp.stats(with_db=False)["process"]["errors"] == 3


def test_the_redline_surface_records_its_attribution_without_failing_on_producer_errors(monkeypatch):
    rd = importlib.import_module("tools.doc_modernization.redline_drafter")
    seen = []
    monkeypatch.setattr(qp, "record_grounding_score", lambda *a, **k: seen.append((a, k)))
    rd._record_grounding("docmod_redline", 0.73, "f-1")
    assert seen == [(("docmod_redline", 0.73), {"surface": "doc_modernization.redline_drafter",
                                                 "metadata": {"finding_id": "f-1"}})]
    monkeypatch.setattr(qp, "record_grounding_score", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    rd._record_grounding("docmod_redline", 0.73, "f-1")  # does not raise


def test_drift_detection_receives_the_produced_scores_end_to_end(db):
    qp._config["production_sample_rate"] = 1.0
    for score in [0.9, 0.92, 0.88, 0.91, 0.89, 0.9, 0.93, 0.87]:
        qp.note_response("cortex_summarize", SimpleNamespace(model_id="claude-x"))
        qp.record_grounding_score("cortex_summarize", score, surface="test")
    # the baseline is the monitor's first 30 days of data: age these 40 days
    conn = sqlite3.connect(str(db))
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    conn.execute("UPDATE model_quality_scores SET created_at = ?", (old,))
    conn.commit()
    conn.close()
    for score in [0.5, 0.52, 0.48, 0.51, 0.49, 0.5]:
        qp.note_response("cortex_summarize", SimpleNamespace(model_id="claude-x"))
        qp.record_grounding_score("cortex_summarize", score, surface="test")

    events = mon.detect_drift(model_id="claude-x", function_name="cortex_summarize")
    (evt,) = [e for e in events if e["drift_type"] == "quality_degradation"]
    assert evt["severity"] == "critical"


def test_grounding_metric_is_measured_from_sampled_scores(db):
    qp._config["production_sample_rate"] = 1.0
    for score in (0.6, 0.8):
        qp.note_response("claims_triage", SimpleNamespace(model_id="m"))
        qp.record_grounding_score("claims_triage", score, surface="test")
    assert qp.grounding_mean(["claims_triage"], 7) == 0.7
    assert qp.grounding_mean(["unrelated"], 7) is None


def test_the_shipped_config_is_small_and_valid():
    cfg = yaml.safe_load((REPO_ROOT / "args/quality_producer.yaml").read_text(encoding="utf-8"))
    assert 0 < cfg["production_sample_rate"] <= 0.1 and cfg["enabled"] and cfg["eval_enabled"]
