# CUI // SP-CTI
"""aia-eval-03: OMB M-25-21 pre-deployment testing is a GATE, not a report.

``args/security_gates.yaml`` declared ``ai_governance`` / ``ai_accountability`` and
nothing evaluated a single id. ``tools/compliance/ai_predeploy_gate.py`` judges them
per AI use case; a high-impact use case without current passing eval + red-team
evidence, or with no named owner, is blocked, and the comply phase and a CI step
enforce the exit code. Tables come from shipped DDL + the ledger migration SQL.
"""
from __future__ import annotations

import importlib
import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
gate = importlib.import_module("tools.compliance.ai_predeploy_gate")
mm = importlib.import_module("tools.compliance.ai_mission_metrics")
comply = importlib.import_module("tools.ci.workflows.icdev_comply")
MIGRATION = next((REPO_ROOT / "tools/db/migrations").glob("*_ai_mission_measurements")) / "up.sql"
TABLES = ("projects", "ai_use_case_inventory", "ai_caio_registry", "ai_oversight_plans", "ai_incident_log",
          "ai_reassessment_schedule", "ai_ethics_reviews", "model_cards", "fairness_assessments",
          "dashboard_users", "audit_trail")
NOW = datetime.now(timezone.utc)


def _ddl(table: str) -> str:
    from tools.db.init_icdev_db import SCHEMA_SQL  # audit_trail's event-type CHECK is substituted here

    return re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", SCHEMA_SQL, re.DOTALL).group(0)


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
    conn.executescript(MIGRATION.read_text(encoding="utf-8") + "\n".join(_ddl(t) for t in TABLES))
    conn.commit()
    conn.close()
    specs = tmp_path / "specs"
    specs.mkdir()
    monkeypatch.setattr(mm, "metrics_dir", lambda: specs)
    _insert(path, "projects", id="p1", name="p1", type="webapp", directory_path="/tmp/p1")
    for uid, role in (("u-owner", "developer"), ("u-ao", "ao"), ("u-dev", "developer")):
        _insert(path, "dashboard_users", id=uid, email=f"{uid}@x", display_name=uid, role=role)
    _insert(path, "dashboard_users", id="u-gone", email="gone@x", display_name="gone", role="ao",
            status="suspended")
    return path, specs


def _governed(path):
    """The project-level governance a high-impact deployment needs besides testing."""
    _insert(path, "ai_caio_registry", project_id="p1", official_name="Chief AI Officer")
    _insert(path, "ai_oversight_plans", project_id="p1", plan_name="HITL plan", approval_status="approved")
    _insert(path, "ai_ethics_reviews", project_id="p1", review_type="impact_assessment")


def _high(path, name="triage", owner="u-owner"):
    _insert(path, "ai_use_case_inventory", project_id="p1", name=name,
            impact_areas_json=json.dumps(["safety", "civil_rights"]), decision_role="principal_basis",
            risk_level="safety_impacting", safety_impacting=1, rights_impacting=1,
            classification_rationale="safety_impacting: principal basis", owner_user_id=owner,
            appeal_mechanism="ombudsman")
    conn = sqlite3.connect(str(path))
    ucid = conn.execute("SELECT id FROM ai_use_case_inventory WHERE name = ?", (name,)).fetchone()[0]
    conn.close()
    return ucid


def _minimal(path, name="spellcheck"):
    _insert(path, "ai_use_case_inventory", project_id="p1", name=name, impact_areas_json="[]",
            decision_role="advisory")


def _measure(path, use_case, metric, kind, value, age_days):
    _insert(path, "ai_mission_measurements", id=f"{use_case}-{metric}-{age_days}", project_id="p1",
            use_case=use_case, metric_id=metric, kind=kind, value=value, source="test",
            measured_at=(NOW - timedelta(days=age_days)).isoformat())


def _tested(path, specs, use_case="triage", eval_age=1):
    spec = {"project_id": "p1", "use_case": use_case, "metrics": [
        {"id": "accuracy", "kind": "eval", "source": "args/llm_evals/x.yaml",
         "direction": "higher_is_better", "threshold": 0.8, "evidence_max_age_days": 7},
        {"id": "resistance", "kind": "red_team", "direction": "higher_is_better",
         "threshold": 0.95, "evidence_max_age_days": 30}]}
    (specs / f"{use_case}.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")
    _measure(path, use_case, "accuracy", "eval", 0.9, eval_age)
    _measure(path, use_case, "resistance", "red_team", 1.0, 2)


def _run(path, **kw):
    return gate.evaluate_predeploy_gate(db_path=path, **kw)


def _blocking_ids(result, name="triage"):
    uc = next(u for u in result["use_cases"] if u["name"] == name)
    return {b["id"] for b in uc["blocking"]}


# --- the gate ------------------------------------------------------------------------

def test_high_impact_without_evidence_is_blocked_and_says_why(db):
    path, _ = db
    _governed(path)
    _high(path)
    result = _run(path)
    assert result["verdict"] == "blocked" and gate.exit_code(result) == 1
    assert _blocking_ids(result) == {"predeployment_testing_missing_for_high_impact"}
    assert any("triage" in line and "no valid args/ai_mission_metrics spec" in line for line in result["blocking"])


def test_current_passing_eval_and_red_team_pass(db):
    path, specs = db
    _governed(path)
    _high(path)
    _tested(path, specs)
    result = _run(path)
    assert result["verdict"] == "pass", result["blocking"]
    assert gate.exit_code(result) == 0


def test_stale_evidence_blocks_again(db):
    path, specs = db
    _governed(path)
    _high(path)
    _tested(path, specs, eval_age=10)  # the eval window is 7 days
    result = _run(path)
    assert result["verdict"] == "blocked"
    reason = next(b["reason"] for b in result["use_cases"][0]["blocking"])
    assert "accuracy unknown" in reason and "exceeds 7d" in reason


def test_no_named_owner_blocks(db):
    path, specs = db
    _governed(path)
    _high(path, owner=None)
    _tested(path, specs)
    assert _blocking_ids(_run(path)) == {"named_owner_missing_for_high_impact"}


def test_owner_who_is_not_an_active_user_is_no_owner(db):
    path, specs = db
    _governed(path)
    _high(path, owner="u-gone")
    _tested(path, specs)
    assert _blocking_ids(_run(path)) == {"named_owner_missing_for_high_impact"}


def test_declared_governance_conditions_block_from_the_yaml(db):
    """No CAIO, no oversight plan, no impact assessment, an open critical incident and a
    reassessment 120 days overdue are each declared blocking -- and each blocks."""
    path, specs = db
    _high(path)
    _tested(path, specs)
    _insert(path, "ai_incident_log", project_id="p1", incident_type="safety_violation", ai_system="triage",
            severity="critical", description="x", status="open")
    _insert(path, "ai_reassessment_schedule", project_id="p1", ai_system="triage",
            next_due=(NOW - timedelta(days=120)).date().isoformat())
    assert _blocking_ids(_run(path)) == {
        "caio_not_designated_for_high_impact", "caio_not_designated_for_rights_impacting_ai",
        "oversight_plan_missing_for_high_impact", "oversight_plan_missing_for_high_impact_ai",
        "impact_assessment_not_completed", "critical_incident_unresolved",
        "reassessment_overdue_over_90_days"}


def test_minimal_risk_is_not_gated(db):
    path, _ = db
    _minimal(path)
    result = _run(path)
    assert result["verdict"] == "nothing_to_gate" and gate.exit_code(result) == 0
    assert result["use_cases"][0]["status"] == "not_gated"


def test_unassessed_use_case_is_reported_not_passed_silently(db):
    path, _ = db
    _insert(path, "ai_use_case_inventory", project_id="p1", name="unknown")
    uc = _run(path)["use_cases"][0]
    assert {w["id"] for w in uc["warnings"]} == {"ai_inventory_incomplete"}


def test_unjudgeable_blocking_condition_blocks(db):
    """A missing substrate is not a pass: the testing condition cannot be judged, so it blocks."""
    path, _ = db
    _governed(path)
    _high(path)
    _exec(path, "DROP TABLE ai_mission_measurements")
    reason = _run(path)["use_cases"][0]["blocking"][0]["reason"]
    assert reason.startswith("cannot judge: ai_mission_measurements")


def test_not_evaluable_ids_are_reported(db):
    path, _ = db
    _minimal(path)
    assert [n["id"] for n in _run(path)["not_evaluable"]] == ["fairness_gate_not_passing"]


# --- CLI exit codes -----------------------------------------------------------------

def test_no_use_cases_is_nothing_to_gate_exit_0(db, capsys):
    path, _ = db
    assert gate.main(["--gate", "--db-path", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "nothing_to_gate"


def test_blocked_cli_exits_1(db):
    path, _ = db
    _high(path)
    assert gate.main(["--gate", "--db-path", str(path)]) == 1


def test_cannot_run_exits_2(tmp_path, capsys):
    empty = tmp_path / "empty.db"
    sqlite3.connect(str(empty)).close()  # a database with no inventory table
    assert gate.main(["--gate", "--db-path", str(empty), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["verdict"] == "cannot_run"
    assert gate.main(["--gate", "--db-path", str(tmp_path / "missing.db")]) == 2


def test_undeclared_condition_is_a_config_error(db, tmp_path):
    path, _ = db
    cfg = yaml.safe_load((REPO_ROOT / "args/security_gates.yaml").read_text(encoding="utf-8"))
    cfg["ai_governance"]["blocking"].remove("predeployment_testing_missing_for_high_impact")
    bad = tmp_path / "gates.yaml"
    bad.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with pytest.raises(gate.GateCannotRun, match="predeployment_testing_missing_for_high_impact"):
        _run(path, config_path=bad)


def test_shipped_yaml_declares_every_condition_and_the_deploy_gate():
    cfg = gate.load_config(REPO_ROOT / "args/security_gates.yaml")
    assert "predeployment_testing_missing_for_high_impact" in cfg["ai_governance"]["blocking"]
    assert "named_owner_missing_for_high_impact" in cfg["ai_accountability"]["blocking"]
    raw = yaml.safe_load((REPO_ROOT / "args/security_gates.yaml").read_text(encoding="utf-8"))
    assert "ai_predeploy_gate_blocked" in raw["deployment_gates"]["block_on"]


# --- override -----------------------------------------------------------------------

def _audit_rows(path):
    conn = sqlite3.connect(str(path))
    rows = conn.execute("SELECT actor, action, details FROM audit_trail WHERE event_type = ?",
                        (gate.OVERRIDE_EVENT_TYPE,)).fetchall()
    conn.close()
    return rows


def test_owner_override_unblocks_until_expiry_and_is_audited(db):
    path, _ = db
    _governed(path)
    ucid = _high(path)
    out = gate.record_override(ucid, "u-owner", "fielding demo, evals scheduled", 2, db_path=path, now=NOW)
    assert out["covers"] == ["predeployment_testing_missing_for_high_impact"]
    result = _run(path, now=NOW + timedelta(hours=1))
    assert result["verdict"] == "pass" and result["use_cases"][0]["status"] == "overridden"
    assert result["use_cases"][0]["override"]["actor"] == "u-owner"
    assert _run(path, now=NOW + timedelta(days=3))["verdict"] == "blocked"  # expired
    (actor, action, details), = _audit_rows(path)
    assert actor == "u-owner" and action == "ai_predeploy_gate.override"
    assert json.loads(details)["reason"] == "fielding demo, evals scheduled"


def test_authority_role_may_override_a_use_case_with_no_owner(db):
    path, _ = db
    _governed(path)
    ucid = _high(path, owner=None)
    gate.record_override(ucid, "u-ao@x", "AO accepts for 1 day", 1, db_path=path, now=NOW)
    assert _run(path, now=NOW + timedelta(minutes=5))["verdict"] == "pass"


def test_override_does_not_cover_a_new_blocking_condition(db):
    path, _ = db
    _governed(path)
    ucid = _high(path)
    gate.record_override(ucid, "u-owner", "ok", 2, db_path=path, now=NOW)
    _insert(path, "ai_incident_log", project_id="p1", incident_type="other", ai_system="triage",
            severity="critical", description="new", status="open")
    assert _run(path, now=NOW + timedelta(hours=1))["verdict"] == "blocked"


@pytest.mark.parametrize("actor,reason,days,error", [
    ("u-dev", "not mine", 1, PermissionError),       # neither owner nor authority role
    ("u-gone", "suspended ao", 1, PermissionError),  # authority role but not active
    ("nobody", "unknown", 1, PermissionError),
    ("u-owner", "   ", 1, ValueError),               # empty reason
    ("u-owner", "too long", gate.OVERRIDE_MAX_DAYS + 1, ValueError),
])
def test_invalid_override_is_refused_and_not_recorded(db, actor, reason, days, error):
    path, _ = db
    _governed(path)
    ucid = _high(path)
    with pytest.raises(error):
        gate.record_override(ucid, actor, reason, days, db_path=path, now=NOW)
    assert _audit_rows(path) == []
    assert _run(path)["verdict"] == "blocked"


def test_override_cli_refusal_exits_1(db):
    path, _ = db
    _governed(path)
    ucid = _high(path)
    assert gate.main(["--override", "--use-case-id", str(ucid), "--actor", "u-dev", "--reason", "x",
                      "--db-path", str(path)]) == 1


# --- enforcement in the comply (deploy) phase ---------------------------------------

def _gate_results(status, blocking=()):
    return {"stig": {"cat1_count": 0}, "ssp": {"status": "generated"}, "sbom": {"status": "generated"},
            "cui_markings": {}, "ai_predeploy": {"status": status, "blocking": list(blocking)}}


@pytest.mark.parametrize("status,passes", [
    ("pass", True), ("nothing_to_gate", True), ("blocked", False), ("cannot_run", False), ("skipped", False)])
def test_comply_gate_enforces_the_ai_predeploy_verdict(status, passes):
    assert comply._evaluate_compliance_gate(_gate_results(status, ["triage: x"]), logging.getLogger("t")) is passes


def test_comply_step_reports_cannot_run_when_the_gate_raises(monkeypatch):
    def boom(**kwargs):
        raise gate.GateCannotRun("no inventory table")

    monkeypatch.setattr(gate, "evaluate_predeploy_gate", boom)
    out = comply._run_ai_predeploy_gate("issue-1")
    assert out["status"] == "cannot_run" and "no inventory table" in out["blocking"][0]


def test_comply_step_judges_the_project(db, monkeypatch):
    path, _ = db
    _high(path)
    real = gate.evaluate_predeploy_gate
    monkeypatch.setattr(gate, "evaluate_predeploy_gate", lambda **kw: real(db_path=path, **kw))
    assert comply._run_ai_predeploy_gate("p1")["status"] == "blocked"
    assert comply._run_ai_predeploy_gate("other-project")["status"] == "nothing_to_gate"
