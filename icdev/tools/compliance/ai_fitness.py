#!/usr/bin/env python3
# CUI // SP-CTI
"""AI system fitness: is this AI use case fit for its declared purpose RIGHT NOW? (aia-ao-01)

The spine of the ``aia`` card: an AI system should be trusted only while current,
traceable evidence shows it is fit for its declared purpose and a named person has the
authority to act when it isn't. Every input to that sentence already exists as a merged
module; this one only COMBINES them into one verdict per ``ai_use_case_inventory`` row
and shows the evidence behind it. Nothing here re-implements a judgement:

=====================  ===================================================================
Input                  Module (public API)
=====================  ===================================================================
purpose, designation,  ``ai_use_case_inventory`` row + ``ai_inventory_manager.determine_impact``
owner                  + ``dashboard_users`` (is the owner an ACTIVE user?)
mission metrics        ``ai_mission_metrics.get_spec`` / ``evaluate`` fed by
                       ``ai_evidence.latest_measurements`` (pass/warn/fail/unknown, with age)
pre-deployment gate    ``ai_predeploy_gate.evaluate_predeploy_gate`` (blocking + override)
drift                  ``ai_continuous_monitoring.drift_fitness_input`` (degraded/none)
forecast               ``ai_degradation_forecast.forecast_use_case`` (degraded_forecast)
suspension             ``ai_suspension.current_state`` (latest row: actor, role, reason)
risk acceptance        ``ai_risk_acceptance.active_acceptances`` (scope, expires_at, poam_ref)
=====================  ===================================================================

Verdict rules -- applied top to bottom, the FIRST that matches wins:

====  ===========  ==========================================================================
 #    Verdict      When
====  ===========  ==========================================================================
 1    suspended    the latest suspension row is ``suspend`` -- a named person already acted.
 2    unknown      no use case row, no valid mission-metrics spec, or no metric can be
                   judged: EVERY metric is ``unknown`` (no measurement / evidence older
                   than its window) or the evidence could not be read. Never ``fit``
                   without evidence (rem-hyg-13).
 3    unfit        an UNCOVERED failure: a metric ``fail``, or a blocking pre-deployment
                   gate condition.
 4    unknown      it would otherwise be ``fit`` but an input could not be read
                   (``source_unavailable``) -- an unread input is never a pass.
 5    degraded     a metric ``warn``; a metric ``unknown`` while others are measured;
                   drift degraded; forecast ``degrading``/``already_breached``; a COVERED
                   failure ("accepted until <date>", POA&M ref, or a gate override); or
                   ``unowned`` (high-impact with no active owner) -- which caps at degraded.
 6    fit          every metric ``pass`` with current evidence, the gate does not block,
                   no drift, no degrading forecast, every input read.
====  ===========  ==========================================================================

Covering a failure (rule 3 -> rule 5). Matching is EXACT, as ai_risk_acceptance defines:

* metric ``m`` fails -> covered by an active acceptance of scope ``mission_metric:m``;
* gate condition ``c`` blocks -> covered by scope ``predeploy_gate:c``, or by an active gate
  override (the gate reports status ``overridden``, which already covers only the conditions
  present when it was granted);
* ``predeployment_testing_missing_for_high_impact`` is the gate's view of the SAME eval and
  red-team metrics this verdict judges directly, so it is also covered when every eval /
  red-team metric is passing or its failure is itself covered by ``mission_metric:<id>``.

A bare-kind scope (``predeploy_gate``, ``mission_metric``) is reported but covers nothing:
it would silently cover conditions that did not exist when the risk was accepted.
An expired or revoked acceptance is not active (read-time, ai_risk_acceptance) -- so the
verdict falls back to ``unfit`` by itself, with no job to run.

Usage:
    python -m tools.compliance.ai_fitness --project-id P --use-case U [--json]
    python -m tools.compliance.ai_fitness --portfolio [--project-id P] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional

VERDICTS = ("fit", "degraded", "unfit", "unknown", "suspended")
HIGH_IMPACT_LEVELS = ("high_impact", "safety_impacting")
TESTING_CONDITION = "predeployment_testing_missing_for_high_impact"
TESTING_KINDS = ("eval", "red_team")


def _conn(db_path=None):
    from icdev.tools.db.storage import get_connection

    return get_connection(db_path=str(db_path)) if db_path else get_connection()


def _parse_ts(value) -> Optional[datetime]:
    from icdev.tools.compliance.ai_mission_metrics import _parse_ts as parse

    return parse(value)


def _reason(source: str, condition: str, detail: str) -> Dict:
    return {"source": source, "condition": condition, "detail": detail}


def _unavailable(source: str, exc: BaseException) -> Dict:
    return _reason(source, "source_unavailable", f"{type(exc).__name__}: {exc}")


# --- inputs -------------------------------------------------------------------------

def _inventory_rows(project_id: Optional[str] = None, use_case: Optional[str] = None, db_path=None) -> List[Dict]:
    sql, params, where = "SELECT * FROM ai_use_case_inventory", [], []
    if project_id is not None:
        where.append("project_id = %s")
        params.append(project_id)
    if use_case is not None:
        where.append("name = %s")
        params.append(use_case)
    if where:
        sql += " WHERE " + " AND ".join(where)
    conn = _conn(db_path)
    try:
        rows = [dict(r) for r in conn.execute(sql + " ORDER BY project_id, name", tuple(params)).fetchall()]
    finally:
        conn.close()
    return rows


def _designation(uc: Dict) -> Dict:
    """Stored designation, raised to what the M25-CLS rule implies when that is worse."""
    from icdev.tools.compliance.ai_inventory_manager import VALID_RISK_LEVELS, determine_impact

    level = uc.get("risk_level") or "minimal_risk"
    rights, safety = bool(uc.get("rights_impacting")), bool(uc.get("safety_impacting"))
    try:
        areas = json.loads(uc["impact_areas_json"]) if uc.get("impact_areas_json") else None
        det = determine_impact(areas or [], uc.get("decision_role") or "") if areas is not None else None
    except (TypeError, ValueError):
        det = None
    if det:
        rank = {lvl: i for i, lvl in enumerate(VALID_RISK_LEVELS)}
        if rank.get(det["risk_level"], 0) > rank.get(level, 0):
            level = det["risk_level"]
        rights, safety = rights or det["rights_impacting"], safety or det["safety_impacting"]
    return {"risk_level": level, "rights_impacting": rights, "safety_impacting": safety,
            "high_impact": level in HIGH_IMPACT_LEVELS or rights or safety,
            "rationale": uc.get("classification_rationale")}


def _owner(uc: Dict, db_path=None) -> Dict:
    owner = str(uc.get("owner_user_id") or "").strip() or None
    if owner is None:
        return {"user_id": None, "active": False, "status": None}
    conn = _conn(db_path)
    try:
        row = conn.execute("SELECT id, status, role FROM dashboard_users WHERE id = %s", (owner,)).fetchone()
    finally:
        conn.close()
    row = dict(row) if row else None
    return {"user_id": owner, "active": bool(row and row.get("status") == "active"),
            "status": row.get("status") if row else "not_a_dashboard_user",
            "role": row.get("role") if row else None}


def _age_days(measured_at, now: datetime) -> Optional[float]:
    ts = _parse_ts(measured_at) if measured_at else None
    return None if ts is None else round((now - ts).total_seconds() / 86400.0, 2)


# --- the verdict --------------------------------------------------------------------

def compute_fitness(project_id: str, use_case: str, db_path=None, now: Optional[datetime] = None) -> Dict:
    """The fitness verdict for one AI use case, with every input behind it (rules above)."""
    from icdev.tools.compliance import (ai_continuous_monitoring, ai_degradation_forecast, ai_evidence,
                                        ai_mission_metrics, ai_predeploy_gate, ai_risk_acceptance,
                                        ai_suspension)

    now = now or datetime.now(timezone.utc)
    reasons: List[Dict] = []
    unavailable: List[str] = []
    out: Dict = {"project_id": project_id, "use_case": use_case, "verdict": "unknown", "reasons": reasons,
                 "owner": {"user_id": None, "active": False}, "designation": None, "purpose": None,
                 "evidence": [], "gate": None, "drift": None, "forecast": None, "suspension": None,
                 "acceptances": [], "computed_at": now.isoformat()}

    def fail_source(source, exc):
        unavailable.append(source)
        reasons.append(_unavailable(source, exc))

    # declared purpose, designation, owner
    uc = None
    try:
        rows = _inventory_rows(project_id, use_case, db_path)
        uc = rows[0] if rows else None
        if uc is None:
            reasons.append(_reason("inventory", "not_registered",
                                   f"no ai_use_case_inventory row for {project_id}/{use_case}"))
    except Exception as exc:  # noqa: BLE001 - reported as source_unavailable, never skipped
        fail_source("inventory", exc)
    if uc is not None:
        out["designation"] = _designation(uc)
        out["purpose"] = {"mission": uc.get("mission"), "decision_role": uc.get("decision_role"),
                          "impact_areas_json": uc.get("impact_areas_json"),
                          "llm_functions_json": uc.get("llm_functions_json")}
        try:
            out["owner"] = _owner(uc, db_path)
        except Exception as exc:  # noqa: BLE001
            fail_source("owner", exc)
        if out["designation"]["high_impact"] and not out["owner"].get("active") and "owner" not in unavailable:
            who = out["owner"].get("user_id")
            reasons.append(_reason("owner", "unowned", "high-impact use case with no active owner"
                                   + (f" ({who!r} is {out['owner'].get('status')})" if who else "")))

    # suspension
    try:
        state = ai_suspension.current_state(project_id, use_case, db_path=db_path)
        if state and state.get("action") == "suspend":
            out["suspension"] = {k: state.get(k) for k in ("id", "actor_user_id", "actor_role", "authority",
                                                           "reason", "created_at")}
            reasons.append(_reason("suspension", "suspended",
                                   f"suspended by {state.get('actor_user_id')} ({state.get('actor_role')}) "
                                   f"at {state.get('created_at')}: {state.get('reason')}"))
    except Exception as exc:  # noqa: BLE001
        fail_source("suspension", exc)

    # risk acceptances
    acceptances: List[Dict] = []
    try:
        acceptances = ai_risk_acceptance.active_acceptances(project_id, use_case, now=now, db_path=db_path)
    except Exception as exc:  # noqa: BLE001
        fail_source("risk_acceptance", exc)
    out["acceptances"] = acceptances
    by_scope = {a["scope"]: a for a in acceptances}

    def accepted(scope: str) -> Optional[Dict]:
        return by_scope.get(scope)

    def accepted_detail(a: Dict) -> str:
        return f"accepted until {a['expires_at']} by {a['actor_user_id']} (POA&M {a.get('poam_ref') or 'none'})"

    # mission metrics
    spec, metric_results = None, []
    try:
        spec = ai_mission_metrics.get_spec(project_id, use_case)
        if spec is None:
            reasons.append(_reason("mission_metrics", "no_spec",
                                   "no valid args/ai_mission_metrics spec: nothing defines fitness"))
    except Exception as exc:  # noqa: BLE001
        fail_source("mission_metrics", exc)
    if spec is not None:
        try:
            latest = ai_evidence.latest_measurements(project_id, use_case, db_path=db_path)
            metric_results = ai_mission_metrics.evaluate(spec, latest, now=now)["metrics"]
        except Exception as exc:  # noqa: BLE001
            fail_source("evidence", exc)
    covered_metrics = set()
    for r in metric_results:
        out["evidence"].append({"metric": r["id"], "kind": r["kind"], "verdict": r["verdict"],
                                "value": r["value"], "threshold": r["threshold"],
                                "measured_at": r["measured_at"], "age_days": _age_days(r["measured_at"], now),
                                "reason": r["reason"]})
        if r["verdict"] == "fail":
            a = accepted(f"mission_metric:{r['id']}")
            if a:
                covered_metrics.add(r["id"])
                reasons.append(_reason("mission_metrics", "accepted_failure",
                                       f"{r['id']} fails ({r['reason']}); {accepted_detail(a)}"))
            else:
                reasons.append(_reason("mission_metrics", "metric_fail", f"{r['id']}: {r['reason']}"))
        elif r["verdict"] == "warn":
            reasons.append(_reason("mission_metrics", "metric_warn", f"{r['id']}: {r['reason']}"))
        elif r["verdict"] == "unknown":
            reasons.append(_reason("mission_metrics", "metric_unknown", f"{r['id']}: {r['reason']}"))
    no_evidence = not metric_results or all(r["verdict"] == "unknown" for r in metric_results)

    # pre-deployment gate
    if uc is not None:
        try:
            result = ai_predeploy_gate.evaluate_predeploy_gate(use_case_id=int(uc["id"]), db_path=db_path, now=now)
            g = result["use_cases"][0] if result["use_cases"] else {}
            testing_ok = all(r["verdict"] in ("pass", "warn") or r["id"] in covered_metrics
                             for r in metric_results if r["kind"] in TESTING_KINDS) and \
                any(r["kind"] in TESTING_KINDS for r in metric_results)
            covered, uncovered = [], []
            for b in g.get("blocking") or []:
                if g.get("status") == "overridden":
                    ov = g.get("override") or {}
                    covered.append(b["id"])
                    reasons.append(_reason("predeploy_gate", "overridden_block",
                                           f"{b['id']}: {b['reason']}; overridden until {ov.get('expires_at')} "
                                           f"by {ov.get('actor')}"))
                    continue
                a = accepted(f"predeploy_gate:{b['id']}")
                if a:
                    covered.append(b["id"])
                    reasons.append(_reason("predeploy_gate", "accepted_block",
                                           f"{b['id']}: {b['reason']}; {accepted_detail(a)}"))
                elif b["id"] == TESTING_CONDITION and testing_ok and covered_metrics:
                    covered.append(b["id"])
                    reasons.append(_reason("predeploy_gate", "accepted_block",
                                           f"{b['id']}: {b['reason']}; covered by the accepted mission-metric "
                                           f"failure(s) {sorted(covered_metrics)}"))
                else:
                    uncovered.append(b["id"])
                    reasons.append(_reason("predeploy_gate", "gate_block", f"{b['id']}: {b['reason']}"))
            out["gate"] = {"status": g.get("status"), "gated": g.get("gated"), "blocking": g.get("blocking") or [],
                           "warnings": g.get("warnings") or [], "override": g.get("override"),
                           "covered": covered, "uncovered": uncovered}
        except Exception as exc:  # noqa: BLE001 - GateCannotRun included: never a pass
            fail_source("predeploy_gate", exc)

    # drift
    try:
        drift = ai_continuous_monitoring.drift_fitness_input(project_id, use_case, db_path=db_path, now=now)
        out["drift"] = drift
        if drift.get("degraded"):
            kinds = sorted({f"{d['function_name']}/{d['drift_type']}" for d in drift.get("drift") or []})
            reasons.append(_reason("drift", "drift_degraded", f"current CA-7 drift evidence: {', '.join(kinds)}"))
    except Exception as exc:  # noqa: BLE001
        fail_source("drift", exc)

    # forecast
    if spec is not None:
        try:
            fc = ai_degradation_forecast.forecast_use_case(project_id, use_case, db_path=db_path, now=now, spec=spec)
            out["forecast"] = {"status": fc.get("status"), "degraded_forecast": bool(fc.get("degraded_forecast")),
                               "earliest_crossing_at": fc.get("earliest_crossing_at"),
                               "metrics": [{"id": m["id"], "status": m["status"], "reason": m.get("reason"),
                                            "projected_crossing_at": m.get("projected_crossing_at")}
                                           for m in fc.get("metrics") or []]}
            if out["forecast"]["degraded_forecast"]:
                reasons.append(_reason("forecast", f"forecast_{fc.get('status')}",
                                       f"forecast {fc.get('status')}; earliest crossing "
                                       f"{fc.get('earliest_crossing_at') or 'already past'}"))
        except Exception as exc:  # noqa: BLE001
            fail_source("forecast", exc)

    out["verdict"] = _verdict(out, reasons, no_evidence, uc is None)
    return out


def _verdict(out: Dict, reasons: List[Dict], no_evidence: bool, unregistered: bool) -> str:
    conds = {r["condition"] for r in reasons}
    if out["suspension"]:
        return "suspended"
    if unregistered or no_evidence:
        return "unknown"
    if conds & {"metric_fail", "gate_block"}:
        return "unfit"
    degraded = conds & {"metric_warn", "metric_unknown", "drift_degraded", "accepted_failure", "accepted_block",
                        "overridden_block", "unowned"} or any(c.startswith("forecast_") for c in conds)
    if degraded:
        return "degraded"
    if "source_unavailable" in conds:
        return "unknown"
    return "fit"


def compute_portfolio(project_id: Optional[str] = None, db_path=None, now: Optional[datetime] = None) -> Dict:
    """compute_fitness over every inventory row (optionally one project's)."""
    now = now or datetime.now(timezone.utc)
    out: Dict = {"project_id": project_id, "computed_at": now.isoformat(), "use_cases": [],
                 "counts": {v: 0 for v in VERDICTS}, "error": None}
    try:
        rows = _inventory_rows(project_id, None, db_path)
    except Exception as exc:  # noqa: BLE001 - an unreadable inventory is said so, not an empty portfolio
        out["error"] = _unavailable("inventory", exc)
        return out
    for uc in rows:
        result = compute_fitness(uc["project_id"], uc["name"], db_path=db_path, now=now)
        out["use_cases"].append(result)
        out["counts"][result["verdict"]] += 1
    out["total"] = len(rows)
    return out


# --- CLI ----------------------------------------------------------------------------

def _print_one(r: Dict) -> None:
    print(f"{r['project_id']}/{r['use_case']}: {r['verdict'].upper()}")
    for reason in r["reasons"]:
        print(f"  [{reason['source']}] {reason['condition']}: {reason['detail']}")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="AI system fitness verdict (aia-ao-01)")
    ap.add_argument("--project-id")
    ap.add_argument("--use-case")
    ap.add_argument("--portfolio", action="store_true", help="every inventory row (optionally one project)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.portfolio:
        result = compute_portfolio(args.project_id)
        if args.json:
            print(json.dumps(result, indent=2, default=str))
        elif result["error"]:
            print(f"portfolio unavailable: {result['error']['detail']}", file=sys.stderr)
        else:
            print(f"AI fitness portfolio: {result['total']} use case(s) -- "
                  + ", ".join(f"{k} {v}" for k, v in result["counts"].items()))
            for r in result["use_cases"]:
                _print_one(r)
        return 2 if result["error"] else 0
    if not (args.project_id and args.use_case):
        ap.error("--project-id and --use-case are required (or --portfolio)")
    result = compute_fitness(args.project_id, args.use_case)
    print(json.dumps(result, indent=2, default=str)) if args.json else _print_one(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
