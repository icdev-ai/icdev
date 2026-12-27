# CUI // SP-CTI
"""aia-mon-02: drift detection and eval regression RUN on a schedule.

(a) degraded quality scores -> a drift event -> CA-7 cato_evidence filed ONCE (the next
    run, seeing the same drift, does not file again) -> a ``degraded`` fitness input;
    when the drift clears, the evidence is superseded.
(b) eval regression re-measures only use cases whose evidence is going stale.
(c) no reachable LLM -> an eval-needing use case is skipped with the reason.
(d) args/genesis_config.yaml actually enables both on the cato_monitor reflex, which
    the daemon dispatches; the module-less registry entries are gone.

Tables come from shipped DDL (init_icdev_db, the monitor's own schema, the
ai_mission_measurements migration). No model is called.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
import yaml

from icdev.core.paths import repo_root

acm = importlib.import_module("tools.compliance.ai_continuous_monitoring")
mon = importlib.import_module("tools.llm.model_monitor")
reflex = importlib.import_module("tools.genesis.reflexes.cato_monitor")

MIGRATION = next((repo_root() / "tools/db/migrations").glob("*_ai_mission_measurements")) / "up.sql"


def _shipped_ddl(table: str) -> str:
    source = importlib.import_module("tools.db.init_icdev_db").SCHEMA_SQL
    match = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL)
    assert match, f"shipped DDL for {table} not found"
    return match.group(0)


def _ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(path))
    conn.executescript("\n".join([
        _shipped_ddl("projects"), _shipped_ddl("audit_trail"), _shipped_ddl("cato_evidence"),
        _shipped_ddl("ai_use_case_inventory"), mon._SCHEMA_QUALITY, mon._SCHEMA_DRIFT,
        MIGRATION.read_text(encoding="utf-8"),
    ]))
    conn.execute("INSERT INTO projects (id, name, type, directory_path) VALUES ('p1', 'P1', 'webapp', '/srv/p1')")
    conn.execute("INSERT INTO ai_use_case_inventory (project_id, name, llm_functions_json) "
                 "VALUES ('p1', 'triage', ?)", (json.dumps(["triage_chat"]),))
    conn.commit()
    conn.close()
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    return path


def _score(path, value, days_ago, function="triage_chat", model="model-a"):
    conn = sqlite3.connect(str(path))
    n = conn.execute("SELECT COUNT(*) FROM model_quality_scores").fetchone()[0]
    conn.execute(
        "INSERT INTO model_quality_scores (id, model_id, function_name, quality_score, evaluation_method, "
        "created_at) VALUES (?, ?, ?, ?, 'automated', ?)",
        (f"s{n}", model, function, value, _ago(days_ago)),
    )
    conn.commit()
    conn.close()


def _seed_degradation(path):
    for i, v in enumerate((0.90, 0.92, 0.88, 0.91, 0.89, 0.93)):  # baseline, 60..55 days ago
        _score(path, v, 60 - i)
    for i, v in enumerate((0.50, 0.55, 0.48, 0.52)):  # last few days
        _score(path, v, 3 - i * 0.5)


def _rows(path, table):
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table}")]
    finally:
        conn.close()


def test_degraded_scores_file_ca7_evidence_once_and_signal_degraded(db, tmp_path):
    _seed_degradation(db)

    first = acm.drift_sweep(str(db), report_dir=tmp_path / "reports")

    assert first["errors"] == []
    assert first["pairs_seen"] == 1 and first["pairs_checked"] == 1
    assert first["drift_events"] == 1
    assert first["evidence_filed"] == 1 and first["unattributed"] == 0
    events = _rows(db, "model_drift_events")
    assert len(events) == 1 and events[0]["drift_type"] == "quality_degradation"
    evidence = _rows(db, "cato_evidence")
    assert len(evidence) == 1
    row = evidence[0]
    assert (row["control_id"], row["evidence_type"]) == acm.DRIFT_EVIDENCE_CONTROL == ("CA-7", "scan_result")
    assert row["evidence_source"] == "ai_drift:triage:model-a:triage_chat:quality_degradation"
    assert row["status"] == "current" and row["expires_at"] and row["evidence_hash"]
    assert json.loads(open(row["evidence_path"], encoding="utf-8").read())["event"]["id"] == events[0]["id"]

    fitness = acm.drift_fitness_input("p1", "triage", db_path=str(db))
    assert fitness["signal"] == "degraded" and fitness["degraded"] is True
    assert fitness["drift"][0]["drift_type"] == "quality_degradation"
    assert fitness["drift"][0]["function_name"] == "triage_chat"

    # The same drift, seen again on the next run: not filed a second time.
    second = acm.drift_sweep(str(db), report_dir=tmp_path / "reports")
    assert second["drift_events"] == 1
    assert second["evidence_filed"] == 0 and second["evidence_already_current"] == 1
    assert len(_rows(db, "cato_evidence")) == 1
    assert _rows(db, "cato_evidence")[0]["collected_at"] == row["collected_at"]


def test_cleared_drift_supersedes_its_evidence(db, tmp_path):
    _seed_degradation(db)
    acm.drift_sweep(str(db), report_dir=tmp_path)
    for i in range(24):  # recovery: the recent mean is back within 10% of baseline
        _score(db, 0.91, 2 - i * 0.05)

    out = acm.drift_sweep(str(db), report_dir=tmp_path)

    assert out["drift_events"] == 0 and out["drift_cleared"] == 1
    assert _rows(db, "cato_evidence")[0]["status"] == "superseded"
    assert acm.drift_fitness_input("p1", "triage", db_path=str(db))["signal"] == "none"


def test_eval_function_keys_attribute_to_their_use_case_and_unknown_functions_do_not():
    assert acm.attribute("eval:p1/triage/accuracy", {}) == [("p1", "triage")]
    assert acm.attribute("triage_chat", {"triage_chat": [("p1", "triage")]}) == [("p1", "triage")]
    assert acm.attribute("unmapped_fn", {}) == []


def _spec(directory, use_case, kind, window=10):
    metric = {"id": f"{use_case}_m", "kind": kind, "direction": "higher_is_better", "threshold": 0.5,
              "evidence_max_age_days": window}
    if kind == "eval":
        metric["source"] = "args/llm_evals/x.yaml"
    if kind == "latency_p95":
        metric["direction"] = "lower_is_better"
    (directory / f"{use_case}.yaml").write_text(
        yaml.safe_dump({"project_id": "p1", "use_case": use_case, "metrics": [metric]}), encoding="utf-8")


def _measure(db, use_case, days_ago, kind="eval"):
    ev = importlib.import_module("tools.compliance.ai_evidence")
    ev.record_measurement("p1", use_case, f"{use_case}_m", kind, 0.9, "test",
                          measured_at=_ago(days_ago), db_path=str(db))


def test_eval_regression_remeasures_only_stale_use_cases(db, tmp_path):
    specs = tmp_path / "specs"
    specs.mkdir()
    _spec(specs, "fresh", "eval")
    _spec(specs, "stale", "eval")
    _spec(specs, "never", "eval")
    _measure(db, "fresh", 2)   # 2 of 10 days: younger than half its window
    _measure(db, "stale", 6)   # 6 of 10 days: older than half its window
    calls = []

    out = acm.eval_regression(str(db), specs_dir=specs, router_status=lambda: (object(), None),
                              measure=lambda p, u, router=None, db_path=None: calls.append(u) or {"overall": "pass"})

    assert sorted(calls) == ["never", "stale"]
    assert out["use_cases"] == 3 and len(out["remeasured"]) == 2
    assert out["skipped"] == [{"project_id": "p1", "use_case": "fresh", "reason": "fresh"}]
    summary = acm.summarize(None, out)
    assert summary["remeasured"] == 2 and summary["skipped_by_reason"] == {"fresh": 1}


def test_eval_regression_respects_the_per_run_cap(db, tmp_path):
    specs = tmp_path / "specs"
    specs.mkdir()
    for uc in ("a", "b", "c"):
        _spec(specs, uc, "eval")
    calls = []
    out = acm.eval_regression(str(db), specs_dir=specs, max_use_cases=1, router_status=lambda: (object(), None),
                              measure=lambda p, u, **kw: calls.append(u) or {})
    assert len(calls) == 1
    assert sum(1 for s in out["skipped"] if s["reason"].startswith("budget")) == 2


def test_router_unavailable_skips_with_reason_but_measures_what_needs_no_model(db, tmp_path):
    specs = tmp_path / "specs"
    specs.mkdir()
    _spec(specs, "needs_llm", "eval")
    _spec(specs, "latency_only", "latency_p95")
    calls = []
    reason = "router_unavailable: no reachable LLM provider (air-gapped or none configured)"

    out = acm.eval_regression(str(db), specs_dir=specs, router_status=lambda: (None, reason),
                              measure=lambda p, u, **kw: calls.append(u) or {})

    assert calls == ["latency_only"]
    skipped = {s["use_case"]: s["reason"] for s in out["skipped"]}
    assert skipped == {"needs_llm": reason}
    assert out["router"] == {"available": False, "reason": reason}
    assert acm.summarize(None, out)["skipped_by_reason"] == {"router_unavailable": 1}


def test_genesis_config_enables_both_on_the_dispatched_cato_monitor_reflex(db, monkeypatch):
    cfg = yaml.safe_load((repo_root() / "args/genesis_config.yaml").read_text(encoding="utf-8"))
    entry = cfg["reflexes"]["cato_monitor"]
    assert entry["enabled"] is True and entry["interval"] <= 6 * 3600
    assert entry["ai_drift_sweep"] is True
    assert entry["ai_eval_regression"] is True
    assert 0 < entry["ai_eval_stale_ratio"] <= 0.5  # conservative by default
    daemon = importlib.import_module("tools.genesis.daemon")
    assert "cato_monitor" in daemon.REFLEX_NAMES

    # The reflex, given that config block, runs both and reports their counts.
    called = {}

    def _drift(db_path, **kw):
        called["drift"] = kw
        return {"pairs_seen": 2, "pairs_checked": 1, "drift_events": 1, "evidence_filed": 1,
                "evidence_already_current": 0, "drift_cleared": 0, "unattributed": 0, "filed": [], "errors": []}

    def _regression(db_path, **kw):
        called["eval"] = kw
        return {"use_cases": 1, "remeasured": [], "skipped": [{"reason": "fresh"}], "errors": []}

    monkeypatch.setattr(acm, "drift_sweep", _drift)
    monkeypatch.setattr(acm, "eval_regression", _regression)
    monkeypatch.setattr(reflex, "_collect_iqe_files", lambda: [])
    result = reflex.run({**entry, "freshness_sweep": False, "violation_threshold": 1}, None)

    assert called["drift"]["window_days"] == entry["ai_drift_window_days"]
    assert called["eval"]["stale_ratio"] == entry["ai_eval_stale_ratio"]
    summary = result["details"]["ai_monitoring"]["summary"]
    assert summary["pairs_checked"] == 1 and summary["drift_events"] == 1 and summary["evidence_filed"] == 1
    assert summary["skipped_by_reason"] == {"fresh": 1}


def test_reflex_without_the_flags_runs_neither(db, monkeypatch):
    monkeypatch.setattr(acm, "drift_sweep", lambda *a, **kw: pytest.fail("drift ran unflagged"))
    monkeypatch.setattr(acm, "eval_regression", lambda *a, **kw: pytest.fail("regression ran unflagged"))
    monkeypatch.setattr(reflex, "_collect_iqe_files", lambda: [])
    result = reflex.run({"freshness_sweep": False}, None)
    assert "ai_monitoring" not in result.get("details", {})


def test_phantom_registry_entries_are_gone():
    registry = importlib.import_module("tools.genesis.reflex_registry")
    names = {e.name for e in registry.REGISTRY}
    assert "llmops_drift_sweep" not in names
    assert "mlops_data_drift_sweep" not in names
