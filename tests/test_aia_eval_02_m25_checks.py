# CUI // SP-CTI
"""aia-eval-02: OMB M-25-21 checks judge EACH AI system, and evidence has an age.

Most checks were ``COUNT(*) > 0`` per project: one inventory row with a responsible
official satisfied M25-INV-2 for every system, any telemetry row ever satisfied
M25-RISK-3, and M25-RISK-2 (testing), M25-CLS-2 (safety designation) and M25-CLS-3
(rights designation) had no check at all. Tables come from shipped DDL.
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
mm = importlib.import_module("tools.compliance.ai_mission_metrics")
omb = importlib.import_module("tools.compliance.omb_m25_21_assessor")
MIGRATION = next((REPO_ROOT / "tools/db/migrations").glob("*_ai_mission_measurements")) / "up.sql"
TABLES = ("ai_use_case_inventory", "ai_telemetry", "nist_ai_rmf_assessments", "atlas_assessments")
NOW = datetime.now(timezone.utc)


def _ddl(table: str) -> str:
    # SCHEMA_SQL, not the file text: CHECK lists are filled from Python constants
    # at import (@@ASSESSOR_STATUS_VALUES@@, svc-fu-24).
    from tools.db.init_icdev_db import SCHEMA_SQL as source
    return re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)


def _spec(use_case: str) -> dict:
    return {"project_id": "p1", "use_case": use_case, "metrics": [
        {"id": "accuracy", "kind": "eval", "source": "args/llm_evals/x.yaml",
         "direction": "higher_is_better", "threshold": 0.8, "evidence_max_age_days": 7},
        {"id": "resistance", "kind": "red_team", "direction": "higher_is_better",
         "threshold": 0.95, "evidence_max_age_days": 30},
    ]}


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
    return path, specs


def _add(path, **cols):
    cols.setdefault("project_id", "p1")
    conn = sqlite3.connect(str(path))
    conn.execute(f"INSERT INTO ai_use_case_inventory ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                 tuple(cols.values()))
    conn.commit()
    conn.close()


def _high(path, name, **extra):
    """A use case the CLS rule calls safety- and rights-impacting, fully designated."""
    _add(path, name=name, impact_areas_json=json.dumps(["safety", "civil_rights"]),
         decision_role="principal_basis", risk_level="safety_impacting", safety_impacting=1,
         rights_impacting=1, classification_rationale="safety_impacting: principal basis",
         llm_functions_json=json.dumps([f"{name}_fn"]), **extra)


def _measure(path, use_case, metric, kind, value, age_days=0):
    conn = sqlite3.connect(str(path))
    conn.execute("INSERT INTO ai_mission_measurements (id, project_id, use_case, metric_id, kind, value, "
                 "source, measured_at) VALUES (?, 'p1', ?, ?, ?, ?, 'test', ?)",
                 (f"{use_case}-{metric}-{age_days}-{value}", use_case, metric, kind, value,
                  (NOW - timedelta(days=age_days)).isoformat()))
    conn.commit()
    conn.close()


def _tested(path, specs, use_case, eval_age=1, eval_value=0.9):
    (specs / f"{use_case}.yaml").write_text(yaml.safe_dump(_spec(use_case)), encoding="utf-8")
    _measure(path, use_case, "accuracy", "eval", eval_value, eval_age)
    _measure(path, use_case, "resistance", "red_team", 1.0, 2)


def _checks(path):
    return omb.OMBM2521Assessor(db_path=path).get_automated_checks({"id": "p1"})


# --- M25-RISK-2 -------------------------------------------------------------------

def test_risk2_satisfied_by_current_passing_eval_and_red_team(db):
    path, specs = db
    _high(path, "triage")
    _tested(path, specs, "triage")
    assert _checks(path)["M25-RISK-2"][0] == "satisfied"


def test_risk2_expired_eval_is_not_evidence(db):
    path, specs = db
    _high(path, "triage")
    _tested(path, specs, "triage", eval_age=10)  # window is 7d
    status, detail = _checks(path)["M25-RISK-2"]
    assert status == "not_satisfied"
    assert "accuracy unknown" in detail and "triage" in detail


def test_risk2_failing_eval_is_not_evidence(db):
    path, specs = db
    _high(path, "triage")
    _tested(path, specs, "triage", eval_value=0.5)
    assert _checks(path)["M25-RISK-2"][0] == "not_satisfied"


def test_risk2_newest_measurement_wins(db):
    path, specs = db
    _high(path, "triage")
    _tested(path, specs, "triage", eval_value=0.5, eval_age=3)
    _measure(path, "triage", "accuracy", "eval", 0.95, 1)
    assert _checks(path)["M25-RISK-2"][0] == "satisfied"


def test_risk2_is_per_system(db):
    path, specs = db
    _high(path, "triage")
    _high(path, "routing")
    _tested(path, specs, "triage")
    status, detail = _checks(path)["M25-RISK-2"]
    assert status == "partially_satisfied"
    assert "routing: no valid args/ai_mission_metrics spec" in detail


def test_risk2_spec_without_red_team_fails(db):
    path, specs = db
    _high(path, "triage")
    spec = _spec("triage")
    spec["metrics"] = spec["metrics"][:1]
    (specs / "triage.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")
    _measure(path, "triage", "accuracy", "eval", 0.9, 1)
    status, detail = _checks(path)["M25-RISK-2"]
    assert status == "not_satisfied" and "no red_team metric" in detail


def test_risk2_unassessed_use_case_withholds_satisfied(db):
    path, specs = db
    _high(path, "triage")
    _tested(path, specs, "triage")
    _add(path, name="mystery")
    status, detail = _checks(path)["M25-RISK-2"]
    assert status == "partially_satisfied" and "mystery" in detail


def test_risk2_no_high_impact_falls_through_to_crosswalk(db):
    path, _ = db
    _add(path, name="summarizer", impact_areas_json="[]", decision_role="advisory",
         classification_rationale="minimal_risk")
    status, detail = _checks(path)["M25-RISK-2"]
    assert status == "not_assessed" and "no high-impact use case" in detail


# --- M25-CLS-2 / CLS-3 --------------------------------------------------------------

def test_cls2_cls3_satisfied_when_designated_with_rationale(db):
    path, _ = db
    _high(path, "triage")
    checks = _checks(path)
    assert checks["M25-CLS-2"][0] == "satisfied"
    assert checks["M25-CLS-3"][0] == "satisfied"


def test_cls2_missing_designation_fails(db):
    path, _ = db
    _add(path, name="triage", impact_areas_json=json.dumps(["safety"]), decision_role="material_input",
         classification_rationale="x")
    status, detail = _checks(path)["M25-CLS-2"]
    assert status == "not_satisfied" and "safety_impacting is not set" in detail


def test_cls3_missing_rationale_fails(db):
    path, _ = db
    _add(path, name="triage", impact_areas_json=json.dumps(["privacy"]), decision_role="principal_basis",
         rights_impacting=1)
    status, detail = _checks(path)["M25-CLS-3"]
    assert status == "not_satisfied" and "no classification_rationale" in detail


def test_cls_unassessed_use_case_fails(db):
    path, _ = db
    _high(path, "triage")
    _add(path, name="mystery")
    checks = _checks(path)
    for req in ("M25-CLS-2", "M25-CLS-3"):
        status, detail = checks[req]
        assert status == "partially_satisfied" and "mystery: not assessed" in detail


def test_cls_no_inventory_is_not_judged(db):
    path, _ = db
    checks = _checks(path)
    assert "M25-CLS-2" not in checks and "M25-RISK-2" not in checks


# --- per-system existence checks ----------------------------------------------------

def test_inv2_needs_official_on_every_item(db):
    path, _ = db
    _add(path, name="a", responsible_official="Jane Doe")
    _add(path, name="b")
    _add(path, name="c", owner_user_id="u-1")
    status, detail = _checks(path)["M25-INV-2"]
    assert status == "partially_satisfied" and "b:" in detail and "a:" not in detail


def test_risk3_stale_telemetry_is_not_monitoring(db):
    path, _ = db
    _high(path, "triage")
    _add(path, name="nofn")
    conn = sqlite3.connect(str(path))
    conn.execute("INSERT INTO ai_telemetry (id, model_id, provider, prompt_hash, function, project_id, logged_at) "
                 "VALUES ('t1', 'm', 'p', 'h', 'triage_fn', 'p1', ?)", ((NOW - timedelta(days=40)).isoformat(),))
    conn.commit()
    conn.close()
    status, detail = _checks(path)["M25-RISK-3"]
    assert status == "not_satisfied"
    assert "triage: no ai_telemetry" in detail and "nofn: no llm_functions declared" in detail


@pytest.mark.parametrize("age,expected", [(30, "satisfied"), (400, "not_satisfied")])
def test_risk1_assessment_age(db, age, expected):
    path, _ = db
    conn = sqlite3.connect(str(path))
    conn.execute("INSERT INTO nist_ai_rmf_assessments (id, project_id, assessed_at) VALUES ('a1', 'p1', ?)",
                 ((NOW - timedelta(days=age)).isoformat(),))
    conn.commit()
    conn.close()
    assert _checks(path)["M25-RISK-1"][0] == expected


def test_every_status_is_in_the_base_vocabulary(db):
    path, specs = db
    _high(path, "triage")
    _add(path, name="mystery")
    valid = set(omb.OMBM2521Assessor.STATUS_VALUES)
    for raw in _checks(path).values():
        assert (raw[0] if isinstance(raw, tuple) else raw) in valid
