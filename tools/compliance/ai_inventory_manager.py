#!/usr/bin/env python3
# CUI // SP-CTI
# Controlled by: Department of Defense
# CUI Category: CTI
# Distribution: D
# POC: ICDEV™ System Administrator
"""AI Use Case Inventory Manager — OMB M-25-21 compliance.

Maintains a public AI use case inventory as required by OMB M-25-21.
Registers AI components, classifies risk level (minimal, high-impact,
safety-impacting), tracks oversight roles and appeal mechanisms.

ADR D312: Follows OMB M-25-21 schema for government reporting.

Usage:
    python tools/compliance/ai_inventory_manager.py --project-id proj-123 --register --name "Claude Sonnet" --json
    python tools/compliance/ai_inventory_manager.py --project-id proj-123 --list --json
    python tools/compliance/ai_inventory_manager.py --project-id proj-123 --export --json
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

# kax-conflict-05: run by path, sys.path[0] is this file's own directory — never
# the import root. Bootstrap it before the first first-party import below.
# parents[N] is whatever holds this file's `tools` package: the repo root in
# tools/, and <repo>/icdev in the icdev/ mirror (which is what a wheel ships).
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.db.storage import get_connection
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict
from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.compliance.ai_inventory_manager")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DB_PATH = BASE_DIR / "data" / "icdev.db"

VALID_RISK_LEVELS = ("minimal_risk", "high_impact", "safety_impacting")
_RISK_RANK = {level: rank for rank, level in enumerate(VALID_RISK_LEVELS)}

#: aia-fit-01 -- M25-CLS-1's four areas: a use case that drives decisions with a
#: significant effect on any of them is high-impact (context/compliance/omb_m25_21_high_impact_ai.json).
IMPACT_AREAS = ("safety", "civil_rights", "critical_access", "privacy")
#: CLS-3: areas whose effect on individuals makes the use case rights-impacting.
RIGHTS_AREAS = ("civil_rights", "critical_access", "privacy")
#: How far the AI output drives a decision. CLS-1 applies when it is "used in or
#: directly supports" one -- the first two -- not when it is advisory or absent.
DECISION_ROLES = ("principal_basis", "material_input", "advisory", "none")
DETERMINING_ROLES = ("principal_basis", "material_input")


def determine_impact(impact_areas, decision_role: str) -> Dict:
    """The M-25-21 designation a use case's declared effects imply (CLS-1/2/3).

    Deterministic, so the same declaration always lands in the same place and the
    rationale says why. ``impact_areas`` is the list of IMPACT_AREAS the use case
    affects; ``decision_role`` is one of DECISION_ROLES.
    """
    areas = list(dict.fromkeys(impact_areas or []))
    unknown = [a for a in areas if a not in IMPACT_AREAS]
    if unknown:
        raise ValueError(f"Invalid impact area(s) {unknown}. Must be among {IMPACT_AREAS}")
    if decision_role not in DECISION_ROLES:
        raise ValueError(f"Invalid decision_role: {decision_role!r}. Must be one of {DECISION_ROLES}")

    determining = decision_role in DETERMINING_ROLES
    safety = determining and "safety" in areas
    rights = determining and any(a in RIGHTS_AREAS for a in areas)
    if safety:
        level = "safety_impacting"
    elif determining and areas:
        level = "high_impact"
    else:
        level = "minimal_risk"

    if not areas:
        why = "no M25-CLS-1 impact area affected"
    elif not determining:
        why = f"affects {', '.join(areas)} but the output is {decision_role}, not a basis for decisions"
    else:
        why = f"output is the {decision_role.replace('_', ' ')} for decisions affecting {', '.join(areas)}"
    return {
        "risk_level": level,
        "rights_impacting": rights,
        "safety_impacting": safety,
        "rationale": f"{level}: {why} (M25-CLS-1)",
    }


def _require_owner(conn, owner_user_id: str) -> None:
    """The named accountable official must be a real, active dashboard user."""
    row = conn.execute(
        "SELECT status FROM dashboard_users WHERE id = %s", (owner_user_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"owner_user_id {owner_user_id!r} is not a dashboard user")
    status = dict(row).get("status") if not isinstance(row, tuple) else row[0]
    if status != "active":
        raise ValueError(f"owner_user_id {owner_user_id!r} is {status}, not active")


def _get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = get_connection(db_path=str(db_path))
    return conn


def _ensure_table(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS ai_use_case_inventory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT NOT NULL,
            name TEXT NOT NULL,
            purpose TEXT,
            risk_level TEXT DEFAULT 'minimal_risk'
                CHECK(risk_level IN ('minimal_risk', 'high_impact', 'safety_impacting')),
            classification TEXT DEFAULT 'CUI',
            deployment_status TEXT DEFAULT 'development',
            responsible_official TEXT,
            oversight_role TEXT,
            appeal_mechanism TEXT,
            last_assessed TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            -- aia-fit-01 (migration 20261227123802): declared purpose, determination, owner.
            mission TEXT,
            operational_context TEXT,
            out_of_scope_uses TEXT,
            decision_role TEXT,
            impact_areas_json TEXT,
            rights_impacting INTEGER DEFAULT 0,
            safety_impacting INTEGER DEFAULT 0,
            classification_rationale TEXT,
            owner_user_id TEXT,
            llm_functions_json TEXT,
            UNIQUE(project_id, name)
        );
        CREATE INDEX IF NOT EXISTS idx_ai_inventory_project
            ON ai_use_case_inventory(project_id);
    """)
    conn.commit()


def register_ai_component(
    project_id: str,
    name: str,
    purpose: str = "",
    risk_level: str = "minimal_risk",
    classification: str = "CUI",
    deployment_status: str = "development",
    responsible_official: str = "",
    oversight_role: str = "",
    appeal_mechanism: str = "",
    db_path: Path = DB_PATH,
    *,
    mission: str = "",
    operational_context: str = "",
    out_of_scope_uses: str = "",
    decision_role: str = "",
    impact_areas=None,
    owner_user_id: str = "",
    llm_functions=None,
) -> Dict:
    """Register an AI component in the inventory.

    aia-fit-01: pass ``impact_areas`` (a list, ``[]`` for none) and ``decision_role``
    to have the M-25-21 designation DETERMINED by rule. A declared ``risk_level`` may
    raise that determination, never lower it. Without ``impact_areas`` the use case
    stays unassessed (``impact_areas_json`` NULL), which M25-CLS-1 reports as not met.
    ``owner_user_id`` must name an active dashboard user.
    """
    if risk_level not in VALID_RISK_LEVELS:
        raise ValueError(f"Invalid risk_level: {risk_level}. Must be one of {VALID_RISK_LEVELS}")

    determination = None
    if impact_areas is not None:
        determination = determine_impact(impact_areas, decision_role or "none")
        if _RISK_RANK[determination["risk_level"]] > _RISK_RANK[risk_level]:
            risk_level = determination["risk_level"]

    conn = _get_connection(db_path)
    try:
        _ensure_table(conn)
        if owner_user_id:
            _require_owner(conn, owner_user_id)
        now = datetime.now(timezone.utc).isoformat()

        conn.execute(
            """INSERT INTO ai_use_case_inventory
               (project_id, name, purpose, risk_level, classification, deployment_status, responsible_official, oversight_role, appeal_mechanism, last_assessed, created_at, mission, operational_context, out_of_scope_uses, decision_role, impact_areas_json, rights_impacting, safety_impacting, classification_rationale, owner_user_id, llm_functions_json)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                       %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (project_id, name) DO UPDATE SET
                   purpose = EXCLUDED.purpose,
                   risk_level = EXCLUDED.risk_level,
                   classification = EXCLUDED.classification,
                   deployment_status = EXCLUDED.deployment_status,
                   responsible_official = EXCLUDED.responsible_official,
                   oversight_role = EXCLUDED.oversight_role,
                   appeal_mechanism = EXCLUDED.appeal_mechanism,
                   last_assessed = EXCLUDED.last_assessed,
                   mission = EXCLUDED.mission,
                   operational_context = EXCLUDED.operational_context,
                   out_of_scope_uses = EXCLUDED.out_of_scope_uses,
                   decision_role = EXCLUDED.decision_role,
                   impact_areas_json = EXCLUDED.impact_areas_json,
                   rights_impacting = EXCLUDED.rights_impacting,
                   safety_impacting = EXCLUDED.safety_impacting,
                   classification_rationale = EXCLUDED.classification_rationale,
                   owner_user_id = EXCLUDED.owner_user_id,
                   llm_functions_json = EXCLUDED.llm_functions_json""",
            (
                project_id,
                name,
                purpose,
                risk_level,
                classification,
                deployment_status,
                responsible_official,
                oversight_role,
                appeal_mechanism,
                now,
                now,
                mission or None,
                operational_context or None,
                out_of_scope_uses or None,
                decision_role or None,
                json.dumps(list(impact_areas)) if impact_areas is not None else None,
                int(bool(determination and determination["rights_impacting"])),
                int(bool(determination and determination["safety_impacting"])),
                determination["rationale"] if determination else None,
                owner_user_id or None,
                json.dumps(list(llm_functions)) if llm_functions else None,
            ),
        )
        conn.commit()

        # Audit trail
        try:
            conn.execute(
                """INSERT INTO audit_trail
                   (project_id, event_type, actor, action, details, classification)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (
                    project_id,
                    "ai_inventory_registered",
                    "icdev-compliance-engine",
                    f"Registered AI component: {name}",
                    json.dumps({"name": name, "risk_level": risk_level, "owner_user_id": owner_user_id or None,
                                "rationale": determination["rationale"] if determination else None}),
                    "CUI",
                ),
            )
            conn.commit()
        except Exception as exc:  # noqa: BLE001 - best-effort persistence; logged, never raised
            logger.warning("register_ai_component: best-effort INSERT into audit_trail failed (non-blocking): %s", exc)

        return {
            "status": "registered",
            "project_id": project_id,
            "name": name,
            "risk_level": risk_level,
            "classification": classification,
            "determination": determination,
            "owner_user_id": owner_user_id or None,
        }
    finally:
        conn.close()


def list_inventory(project_id: str, db_path: Path = DB_PATH) -> Dict:
    """List all AI components in the inventory."""
    conn = _get_connection(db_path)
    try:
        _ensure_table(conn)
        rows = conn.execute(
            "SELECT * FROM ai_use_case_inventory WHERE project_id = %s ORDER BY name",
            (project_id,),
        ).fetchall()

        items = [dict(r) for r in rows]
        risk_counts = {}
        for item in items:
            rl = item.get("risk_level", "minimal_risk")
            risk_counts[rl] = risk_counts.get(rl, 0) + 1

        return {
            "project_id": project_id,
            "total": len(items),
            "risk_counts": risk_counts,
            "items": items,
        }
    finally:
        conn.close()


def export_inventory(project_id: str, db_path: Path = DB_PATH) -> Dict:
    """Export inventory in OMB M-25-21 reporting format."""
    inventory = list_inventory(project_id, db_path)

    export = {
        "report_type": "OMB M-25-21 AI Use Case Inventory",
        "classification": "CUI // SP-CTI",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "project_id": project_id,
        "summary": {
            "total_ai_components": inventory["total"],
            "high_impact_count": inventory["risk_counts"].get("high_impact", 0),
            "safety_impacting_count": inventory["risk_counts"].get("safety_impacting", 0),
            "minimal_risk_count": inventory["risk_counts"].get("minimal_risk", 0),
        },
        "use_cases": [
            {
                "name": item["name"],
                "purpose": item.get("purpose", ""),
                "risk_level": item.get("risk_level", ""),
                "deployment_status": item.get("deployment_status", ""),
                "responsible_official": item.get("responsible_official", ""),
                "oversight_role": item.get("oversight_role", ""),
                "appeal_mechanism": item.get("appeal_mechanism", ""),
                "last_assessed": item.get("last_assessed", ""),
                "mission": item.get("mission") or "",
                "operational_context": item.get("operational_context") or "",
                "out_of_scope_uses": item.get("out_of_scope_uses") or "",
                "decision_role": item.get("decision_role") or "",
                "impact_areas": json.loads(item["impact_areas_json"]) if item.get("impact_areas_json") else None,
                "rights_impacting": bool(item.get("rights_impacting")),
                "safety_impacting": bool(item.get("safety_impacting")),
                "classification_rationale": item.get("classification_rationale") or "",
                "owner_user_id": item.get("owner_user_id") or "",
            }
            for item in inventory["items"]
        ],
    }

    return export


def main():
    parser = argparse.ArgumentParser(description="AI Use Case Inventory Manager (OMB M-25-21)")
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--register", action="store_true", help="Register an AI component")
    parser.add_argument("--name", help="AI component name")
    parser.add_argument("--purpose", default="", help="Component purpose")
    parser.add_argument("--risk-level", default="minimal_risk", choices=VALID_RISK_LEVELS)
    parser.add_argument("--responsible-official", default="")
    parser.add_argument("--oversight-role", default="")
    parser.add_argument("--appeal-mechanism", default="")
    parser.add_argument("--mission", default="", help="What the use case is for")
    parser.add_argument("--operational-context", default="")
    parser.add_argument("--out-of-scope-uses", default="")
    parser.add_argument("--decision-role", default="", choices=("",) + DECISION_ROLES)
    parser.add_argument("--impact-areas", default=None,
                        help=f"Comma-separated M25-CLS-1 areas ({','.join(IMPACT_AREAS)}); '' for none")
    parser.add_argument("--owner-user-id", default="", help="dashboard_users id of the accountable official")
    parser.add_argument("--llm-functions", default="", help="Comma-separated router functions serving it")
    parser.add_argument("--list", action="store_true", help="List inventory")
    parser.add_argument("--export", action="store_true", help="Export for OMB reporting")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--db-path", type=Path, default=None)
    args = parser.parse_args()

    db = args.db_path or DB_PATH
    try:
        if args.register:
            if not args.name:
                print("ERROR: --name required for registration", file=sys.stderr)
                sys.exit(1)
            result = register_ai_component(
                args.project_id,
                args.name,
                args.purpose,
                args.risk_level,
                responsible_official=args.responsible_official,
                oversight_role=args.oversight_role,
                appeal_mechanism=args.appeal_mechanism,
                db_path=db,
                mission=args.mission,
                operational_context=args.operational_context,
                out_of_scope_uses=args.out_of_scope_uses,
                decision_role=args.decision_role,
                impact_areas=None if args.impact_areas is None
                else [a.strip() for a in args.impact_areas.split(",") if a.strip()],
                owner_user_id=args.owner_user_id,
                llm_functions=[f.strip() for f in args.llm_functions.split(",") if f.strip()],
            )
        elif args.export:
            result = export_inventory(args.project_id, db)
        elif args.list:
            result = list_inventory(args.project_id, db)
        else:
            result = list_inventory(args.project_id, db)

        if args.json:
            print(json.dumps(result, indent=2))
        else:
            if args.register:
                print(f"Registered: {result['name']} ({result['risk_level']})")
            else:
                total = result.get("total", result.get("summary", {}).get("total_ai_components", 0))
                print(f"AI Inventory for {args.project_id}: {total} components")
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
