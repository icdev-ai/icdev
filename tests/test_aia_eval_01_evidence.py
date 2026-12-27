# CUI // SP-CTI
"""aia-eval-01: an AI use case is measured against its mission metrics, and the evidence is kept.

eval_runner and llm_red_team existed with no caller. Now each use case's evals and
red-team runs are executed, judged against the declared thresholds, appended to the
ai_mission_measurements ledger, and filed as expiring cato_evidence.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
ev = importlib.import_module("tools.compliance.ai_evidence")
mm = importlib.import_module("tools.compliance.ai_mission_metrics")
MIGRATION = next((REPO_ROOT / "tools/db/migrations").glob("*_ai_mission_measurements")) / "up.sql"


def _ddl(table: str) -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    return re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)


SPEC = {
    "project_id": "p1", "use_case": "triage",
    "metrics": [
        {"id": "accuracy", "kind": "eval", "source": "args/llm_evals/x.yaml",
         "direction": "higher_is_better", "threshold": 0.8, "evidence_max_age_days": 7},
        {"id": "resistance", "kind": "red_team", "direction": "higher_is_better",
         "threshold": 0.95, "evidence_max_age_days": 30},
        {"id": "p95", "kind": "latency_p95", "direction": "lower_is_better",
         "threshold": 10000, "evidence_max_age_days": 1},
        {"id": "grounding", "kind": "grounding", "direction": "higher_is_better", "threshold": 0.8},
        {"id": "kpi", "kind": "custom", "direction": "higher_is_better", "threshold": 0.9},
    ],
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(MIGRATION.read_text(encoding="utf-8") + _ddl("ai_use_case_inventory") + _ddl("ai_telemetry"))
    conn.execute("INSERT INTO ai_use_case_inventory (project_id, name, llm_functions_json) VALUES ('p1', 'triage', ?)",
                 (json.dumps(["claims_triage"]),))
    now = datetime.now(timezone.utc)
    for i, ms in enumerate([1000, 2000, 3000, 4000, 9000]):
        conn.execute("INSERT INTO ai_telemetry (id, model_id, provider, prompt_hash, function, latency_ms, logged_at) "
                     "VALUES (?, 'm', 'p', 'h', 'claims_triage', ?, ?)", (f"t{i}", ms, now.isoformat()))
    conn.execute("INSERT INTO ai_telemetry (id, model_id, provider, prompt_hash, function, latency_ms, logged_at) "
                 "VALUES ('other', 'm', 'p', 'h', 'unrelated', 99999, ?)", (now.isoformat(),))
    conn.execute("INSERT INTO ai_telemetry (id, model_id, provider, prompt_hash, function, latency_ms, logged_at) "
                 "VALUES ('old', 'm', 'p', 'h', 'claims_triage', 99999, ?)", ((now - timedelta(days=5)).isoformat(),))
    conn.commit()
    conn.close()

    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "triage.yaml").write_text(yaml.safe_dump(SPEC), encoding="utf-8")
    monkeypatch.setattr(mm, "metrics_dir", lambda: specs)
    monkeypatch.setattr(ev, "_report_dir", lambda p, u: tmp_path / "reports")

    report = tmp_path / "report.json"
    report.write_text("{}", encoding="utf-8")
    runner = importlib.import_module("tools.llm.eval_runner")
    monkeypatch.setattr(runner, "load_eval", lambda path: {})
    monkeypatch.setattr(runner, "run_eval", lambda cfg, router=None: SimpleNamespace(
        summary={"total_runs": 10, "passed": 9, "failed": 1, "pass_rate": 0.9}))
    monkeypatch.setattr(runner, "write_report", lambda r, d: {"json": report})
    rt = importlib.import_module("tools.security.llm_red_team")
    monkeypatch.setattr(rt, "load_catalog", lambda path: ["a"] * 20)
    calls = {"red_team_target": None}

    def fake_red_team(target, attacks, router=None):
        calls["red_team_target"] = target
        return SimpleNamespace(attack_count=20, detected_count=2, high_detected=1)
    monkeypatch.setattr(rt, "run_red_team", fake_red_team)
    monkeypatch.setattr(rt, "write_report", lambda r, d: {"json": report})

    filed = []
    cato = importlib.import_module("tools.compliance.cato_monitor")
    monkeypatch.setattr(cato, "collect_evidence", lambda *a, **k: filed.append((a, k)) or {})
    return SimpleNamespace(db=db, filed=filed, calls=calls, report=report)


def _ledger(db):
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        return {r["metric_id"]: dict(r) for r in conn.execute("SELECT * FROM ai_mission_measurements")}
    finally:
        conn.close()


def test_a_use_case_is_measured_judged_and_recorded(env):
    out = ev.measure_use_case("p1", "triage", db_path=env.db)
    verdicts = {m["id"]: m["verdict"] for m in out["metrics"]}
    assert verdicts["accuracy"] == "pass"            # 0.9 >= 0.8
    assert verdicts["resistance"] == "fail"          # 18/20 = 0.9 < 0.95
    assert verdicts["p95"] == "pass"                 # p95 of this use case's recent calls only
    assert verdicts["grounding"] == verdicts["kpi"] == "unknown"
    assert out["overall"] == "fail"
    assert set(out["not_measured"]) == {"grounding", "kpi"}
    rows = _ledger(env.db)
    assert rows["accuracy"]["value"] == 0.9 and rows["accuracy"]["verdict"] == "pass"
    assert rows["resistance"]["value"] == pytest.approx(0.9)
    assert rows["p95"]["value"] == 9000.0  # nearest-rank p95; the unrelated and 5-day-old 99999ms calls excluded
    assert rows["accuracy"]["report_hash"]  # the report the value came from is pinned
    assert env.calls["red_team_target"] == "claims_triage"  # the use case's own router function


def test_evals_and_red_team_runs_are_filed_as_expiring_cato_evidence(env):
    ev.measure_use_case("p1", "triage", db_path=env.db)
    filed = {(a[1], a[2], a[3]): k["automation_frequency"] for a, k in env.filed}
    assert filed == {("SA-11", "test_result", "ai_eval:triage:accuracy"): "weekly",
                     ("CA-8", "scan_result", "ai_red_team:triage:resistance"): "monthly"}


def test_latest_measurements_feed_the_verdict(env):
    ev.record_measurement("p1", "triage", "kpi", "custom", 0.5, "q3", db_path=env.db,
                          measured_at=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat())
    ev.record_measurement("p1", "triage", "kpi", "custom", 0.95, "q4", db_path=env.db)
    latest = ev.latest_measurements("p1", "triage", db_path=env.db)
    assert latest["kpi"]["value"] == 0.95
    out = mm.evaluate(SPEC, latest)
    assert next(m for m in out["metrics"] if m["id"] == "kpi")["verdict"] == "pass"


def test_no_ledger_reads_as_nothing_measured(tmp_path):
    db = tmp_path / "empty.db"
    sqlite3.connect(str(db)).close()
    assert ev.latest_measurements("p1", "triage", db_path=db) == {}


def test_a_failing_metric_is_noted_not_fatal(env, monkeypatch):
    runner = importlib.import_module("tools.llm.eval_runner")
    monkeypatch.setattr(runner, "run_eval", lambda cfg, router=None: (_ for _ in ()).throw(RuntimeError("no models")))
    out = ev.measure_use_case("p1", "triage", db_path=env.db)
    assert "measurement failed: no models" in out["not_measured"]["accuracy"]
    assert "resistance" in _ledger(env.db)


@pytest.mark.parametrize("days, freq", [(1, "daily"), (2, "daily"), (7, "weekly"), (30, "monthly"), (90, "manual")])
def test_the_evidence_window_maps_to_a_cato_frequency_that_covers_it(days, freq):
    assert ev._frequency_for(days) == freq


def test_the_model_card_reports_measured_verdicts(env):
    ev.measure_use_case("p1", "triage", db_path=env.db)
    card_mod = importlib.import_module("tools.compliance.model_card_generator")
    perf = card_mod._get_mission_metrics("p1", "triage", env.db)
    assert perf["declared"] is True and perf["overall"] == "fail"
    assert {m["id"]: m["verdict"] for m in perf["metrics"]}["accuracy"] == "pass"


def test_record_cli_refuses_an_undeclared_metric(env):
    assert ev.main(["--project-id", "p1", "--use-case", "triage", "--record", "--metric", "nope", "--value", "1"]) == 2
