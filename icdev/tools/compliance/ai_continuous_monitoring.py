#!/usr/bin/env python3
# CUI // SP-CTI
"""Scheduled AI drift detection and eval regression (aia-mon-02).

Two capabilities existed and nothing ran them on a clock:

* ``tools/llm/model_monitor.detect_drift`` -- a Welch t-test of each (model, function)
  pair's recent quality scores against its baseline. Since aia-mon-01 something writes
  those scores (``tools/llm/quality_producer.py``); nothing ever asked the question.
* ``tools/compliance/ai_evidence.measure_use_case`` -- re-runs a use case's evals, red
  team, grounding and latency metrics and files expiring ``cato_evidence``. Nothing
  scheduled it, so every piece of evidence it wrote simply aged out.

``tools/genesis/reflex_registry.py`` declared ``llmops_drift_sweep`` /
``mlops_data_drift_sweep`` for this, but that file schedules nothing and neither had a
module. This module is the work; the ``cato_monitor`` reflex (6 h, already in the
daemon's ``REFLEX_NAMES`` and enabled in ``args/genesis_config.yaml``) is what runs it,
behind the ``ai_drift_sweep`` / ``ai_eval_regression`` flags -- the same ride
aia-mon-03's ``freshness_sweep`` takes, because both outputs are cATO evidence.

Drift -> evidence. Each drift event ``detect_drift`` records is attributed to the AI use
case(s) it concerns -- ``eval:<project>/<use_case>/<metric>`` function keys name theirs,
a router function is matched against ``ai_use_case_inventory.llm_functions_json`` -- and
filed ONCE as ``cato_evidence`` against **CA-7 Continuous Monitoring**, type
``scan_result``: drift detection is the ongoing monitoring of the AI system's fitness
that CA-7 requires, and it is the output of an automated scheduled scan, not a test of
a change (SA-11, used for evals) or a configuration assertion (``config_check``). The
evidence source is ``ai_drift:<use_case>:<model>:<function>:<drift_type>``; while a row
for that source is current, a later run that sees the same drift does not file again.
When a pair is checked and that drift type is no longer present, the row is marked
``superseded``. :func:`drift_fitness_input` reads the current rows back as the
``degraded`` input to the fitness verdict (aia-ao-01).

Eval regression. For every valid ``args/ai_mission_metrics/*.yaml`` spec, a use case is
re-measured only when one of its measurable metrics has no measurement, or its newest
is older than ``stale_ratio`` (default 0.5) of that metric's ``evidence_max_age_days``.
A re-measure that needs a model (an ``eval`` or ``red_team`` metric) is skipped, with the
reason, when no LLM provider is reachable (air-gap / no-LLM mode). ``max_use_cases``
caps one run.

Usage:
    python -m tools.compliance.ai_continuous_monitoring --drift [--json]
    python -m tools.compliance.ai_continuous_monitoring --eval-regression [--stale-ratio 0.5] [--json]
    python -m tools.compliance.ai_continuous_monitoring --fitness --project-id P --use-case U [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

#: NIST control + cato_evidence type a drift event evidences (see module docstring).
DRIFT_EVIDENCE_CONTROL = ("CA-7", "scan_result")
DRIFT_SOURCE_PREFIX = "ai_drift"
#: 14-day expiry: covers detect_drift's 7-day window with room for one missed sweep.
DRIFT_AUTOMATION_FREQUENCY = "weekly"
#: Metric kinds that need a model to re-measure.
LLM_KINDS = ("eval", "red_team")
DEFAULT_STALE_RATIO = 0.5
#: detect_drift's own minimums (model_monitor.detect_drift).
MIN_BASELINE_SAMPLES = 5
MIN_RECENT_SAMPLES = 3


def _conn(db_path=None):
    from tools.db.storage import get_connection

    return get_connection(db_path=str(db_path)) if db_path else get_connection()


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001 - de-poisoning a PG transaction is best-effort
        pass


def _parse_ts(value) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- attribution

def use_case_index(db_path=None) -> Dict[str, List[Tuple[str, str]]]:
    """Router function -> [(project_id, use_case)] from the inventory's declared functions."""
    conn = _conn(db_path)
    try:
        rows = conn.execute(
            "SELECT project_id, name, llm_functions_json FROM ai_use_case_inventory"
        ).fetchall()
    except Exception:  # noqa: BLE001 - no inventory (or no column) means nothing is attributable
        _rollback(conn)
        return {}
    finally:
        conn.close()
    index: Dict[str, List[Tuple[str, str]]] = {}
    for r in rows:
        r = dict(r)
        try:
            functions = json.loads(r.get("llm_functions_json") or "[]")
        except (TypeError, ValueError):
            continue
        for fn in functions if isinstance(functions, list) else []:
            index.setdefault(str(fn), []).append((r["project_id"], r["name"]))
    return index


def attribute(function_name: str, index: Dict[str, List[Tuple[str, str]]]) -> List[Tuple[str, str]]:
    """The (project_id, use_case) pairs a model_quality_scores function key belongs to."""
    if function_name.startswith("eval:"):
        parts = function_name[len("eval:"):].split("/")
        if len(parts) >= 3 and parts[0] and parts[1]:
            return [(parts[0], parts[1])]
        return []
    return list(index.get(function_name, []))


def drift_source(use_case: str, model_id: str, function_name: str, drift_type: str) -> str:
    return f"{DRIFT_SOURCE_PREFIX}:{use_case}:{model_id}:{function_name}:{drift_type}"


def _drift_rows(conn, project_id: str, use_case: Optional[str] = None) -> List[Dict]:
    control, etype = DRIFT_EVIDENCE_CONTROL
    rows = conn.execute(
        """SELECT id, evidence_source, evidence_path, collected_at, expires_at, status, is_fresh
           FROM cato_evidence WHERE project_id = %s AND control_id = %s AND evidence_type = %s""",
        (project_id, control, etype),
    ).fetchall()
    prefix = f"{DRIFT_SOURCE_PREFIX}:" + (f"{use_case}:" if use_case is not None else "")
    return [dict(r) for r in rows if str(dict(r)["evidence_source"]).startswith(prefix)]


def _is_current(row: Dict, now: datetime) -> bool:
    exp = _parse_ts(row.get("expires_at"))
    return row.get("status") == "current" and bool(row.get("is_fresh")) and exp is not None and now < exp


def _report_dir(project_id: str, use_case: str, base: Optional[Path]) -> Path:
    if base is not None:
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in f"{project_id}/{use_case}")
        return Path(base) / safe
    from tools.compliance.ai_evidence import _report_dir as evidence_dir

    return evidence_dir(project_id, use_case)


# --------------------------------------------------------------------------- drift sweep

def _pair_eligibility(db_path, window_days: int, baseline_days: int) -> Tuple[List[Tuple[str, str]], int]:
    """(pairs with enough scores for detect_drift to judge, pairs seen at all)."""
    from tools.llm import model_monitor as mon

    conn = _conn(db_path)
    try:
        mon._ensure_tables(conn)
        pairs = [dict(r) for r in conn.execute(
            "SELECT DISTINCT model_id, function_name FROM model_quality_scores").fetchall()]
        since = (datetime.now(timezone.utc) - timedelta(days=window_days)).isoformat()
        eligible = []
        for p in pairs:
            recent = conn.execute(
                """SELECT COUNT(*) AS n FROM model_quality_scores
                   WHERE model_id = %s AND function_name = %s AND created_at >= %s""",
                (p["model_id"], p["function_name"], since),
            ).fetchone()
            if int(dict(recent)["n"]) < MIN_RECENT_SAMPLES:
                continue
            base = mon.get_baseline(p["model_id"], p["function_name"], baseline_days, db_path=db_path)
            if base.get("status") == "ok" and base["sample_count"] >= MIN_BASELINE_SAMPLES:
                eligible.append((p["model_id"], p["function_name"]))
    finally:
        conn.close()
    return eligible, len(pairs)


def drift_sweep(db_path=None, *, window_days: int = 7, baseline_days: int = 30,
                report_dir: Optional[Path] = None, now: Optional[datetime] = None) -> Dict:
    """Run detect_drift over every pair and file each new drift as CA-7 cato_evidence.

    Never raises: every failure is counted in ``errors`` rather than read as "no drift".
    """
    from tools.compliance import cato_monitor as cm
    from tools.llm import model_monitor as mon

    now = now or datetime.now(timezone.utc)
    out: Dict = {"pairs_seen": 0, "pairs_checked": 0, "drift_events": 0, "evidence_filed": 0,
                 "evidence_already_current": 0, "drift_cleared": 0, "unattributed": 0,
                 "filed": [], "errors": []}
    try:
        eligible, out["pairs_seen"] = _pair_eligibility(db_path, window_days, baseline_days)
        out["pairs_checked"] = len(eligible)
        events = mon.detect_drift(window_days=window_days, baseline_days=baseline_days, db_path=db_path)
    except Exception as exc:  # noqa: BLE001 - reported, never a silent zero
        out["errors"].append({"stage": "detect", "error": str(exc)})
        return out
    out["drift_events"] = len(events)
    index = use_case_index(db_path)
    control, etype = DRIFT_EVIDENCE_CONTROL
    seen_sources: Dict[Tuple[str, str], set] = {}

    for evt in events:
        targets = attribute(evt["function_name"], index)
        if not targets:
            out["unattributed"] += 1
            continue
        for project_id, use_case in targets:
            source = drift_source(use_case, evt["model_id"], evt["function_name"], evt["drift_type"])
            seen_sources.setdefault((project_id, use_case), set()).add(source)
            try:
                conn = _conn(db_path)
                try:
                    current = [r for r in _drift_rows(conn, project_id, use_case)
                               if r["evidence_source"] == source and _is_current(r, now)]
                finally:
                    conn.close()
                if current:
                    out["evidence_already_current"] += 1
                    continue
                folder = _report_dir(project_id, use_case, report_dir)
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / f"drift-{evt['id']}.json"
                path.write_text(json.dumps({"project_id": project_id, "use_case": use_case,
                                            "control": control, "event": evt}, indent=2, default=str),
                                encoding="utf-8")
                cm.collect_evidence(project_id, control, etype, source, evidence_path=str(path),
                                    automation_frequency=DRIFT_AUTOMATION_FREQUENCY, db_path=db_path)
                out["evidence_filed"] += 1
                out["filed"].append({"project_id": project_id, "use_case": use_case, "source": source,
                                     "drift_event_id": evt["id"], "severity": evt.get("severity")})
            except Exception as exc:  # noqa: BLE001 - one failed filing must not hide the rest
                out["errors"].append({"stage": "file", "source": source, "error": str(exc)})

    # A pair that was checked and no longer shows a drift type: its current row is superseded,
    # so the degraded signal tracks the detector instead of lingering until expiry.
    checked = set(eligible)
    projects = {p for _, f in checked for p, _ in attribute(f, index)}
    for project_id in sorted(projects):
        try:
            conn = _conn(db_path)
            try:
                for row in _drift_rows(conn, project_id):
                    if not _is_current(row, now):
                        continue
                    parts = row["evidence_source"].split(":")
                    # ai_drift:<use_case>:<model>:<function...>:<drift_type> -- the function
                    # key may itself contain ':' (eval:p/u/m), so take the ends.
                    if len(parts) < 5:
                        continue
                    use_case, model_id = parts[1], parts[2]
                    function_name = ":".join(parts[3:-1])
                    if (model_id, function_name) not in checked:
                        continue
                    if row["evidence_source"] in seen_sources.get((project_id, use_case), set()):
                        continue
                    conn.execute(
                        "UPDATE cato_evidence SET status = 'superseded', is_fresh = 0, "
                        "freshness_check_at = %s WHERE id = %s",
                        (now.isoformat(), row["id"]),
                    )
                    out["drift_cleared"] += 1
                conn.commit()
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            out["errors"].append({"stage": "clear", "project_id": project_id, "error": str(exc)})
    return out


def drift_fitness_input(project_id: str, use_case: str, db_path=None, now: Optional[datetime] = None) -> Dict:
    """The drift input to the fitness verdict (aia-ao-01): ``degraded`` while any current
    CA-7 drift evidence exists for the use case.

    Shape (stable)::

        {"project_id", "use_case", "signal": "degraded" | "none", "degraded": bool,
         "drift": [{"source", "model_id", "function_name", "drift_type",
                    "evidence_path", "collected_at", "expires_at"}]}
    """
    now = now or datetime.now(timezone.utc)
    conn = _conn(db_path)
    try:
        rows = [r for r in _drift_rows(conn, project_id, use_case) if _is_current(r, now)]
    finally:
        conn.close()
    drift = []
    for r in rows:
        parts = r["evidence_source"].split(":")
        if len(parts) < 5:
            continue
        drift.append({"source": r["evidence_source"], "model_id": parts[2],
                      "function_name": ":".join(parts[3:-1]), "drift_type": parts[-1],
                      "evidence_path": r.get("evidence_path"), "collected_at": r.get("collected_at"),
                      "expires_at": r.get("expires_at")})
    return {"project_id": project_id, "use_case": use_case, "signal": "degraded" if drift else "none",
            "degraded": bool(drift), "drift": drift}


# --------------------------------------------------------------------------- eval regression

def _router_status() -> Tuple[object, Optional[str]]:
    """(router, None) when a model is reachable, else (None, why not)."""
    try:
        from tools.llm.router import LLMRouter

        router = LLMRouter()
        if router.is_no_llm_mode():
            return None, "router_unavailable: no-LLM mode (ICDEV_NO_LLM / settings.no_llm)"
        if not router.has_any_llm():
            return None, "router_unavailable: no reachable LLM provider (air-gapped or none configured)"
        return router, None
    except Exception as exc:  # noqa: BLE001 - an unbuildable router is unavailable, said so
        return None, f"router_unavailable: {exc}"


def stale_metrics(spec: Dict, latest: Dict[str, Dict], now: datetime, stale_ratio: float) -> List[Dict]:
    """Measurable metrics whose newest measurement is missing or older than ratio x window."""
    from tools.compliance.ai_evidence import NOT_MEASURED_HERE
    from tools.compliance.ai_mission_metrics import DEFAULT_EVIDENCE_MAX_AGE_DAYS

    stale = []
    for m in spec.get("metrics") or []:
        if m.get("kind") in NOT_MEASURED_HERE:
            continue
        window = float(m.get("evidence_max_age_days", DEFAULT_EVIDENCE_MAX_AGE_DAYS))
        ts = _parse_ts((latest.get(m["id"]) or {}).get("measured_at"))
        age_days = None if ts is None else (now - ts).total_seconds() / 86400.0
        if age_days is None or age_days > stale_ratio * window:
            stale.append({"id": m["id"], "kind": m["kind"], "age_days": None if age_days is None
                          else round(age_days, 2), "window_days": window})
    return stale


def eval_regression(db_path=None, *, stale_ratio: float = DEFAULT_STALE_RATIO,
                    max_use_cases: Optional[int] = None, specs_dir: Optional[Path] = None,
                    measure: Optional[Callable] = None, router_status: Optional[Callable] = None,
                    now: Optional[datetime] = None) -> Dict:
    """Re-measure every use case whose mission-metric evidence is going stale."""
    from tools.compliance import ai_evidence
    from tools.compliance.ai_mission_metrics import load_all

    now = now or datetime.now(timezone.utc)
    measure = measure or ai_evidence.measure_use_case
    router_status = router_status or _router_status
    out: Dict = {"use_cases": 0, "remeasured": [], "skipped": [], "invalid_specs": [], "errors": [],
                 "router": None, "stale_ratio": stale_ratio}
    router, router_reason, router_checked = None, None, False

    for spec in load_all(specs_dir):
        if spec.get("_errors"):
            out["invalid_specs"].append({"file": spec.get("_file"), "errors": spec["_errors"]})
            continue
        out["use_cases"] += 1
        pid, uc = spec["project_id"], spec["use_case"]
        entry = {"project_id": pid, "use_case": uc}
        stale = stale_metrics(spec, ai_evidence.latest_measurements(pid, uc, db_path), now, stale_ratio)
        if not stale:
            out["skipped"].append({**entry, "reason": "fresh"})
            continue
        if any(m["kind"] in LLM_KINDS for m in stale):
            if not router_checked:
                router, router_reason = router_status()
                router_checked = True
                out["router"] = {"available": router is not None, "reason": router_reason}
            if router is None:
                out["skipped"].append({**entry, "reason": router_reason, "stale": stale})
                continue
        if max_use_cases is not None and len(out["remeasured"]) >= max_use_cases:
            out["skipped"].append({**entry, "reason": f"budget: max_use_cases={max_use_cases}", "stale": stale})
            continue
        try:
            result = measure(pid, uc, router=router, db_path=db_path)
            out["remeasured"].append({**entry, "stale": stale, "overall": (result or {}).get("overall")})
        except Exception as exc:  # noqa: BLE001 - one failing use case is reported, not fatal
            out["errors"].append({**entry, "error": str(exc)})
    return out


def summarize(drift: Optional[Dict], regression: Optional[Dict]) -> Dict:
    """Flat counts for a reflex result."""
    out: Dict = {}
    if drift is not None:
        out.update({k: drift[k] for k in ("pairs_seen", "pairs_checked", "drift_events", "evidence_filed",
                                          "evidence_already_current", "drift_cleared", "unattributed")})
        out["drift_errors"] = len(drift["errors"])
    if regression is not None:
        out.update({"use_cases": regression["use_cases"], "remeasured": len(regression["remeasured"]),
                    "skipped": len(regression["skipped"]), "regression_errors": len(regression["errors"])})
        reasons: Dict[str, int] = {}
        for s in regression["skipped"]:
            key = str(s["reason"]).split(":")[0]
            reasons[key] = reasons.get(key, 0) + 1
        out["skipped_by_reason"] = reasons
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Scheduled AI drift sweep and eval regression (aia-mon-02)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--drift", action="store_true", help="run detect_drift and file new drift as CA-7 evidence")
    mode.add_argument("--eval-regression", action="store_true", help="re-measure use cases with stale evidence")
    mode.add_argument("--fitness", action="store_true", help="show the drift fitness input for one use case")
    ap.add_argument("--stale-ratio", type=float, default=DEFAULT_STALE_RATIO)
    ap.add_argument("--max-use-cases", type=int)
    ap.add_argument("--project-id")
    ap.add_argument("--use-case")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.drift:
        out = drift_sweep()
    elif args.eval_regression:
        out = eval_regression(stale_ratio=args.stale_ratio, max_use_cases=args.max_use_cases)
    else:
        if not (args.project_id and args.use_case):
            print("ERROR: --fitness needs --project-id and --use-case", file=sys.stderr)
            return 2
        out = drift_fitness_input(args.project_id, args.use_case)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    elif args.fitness:
        print(f"{args.use_case}: {out['signal']} ({len(out['drift'])} current drift evidence row(s))")
    else:
        print(json.dumps(summarize(out if args.drift else None, out if args.eval_regression else None)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
