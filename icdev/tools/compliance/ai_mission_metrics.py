#!/usr/bin/env python3
# CUI // SP-CTI
"""Mission metrics for an AI use case -- what "fit for its declared purpose" is measured by (aia-fit-02).

A use case in ``ai_use_case_inventory`` declares a mission (aia-fit-01). This module holds
how that mission is MEASURED: one YAML file per use case under ``args/ai_mission_metrics/``
naming each metric, which direction is good, the threshold it must meet, and how old its
evidence may get before it no longer counts. Generic benchmarks (BLEU, call counts) say
nothing about whether a benefits-triage assistant routes claims correctly; these do.

``evaluate`` is pure: given the spec and whatever measurements exist, it says pass, warn,
fail -- or ``unknown`` when there is no measurement or it is older than the metric's
evidence window. Unknown is never pass (rem-hyg-13): no evidence is not fitness.

Usage:
    python -m tools.compliance.ai_mission_metrics --validate [--json]
    python -m tools.compliance.ai_mission_metrics --show --project-id p1 --use-case triage [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from icdev._paths import get_data_path

#: What a metric measures. ``eval`` = a pass rate from an eval spec run against the use
#: case's own golden set; ``grounding`` = citation-grounding attribution of its outputs;
#: ``red_team`` = share of adversarial probes resisted; ``latency_p95`` = milliseconds;
#: ``custom`` = a mission KPI recorded by the operator.
METRIC_KINDS = ("eval", "grounding", "red_team", "latency_p95", "custom")
DIRECTIONS = ("higher_is_better", "lower_is_better")
VERDICTS = ("pass", "warn", "fail", "unknown")
DEFAULT_EVIDENCE_MAX_AGE_DAYS = 30
_REQUIRED = ("project_id", "use_case", "metrics")


def metrics_dir() -> Path:
    """args/ai_mission_metrics, resolved when called (never frozen at import)."""
    return get_data_path("args") / "ai_mission_metrics"


def validate_spec(spec: Dict) -> List[str]:
    """Problems with one spec; an empty list means it is usable."""
    errors = [f"missing '{k}'" for k in _REQUIRED if not spec.get(k)]
    seen = set()
    for i, m in enumerate(spec.get("metrics") or []):
        where = f"metrics[{i}]"
        mid = m.get("id")
        if not mid:
            errors.append(f"{where}: missing 'id'")
        elif mid in seen:
            errors.append(f"{where}: duplicate id {mid!r}")
        seen.add(mid)
        if m.get("kind") not in METRIC_KINDS:
            errors.append(f"{where}: kind must be one of {METRIC_KINDS}")
        if m.get("direction") not in DIRECTIONS:
            errors.append(f"{where}: direction must be one of {DIRECTIONS}")
        if not isinstance(m.get("threshold"), (int, float)) or isinstance(m.get("threshold"), bool):
            errors.append(f"{where}: threshold must be a number")
        warn = m.get("warn_threshold")
        if warn is not None and isinstance(m.get("threshold"), (int, float)):
            better = (warn > m["threshold"]) if m.get("direction") == "higher_is_better" else (warn < m["threshold"])
            if not better:
                errors.append(f"{where}: warn_threshold must sit on the good side of threshold")
        if m.get("kind") == "eval" and not m.get("source"):
            errors.append(f"{where}: an eval metric names its eval spec in 'source'")
    return errors


def load_all(directory: Optional[Path] = None) -> List[Dict]:
    """Every spec file, each with ``_file`` and ``_errors``. Files starting with ``_`` are examples."""
    d = Path(directory) if directory else metrics_dir()
    specs = []
    for path in sorted(d.glob("*.yaml")) if d.is_dir() else []:
        if path.name.startswith("_"):
            continue
        try:
            spec = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            errors = validate_spec(spec) if isinstance(spec, dict) else ["not a mapping"]
        except yaml.YAMLError as exc:
            spec, errors = {}, [f"invalid YAML: {exc}"]
        spec = spec if isinstance(spec, dict) else {}
        spec["_file"], spec["_errors"] = path.name, errors
        specs.append(spec)
    return specs


def get_spec(project_id: str, use_case: str, directory: Optional[Path] = None) -> Optional[Dict]:
    """The valid spec for one use case, or None."""
    for spec in load_all(directory):
        if spec.get("project_id") == project_id and spec.get("use_case") == use_case and not spec["_errors"]:
            return spec
    return None


def _parse_ts(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def evaluate(spec: Dict, measurements: Dict[str, Dict], now: Optional[datetime] = None) -> Dict:
    """Judge each metric against its threshold.

    ``measurements`` maps metric id -> ``{"value": float, "measured_at": iso8601}``.
    A metric with no measurement, an unparseable timestamp, or evidence older than its
    ``evidence_max_age_days`` is ``unknown``. Overall: fail if any metric fails, else
    unknown if any is unknown, else warn if any warns, else pass.
    """
    now = now or datetime.now(timezone.utc)
    results = []
    for m in spec.get("metrics") or []:
        meas = measurements.get(m["id"]) or {}
        value, ts = meas.get("value"), _parse_ts(meas.get("measured_at"))
        max_age = timedelta(days=m.get("evidence_max_age_days", DEFAULT_EVIDENCE_MAX_AGE_DAYS))
        if value is None or ts is None:
            verdict, why = "unknown", "no measurement"
        elif now - ts > max_age:
            verdict, why = "unknown", f"evidence {(now - ts).days}d old exceeds {max_age.days}d"
        else:
            higher = m["direction"] == "higher_is_better"
            meets = value >= m["threshold"] if higher else value <= m["threshold"]
            warn = m.get("warn_threshold")
            comfortable = warn is None or (value >= warn if higher else value <= warn)
            verdict = "fail" if not meets else ("pass" if comfortable else "warn")
            why = f"{value} vs threshold {m['threshold']}"
        results.append({"id": m["id"], "kind": m["kind"], "threshold": m["threshold"],
                        "value": value, "measured_at": meas.get("measured_at"),
                        "verdict": verdict, "reason": why})
    verdicts = {r["verdict"] for r in results}
    if not results:
        overall = "unknown"
    elif "fail" in verdicts:
        overall = "fail"
    elif "unknown" in verdicts:
        overall = "unknown"
    elif "warn" in verdicts:
        overall = "warn"
    else:
        overall = "pass"
    return {"project_id": spec.get("project_id"), "use_case": spec.get("use_case"),
            "overall": overall, "metrics": results}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="AI use-case mission metrics (aia-fit-02)")
    ap.add_argument("--validate", action="store_true", help="validate every spec; exit 1 on a problem")
    ap.add_argument("--show", action="store_true", help="evaluate one use case with no measurements")
    ap.add_argument("--project-id")
    ap.add_argument("--use-case")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.show:
        spec = get_spec(args.project_id or "", args.use_case or "")
        if spec is None:
            print(f"no valid mission-metrics spec for {args.project_id}/{args.use_case}", file=sys.stderr)
            return 1
        out = evaluate(spec, {})
        print(json.dumps(out, indent=2) if args.json else f"{out['use_case']}: {out['overall']}")
        return 0

    specs = load_all()
    bad = [s for s in specs if s["_errors"]]
    if args.json:
        print(json.dumps({"specs": len(specs), "invalid": [{s["_file"]: s["_errors"]} for s in bad]}, indent=2))
    else:
        print(f"mission metrics: {len(specs)} spec(s), {len(bad)} invalid")
        for s in bad:
            print(f"  {s['_file']}: {'; '.join(s['_errors'])}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
