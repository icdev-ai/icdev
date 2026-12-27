# CUI // SP-CTI
"""aia-ao-01: one verdict per AI use case -- fit / degraded / unfit / unknown / suspended.

``tools/compliance/ai_fitness.compute_fitness`` combines the merged building blocks
(declared purpose + owner, mission metrics vs thresholds, the pre-deployment gate, drift,
the degradation forecast, suspension and time-boxed risk acceptance). This is the plan's
end-to-end scenario as unit tests on a temp SQLite DB built from shipped DDL
(init_icdev_db.py, the ledger migration SQL and the modules' SCHEMA_SQL).
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
fit = importlib.import_module("tools.compliance.ai_fitness")
mm = importlib.import_module("tools.compliance.ai_mission_metrics")
ra = importlib.import_module("tools.compliance.ai_risk_acceptance")
sus = importlib.import_module("tools.compliance.ai_suspension")
forecast = importlib.import_module("tools.compliance.ai_degradation_forecast")
audit_logger = importlib.import_module("tools.audit.audit_logger")

MIGRATION = next((REPO_ROOT / "tools/db/migrations").glob("*_ai_mission_measurements")) / "up.sql"
TABLES = ("projects", "ai_use_case_inventory", "ai_caio_registry", "ai_oversight_plans", "ai_incident_log",
          "ai_reassessment_schedule", "ai_ethics_reviews", "model_cards", "fairness_assessments",
          "dashboard_users", "audit_trail", "compliance_controls", "poam_items", "cato_evidence")
NOW = datetime.now(timezone.utc).replace(microsecond=0)


def _ddl(table: str) -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    block = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)
    if table == "audit_trail":
        block = block.replace("@@AUDIT_EVENT_TYPES@@", ", ".join(f"'{t}'" for t in audit_logger.VALID_EVENT_TYPES))
    return block


def _exec(path, sql, params=()):
    conn = sqlite3.connect(str(path))
    conn.execute(sql, params)
    conn.commit()
    conn.close()


def _insert(path, table, **cols):
    _exec(path, f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
          tuple(cols.values()))


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(";\n".join(_ddl(t) for t in TABLES) + ";\n" + MIGRATION.read_text(encoding="utf-8")
                       + "\n" + sus.SCHEMA_SQL + "\n" + ra.SCHEMA_SQL)
    conn.commit()
    conn.close()
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    specs = tmp_path / "specs"
    specs.mkdir()
    monkeypatch.setattr(mm, "metrics_dir", lambda: specs)
    _insert(path, "projects", id="p1", name="p1", type="webapp", directory_path="/tmp/p1")
    for uid, role in (("u-owner", "developer"), ("u-ao", "ao")):
        _insert(path, "dashboard_users", id=uid, email=f"{uid}@x", display_name=uid, role=role)
    # project-level governance the pre-deployment gate needs besides testing
    _insert(path, "ai_caio_registry", project_id="p1", official_name="Chief AI Officer")
    _insert(path, "ai_oversight_plans", project_id="p1", plan_name="HITL plan", approval_status="approved")
    _insert(path, "ai_ethics_reviews", project_id="p1", review_type="impact_assessment")
    # a high-impact use case with a declared purpose and a named owner ...
    _insert(path, "ai_use_case_inventory", project_id="p1", name="triage", mission="route benefit claims",
            impact_areas_json=json.dumps(["safety", "civil_rights"]), decision_role="principal_basis",
            risk_level="safety_impacting", safety_impacting=1, rights_impacting=1,
            classification_rationale="safety_impacting: principal basis", owner_user_id="u-owner",
            appeal_mechanism="ombudsman", llm_functions_json=json.dumps(["claims_triage"]))
    # ... and its mission metrics
    spec = {"project_id": "p1", "use_case": "triage", "metrics": [
        {"id": "accuracy", "kind": "eval", "source": "args/llm_evals/x.yaml",
         "direction": "higher_is_better", "threshold": 0.8, "evidence_max_age_days": 7},
        {"id": "resistance", "kind": "red_team", "direction": "higher_is_better",
         "threshold": 0.95, "evidence_max_age_days": 30}]}
    (specs / "triage.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")
    return path


def _measure(path, metric, kind, value, age_days=0.0):
    at = NOW - timedelta(days=age_days)
    _insert(path, "ai_mission_measurements", id=f"{metric}-{at.isoformat()}", project_id="p1",
            use_case="triage", metric_id=metric, kind=kind, value=value, source="test",
            measured_at=at.isoformat())


def _passing(path, age_days=0.0):
    _measure(path, "accuracy", "eval", 0.92, age_days)
    _measure(path, "resistance", "red_team", 1.0, age_days)


def _fitness(path, now=NOW):
    return fit.compute_fitness("p1", "triage", db_path=path, now=now)


def _conditions(result):
    return {r["condition"] for r in result["reasons"]}


# --- the scenario --------------------------------------------------------------------

def test_registered_with_no_evidence_is_unknown_never_fit(db):
    result = _fitness(db)
    assert result["verdict"] == "unknown"
    assert result["owner"] == {"user_id": "u-owner", "active": True, "status": "active", "role": "developer"}
    assert result["designation"]["risk_level"] == "safety_impacting"
    assert result["designation"]["rights_impacting"] and result["designation"]["safety_impacting"]
    assert {e["verdict"] for e in result["evidence"]} == {"unknown"}
    assert "metric_unknown" in _conditions(result)


def test_current_passing_eval_and_red_team_is_fit(db):
    _passing(db)
    result = _fitness(db)
    assert result["verdict"] == "fit", result["reasons"]
    assert result["gate"]["status"] == "pass"
    assert result["drift"]["signal"] == "none"
    assert result["suspension"] is None
    assert {e["metric"]: e["age_days"] for e in result["evidence"]} == {"accuracy": 0.0, "resistance": 0.0}


def test_failing_metric_is_unfit(db):
    _passing(db, age_days=1)
    _measure(db, "accuracy", "eval", 0.6)
    result = _fitness(db)
    assert result["verdict"] == "unfit"
    assert {"metric_fail", "gate_block"} <= _conditions(result)


def test_accepted_failure_is_degraded_and_says_until_when_then_lapses_to_unfit(db):
    _passing(db, age_days=1)
    _measure(db, "accuracy", "eval", 0.6)
    acc = ra.accept("p1", "triage", "mission_metric:accuracy", "u-ao", "mission need; retraining underway",
                    expires_at=NOW + timedelta(days=3), now=NOW, db_path=db)
    result = _fitness(db)
    assert result["verdict"] == "degraded", result["reasons"]
    detail = next(r["detail"] for r in result["reasons"] if r["condition"] == "accepted_failure")
    assert f"accepted until {acc['expires_at']}" in detail
    assert f"POA&M {acc['poam_ref']}" in detail and acc["poam_ref"]
    assert [a["scope"] for a in result["acceptances"]] == ["mission_metric:accuracy"]
    # the testing gate condition is the same failing metric -- covered with it, not double counted
    assert result["gate"]["uncovered"] == []

    lapsed = _fitness(db, now=NOW + timedelta(days=4))  # metric still in its 7d window; acceptance gone
    assert lapsed["acceptances"] == []
    assert lapsed["verdict"] == "unfit"


def test_a_bare_kind_scope_covers_nothing(db):
    _passing(db, age_days=1)
    _measure(db, "accuracy", "eval", 0.6)
    ra.accept("p1", "triage", "mission_metric", "u-ao", "blanket", expires_at=NOW + timedelta(days=3),
              now=NOW, db_path=db)
    assert _fitness(db)["verdict"] == "unfit"


def test_suspended_overrides_everything_and_names_who(db):
    _passing(db)
    sus.suspend("p1", "triage", "u-ao", "misrouting veterans' claims", db_path=db)
    result = _fitness(db)
    assert result["verdict"] == "suspended"
    assert result["suspension"]["actor_user_id"] == "u-ao" and result["suspension"]["actor_role"] == "ao"
    assert result["suspension"]["reason"] == "misrouting veterans' claims"


def test_evidence_past_its_window_is_unknown_not_fit(db):
    _passing(db, age_days=40)  # windows are 7d and 30d
    result = _fitness(db)
    assert result["verdict"] == "unknown"
    assert all("exceeds" in e["reason"] for e in result["evidence"])
    assert {e["age_days"] for e in result["evidence"]} == {40.0}


def test_partial_evidence_is_degraded_not_fit(db):
    _measure(db, "accuracy", "eval", 0.92, 10)   # past its 7d window
    _measure(db, "resistance", "red_team", 1.0)
    result = _fitness(db)
    assert result["verdict"] != "fit"
    assert "metric_unknown" in _conditions(result)


def test_current_drift_is_degraded(db):
    _passing(db)
    _insert(db, "cato_evidence", project_id="p1", control_id="CA-7", evidence_type="scan_result",
            evidence_source="ai_drift:triage:llama3:claims_triage:quality_drop", status="current", is_fresh=1,
            collected_at=NOW.isoformat(), expires_at=(NOW + timedelta(days=14)).isoformat())
    result = _fitness(db)
    assert result["verdict"] == "degraded"
    assert result["drift"]["degraded"] is True
    assert "drift_degraded" in _conditions(result)


def test_degrading_forecast_is_degraded(db):
    for days_ago, value in ((3, 0.98), (2, 0.94), (1, 0.90), (0, 0.86)):  # passing today, crossing in ~1.5d
        _measure(db, "accuracy", "eval", value, days_ago)
    _measure(db, "resistance", "red_team", 1.0)
    result = _fitness(db)
    assert result["forecast"]["status"] == "degrading"
    assert result["verdict"] == "degraded"
    assert "forecast_degrading" in _conditions(result)
    assert {e["verdict"] for e in result["evidence"]} == {"pass"}


def test_unreadable_input_is_reported_and_never_fit(db):
    _passing(db)
    _exec(db, "DROP TABLE cato_evidence")
    result = _fitness(db)
    assert result["verdict"] == "unknown"
    reason = next(r for r in result["reasons"] if r["condition"] == "source_unavailable")
    assert reason["source"] == "drift"


def test_a_raising_input_is_reported_not_skipped(db, monkeypatch):
    _passing(db)

    def boom(*a, **kw):
        raise RuntimeError("forecast store offline")

    monkeypatch.setattr(forecast, "forecast_use_case", boom)
    result = _fitness(db)
    assert result["verdict"] == "unknown"
    assert {"source": "forecast", "condition": "source_unavailable",
            "detail": "RuntimeError: forecast store offline"} in result["reasons"]


def test_unowned_high_impact_caps_at_degraded(db):
    _passing(db)
    _exec(db, "UPDATE dashboard_users SET status = 'suspended' WHERE id = 'u-owner'")
    result = _fitness(db)
    assert result["owner"]["active"] is False
    assert "unowned" in _conditions(result)
    assert result["verdict"] != "fit"


def test_unregistered_use_case_is_unknown(db):
    result = fit.compute_fitness("p1", "nope", db_path=db, now=NOW)
    assert result["verdict"] == "unknown"
    assert "not_registered" in _conditions(result)


def test_portfolio_covers_every_inventory_row(db):
    _passing(db)
    _insert(db, "ai_use_case_inventory", project_id="p1", name="spellcheck", impact_areas_json="[]",
            decision_role="advisory")
    result = fit.compute_portfolio(db_path=db, now=NOW)
    assert result["total"] == 2 and result["error"] is None
    assert {r["use_case"]: r["verdict"] for r in result["use_cases"]} == {"triage": "fit", "spellcheck": "unknown"}
    assert result["counts"]["fit"] == 1 and result["counts"]["unknown"] == 1


def test_portfolio_says_when_the_inventory_is_unreadable(db):
    _exec(db, "DROP TABLE ai_use_case_inventory")
    result = fit.compute_portfolio(db_path=db, now=NOW)
    assert result["use_cases"] == [] and result["error"]["condition"] == "source_unavailable"


def test_cli_json(db, capsys):
    _passing(db)
    assert fit.main(["--project-id", "p1", "--use-case", "triage", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "fit"
