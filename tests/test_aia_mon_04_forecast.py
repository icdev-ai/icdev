# CUI // SP-CTI
"""aia-mon-04: a mission metric's trend is projected to its threshold, so degradation is
seen before it reaches the mission -- and never guessed from too few points."""
from __future__ import annotations

import importlib
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
fc = importlib.import_module("tools.compliance.ai_degradation_forecast")
MIGRATION = next((REPO_ROOT / "tools/db/migrations").glob("*_ai_mission_measurements")) / "up.sql"

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
ACC = {"id": "accuracy", "kind": "eval", "direction": "higher_is_better", "threshold": 5}
LAT = {"id": "p95", "kind": "latency_p95", "direction": "lower_is_better", "threshold": 1000}


def _series(values, start=T0):
    return [((start + timedelta(days=i)).isoformat(), v) for i, v in enumerate(values)]


def test_flat_series_is_stable():
    out = fc.forecast_metric(ACC, _series([8, 8, 8, 8, 8]), T0 + timedelta(days=4))
    assert out["status"] == "stable"
    assert out["trend_per_day"] == 0 and out["projected_crossing_at"] is None


def test_linear_decline_projects_the_exact_crossing_date():
    # 10, 9, 8, 7 on days 0..3: y = 10 - x reaches 5 on day 5; now is day 3 -> 2 days away
    out = fc.forecast_metric(ACC, _series([10, 9, 8, 7]), T0 + timedelta(days=3))
    assert out["status"] == "degrading"
    assert out["trend_per_day"] == -1.0 and out["r2"] == 1.0
    assert out["projected_crossing_at"] == (T0 + timedelta(days=5)).isoformat()
    assert out["days_to_crossing"] == 2.0
    assert out["level"] == 7.875  # EWMA(0.5): 10 -> 9.5 -> 8.75 -> 7.875


def test_crossing_beyond_the_horizon_is_declining_not_degrading():
    out = fc.forecast_metric(ACC, _series([10, 9, 8, 7]), T0 + timedelta(days=3), horizon_days=1)
    assert out["status"] == "declining" and out["days_to_crossing"] == 2.0


def test_lower_is_better_rising_latency_degrades():
    # 600..900 ms rising 100/day reaches 1000 on day 4; now is day 3
    out = fc.forecast_metric(LAT, _series([600, 700, 800, 900]), T0 + timedelta(days=3))
    assert out["status"] == "degrading"
    assert out["projected_crossing_at"] == (T0 + timedelta(days=4)).isoformat()
    assert out["days_to_crossing"] == 1.0


def test_falling_latency_is_improving():
    out = fc.forecast_metric(LAT, _series([900, 800, 700, 600]), T0 + timedelta(days=3))
    assert out["status"] == "improving" and out["projected_crossing_at"] is None


def test_already_past_threshold_is_already_breached():
    out = fc.forecast_metric(ACC, _series([4, 4, 4, 4]), T0 + timedelta(days=3))
    assert out["status"] == "already_breached"


def test_too_few_points_is_insufficient_data_not_a_guess():
    out = fc.forecast_metric(ACC, _series([10, 9, 8]), T0 + timedelta(days=2))
    assert out["status"] == "insufficient_data"
    assert out["trend_per_day"] is None and out["projected_crossing_at"] is None
    assert out["confidence"] == 0.0


def test_points_outside_the_window_do_not_count():
    old = _series([10, 9], start=T0 - timedelta(days=200))
    out = fc.forecast_metric(ACC, old + _series([8, 7]), T0 + timedelta(days=1))
    assert out["points"] == 2 and out["status"] == "insufficient_data"


def test_noise_lowers_confidence():
    now = T0 + timedelta(days=7)
    clean = fc.forecast_metric(ACC, _series([10, 9.5, 9, 8.5, 8, 7.5, 7, 6.5]), now)
    noisy = fc.forecast_metric(ACC, _series([10, 8.2, 9.9, 7.4, 8.8, 6.6, 8.1, 6.4]), now)
    assert clean["confidence"] == 1.0 and clean["confidence_label"] == "high"
    assert noisy["confidence"] < clean["confidence"]
    assert noisy["r2"] < 1.0


def test_linear_fit_and_ewma_math():
    slope, intercept, r2 = fc.linear_fit([0, 1, 2], [1, 3, 5])
    assert (slope, intercept, r2) == (2.0, 1.0, 1.0)
    assert fc.ewma([0, 4], alpha=0.25) == 1.0


@pytest.fixture
def ledger(tmp_path):
    db = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(MIGRATION.read_text(encoding="utf-8"))
    rows = [("accuracy", "eval", ts, v) for ts, v in _series([10, 9, 8, 7])]
    rows += [("p95", "latency_p95", ts, v) for ts, v in _series([900, 800, 700])]
    rows += [("accuracy", "eval", ts, v) for ts, v in _series([1, 1, 1, 1], start=T0)]  # other use case
    for i, (mid, kind, ts, v) in enumerate(rows):
        uc = "triage" if i < 7 else "other"
        conn.execute("INSERT INTO ai_mission_measurements (id, project_id, use_case, metric_id, kind, value, "
                     "source, measured_at) VALUES (?, 'p1', ?, ?, ?, ?, 'test', ?)", (f"m{i}", uc, mid, kind, v, ts))
    conn.commit()
    conn.close()
    return db


def test_forecast_use_case_reads_the_ledger_and_flags_degraded_forecast(ledger):
    spec = {"project_id": "p1", "use_case": "triage", "metrics": [ACC, LAT]}
    out = fc.forecast_use_case("p1", "triage", db_path=ledger, now=T0 + timedelta(days=3), spec=spec)
    by_id = {m["id"]: m for m in out["metrics"]}
    assert by_id["accuracy"]["status"] == "degrading" and by_id["accuracy"]["points"] == 4
    assert by_id["p95"]["status"] == "insufficient_data"
    assert out["status"] == "degrading" and out["degraded_forecast"] is True
    assert out["earliest_crossing_at"] == (T0 + timedelta(days=5)).isoformat()
    assert set(out["method"]) == {"min_points", "max_points", "window_days", "horizon_days", "ewma_alpha"}


def test_no_spec_and_no_ledger(tmp_path, monkeypatch):
    mm = importlib.import_module("tools.compliance.ai_mission_metrics")
    monkeypatch.setattr(mm, "metrics_dir", lambda: tmp_path / "none")
    assert fc.forecast_use_case("p1", "x", db_path=tmp_path / "e.db")["status"] == "no_spec"
    sqlite3.connect(str(tmp_path / "e.db")).close()
    spec = {"project_id": "p1", "use_case": "x", "metrics": [ACC]}
    out = fc.forecast_use_case("p1", "x", db_path=tmp_path / "e.db", spec=spec)
    assert out["status"] == "insufficient_data" and out["degraded_forecast"] is False
