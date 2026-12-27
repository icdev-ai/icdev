#!/usr/bin/env python3
# CUI // SP-CTI
"""Degradation forecast for an AI use case's mission metrics (aia-mon-04).

Everything else in ICDEV looks backward: ``ai_mission_metrics.evaluate`` judges the
latest value. This module looks forward. For each metric it reads the series in the
append-only ``ai_mission_measurements`` ledger and asks one question: on its current
trend, when does this metric cross its threshold in the bad direction?

The method is deliberately simple and explainable, so an AO can check it by hand:

* the series is the metric's measurements inside ``window_days`` (newest ``max_points``);
* fewer than ``min_points`` -> ``insufficient_data``. A forecast is never guessed from
  too few points;
* an ordinary least-squares line through (days, value) gives ``trend_per_day`` and R²;
* an EWMA gives the smoothed current ``level`` -- a breach is judged on it, so one
  noisy point neither raises nor clears ``already_breached``;
* the date the LINE reaches the threshold is ``projected_crossing_at``.

TimesFM: ``tools/forecast/timesfm_adapter.py`` and ``forecast_jobs`` exist, but nothing
schedules a job (measured 2026-12-27 on the live board: one ``manual`` job, ``pending``
since 2026-06-27, never completed). It is not used here; see ``TIMESFM_NOTE``.

Return shape of ``forecast_use_case`` (stable -- it is the ``degraded-forecast`` input to
the fitness verdict, aia-ao-01)::

    {
      "project_id", "use_case", "generated_at": iso8601,
      "status": "no_spec" | worst metric status (see USE_CASE_STATUS_ORDER),
      "degraded_forecast": bool,        # any metric degrading or already_breached
      "earliest_crossing_at": iso8601 | None,
      "method": {min_points, max_points, window_days, horizon_days, ewma_alpha},
      "timesfm": TIMESFM_NOTE,
      "metrics": [ forecast_metric(...) dict, ... ],
    }

and of each metric (``forecast_metric``)::

    {"id", "kind", "direction", "threshold", "points": int,
     "level": float | None,              # EWMA-smoothed current value
     "latest_value", "latest_at",
     "trend_per_day": float | None, "r2": float | None,
     "projected_crossing_at": iso8601 | None, "days_to_crossing": float | None,
     "confidence": float (0..1), "confidence_label": "none"|"low"|"medium"|"high",
     "status": one of STATUSES, "reason": str}

Usage:
    python -m tools.compliance.ai_degradation_forecast --project-id P --use-case U [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Tuple

#: Per-metric statuses. ``declining`` = moving the bad way, but the crossing is beyond
#: the horizon; ``stable`` = no trend the data explains (flat, or R² too low to call).
STATUSES = ("insufficient_data", "stable", "improving", "declining", "degrading", "already_breached")
#: Worst first: the use case's status is the first of these any metric has.
USE_CASE_STATUS_ORDER = ("already_breached", "degrading", "declining", "insufficient_data", "stable", "improving")
DEGRADED_STATUSES = ("already_breached", "degrading")

DEFAULT_MIN_POINTS = 4
DEFAULT_MAX_POINTS = 30
DEFAULT_WINDOW_DAYS = 90
DEFAULT_HORIZON_DAYS = 30
DEFAULT_EWMA_ALPHA = 0.5
#: Below this R² a non-threatening slope is called ``stable``, not improving/declining.
MIN_R2_FOR_TREND = 0.3
TIMESFM_NOTE = ("not used: tools/forecast/timesfm_adapter.py has no scheduled producer; "
                "forecast_jobs held one manual job pending since 2026-06-27 (measured 2026-12-27)")


# --------------------------------------------------------------------------- pure math

def linear_fit(xs: Sequence[float], ys: Sequence[float]) -> Tuple[float, float, float]:
    """Ordinary least squares ``y = intercept + slope * x``. Returns (slope, intercept, r2).

    A perfectly flat series fits exactly, so its R² is 1.0 (nothing left unexplained).
    All-equal ``xs`` have no slope: (0.0, mean(y), 0.0).
    """
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0, my, 0.0
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    intercept = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys))
    r2 = 1.0 if ss_tot == 0 else max(0.0, 1.0 - ss_res / ss_tot)
    return slope, intercept, r2


def ewma(values: Sequence[float], alpha: float = DEFAULT_EWMA_ALPHA) -> float:
    """Exponentially weighted moving average, oldest first; returns the final level."""
    level = values[0]
    for v in values[1:]:
        level = alpha * v + (1 - alpha) * level
    return level


def confidence(points: int, r2: float, min_points: int = DEFAULT_MIN_POINTS) -> float:
    """R² scaled by how much data there is: full weight at twice ``min_points``."""
    if points < min_points:
        return 0.0
    return round(r2 * min(1.0, points / (2 * min_points)), 3)


def confidence_label(value: float) -> str:
    if value <= 0:
        return "none"
    return "high" if value >= 0.7 else ("medium" if value >= 0.4 else "low")


def _parse_ts(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def forecast_metric(metric: Dict, series: Sequence[Tuple[object, Optional[float]]], now: datetime, *,
                    min_points: int = DEFAULT_MIN_POINTS, max_points: int = DEFAULT_MAX_POINTS,
                    window_days: int = DEFAULT_WINDOW_DAYS, horizon_days: int = DEFAULT_HORIZON_DAYS,
                    alpha: float = DEFAULT_EWMA_ALPHA) -> Dict:
    """Forecast one metric. ``metric`` is a mission-metrics spec entry (id, kind,
    direction, threshold); ``series`` is ``(measured_at, value)`` pairs in any order."""
    higher = metric["direction"] == "higher_is_better"
    threshold = float(metric["threshold"])
    start = now - timedelta(days=window_days)
    pts = sorted((ts, float(v)) for ts, v in ((_parse_ts(t), v) for t, v in series)
                 if ts is not None and v is not None and start <= ts <= now)[-max_points:]
    out = {"id": metric["id"], "kind": metric.get("kind"), "direction": metric["direction"],
           "threshold": threshold, "points": len(pts), "level": None,
           "latest_value": pts[-1][1] if pts else None,
           "latest_at": pts[-1][0].isoformat() if pts else None,
           "trend_per_day": None, "r2": None, "projected_crossing_at": None,
           "days_to_crossing": None, "confidence": 0.0, "confidence_label": "none"}
    if len(pts) < min_points:
        return {**out, "status": "insufficient_data",
                "reason": f"{len(pts)} point(s) in the last {window_days}d; a forecast needs {min_points}"}

    t0 = pts[0][0]
    xs = [(ts - t0).total_seconds() / 86400 for ts, _ in pts]
    ys = [v for _, v in pts]
    slope, intercept, r2 = linear_fit(xs, ys)
    level = ewma(ys, alpha)
    conf = confidence(len(pts), r2, min_points)
    out.update(level=round(level, 6), trend_per_day=round(slope, 6), r2=round(r2, 4),
               confidence=conf, confidence_label=confidence_label(conf))

    if (level < threshold) if higher else (level > threshold):
        return {**out, "status": "already_breached",
                "reason": f"smoothed level {level:.4g} is past threshold {threshold:g}"}

    bad_slope = slope < 0 if higher else slope > 0
    if not bad_slope:
        trending = slope != 0 and r2 >= MIN_R2_FOR_TREND
        return {**out, "status": "improving" if trending else "stable",
                "reason": f"trend {slope:+.4g}/day does not approach threshold {threshold:g}"}

    crossing = t0 + timedelta(days=(threshold - intercept) / slope)
    days = max(0.0, (crossing - now).total_seconds() / 86400)
    out.update(projected_crossing_at=max(crossing, now).isoformat(), days_to_crossing=round(days, 2))
    if days <= horizon_days:
        return {**out, "status": "degrading",
                "reason": f"trend {slope:+.4g}/day crosses {threshold:g} in {days:.1f}d (horizon {horizon_days}d)"}
    status = "declining" if r2 >= MIN_R2_FOR_TREND else "stable"
    return {**out, "status": status,
            "reason": f"trend {slope:+.4g}/day crosses {threshold:g} in {days:.0f}d, beyond the {horizon_days}d horizon"}


def summarize(project_id: str, use_case: str, metrics: List[Dict], now: datetime, method: Dict) -> Dict:
    """Roll per-metric forecasts into the use-case shape documented above."""
    statuses = {m["status"] for m in metrics}
    status = next((s for s in USE_CASE_STATUS_ORDER if s in statuses), "insufficient_data")
    crossings = [m["projected_crossing_at"] for m in metrics
                 if m["status"] in DEGRADED_STATUSES and m["projected_crossing_at"]]
    return {"project_id": project_id, "use_case": use_case, "generated_at": now.isoformat(),
            "status": status, "degraded_forecast": bool(statuses & set(DEGRADED_STATUSES)),
            "earliest_crossing_at": min(crossings) if crossings else None,
            "method": method, "timesfm": TIMESFM_NOTE, "metrics": metrics}


# --------------------------------------------------------------------------- ledger I/O

def read_series(project_id: str, use_case: str, db_path=None) -> Dict[str, List[Tuple[object, Optional[float]]]]:
    """metric_id -> [(measured_at, value)] from the ledger. No ledger reads as no series."""
    from tools.db.storage import get_connection

    conn = get_connection(db_path=str(db_path)) if db_path else get_connection()
    try:
        rows = conn.execute(
            """SELECT metric_id, value, measured_at FROM ai_mission_measurements
               WHERE project_id = %s AND use_case = %s ORDER BY measured_at""",
            (project_id, use_case),
        ).fetchall()
    except Exception:  # noqa: BLE001 - absent ledger = no data = insufficient_data, never a guess
        return {}
    finally:
        conn.close()
    series: Dict[str, List] = {}
    for r in rows:
        r = dict(r)
        series.setdefault(r["metric_id"], []).append((r["measured_at"], r["value"]))
    return series


def forecast_use_case(project_id: str, use_case: str, db_path=None, now: Optional[datetime] = None, *,
                      spec: Optional[Dict] = None, min_points: int = DEFAULT_MIN_POINTS,
                      max_points: int = DEFAULT_MAX_POINTS, window_days: int = DEFAULT_WINDOW_DAYS,
                      horizon_days: int = DEFAULT_HORIZON_DAYS, alpha: float = DEFAULT_EWMA_ALPHA) -> Dict:
    """Forecast every metric of one use case's mission-metrics spec from the ledger."""
    from tools.compliance.ai_mission_metrics import get_spec

    now = now or datetime.now(timezone.utc)
    method = {"min_points": min_points, "max_points": max_points, "window_days": window_days,
              "horizon_days": horizon_days, "ewma_alpha": alpha}
    spec = spec or get_spec(project_id, use_case)
    if spec is None:
        return {**summarize(project_id, use_case, [], now, method), "status": "no_spec",
                "reason": "no valid mission-metrics spec in args/ai_mission_metrics/"}
    series = read_series(project_id, use_case, db_path)
    metrics = [forecast_metric(m, series.get(m["id"], []), now, min_points=min_points,
                               max_points=max_points, window_days=window_days,
                               horizon_days=horizon_days, alpha=alpha)
               for m in spec.get("metrics") or []]
    return summarize(project_id, use_case, metrics, now, method)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="AI mission-metric degradation forecast (aia-mon-04)")
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--use-case", required=True)
    ap.add_argument("--min-points", type=int, default=DEFAULT_MIN_POINTS)
    ap.add_argument("--window-days", type=int, default=DEFAULT_WINDOW_DAYS)
    ap.add_argument("--horizon-days", type=int, default=DEFAULT_HORIZON_DAYS)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    out = forecast_use_case(args.project_id, args.use_case, min_points=args.min_points,
                            window_days=args.window_days, horizon_days=args.horizon_days)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(f"{out['project_id']}/{out['use_case']}: {out['status']}"
              f"{'  DEGRADED FORECAST' if out['degraded_forecast'] else ''}")
        for m in out["metrics"]:
            print(f"  {m['id']:<20} {m['status']:<18} {m['reason']}")
        if out.get("reason"):
            print(f"  {out['reason']}")
    return 1 if out["status"] == "no_spec" else 0


if __name__ == "__main__":
    sys.exit(main())
