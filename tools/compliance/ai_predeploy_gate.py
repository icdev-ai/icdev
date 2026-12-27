#!/usr/bin/env python3
# CUI // SP-CTI
"""AI pre-deployment gate -- OMB M-25-21 testing as a GATE, not a report (aia-eval-03).

``args/security_gates.yaml`` declared the ``ai_governance`` and ``ai_accountability``
gate sections from the beginning, and no Python file ever evaluated one of their ids:
a high-impact AI use case with no testing evidence, no owner and an open critical
incident deployed exactly as easily as a spell-checker. This module evaluates them,
per AI use case (``ai_use_case_inventory`` row), and says which condition blocked
which use case and why.

What is gated: a use case that is high-impact or safety-/rights-impacting -- by its
stored designation OR by the M-25-21 rule (``omb_m25_21_assessor._is_high_impact``).
A use case the rule calls minimal-risk is not gated; one never assessed is reported
(``ai_inventory_incomplete``) but cannot be gated as high-impact until it is.

Blocking vs warning is NOT decided here: each condition id is looked up in its
section's ``blocking`` / ``warning`` list in ``args/security_gates.yaml``, and a
condition this module evaluates but the YAML does not declare is a config error
(exit 2), never a silent pass. Thresholds come from the same sections.

A blocking condition whose substrate cannot be read (a missing table) BLOCKS with
"cannot judge" -- no evidence is not fitness (rem-hyg-13). A warning that cannot be
judged is listed under ``not_evaluable``.

Override: a deliberate, time-boxed exception recorded append-only in ``audit_trail``
(``ai.predeploy_gate_override``). It needs an ACTIVE dashboard user who is the use
case's ``owner_user_id`` or holds an authority role, a non-empty reason and an expiry
at most ``OVERRIDE_MAX_DAYS`` ahead. It covers only the blocking conditions present
when it was granted -- a NEW blocking condition is not covered -- and stops applying
at expiry.

Exit codes (``--gate``): 0 pass or nothing to gate, 1 blocked, 2 the gate could not
run. An empty inventory is "nothing to gate", reported as such -- that is what every
CI database is -- and never a pass invented for a use case that exists.

Usage:
    python -m tools.compliance.ai_predeploy_gate --gate [--project-id P] [--json]
    python -m tools.compliance.ai_predeploy_gate --override --use-case-id 7 \\
        --actor <dashboard user id|email> --reason "<why>" --days 7
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

import yaml

from icdev._paths import get_data_path

#: The dashboard roles that may override the gate for a use case they do not own.
#: aia-act-01's ai_suspension role set is not on main yet; this is the one constant.
AUTHORITY_ROLES = ("ao", "issm", "isso", "admin")
#: An override is time-boxed; it may not be granted for longer than this.
OVERRIDE_MAX_DAYS = 30
OVERRIDE_EVENT_TYPE = "ai.predeploy_gate_override"
SECTIONS = ("ai_governance", "ai_accountability")
GATE_NAME = "ai_predeploy"

EXIT_PASS, EXIT_BLOCKED, EXIT_CANNOT_RUN = 0, 1, 2


class GateCannotRun(RuntimeError):
    """The gate could not evaluate (no inventory table, bad config). Never a pass."""


# --- conditions -------------------------------------------------------------------
# id -> (section, scope). scope "gated" = judged for high-impact use cases only;
# "all" = judged for every use case.
CONDITIONS: Dict[str, tuple] = {
    "predeployment_testing_missing_for_high_impact": ("ai_governance", "gated"),
    "caio_not_designated_for_rights_impacting_ai": ("ai_governance", "gated"),
    "oversight_plan_missing_for_high_impact_ai": ("ai_governance", "gated"),
    "impact_assessment_not_completed": ("ai_governance", "gated"),
    "model_card_missing": ("ai_governance", "gated"),
    "fairness_assessment_stale": ("ai_governance", "gated"),
    "reassessment_overdue": ("ai_governance", "gated"),
    "ai_inventory_incomplete": ("ai_governance", "all"),
    "named_owner_missing_for_high_impact": ("ai_accountability", "gated"),
    "caio_not_designated_for_high_impact": ("ai_accountability", "gated"),
    "oversight_plan_missing_for_high_impact": ("ai_accountability", "gated"),
    "critical_incident_unresolved": ("ai_accountability", "gated"),
    "reassessment_overdue_over_90_days": ("ai_accountability", "gated"),
    "appeal_process_not_defined": ("ai_accountability", "gated"),
    "ethics_review_not_conducted": ("ai_accountability", "gated"),
    "impact_assessment_missing": ("ai_accountability", "gated"),
}

#: Declared ids with no data to judge them yet -- reported, never silently passed.
NOT_EVALUABLE: Dict[str, tuple] = {
    "fairness_gate_not_passing": (
        "ai_accountability",
        "the fairness pass rule lives inside fairness_assessor.evaluate_gate, which creates "
        "its table on read; this gate does not invoke a writer. fairness_assessment_stale "
        "covers the evidence age"),
}

_CANNOT_JUDGE = "cannot judge: {} unreadable"


def gates_config_path() -> Path:
    return get_data_path("args") / "security_gates.yaml"


def load_config(path: Optional[Path] = None) -> Dict[str, Dict]:
    """The two sections, each with blocking/warning sets and thresholds; raises GateCannotRun."""
    p = Path(path) if path else gates_config_path()
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise GateCannotRun(f"cannot read {p}: {exc}") from exc
    out = {}
    for name in SECTIONS:
        sec = data.get(name)
        if not isinstance(sec, dict):
            raise GateCannotRun(f"{p} has no '{name}' section")
        out[name] = {"blocking": set(sec.get("blocking") or []),
                     "warning": set(sec.get("warning") or []),
                     "thresholds": dict(sec.get("thresholds") or {})}
    for cid, (name, _) in CONDITIONS.items():
        if cid not in out[name]["blocking"] | out[name]["warning"]:
            raise GateCannotRun(f"condition {cid} is evaluated but not declared in {name} of {p}")
    out["ai_transparency"] = dict((data.get("ai_transparency") or {}).get("thresholds") or {})
    return out


def _severity(cfg: Dict, cid: str) -> str:
    section = cfg[CONDITIONS[cid][0]]
    return "blocking" if cid in section["blocking"] else "warning"


# --- substrate reads --------------------------------------------------------------

def _connect(db_path: Optional[Path]):
    from tools.db.storage import get_connection

    if db_path is not None:
        if not Path(db_path).exists():
            raise GateCannotRun(f"database not found: {db_path}")
        return get_connection(db_path=str(db_path))
    return get_connection()


def _rows(conn, sql: str, params: tuple = ()) -> Optional[List[Dict]]:
    from tools.compliance.omb_m25_21_assessor import _query

    return _query(conn, sql, params)


def _age_days(value, now: datetime) -> Optional[int]:
    from tools.compliance.omb_m25_21_assessor import _parse_ts

    ts = _parse_ts(value) if value else None
    return None if ts is None else (now - ts).days


def _for_system(rows: List[Dict], name: str, key: str = "ai_system") -> List[Dict]:
    """Rows naming this use case, plus project-wide rows that name no system."""
    return [r for r in rows if not str(r.get(key) or "").strip() or r.get(key) == name]


class _ProjectData:
    """Per-project substrate, read once. Each attribute is a row list, or None if unreadable."""

    def __init__(self, conn, project_id: str):
        p = (project_id,)
        self.ledger = _rows(conn, "SELECT use_case, metric_id, value, measured_at FROM ai_mission_measurements "
                                  "WHERE project_id = %s", p)
        self.caio = _rows(conn, "SELECT status FROM ai_caio_registry WHERE project_id = %s", p)
        self.oversight = _rows(conn, "SELECT plan_name, approval_status FROM ai_oversight_plans "
                                     "WHERE project_id = %s", p)
        self.incidents = _rows(conn, "SELECT id, ai_system, severity, status FROM ai_incident_log "
                                     "WHERE project_id = %s", p)
        self.reassess = _rows(conn, "SELECT ai_system, next_due FROM ai_reassessment_schedule "
                                    "WHERE project_id = %s", p)
        self.ethics = _rows(conn, "SELECT ai_system, review_type, created_at FROM ai_ethics_reviews "
                                  "WHERE project_id = %s", p)
        self.model_cards = _rows(conn, "SELECT model_name FROM model_cards WHERE project_id = %s", p)
        self.fairness = _rows(conn, "SELECT assessed_at FROM fairness_assessments WHERE project_id = %s", p)


# --- evaluators: (use case, project data, ctx) -> reason string or None ------------

def _testing(uc, pd, ctx):
    from tools.compliance.omb_m25_21_assessor import _latest_by_use_case, _testing_gap

    if pd.ledger is None:
        return _CANNOT_JUDGE.format("ai_mission_measurements")
    gap = _testing_gap(uc["project_id"], uc["name"], _latest_by_use_case(pd.ledger).get(uc["name"], {}))
    return f"no current passing eval + red-team evidence: {gap}" if gap else None


def _owner(uc, pd, ctx):
    owner = str(uc.get("owner_user_id") or "").strip()
    if not owner:
        return "no owner_user_id: no named person is accountable for this system"
    users = ctx["users"]
    if users is None:
        return _CANNOT_JUDGE.format("dashboard_users")
    user = users.get(owner)
    if user is None:
        return f"owner_user_id {owner!r} is not a dashboard user"
    if user.get("status") != "active":
        return f"owner {owner!r} is {user.get('status')}, not active"
    return None


def _caio(required_key: str, only_rights: bool):
    def check(uc, pd, ctx):
        if only_rights and not uc.get("_rights"):
            return None
        if not ctx["cfg"][CONDITIONS[ctx["cid"]][0]]["thresholds"].get(required_key, True):
            return None
        if pd.caio is None:
            return _CANNOT_JUDGE.format("ai_caio_registry")
        if not any((r.get("status") or "active") == "active" for r in pd.caio):
            return "no active CAIO in ai_caio_registry for this project"
        return None
    return check


def _oversight(uc, pd, ctx):
    if not ctx["cfg"][CONDITIONS[ctx["cid"]][0]]["thresholds"].get("oversight_plan_required", True):
        return None
    if pd.oversight is None:
        return _CANNOT_JUDGE.format("ai_oversight_plans")
    if not [r for r in pd.oversight if r.get("approval_status") != "rejected"]:
        return "no human-oversight plan (ai_oversight_plans, project-level) that is not rejected"
    return None


def _impact_assessment(uc, pd, ctx):
    if ctx["cid"] == "impact_assessment_not_completed" and not \
            ctx["cfg"]["ai_governance"]["thresholds"].get("impact_assessment_required", True):
        return None
    if pd.ethics is None:
        return _CANNOT_JUDGE.format("ai_ethics_reviews")
    if not [r for r in _for_system(pd.ethics, uc["name"]) if r.get("review_type") == "impact_assessment"]:
        return "no impact_assessment review in ai_ethics_reviews for this system or project"
    return None


def _incidents(uc, pd, ctx):
    if pd.incidents is None:
        return _CANNOT_JUDGE.format("ai_incident_log")
    limit = int(ctx["cfg"]["ai_accountability"]["thresholds"].get("max_unresolved_critical_incidents", 0))
    open_ = [r for r in _for_system(pd.incidents, uc["name"])
             if r.get("severity") == "critical" and r.get("status") not in ("resolved", "closed")]
    if len(open_) > limit:
        return (f"{len(open_)} unresolved critical incident(s) (ids {', '.join(str(r['id']) for r in open_)}); "
                f"max {limit}")
    return None


def _overdue(min_days_key: Optional[str]):
    def check(uc, pd, ctx):
        if pd.reassess is None:
            return _CANNOT_JUDGE.format("ai_reassessment_schedule")
        limit = int(ctx["cfg"]["ai_accountability"]["thresholds"].get(min_days_key, 90)) if min_days_key else 0
        worst = None
        for r in pd.reassess:
            if r.get("ai_system") != uc["name"]:
                continue
            age = _age_days(r.get("next_due"), ctx["now"])
            if age is not None and age > 0 and (worst is None or age > worst):
                worst = age
        if worst is None:
            return None
        if min_days_key and worst > limit:
            return f"reassessment overdue {worst}d (more than {limit}d)"
        if not min_days_key and worst <= int(
                ctx["cfg"]["ai_accountability"]["thresholds"].get("reassessment_max_overdue_days", 90)):
            return f"reassessment overdue {worst}d"
        return None
    return check


def _model_card(uc, pd, ctx):
    if pd.model_cards is None:
        return _CANNOT_JUDGE.format("model_cards")
    return None if pd.model_cards else "no model card for this project (model_cards)"


def _fairness_stale(uc, pd, ctx):
    if pd.fairness is None:
        return _CANNOT_JUDGE.format("fairness_assessments")
    max_age = int(ctx["cfg"]["ai_transparency"].get("fairness_assessment_max_age_days", 180))
    ages = [a for a in (_age_days(r.get("assessed_at"), ctx["now"]) for r in pd.fairness) if a is not None]
    if not ages:
        return "no fairness assessment for this project"
    if min(ages) > max_age:
        return f"newest fairness assessment {min(ages)}d old, older than {max_age}d"
    return None


def _appeal(uc, pd, ctx):
    return None if str(uc.get("appeal_mechanism") or "").strip() else "no appeal_mechanism declared"


def _ethics(uc, pd, ctx):
    if pd.ethics is None:
        return _CANNOT_JUDGE.format("ai_ethics_reviews")
    max_age = int(ctx["cfg"]["ai_accountability"]["thresholds"].get("ethics_review_max_age_days", 365))
    ages = [a for a in (_age_days(r.get("created_at"), ctx["now"]) for r in _for_system(pd.ethics, uc["name"]))
            if a is not None]
    if not ages or min(ages) > max_age:
        return f"no ethics review within {max_age}d"
    return None


def _inventory_incomplete(uc, pd, ctx):
    if uc.get("_det") is None:
        return "impact not determined (impact_areas_json/decision_role unset); cannot be gated as high-impact"
    return None


EVALUATORS: Dict[str, Callable] = {
    "predeployment_testing_missing_for_high_impact": _testing,
    "caio_not_designated_for_rights_impacting_ai": _caio("caio_required_for_rights_impacting", True),
    "oversight_plan_missing_for_high_impact_ai": _oversight,
    "impact_assessment_not_completed": _impact_assessment,
    "model_card_missing": _model_card,
    "fairness_assessment_stale": _fairness_stale,
    "reassessment_overdue": _overdue(None),
    "ai_inventory_incomplete": _inventory_incomplete,
    "named_owner_missing_for_high_impact": _owner,
    "caio_not_designated_for_high_impact": _caio("caio_required_for_high_impact", False),
    "oversight_plan_missing_for_high_impact": _oversight,
    "critical_incident_unresolved": _incidents,
    "reassessment_overdue_over_90_days": _overdue("reassessment_max_overdue_days"),
    "appeal_process_not_defined": _appeal,
    "ethics_review_not_conducted": _ethics,
    "impact_assessment_missing": _impact_assessment,
}


# --- users and overrides ----------------------------------------------------------

def _users(conn) -> Optional[Dict[str, Dict]]:
    rows = _rows(conn, "SELECT id, email, role, status FROM dashboard_users")
    return None if rows is None else {str(r["id"]): r for r in rows}


def _active_overrides(conn, now: datetime) -> Dict[int, Dict]:
    """use_case_id -> the newest unexpired override. Unreadable audit trail -> none (fail closed)."""
    rows = _rows(conn, "SELECT id, actor, details, created_at FROM audit_trail WHERE event_type = %s",
                 (OVERRIDE_EVENT_TYPE,)) or []
    out: Dict[int, Dict] = {}
    for r in sorted(rows, key=lambda r: r["id"]):
        try:
            d = json.loads(r["details"] or "{}")
            expires = datetime.fromisoformat(d["expires_at"])
            granted = datetime.fromisoformat(d["granted_at"])
            ucid = int(d["use_case_id"])
        except (TypeError, ValueError, KeyError):
            continue
        if granted <= now < expires:
            out[ucid] = {"audit_id": r["id"], "actor": r["actor"], "reason": d.get("reason"),
                         "granted_at": d["granted_at"], "expires_at": d["expires_at"],
                         "covers": list(d.get("covers") or [])}
    return out


# --- the gate ---------------------------------------------------------------------

def evaluate_predeploy_gate(project_id: Optional[str] = None, use_case_id: Optional[int] = None,
                            db_path: Optional[Path] = None, now: Optional[datetime] = None,
                            config_path: Optional[Path] = None) -> Dict:
    """Judge every (or one project's / one) AI use case. Raises GateCannotRun."""
    from tools.compliance.omb_m25_21_assessor import _determination, _is_high_impact

    now = now or datetime.now(timezone.utc)
    cfg = load_config(config_path)
    conn = _connect(db_path)
    try:
        sql, params = "SELECT * FROM ai_use_case_inventory", []
        where = []
        if project_id:
            where.append("project_id = %s")
            params.append(project_id)
        if use_case_id is not None:
            where.append("id = %s")
            params.append(int(use_case_id))
        if where:
            sql += " WHERE " + " AND ".join(where)
        inventory = _rows(conn, sql + " ORDER BY id", tuple(params))
        if inventory is None:
            raise GateCannotRun("ai_use_case_inventory is unreadable (table absent?)")
        users = _users(conn)
        overrides = _active_overrides(conn, now)
        projects: Dict[str, _ProjectData] = {}
        results = []
        for uc in inventory:
            det = _determination(uc)
            uc["_det"] = det
            uc["_rights"] = bool(uc.get("rights_impacting") or (det and det.get("rights_impacting")))
            gated = _is_high_impact(uc, det)
            pd = projects.get(uc["project_id"])
            if pd is None and gated:
                pd = projects[uc["project_id"]] = _ProjectData(conn, uc["project_id"])
            blocking, warnings = [], []
            for cid, (section, scope) in CONDITIONS.items():
                if scope == "gated" and not gated:
                    continue
                why = EVALUATORS[cid](uc, pd, {"cfg": cfg, "cid": cid, "users": users, "now": now})
                if why:
                    entry = {"id": cid, "section": section, "reason": why}
                    (blocking if _severity(cfg, cid) == "blocking" else warnings).append(entry)
            ov = overrides.get(int(uc["id"]))
            if not gated:
                status = "not_gated"
            elif not blocking:
                status = "pass"
            elif ov and {b["id"] for b in blocking} <= set(ov["covers"]):
                status = "overridden"
            else:
                status = "blocked"
            results.append({
                "id": uc["id"], "project_id": uc["project_id"], "name": uc["name"],
                "gated": gated, "risk_level": uc.get("risk_level"),
                "determined": det["risk_level"] if det else None,
                "owner_user_id": uc.get("owner_user_id"),
                "status": status, "blocking": blocking, "warnings": warnings,
                "override": ov if status == "overridden" else None,
            })
    finally:
        conn.close()

    blocked = [r for r in results if r["status"] == "blocked"]
    if not results:
        verdict = "nothing_to_gate"
    elif not any(r["gated"] for r in results):
        verdict = "nothing_to_gate"
    else:
        verdict = "blocked" if blocked else "pass"
    return {
        "gate": GATE_NAME,
        "verdict": verdict,
        "evaluated_at": now.isoformat(),
        "use_cases_total": len(results),
        "gated": sum(1 for r in results if r["gated"]),
        "blocked": len(blocked),
        "overridden": sum(1 for r in results if r["status"] == "overridden"),
        "use_cases": results,
        "blocking": [f"{r['name']} (#{r['id']}): {b['id']}: {b['reason']}" for r in blocked for b in r["blocking"]],
        "not_evaluable": [{"id": k, "section": s, "why": w} for k, (s, w) in NOT_EVALUABLE.items()],
        "conditions": sorted(CONDITIONS),
    }


def exit_code(result: Dict) -> int:
    return EXIT_BLOCKED if result["verdict"] == "blocked" else EXIT_PASS


# --- override ---------------------------------------------------------------------

def record_override(use_case_id: int, actor: str, reason: str, days: float,
                    db_path: Optional[Path] = None, now: Optional[datetime] = None) -> Dict:
    """Grant a time-boxed override, audited append-only. Raises ValueError / PermissionError."""
    from tools.audit.audit_logger import log_event

    now = now or datetime.now(timezone.utc)
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("an override needs a non-empty reason")
    if not (0 < float(days) <= OVERRIDE_MAX_DAYS):
        raise ValueError(f"an override expires within 0 < days <= {OVERRIDE_MAX_DAYS}")
    gate = evaluate_predeploy_gate(use_case_id=use_case_id, db_path=db_path, now=now)
    if not gate["use_cases"]:
        raise ValueError(f"no AI use case with id {use_case_id}")
    uc = gate["use_cases"][0]
    if not uc["blocking"]:
        raise ValueError(f"use case {uc['name']} is not blocked; there is nothing to override")
    conn = _connect(db_path)
    try:
        rows = _rows(conn, "SELECT id, email, role, status FROM dashboard_users WHERE id = %s OR email = %s",
                     (actor, actor)) or []
        user = rows[0] if rows else None
        if user is None or user.get("status") != "active":
            raise PermissionError(f"{actor!r} is not an active dashboard user")
        is_owner = str(uc.get("owner_user_id") or "") == str(user["id"])
        if not is_owner and user.get("role") not in AUTHORITY_ROLES:
            raise PermissionError(f"{actor!r} is neither the owner of {uc['name']} nor one of {AUTHORITY_ROLES}")
        expires = now + timedelta(days=float(days))
        details = {"use_case_id": int(uc["id"]), "use_case": uc["name"], "reason": reason,
                   "granted_at": now.isoformat(), "expires_at": expires.isoformat(),
                   "actor_role": user.get("role"), "as_owner": is_owner,
                   "covers": [b["id"] for b in uc["blocking"]]}
        audit_id = log_event(OVERRIDE_EVENT_TYPE, actor=str(user["id"]), action="ai_predeploy_gate.override",
                             project_id=uc["project_id"], details=details, conn=conn, raise_on_error=True)
    finally:
        conn.close()
    return {"audit_id": audit_id, **details}


# --- CLI --------------------------------------------------------------------------

def _print_human(result: Dict) -> None:
    print(f"AI pre-deployment gate: {result['verdict'].upper()} "
          f"({result['gated']} gated of {result['use_cases_total']} use cases, {result['blocked']} blocked)")
    if result["verdict"] == "nothing_to_gate":
        print("  nothing to gate: no high-impact AI use case in the inventory")
    for r in result["use_cases"]:
        print(f"  [{r['status']}] {r['name']} (#{r['id']}, {r['project_id']})")
        for b in r["blocking"]:
            print(f"      BLOCK {b['id']}: {b['reason']}")
        for w in r["warnings"]:
            print(f"      warn  {w['id']}: {w['reason']}")
        if r["override"]:
            print(f"      overridden by {r['override']['actor']} until {r['override']['expires_at']}: "
                  f"{r['override']['reason']}")
    for n in result["not_evaluable"]:
        print(f"  not evaluable yet: {n['id']} -- {n['why']}")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="AI pre-deployment gate (OMB M-25-21, aia-eval-03)")
    ap.add_argument("--gate", action="store_true", help="exit 1 when a use case is blocked, 2 when the gate cannot run")
    ap.add_argument("--override", action="store_true", help="grant a time-boxed, audited override")
    ap.add_argument("--project-id")
    ap.add_argument("--use-case-id", type=int)
    ap.add_argument("--actor", help="dashboard user id or email granting the override")
    ap.add_argument("--reason")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--db-path", type=Path)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.override:
        if args.use_case_id is None or not args.actor:
            print("--override needs --use-case-id and --actor", file=sys.stderr)
            return EXIT_BLOCKED
        try:
            out = record_override(args.use_case_id, args.actor, args.reason or "", args.days, db_path=args.db_path)
        except GateCannotRun as exc:
            print(f"ERROR: gate could not run: {exc}", file=sys.stderr)
            return EXIT_CANNOT_RUN
        except (ValueError, PermissionError) as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return EXIT_BLOCKED
        print(json.dumps(out, indent=2) if args.json else
              f"override recorded (audit #{out['audit_id']}) for {out['use_case']} until {out['expires_at']}")
        return EXIT_PASS

    try:
        result = evaluate_predeploy_gate(project_id=args.project_id, use_case_id=args.use_case_id,
                                         db_path=args.db_path)
    except GateCannotRun as exc:
        if args.json:
            print(json.dumps({"gate": GATE_NAME, "verdict": "cannot_run", "error": str(exc)}, indent=2))
        else:
            print(f"AI pre-deployment gate: CANNOT RUN -- {exc}", file=sys.stderr)
        return EXIT_CANNOT_RUN
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        _print_human(result)
    return exit_code(result) if args.gate else EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
