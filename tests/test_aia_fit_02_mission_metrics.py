# CUI // SP-CTI
"""aia-fit-02: an AI use case is measured against its declared mission, not generic numbers.

The model card's "performance_metrics" were API call counts -- and even those read 0,
because the query counted a column (``model``) ai_telemetry does not have.
"""
from __future__ import annotations

import importlib
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
mm = importlib.import_module("tools.compliance.ai_mission_metrics")
NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)


def _spec(**over):
    spec = {
        "project_id": "p1", "use_case": "triage",
        "metrics": [
            {"id": "accuracy", "kind": "eval", "source": "args/llm_evals/x.yaml",
             "direction": "higher_is_better", "threshold": 0.9, "warn_threshold": 0.95,
             "evidence_max_age_days": 7},
            {"id": "p95", "kind": "latency_p95", "direction": "lower_is_better", "threshold": 8000},
        ],
    }
    spec.update(over)
    return spec


def _at(days_ago=0):
    return (NOW - timedelta(days=days_ago)).isoformat()


def test_the_shipped_example_is_valid_and_every_shipped_spec_validates():
    example = yaml.safe_load((REPO_ROOT / "args/ai_mission_metrics/_example.yaml").read_text(encoding="utf-8"))
    assert mm.validate_spec(example) == []
    assert [s for s in mm.load_all() if s["_errors"]] == []
    assert mm.main(["--validate"]) == 0


@pytest.mark.parametrize("broken, needle", [
    ({"metrics": [{"id": "a", "kind": "vibes", "direction": "higher_is_better", "threshold": 1}]}, "kind"),
    ({"metrics": [{"id": "a", "kind": "custom", "direction": "up", "threshold": 1}]}, "direction"),
    ({"metrics": [{"id": "a", "kind": "custom", "direction": "higher_is_better", "threshold": "high"}]}, "threshold"),
    ({"metrics": [{"id": "a", "kind": "eval", "direction": "higher_is_better", "threshold": 1}]}, "source"),
    ({"metrics": [{"id": "a", "kind": "custom", "direction": "higher_is_better", "threshold": 0.9,
                   "warn_threshold": 0.8}]}, "warn_threshold"),
    ({"use_case": ""}, "use_case"),
])
def test_validation_names_the_problem(broken, needle):
    assert any(needle in e for e in mm.validate_spec(_spec(**broken)))


def test_no_measurement_is_unknown_never_pass():
    out = mm.evaluate(_spec(), {}, now=NOW)
    assert out["overall"] == "unknown"
    assert {m["verdict"] for m in out["metrics"]} == {"unknown"}


def test_an_empty_spec_is_unknown():
    assert mm.evaluate(_spec(metrics=[]), {}, now=NOW)["overall"] == "unknown"


def test_pass_warn_fail_by_direction():
    good = {"accuracy": {"value": 0.97, "measured_at": _at()}, "p95": {"value": 4000, "measured_at": _at()}}
    assert mm.evaluate(_spec(), good, now=NOW)["overall"] == "pass"
    warn = {**good, "accuracy": {"value": 0.92, "measured_at": _at()}}
    assert mm.evaluate(_spec(), warn, now=NOW)["overall"] == "warn"
    slow = {**good, "p95": {"value": 9000, "measured_at": _at()}}
    assert mm.evaluate(_spec(), slow, now=NOW)["overall"] == "fail"


def test_stale_evidence_is_unknown_and_fail_outranks_it():
    stale = {"accuracy": {"value": 0.99, "measured_at": _at(days_ago=8)}, "p95": {"value": 100, "measured_at": _at()}}
    out = mm.evaluate(_spec(), stale, now=NOW)
    assert out["overall"] == "unknown"
    assert "exceeds 7d" in next(m for m in out["metrics"] if m["id"] == "accuracy")["reason"]
    failing = {**stale, "p95": {"value": 9999, "measured_at": _at()}}
    assert mm.evaluate(_spec(), failing, now=NOW)["overall"] == "fail"


def test_get_spec_returns_only_a_valid_match(tmp_path):
    (tmp_path / "triage.yaml").write_text(yaml.safe_dump(_spec()), encoding="utf-8")
    (tmp_path / "bad.yaml").write_text(yaml.safe_dump(_spec(use_case="bad", metrics=[{"id": "x"}])), encoding="utf-8")
    (tmp_path / "_example.yaml").write_text(yaml.safe_dump(_spec(use_case="example")), encoding="utf-8")
    assert mm.get_spec("p1", "triage", tmp_path)["use_case"] == "triage"
    assert mm.get_spec("p1", "bad", tmp_path) is None
    assert mm.get_spec("p1", "example", tmp_path) is None  # examples are never loaded


def _card_db(tmp_path):
    """ai_telemetry from the shipped DDL -- a narrower private copy would be schema drift."""
    import re

    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    ddl = re.search(r"CREATE TABLE IF NOT EXISTS ai_telemetry \(.*?\n\);", source, re.DOTALL).group(0)
    db = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(ddl)
    conn.executemany(
        "INSERT INTO ai_telemetry (id, project_id, model_id, provider, prompt_hash) VALUES (?, ?, ?, 'p', 'h')",
        [("1", "p1", "model-a"), ("2", "p1", "model-a"), ("3", "p1", "model-b")])
    conn.commit()
    conn.close()
    return db


def test_the_model_card_reports_mission_metrics_and_real_usage(tmp_path, monkeypatch):
    card_mod = importlib.import_module("tools.compliance.model_card_generator")
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "triage.yaml").write_text(yaml.safe_dump(_spec()), encoding="utf-8")
    monkeypatch.setattr(mm, "metrics_dir", lambda: specs)
    card = card_mod.generate_model_card("p1", "triage", db_path=_card_db(tmp_path))
    metrics = card["card"]["metrics"]
    perf = metrics["performance_metrics"]
    assert perf["declared"] is True and perf["overall"] == "unknown"
    assert [m["id"] for m in perf["metrics"]] == ["accuracy", "p95"]
    assert metrics["usage"] == {"total_api_calls": 3, "distinct_models_used": 2}


def test_a_use_case_without_a_spec_says_so(tmp_path, monkeypatch):
    card_mod = importlib.import_module("tools.compliance.model_card_generator")
    monkeypatch.setattr(mm, "metrics_dir", lambda: tmp_path / "none")
    card = card_mod.generate_model_card("p1", "untracked", db_path=_card_db(tmp_path))
    metrics = card["card"]["metrics"]
    assert metrics["performance_metrics"]["declared"] is False
