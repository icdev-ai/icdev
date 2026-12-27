#!/usr/bin/env python3
# CUI // SP-CTI
# Controlled by: Department of Defense
# CUI Category: CTI
# Distribution: D
# POC: ICDEV™ System Administrator
"""OMB M-25-21 High-Impact AI Assessor.

Assesses compliance with OMB Memorandum M-25-21 — Advancing the
Responsible Acquisition and Governance of Artificial Intelligence.
Covers: AI inventory, high-impact classification, risk management,
human oversight, transparency, appeal processes, and annual reporting.

Pattern: tools/compliance/base_assessor.py (BaseAssessor ABC).
ADR D307: All Phase 48 assessors use BaseAssessor for automatic
gate/CLI/crosswalk.

Usage:
    python tools/compliance/omb_m25_21_assessor.py --project-id proj-123
    python tools/compliance/omb_m25_21_assessor.py --project-id proj-123 --gate
    python tools/compliance/omb_m25_21_assessor.py --project-id proj-123 --json
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

# Launched by path only this file's own directory is on sys.path, so the repo
# root must be inserted before the first-party imports below can resolve. The
# sys.path entry above adds a SIBLING package directory, not the root.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.db.storage import get_connection  # noqa: E402
from base_assessor import BaseAssessor

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DB_PATH = BASE_DIR / "data" / "icdev.db"

#: M25-RISK-3: a use case is continuously monitored when one of its router functions
#: produced ai_telemetry within this many days (aia-eval-02).
MONITORING_WINDOW_DAYS = 30
#: M25-RISK-1: "updated at least annually" (catalog).
RISK_ASSESSMENT_MAX_AGE_DAYS = 365
#: M25-RISK-2: the measurement kinds that evidence pre-deployment testing (eval) and
#: adversarial / red-team evaluation, both required for a high-impact use case.
TESTING_KINDS = ("eval", "red_team")
_PASSING = ("pass", "warn")  # warn meets the threshold, inside the warning band
_MAX_NAMED = 5


def _query(conn, sql: str, params: tuple) -> Optional[List[Dict]]:
    """Rows as dicts, or None when the query fails (missing table or column).

    Rolls back on failure: on PostgreSQL a failed statement aborts the transaction,
    and every later check on this connection would fail with it.
    """
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except Exception:  # noqa: BLE001 - an absent substrate means "cannot judge", reported as no result
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None


def _names(names: List[str]) -> str:
    shown = ", ".join(names[:_MAX_NAMED])
    return shown + (f" (+{len(names) - _MAX_NAMED} more)" if len(names) > _MAX_NAMED else "")


def _per_system(total: int, failing: Dict[str, str], ok_detail: str) -> Tuple[str, str]:
    """satisfied when no use case fails, not_satisfied when all do, partial between."""
    if not failing:
        return "satisfied", ok_detail
    status = "not_satisfied" if len(failing) == total else "partially_satisfied"
    reasons = [f"{name}: {why}" for name, why in failing.items()]
    return status, f"{total - len(failing)} of {total} use cases meet it; failing -- {_names(reasons)}"


def _determination(uc: Dict) -> Optional[Dict]:
    """The CLS rule's verdict for a use case, or None when it has not been assessed."""
    from tools.compliance.ai_inventory_manager import determine_impact

    raw = uc.get("impact_areas_json")
    if raw is None:
        return None
    try:
        return determine_impact(json.loads(raw) or [], uc.get("decision_role") or "")
    except (TypeError, ValueError):  # bad JSON, unknown area, or no decision_role: not a determination
        return None


def _is_high_impact(uc: Dict, det: Optional[Dict]) -> bool:
    """High-impact or safety-impacting by its stored designation OR by the rule."""
    return (uc.get("risk_level") in ("high_impact", "safety_impacting")
            or bool(uc.get("safety_impacting")) or bool(uc.get("rights_impacting"))
            or bool(det and det["risk_level"] != "minimal_risk"))


def _designation_check(inventory: List[Dict], flag: str, label: str) -> Optional[Tuple[str, str]]:
    """M25-CLS-2/3: every use case the rule says is ``flag`` carries the designation
    and a rationale. An unassessed use case fails: nobody knows whether it should."""
    if not inventory:
        return None
    failing, required = {}, 0
    for uc in inventory:
        det = _determination(uc)
        if det is None:
            failing[uc["name"]] = "not assessed (impact_areas_json/decision_role unset)"
            continue
        if not det[flag]:
            continue
        required += 1
        if not uc.get(flag):
            failing[uc["name"]] = f"determined {label} but {flag} is not set"
        elif not (uc.get("classification_rationale") or "").strip():
            failing[uc["name"]] = "designated with no classification_rationale"
    return _per_system(len(inventory), failing,
                       f"{required} of {len(inventory)} use cases are {label}; each is designated with a rationale")


def _latest_by_use_case(ledger: List[Dict]) -> Dict[str, Dict[str, Dict]]:
    latest: Dict[str, Dict[str, Dict]] = {}
    for r in sorted(ledger, key=lambda r: str(r["measured_at"])):
        latest.setdefault(r["use_case"], {})[r["metric_id"]] = {
            "value": r["value"], "measured_at": r["measured_at"]}
    return latest


def _testing_gap(project_id: str, use_case: str, measurements: Dict[str, Dict]) -> Optional[str]:
    """Why a use case lacks current passing eval + red-team evidence, or None if it has it."""
    from tools.compliance.ai_mission_metrics import evaluate, get_spec

    spec = get_spec(project_id, use_case)
    if spec is None:
        return "no valid args/ai_mission_metrics spec"
    metrics = [m for m in spec["metrics"] if m["kind"] in TESTING_KINDS]
    missing = [k for k in TESTING_KINDS if k not in {m["kind"] for m in metrics}]
    if missing:
        return f"spec declares no {'/'.join(missing)} metric"
    bad = [f"{r['id']} {r['verdict']} ({r['reason']})"
           for r in evaluate({"metrics": metrics}, measurements)["metrics"]
           if r["verdict"] not in _PASSING]
    return "; ".join(bad) or None


def _parse_ts(value) -> Optional[datetime]:
    from tools.compliance.ai_mission_metrics import _parse_ts as parse

    return parse(value)


class OMBM2521Assessor(BaseAssessor):
    FRAMEWORK_ID = "omb_m25_21"
    FRAMEWORK_NAME = "OMB M-25-21 (High-Impact AI)"
    TABLE_NAME = "omb_m25_21_assessments"
    CATALOG_FILENAME = "omb_m25_21_high_impact_ai.json"

    def get_automated_checks(
        self,
        project: Dict,
        project_dir: Optional[str] = None,
    ) -> Dict[str, str]:
        """OMB M-25-21 automated checks.

        Checks for:
        - M25-INV-1: AI use case inventory exists
        - M25-INV-2: Responsible official on EVERY inventory item
        - M25-INV-3: Reassessment schedule defined (Phase 49)
        - M25-CLS-1: High-impact classification completed on every use case
        - M25-CLS-2/3: Safety-/rights-impacting designation + rationale where the rule implies it
        - M25-RISK-1: AI risk assessment documented within the last year
        - M25-RISK-2: Every high-impact use case has current passing eval + red-team evidence
        - M25-RISK-3: Every use case's llm_functions produced ai_telemetry recently

        Per-system checks return ``(status, detail)``; the detail names failing use cases.
        - M25-RISK-4: AI incident response process (Phase 49)
        - M25-OVR-1: Human oversight plan exists (Phase 49)
        - M25-OVR-2: Transparency notices documented
        - M25-OVR-3: Appeal process registered (Phase 49)
        - M25-OVR-4: CAIO/Responsible official designated (Phase 49)
        """
        results = {}
        conn = None

        try:
            if self.db_path.exists():
                conn = get_connection(db_path=str(self.db_path))
                project_id = project.get("id", "")

                # M25-INV-1: AI use case inventory exists
                try:
                    rows = conn.execute(
                        """SELECT COUNT(*) as cnt FROM ai_use_case_inventory
                           WHERE project_id = %s""",
                        (project_id,),
                    ).fetchone()
                    if rows and rows["cnt"] > 0:
                        results["M25-INV-1"] = "satisfied"
                except Exception:
                    pass

                # The inventory, once: the per-system checks below judge EACH use case
                # (aia-eval-02). One row used to satisfy a check for every system.
                inventory = _query(
                    conn, "SELECT * FROM ai_use_case_inventory WHERE project_id = %s", (project_id,)
                ) or []

                # M25-INV-2: a responsible official on EVERY inventory item. owner_user_id
                # (aia-fit-01) is the same designation linked to a dashboard user.
                if inventory:
                    results["M25-INV-2"] = _per_system(
                        len(inventory),
                        {u["name"]: "no responsible_official or owner_user_id" for u in inventory
                         if not (str(u.get("responsible_official") or "").strip()
                                 or str(u.get("owner_user_id") or "").strip())},
                        "every use case names a responsible official",
                    )

                # M25-CLS-2 / M25-CLS-3: the designation the rule implies is recorded.
                for req_id, flag, label in (("M25-CLS-2", "safety_impacting", "safety-impacting"),
                                            ("M25-CLS-3", "rights_impacting", "rights-impacting")):
                    check = _designation_check(inventory, flag, label)
                    if check:
                        results[req_id] = check

                # M25-RISK-2: every high-impact use case has CURRENT passing eval AND
                # red-team measurements (within each metric's evidence window).
                high = [u for u in inventory if _is_high_impact(u, _determination(u))]
                unassessed = [u["name"] for u in inventory if _determination(u) is None]
                if high:
                    ledger = _query(
                        conn,
                        """SELECT use_case, metric_id, value, measured_at FROM ai_mission_measurements
                           WHERE project_id = %s""",
                        (project_id,),
                    ) or []
                    latest = _latest_by_use_case(ledger)
                    failing = {}
                    for u in high:
                        gap = _testing_gap(project_id, u["name"], latest.get(u["name"], {}))
                        if gap:
                            failing[u["name"]] = gap
                    status, detail = _per_system(
                        len(high), failing,
                        f"all {len(high)} high-impact use cases have current passing eval and red-team evidence")
                    if status == "satisfied" and unassessed:
                        # The tested ones are tested, but an unassessed use case may be
                        # high-impact too -- so the requirement is not shown to be met.
                        status = "partially_satisfied"
                        detail += f"; unassessed use cases may also be high-impact: {_names(unassessed)}"
                    results["M25-RISK-2"] = (status, detail)
                elif inventory:
                    # No high-impact use case: the check has nothing to judge. Not
                    # not_applicable -- RISK-2 asks for testing of every AI system, and
                    # this check only proves the high-impact part -- so it falls through
                    # to the NIST crosswalk.
                    why = (f"unassessed use cases may be high-impact: {_names(unassessed)}" if unassessed
                           else "no high-impact use case; eval/red-team evidence is required only for those")
                    results["M25-RISK-2"] = ("not_assessed", why)

                # M25-CLS-1: High-impact classification. risk_level defaults to
                # 'minimal_risk', so its presence proved nothing (aia-fit-01). Met only
                # when every use case has had the CLS-1 rule applied: impact_areas_json
                # is set ([] counts -- assessed, nothing affected).
                try:
                    rows = conn.execute(
                        """SELECT COUNT(*) AS total,
                                  SUM(CASE WHEN impact_areas_json IS NULL THEN 1 ELSE 0 END) AS unassessed
                           FROM ai_use_case_inventory WHERE project_id = %s""",
                        (project_id,),
                    ).fetchone()
                    if rows and rows["total"] > 0 and not rows["unassessed"]:
                        results["M25-CLS-1"] = "satisfied"
                except Exception:
                    pass

                # M25-RISK-1: Risk assessment (NIST AI RMF or ATLAS), updated at least
                # annually. Assessments are per project, so only their AGE is judged.
                now = datetime.now(timezone.utc)
                newest = None
                for table in ["nist_ai_rmf_assessments", "atlas_assessments"]:
                    rows = _query(
                        conn,
                        f"SELECT MAX(assessed_at) AS last FROM {table} WHERE project_id = %s",  # nosec B608 -- table/column names are internal constants, not user input
                        (project_id,),
                    ) or []
                    ts = _parse_ts(rows[0]["last"]) if rows and rows[0]["last"] else None
                    if ts and (newest is None or ts > newest):
                        newest = ts
                if newest is not None:
                    age = (now - newest).days
                    if age <= RISK_ASSESSMENT_MAX_AGE_DAYS:
                        results["M25-RISK-1"] = ("satisfied", f"last AI risk assessment {age}d ago")
                    else:
                        results["M25-RISK-1"] = ("not_satisfied",
                                                 f"last AI risk assessment {age}d ago, older than "
                                                 f"{RISK_ASSESSMENT_MAX_AGE_DAYS}d")

                # M25-RISK-3: continuous monitoring per use case -- ai_telemetry within
                # MONITORING_WINDOW_DAYS for one of ITS llm_functions. Telemetry is
                # matched by function, not project: the router mostly writes project_id ''.
                if inventory:
                    since = (now - timedelta(days=MONITORING_WINDOW_DAYS)).isoformat()
                    seen = {r["function"] for r in _query(
                        conn,
                        "SELECT DISTINCT function FROM ai_telemetry WHERE logged_at >= %s",
                        (since,),
                    ) or []}
                    failing = {}
                    for u in inventory:
                        try:
                            functions = json.loads(u.get("llm_functions_json") or "[]") or []
                        except (TypeError, ValueError):
                            functions = []
                        if not functions:
                            failing[u["name"]] = "no llm_functions declared to monitor"
                        elif not seen.intersection(functions):
                            failing[u["name"]] = f"no ai_telemetry in {MONITORING_WINDOW_DAYS}d"
                    results["M25-RISK-3"] = _per_system(
                        len(inventory), failing,
                        f"every use case has ai_telemetry within {MONITORING_WINDOW_DAYS}d")

                # M25-OVR-1: Human oversight plan exists (Phase 49)
                try:
                    rows = conn.execute(
                        """SELECT COUNT(*) as cnt FROM ai_oversight_plans
                           WHERE project_id = %s""",
                        (project_id,),
                    ).fetchone()
                    if rows and rows["cnt"] > 0:
                        results["M25-OVR-1"] = "satisfied"
                except Exception:
                    pass

                # M25-OVR-3: Appeal process registered (Phase 49)
                try:
                    rows = conn.execute(
                        """SELECT COUNT(*) as cnt FROM ai_accountability_appeals
                           WHERE project_id = %s""",
                        (project_id,),
                    ).fetchone()
                    if rows and rows["cnt"] > 0:
                        results["M25-OVR-3"] = "satisfied"
                except Exception:
                    pass

                # M25-OVR-4: CAIO/Responsible official designated (Phase 49)
                try:
                    rows = conn.execute(
                        """SELECT COUNT(*) as cnt FROM ai_caio_registry
                           WHERE project_id = %s""",
                        (project_id,),
                    ).fetchone()
                    if rows and rows["cnt"] > 0:
                        results["M25-OVR-4"] = "satisfied"
                except Exception:
                    pass

                # M25-INV-3: Reassessment schedule defined (Phase 49)
                try:
                    rows = conn.execute(
                        """SELECT COUNT(*) as cnt FROM ai_reassessment_schedule
                           WHERE project_id = %s""",
                        (project_id,),
                    ).fetchone()
                    if rows and rows["cnt"] > 0:
                        results["M25-INV-3"] = "satisfied"
                except Exception:
                    pass

                # M25-RISK-4: AI incident response process (Phase 49)
                try:
                    rows = conn.execute(
                        """SELECT COUNT(*) as cnt FROM ai_incident_log
                           WHERE project_id = %s""",
                        (project_id,),
                    ).fetchone()
                    if rows and rows["cnt"] > 0:
                        results["M25-RISK-4"] = "satisfied"
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            if conn:
                conn.close()

        # File-based checks
        if project_dir:
            project_path = Path(project_dir)

            # M25-OVR-2: Transparency notices
            for md_file in project_path.rglob("*.md"):
                try:
                    content = md_file.read_text(encoding="utf-8", errors="ignore").lower()
                    if "transparency" in content and ("notice" in content or "ai" in content):
                        results["M25-OVR-2"] = "satisfied"
                        break
                except Exception:
                    continue

            # M25-OVR-3: Appeal process
            for f in project_path.rglob("*"):
                if f.is_file() and f.suffix in (".md", ".yaml", ".json", ".py"):
                    try:
                        content = f.read_text(encoding="utf-8", errors="ignore").lower()
                        if "appeal" in content and ("process" in content or "redress" in content):
                            results["M25-OVR-3"] = "satisfied"
                            break
                    except Exception:
                        continue

        return results


if __name__ == "__main__":
    OMBM2521Assessor().run_cli()
