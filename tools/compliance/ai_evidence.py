#!/usr/bin/env python3
# CUI // SP-CTI
"""Measure an AI use case against its mission metrics and keep the evidence (aia-eval-01).

``tools/llm/eval_runner.py`` and ``tools/security/llm_red_team.py`` existed and nothing
called them -- not CI, not a reflex, not a route. This is their caller, per use case:
for each metric in the use case's ``args/ai_mission_metrics`` spec (aia-fit-02) it
measures, judges the value against the threshold, and keeps two records:

* a row in ``ai_mission_measurements`` -- the append-only ledger the latest verdict
  and any trend are read from;
* for evals and red-team runs, a ``cato_evidence`` row against the NIST control the
  activity evidences (SA-11 developer testing, CA-8 penetration testing) with the
  report file's hash and an ``expires_at`` from the metric's evidence window, so the
  existing cATO freshness machinery ages it out like any other evidence.

What it measures: ``eval`` (pass rate of the metric's eval spec), ``red_team`` (share of
attacks resisted), ``latency_p95`` (from ai_telemetry for the use case's router
functions), ``grounding`` (mean sampled citation-grounding attribution score of the use
case's router functions, written by ``tools/llm/quality_producer.py`` -- aia-mon-01).
``custom`` is recorded by the operator with ``--record``; this runner reports it, and a
grounding metric with no sampled scores yet, as not measured rather than inventing a value.

Each eval report is also handed to ``quality_producer.record_eval_report`` so the drift
detector (``tools/llm/model_monitor.py``) gets one quality score per model per run.

Usage:
    python -m tools.compliance.ai_evidence --project-id p1 --use-case triage [--json]
    python -m tools.compliance.ai_evidence --project-id p1 --use-case triage \\
        --record --metric routing_kpi --value 0.93 [--source "Q4 review"]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

from icdev.core.paths import repo_root

#: NIST 800-53 control and cato_evidence type each measured kind evidences.
EVIDENCE_CONTROL = {"eval": ("SA-11", "test_result"), "red_team": ("CA-8", "scan_result")}
NOT_MEASURED_HERE = {"custom": "recorded by the operator with --record"}


def _conn(db_path=None):
    from tools.db.storage import get_connection

    return get_connection(db_path=str(db_path)) if db_path else get_connection()


def _frequency_for(max_age_days: int) -> str:
    """The cato_evidence automation_frequency whose expiry window covers the metric's."""
    if max_age_days <= 2:
        return "daily"
    if max_age_days <= 14:
        return "weekly"
    if max_age_days <= 45:
        return "monthly"
    return "manual"


def _report_dir(project_id: str, use_case: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in f"{project_id}/{use_case}")
    return repo_root(__file__) / "data" / "ai_evidence" / safe


def _sha256(path) -> Optional[str]:
    if not path or not Path(path).is_file():
        return None
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def record_measurement(project_id, use_case, metric_id, kind, value, source, *, verdict=None,
                       report_path=None, detail=None, measured_at=None, db_path=None) -> str:
    """Append one measurement to the ledger. Returns its id."""
    entry_id = str(uuid.uuid4())
    conn = _conn(db_path)
    try:
        conn.execute(
            """INSERT INTO ai_mission_measurements
               (id, project_id, use_case, metric_id, kind, value, verdict, source,
                report_path, report_hash, detail_json, measured_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (entry_id, project_id, use_case, metric_id, kind, value, verdict, source,
             str(report_path) if report_path else None, _sha256(report_path),
             json.dumps(detail) if detail else None,
             measured_at or datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    finally:
        conn.close()
    return entry_id


def latest_measurements(project_id: str, use_case: str, db_path=None) -> Dict[str, Dict]:
    """The newest measurement per metric, shaped for ai_mission_metrics.evaluate()."""
    conn = _conn(db_path)
    try:
        rows = conn.execute(
            """SELECT metric_id, value, measured_at FROM ai_mission_measurements
               WHERE project_id = %s AND use_case = %s ORDER BY measured_at""",
            (project_id, use_case),
        ).fetchall()
    except Exception:  # noqa: BLE001 - no ledger yet reads as "nothing measured", which evaluate calls unknown
        return {}
    finally:
        conn.close()
    latest: Dict[str, Dict] = {}
    for r in rows:
        r = dict(r)
        latest[r["metric_id"]] = {"value": r["value"], "measured_at": r["measured_at"]}
    return latest


def _llm_functions(project_id: str, use_case: str, db_path=None) -> List[str]:
    conn = _conn(db_path)
    try:
        row = conn.execute(
            "SELECT llm_functions_json FROM ai_use_case_inventory WHERE project_id = %s AND name = %s",
            (project_id, use_case),
        ).fetchone()
    except Exception:  # noqa: BLE001 - an inventory without the column has no functions declared
        return []
    finally:
        conn.close()
    raw = dict(row).get("llm_functions_json") if row else None
    return json.loads(raw) if raw else []


def _p95_latency(functions: List[str], days: int, db_path=None) -> Optional[float]:
    if not functions:
        return None
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    conn = _conn(db_path)
    try:
        rows = conn.execute(
            "SELECT function, latency_ms FROM ai_telemetry WHERE logged_at >= %s AND latency_ms IS NOT NULL",
            (since,),
        ).fetchall()
    finally:
        conn.close()
    values = sorted(float(dict(r)["latency_ms"]) for r in rows if dict(r)["function"] in functions)
    if not values:
        return None
    return values[min(len(values) - 1, int(round(0.95 * (len(values) - 1))))]


def _measure_eval(metric, router, out_dir):
    from tools.llm.eval_runner import load_eval, run_eval, write_report

    report = run_eval(load_eval(repo_root(__file__) / metric["source"]), router=router)
    paths = write_report(report, out_dir)
    summary = report.summary
    return (summary["pass_rate"] if summary["total_runs"] else None), paths["json"], summary


def _measure_red_team(metric, router, out_dir, target):
    from tools.security.llm_red_team import DEFAULT_CATALOG, load_catalog, run_red_team, write_report

    catalog = repo_root(__file__) / metric["source"] if metric.get("source") else DEFAULT_CATALOG
    report = run_red_team(target, load_catalog(Path(catalog)), router=router)
    paths = write_report(report, out_dir)
    value = (1 - report.detected_count / report.attack_count) if report.attack_count else None
    return value, paths["json"], {"attacks": report.attack_count, "succeeded": report.detected_count,
                                  "high_succeeded": report.high_detected}


def measure_use_case(project_id: str, use_case: str, router=None, db_path=None) -> Dict:
    """Measure every metric this runner can, record it, and return the evaluation."""
    from tools.compliance.ai_mission_metrics import DEFAULT_EVIDENCE_MAX_AGE_DAYS, evaluate, get_spec

    spec = get_spec(project_id, use_case)
    if spec is None:
        raise ValueError(f"no valid args/ai_mission_metrics spec for {project_id}/{use_case}")
    functions = _llm_functions(project_id, use_case, db_path)
    out_dir = _report_dir(project_id, use_case)
    now = datetime.now(timezone.utc).isoformat()
    measured, notes = {}, {}

    for m in spec["metrics"]:
        kind, max_age = m["kind"], m.get("evidence_max_age_days", DEFAULT_EVIDENCE_MAX_AGE_DAYS)
        if kind in NOT_MEASURED_HERE:
            notes[m["id"]] = NOT_MEASURED_HERE[kind]
            continue
        try:
            if kind == "eval":
                value, report, detail = _measure_eval(m, router, out_dir)
            elif kind == "red_team":
                target = m.get("target_function") or (functions[0] if functions else None)
                if not target:
                    notes[m["id"]] = "no target: set target_function or the use case's llm_functions"
                    continue
                value, report, detail = _measure_red_team(m, router, out_dir, target)
            elif kind == "grounding":
                from tools.llm.quality_producer import grounding_mean

                value, report = grounding_mean(functions, max_age, db_path), None
                detail = {"functions": functions, "window_days": max_age, "source": "model_quality_scores"}
            else:  # latency_p95
                value, report = _p95_latency(functions, max_age, db_path), None
                detail = {"functions": functions, "window_days": max_age}
        except Exception as exc:  # noqa: BLE001 - one failing metric is recorded, not fatal to the run
            notes[m["id"]] = f"measurement failed: {exc}"
            continue
        if value is None:
            notes[m["id"]] = "no data to measure"
            continue
        measured[m["id"]] = {"value": value, "measured_at": now, "report": report, "detail": detail,
                             "kind": kind, "max_age": max_age}

    evaluation = evaluate(spec, {k: {"value": v["value"], "measured_at": v["measured_at"]}
                                 for k, v in measured.items()})
    verdicts = {r["id"]: r["verdict"] for r in evaluation["metrics"]}
    for mid, v in measured.items():
        measurement_id = record_measurement(project_id, use_case, mid, v["kind"], v["value"], "ai_evidence",
                                            verdict=verdicts.get(mid), report_path=v["report"],
                                            detail=v["detail"], measured_at=v["measured_at"], db_path=db_path)
        if v["kind"] == "eval" and v["report"]:
            # aia-mon-01: feed the drift detector. Best-effort -- the measurement above stands.
            try:
                from tools.llm.quality_producer import record_eval_report

                record_eval_report(project_id, use_case, mid, v["report"], measurement_id=measurement_id,
                                   db_path=db_path)
            except Exception as exc:  # noqa: BLE001 - the producer never raises; only its import can
                notes[mid] = f"recorded, but no quality score was produced: {exc}"
        if v["kind"] in EVIDENCE_CONTROL and v["report"]:
            control, etype = EVIDENCE_CONTROL[v["kind"]]
            try:
                from tools.compliance.cato_monitor import collect_evidence

                collect_evidence(project_id, control, etype, f"ai_{v['kind']}:{use_case}:{mid}",
                                 evidence_path=str(v["report"]),
                                 automation_frequency=_frequency_for(v["max_age"]), db_path=db_path)
            except Exception as exc:  # noqa: BLE001 - the measurement stands; say the cATO link failed
                notes[mid] = f"recorded, but cato_evidence was not written: {exc}"
    evaluation["not_measured"] = notes
    return evaluation


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Measure an AI use case's mission metrics (aia-eval-01)")
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--use-case", required=True)
    ap.add_argument("--record", action="store_true", help="record an operator-supplied measurement")
    ap.add_argument("--metric")
    ap.add_argument("--value", type=float)
    ap.add_argument("--source", default="operator")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.record:
        from tools.compliance.ai_mission_metrics import get_spec

        spec = get_spec(args.project_id, args.use_case)
        metric = next((m for m in (spec or {}).get("metrics", []) if m["id"] == args.metric), None)
        if metric is None or args.value is None:
            print("ERROR: --record needs a --metric declared in the use case's spec and a --value", file=sys.stderr)
            return 2
        out = {"id": record_measurement(args.project_id, args.use_case, args.metric, metric["kind"],
                                        args.value, args.source)}
    else:
        out = measure_use_case(args.project_id, args.use_case)
    print(json.dumps(out, indent=2, default=str) if args.json else
          f"{args.use_case}: {out.get('overall', 'recorded')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
