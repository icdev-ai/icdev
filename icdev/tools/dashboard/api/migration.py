#!/usr/bin/env python3
# CUI // SP-CTI
"""Dashboard API: Migration Tracker (7R Assessment, Plans, Tasks, Artifacts, Progress).

Who sees what (icx-sec-03): an assessment or a plan is its legacy application's project's -- the project's tenant,
within the reader's clearance for the project's, the application's and the row's own marking
(``tools/modernization/visibility``). Every list, count and statistic here is filtered by that rule BEFORE anything
is counted or paged, and every route that names an assessment, a plan or an application the signed-in reader may not
see is run on an id that does not exist, so it answers exactly as an unknown one and has no effect.
"""

import os
import sys
from pathlib import Path

from flask import Blueprint, jsonify, request

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from tools.db.storage import get_connection, table_exists  # noqa: E402

# The rule tools/db/storage.py and seven_r_assessor follow: ICDEV_DB_PATH first. A fixed path here read a different
# SQLite file from the one the assessor wrote (icx-mdz-01); on PostgreSQL the path is not used.
DB_PATH = Path(os.environ.get("ICDEV_DB_PATH") or BASE_DIR / "data" / "icdev.db")

migration_api = Blueprint("migration_api", __name__, url_prefix="/api/migration")


def _reader():
    """The signed-in person, org and clearance read fresh from their own row; None fails closed (sees nothing)."""
    from tools.twin_core.governance import thread_reader

    return thread_reader()


def _visible(kind, ids):
    from tools.modernization import visibility

    return visibility.visible_ids(kind, ids, _reader())


def _held(param, rule):
    from tools.modernization import visibility

    return visibility.held(param, getattr(visibility, rule), reader_fn=_reader)


def _get_db():
    conn = get_connection(db_path=str(DB_PATH))
    return conn


def _table_exists(conn, name):
    """Check if a table exists (works for both SQLite and PostgreSQL)."""
    return table_exists(conn, name)


# ---------------------------------------------------------------------------
# GET /api/migration/stats
# ---------------------------------------------------------------------------
@migration_api.route("/stats", methods=["GET"])
def migration_stats():
    """Aggregate migration statistics."""
    conn = None
    try:
        conn = _get_db()
        result = {
            "total_assessments": 0,
            "strategy_distribution": {},
            "ato_impact_breakdown": {},
            "plans_by_status": {},
            "tasks_by_status": {},
            "completion_pct": 0.0,
        }

        # --- assessments ---
        # icx-sec-03: only the rows the reader may see are counted (filtered before anything is summed).
        if _table_exists(conn, "migration_assessments"):
            rows = conn.execute("SELECT id, recommended_strategy, ato_impact FROM migration_assessments").fetchall()
            seen = _visible("assessment", [r[0] for r in rows])
            rows = [r for r in rows if str(r[0]) in seen]
            result["total_assessments"] = len(rows)
            for r in rows:
                if r[1] is not None:
                    result["strategy_distribution"][r[1]] = result["strategy_distribution"].get(r[1], 0) + 1
                if r[2] is not None:
                    result["ato_impact_breakdown"][r[2]] = result["ato_impact_breakdown"].get(r[2], 0) + 1

        # --- plans ---
        plans_seen = set()
        if _table_exists(conn, "migration_plans"):
            rows = conn.execute("SELECT id, status FROM migration_plans").fetchall()
            plans_seen = _visible("plan", [r[0] for r in rows])
            for r in rows:
                if str(r[0]) in plans_seen:
                    result["plans_by_status"][r[1]] = result["plans_by_status"].get(r[1], 0) + 1

        # --- tasks (a task is its plan's) ---
        if _table_exists(conn, "migration_tasks"):
            total_tasks = 0
            completed_tasks = 0
            for r in conn.execute("SELECT plan_id, status FROM migration_tasks").fetchall():
                if str(r[0]) not in plans_seen:
                    continue
                result["tasks_by_status"][r[1]] = result["tasks_by_status"].get(r[1], 0) + 1
                total_tasks += 1
                if r[1] == "completed":
                    completed_tasks += 1
            if total_tasks > 0:
                result["completion_pct"] = round(completed_tasks / total_tasks * 100, 1)

        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        if conn:
            conn.close()


# ---------------------------------------------------------------------------
# GET /api/migration/assessments
# ---------------------------------------------------------------------------
@migration_api.route("/assessments", methods=["GET"])
def list_assessments():
    """List migration assessments with optional filters."""
    conn = None
    try:
        conn = _get_db()
        if not _table_exists(conn, "migration_assessments"):
            return jsonify({"assessments": [], "total": 0, "page": 1, "per_page": 25})

        strategy = request.args.get("strategy")
        ato_impact = request.args.get("ato_impact")
        page = max(int(request.args.get("page", 1)), 1)
        per_page = min(max(int(request.args.get("per_page", 25)), 1), 100)

        where_clauses = []
        params = []
        if strategy:
            where_clauses.append("recommended_strategy = ?")
            params.append(strategy)
        if ato_impact:
            where_clauses.append("ato_impact = ?")
            params.append(ato_impact)

        where_sql = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

        # icx-sec-03: the reader's rows only, filtered before they are counted or paged.
        rows = conn.execute(
            f"SELECT id, legacy_app_id, component_id, assessment_scope, "  # nosec B608 -- table/column names are internal constants, not user input
            f"rehost_score, replatform_score, refactor_score, rearchitect_score, "
            f"repurchase_score, retire_score, retain_score, "
            f"recommended_strategy, cost_estimate_hours, risk_score, "
            f"timeline_weeks, ato_impact, tech_debt_reduction, assessed_at, evidence "
            f"FROM migration_assessments{where_sql} "
            f"ORDER BY assessed_at DESC, id",
            params,
        ).fetchall()
        seen = _visible("assessment", [r[0] for r in rows])
        rows = [r for r in rows if str(r[0]) in seen]
        total = len(rows)
        rows = rows[(page - 1) * per_page:page * per_page]

        assessments = []
        for r in rows:
            assessments.append(
                {
                    "id": r[0],
                    "legacy_app_id": r[1],
                    "component_id": r[2],
                    "assessment_scope": r[3],
                    "rehost_score": r[4],
                    "replatform_score": r[5],
                    "refactor_score": r[6],
                    "rearchitect_score": r[7],
                    "repurchase_score": r[8],
                    "retire_score": r[9],
                    "retain_score": r[10],
                    "recommended_strategy": r[11],
                    "cost_estimate_hours": r[12],
                    "risk_score": r[13],
                    "timeline_weeks": r[14],
                    "ato_impact": r[15],
                    "tech_debt_reduction": r[16],
                    "assessed_at": r[17],
                    # icx-mdz-02: what the recommendation rests on -- per strategy its score from measured criteria,
                    # its confidence and what was not measured; a strategy with nothing measured is not assessable
                    "seven_r": _seven_r_summary(r),
                }
            )

        # icx-mdz-01: the strategy a person recorded for each assessment, read from the ledger.
        # None means nobody recorded one; a ledger that cannot be read says so, never "none".
        records_error = None
        try:
            from tools.modernization import decisions

            recs = decisions.decided(decisions.TEMPLATE_7R, [a["id"] for a in assessments])
        except Exception as exc:  # noqa: BLE001
            recs, records_error = {}, f"the decision ledger cannot be read: {exc}"
        for a in assessments:
            a["strategy_record"] = decisions.strategy_record(recs.get(a["id"])) if not records_error else None

        # icx-mdz-02: plans refused for want of ICDEV[OS]'s signed may-plan (read from the audit trail). An audit
        # trail that cannot be read says so, never "none refused".
        refusals, refusals_error = None, None
        try:
            from tools.modernization import plan_gate

            refusals = plan_gate.refusals(limit=50)
            from tools.modernization import visibility

            mine = visibility.visible_app_keys([r["application"] for r in refusals], _reader())
            refusals = [r for r in refusals if r["application"] in mine]
        except Exception as exc:  # noqa: BLE001
            refusals_error = f"the audit trail cannot be read: {exc}"

        return jsonify(
            {
                "assessments": assessments,
                "total": total,
                "page": page,
                "per_page": per_page,
                "records_error": records_error,
                "plan_refusals": refusals,
                "plan_refusals_error": refusals_error,
            }
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        if conn:
            conn.close()


def _seven_r_summary(r):
    """The assessor's own reading of one assessment row (``seven_r_assessor.summarise``), for the page."""
    from tools.modernization.seven_r_assessor import summarise

    keys = ("id", "legacy_app_id", "component_id", "assessment_scope", "rehost_score", "replatform_score",
            "refactor_score", "rearchitect_score", "repurchase_score", "retire_score", "retain_score",
            "recommended_strategy")
    out = summarise({**dict(zip(keys, tuple(r)[:12])), "assessed_at": r[17], "evidence": r[18]})
    return {k: out[k] for k in ("confidence", "min_confidence", "recommendation", "strategies", "not_assessable",
                                "method")}


# ---------------------------------------------------------------------------
# GET /api/migration/plans
# ---------------------------------------------------------------------------
@migration_api.route("/plans", methods=["GET"])
def list_plans():
    """List migration plans with optional filters."""
    conn = None
    try:
        conn = _get_db()
        if not _table_exists(conn, "migration_plans"):
            return jsonify({"plans": [], "total": 0, "page": 1, "per_page": 25})

        status = request.args.get("status")
        strategy = request.args.get("strategy")
        page = max(int(request.args.get("page", 1)), 1)
        per_page = min(max(int(request.args.get("per_page", 25)), 1), 100)

        where_clauses = []
        params = []
        if status:
            where_clauses.append("status = ?")
            params.append(status)
        if strategy:
            where_clauses.append("strategy = ?")
            params.append(strategy)

        where_sql = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

        rows = conn.execute(
            f"SELECT id, legacy_app_id, plan_name, strategy, target_language, "  # nosec B608 -- table/column names are internal constants, not user input
            f"target_framework, target_database, target_architecture, "
            f"migration_approach, total_tasks, completed_tasks, status, "
            f"estimated_hours, actual_hours, start_date, target_date, "
            f"completion_date, created_at, updated_at "
            f"FROM migration_plans{where_sql} "
            f"ORDER BY created_at DESC, id",
            params,
        ).fetchall()
        # icx-sec-03: the reader's plans only, filtered before they are counted or paged.
        seen = _visible("plan", [r[0] for r in rows])
        rows = [r for r in rows if str(r[0]) in seen]
        total = len(rows)
        rows = rows[(page - 1) * per_page:page * per_page]

        plans = []
        for r in rows:
            plans.append(
                {
                    "id": r[0],
                    "legacy_app_id": r[1],
                    "plan_name": r[2],
                    "strategy": r[3],
                    "target_language": r[4],
                    "target_framework": r[5],
                    "target_database": r[6],
                    "target_architecture": r[7],
                    "migration_approach": r[8],
                    "total_tasks": r[9],
                    "completed_tasks": r[10],
                    "status": r[11],
                    "estimated_hours": r[12],
                    "actual_hours": r[13],
                    "start_date": r[14],
                    "target_date": r[15],
                    "completion_date": r[16],
                    "created_at": r[17],
                    "updated_at": r[18],
                }
            )

        return jsonify(
            {
                "plans": plans,
                "total": total,
                "page": page,
                "per_page": per_page,
            }
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        if conn:
            conn.close()


# ---------------------------------------------------------------------------
# GET /api/migration/plans/<plan_id>
# ---------------------------------------------------------------------------
@migration_api.route("/plans/<plan_id>", methods=["GET"])
@_held("plan_id", "plan_visible")
def plan_detail(plan_id):
    """Plan detail including tasks, artifacts, and latest progress."""
    conn = None
    try:
        conn = _get_db()

        # --- plan ---
        if not _table_exists(conn, "migration_plans"):
            return jsonify({"error": "migration_plans table not found"}), 404

        plan_row = conn.execute(
            "SELECT id, legacy_app_id, plan_name, strategy, target_language, "
            "target_framework, target_database, target_architecture, "
            "migration_approach, total_tasks, completed_tasks, status, "
            "estimated_hours, actual_hours, start_date, target_date, "
            "completion_date, created_at, updated_at "
            "FROM migration_plans WHERE id = %s",
            (plan_id,),
        ).fetchone()

        if not plan_row:
            return jsonify({"error": "Plan not found"}), 404

        plan = {
            "id": plan_row[0],
            "legacy_app_id": plan_row[1],
            "plan_name": plan_row[2],
            "strategy": plan_row[3],
            "target_language": plan_row[4],
            "target_framework": plan_row[5],
            "target_database": plan_row[6],
            "target_architecture": plan_row[7],
            "migration_approach": plan_row[8],
            "total_tasks": plan_row[9],
            "completed_tasks": plan_row[10],
            "status": plan_row[11],
            "estimated_hours": plan_row[12],
            "actual_hours": plan_row[13],
            "start_date": plan_row[14],
            "target_date": plan_row[15],
            "completion_date": plan_row[16],
            "created_at": plan_row[17],
            "updated_at": plan_row[18],
        }

        # --- tasks ---
        tasks = []
        if _table_exists(conn, "migration_tasks"):
            for r in conn.execute(
                "SELECT id, task_type, title, description, priority, status, "
                "pi_number, assigned_to, estimated_hours, actual_hours, "
                "output_path, created_at, completed_at "
                "FROM migration_tasks WHERE plan_id = %s ORDER BY created_at",
                (plan_id,),
            ).fetchall():
                tasks.append(
                    {
                        "id": r[0],
                        "task_type": r[1],
                        "title": r[2],
                        "description": r[3],
                        "priority": r[4],
                        "status": r[5],
                        "pi_number": r[6],
                        "assigned_to": r[7],
                        "estimated_hours": r[8],
                        "actual_hours": r[9],
                        "output_path": r[10],
                        "created_at": r[11],
                        "completed_at": r[12],
                    }
                )

        # --- artifacts ---
        artifacts = []
        if _table_exists(conn, "migration_artifacts"):
            for r in conn.execute(
                "SELECT id, task_id, artifact_type, file_path, file_hash, "
                "description, created_at "
                "FROM migration_artifacts WHERE plan_id = %s ORDER BY created_at",
                (plan_id,),
            ).fetchall():
                artifacts.append(
                    {
                        "id": r[0],
                        "task_id": r[1],
                        "artifact_type": r[2],
                        "file_path": r[3],
                        "file_hash": r[4],
                        "description": r[5],
                        "created_at": r[6],
                    }
                )

        # --- latest progress ---
        progress = None
        if _table_exists(conn, "migration_progress"):
            pr = conn.execute(
                "SELECT id, pi_number, snapshot_type, tasks_total, tasks_completed, "
                "tasks_in_progress, tasks_blocked, components_migrated, "
                "components_remaining, apis_migrated, tables_migrated, "
                "test_coverage, compliance_score, hours_spent, notes, created_at "
                "FROM migration_progress WHERE plan_id = %s "
                "ORDER BY created_at DESC LIMIT 1",
                (plan_id,),
            ).fetchone()
            if pr:
                progress = {
                    "id": pr[0],
                    "pi_number": pr[1],
                    "snapshot_type": pr[2],
                    "tasks_total": pr[3],
                    "tasks_completed": pr[4],
                    "tasks_in_progress": pr[5],
                    "tasks_blocked": pr[6],
                    "components_migrated": pr[7],
                    "components_remaining": pr[8],
                    "apis_migrated": pr[9],
                    "tables_migrated": pr[10],
                    "test_coverage": pr[11],
                    "compliance_score": pr[12],
                    "hours_spent": pr[13],
                    "notes": pr[14],
                    "created_at": pr[15],
                }

        plan["tasks"] = tasks
        plan["artifacts"] = artifacts
        plan["progress"] = progress
        return jsonify(plan)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        if conn:
            conn.close()


# ---------------------------------------------------------------------------
# GET /api/migration/plans/<plan_id>/progress
# ---------------------------------------------------------------------------
@migration_api.route("/plans/<plan_id>/progress", methods=["GET"])
@_held("plan_id", "plan_visible")
def plan_progress(plan_id):
    """All progress snapshots for a plan."""
    conn = None
    try:
        conn = _get_db()
        if not _table_exists(conn, "migration_progress"):
            return jsonify({"snapshots": [], "plan_id": plan_id})

        rows = conn.execute(
            "SELECT id, pi_number, snapshot_type, tasks_total, tasks_completed, "
            "tasks_in_progress, tasks_blocked, components_migrated, "
            "components_remaining, apis_migrated, tables_migrated, "
            "test_coverage, compliance_score, hours_spent, notes, created_at "
            "FROM migration_progress WHERE plan_id = %s ORDER BY created_at",
            (plan_id,),
        ).fetchall()

        snapshots = []
        for r in rows:
            snapshots.append(
                {
                    "id": r[0],
                    "pi_number": r[1],
                    "snapshot_type": r[2],
                    "tasks_total": r[3],
                    "tasks_completed": r[4],
                    "tasks_in_progress": r[5],
                    "tasks_blocked": r[6],
                    "components_migrated": r[7],
                    "components_remaining": r[8],
                    "apis_migrated": r[9],
                    "tables_migrated": r[10],
                    "test_coverage": r[11],
                    "compliance_score": r[12],
                    "hours_spent": r[13],
                    "notes": r[14],
                    "created_at": r[15],
                }
            )

        return jsonify({"snapshots": snapshots, "plan_id": plan_id})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        if conn:
            conn.close()


# ---------------------------------------------------------------------------
# POST /api/migration/assess
# ---------------------------------------------------------------------------
@migration_api.route("/assess", methods=["POST"])
def trigger_assessment():
    """Run the 7R assessment for one legacy application (``seven_r_assessor``).

    Body: ``{project_id, app_id}``. The assessor scores the seven strategies, recommends one and stores the
    assessment; it decides nothing. A person records the strategy ICDEV proposes with ``record_strategy`` below.
    (This route used to import a ``modernizer`` module that does not exist, so it answered 501 for every call.)
    """
    data = request.get_json(force=True, silent=True) or {}
    project_id = str(data.get("project_id") or request.args.get("project_id", "")).strip()
    app_id = str(data.get("app_id") or request.args.get("app_id", "")).strip()
    if not project_id or not app_id:
        return jsonify({"error": "project_id and app_id (the legacy application's id) are required"}), 400
    from tools.modernization import visibility

    # icx-sec-03: an application the reader may not see is assessed as one that does not exist (nothing is written),
    # and the caller's id is put back in the answer.
    real = app_id
    if not visibility.legacy_app_visible(app_id, _reader()):
        app_id = visibility.stand_in()

    def _unknown(body, status):
        resp = jsonify(body)
        if app_id != real:
            import json as _json

            resp.set_data(resp.get_data(as_text=True).replace(app_id, _json.dumps(real)[1:-1]))
        return resp, status

    try:
        from tools.modernization.seven_r_assessor import run_seven_r_assessment

        result = run_seven_r_assessment(project_id, app_id)
    except ValueError as exc:
        return _unknown({"error": str(exc)}, 404)
    except Exception as exc:  # noqa: BLE001
        return _unknown({"error": str(exc)}, 500)
    keep = ("id", "legacy_app_id", "project_id", "recommended_strategy", "ranking", "risk_score",
            "cost_estimate_hours", "timeline_weeks", "ato_impact", "assessed_at",
            "confidence", "recommendation", "strategies")   # icx-mdz-02: what the recommendation rests on
    return jsonify({k: result.get(k) for k in keep})


# ---------------------------------------------------------------------------
# POST /api/migration/assessments/<assessment_id>/strategy  (icx-mdz-01)
# ---------------------------------------------------------------------------
@migration_api.route("/assessments/<assessment_id>/strategy", methods=["POST"])
@_held("assessment_id", "assessment_visible")
def record_strategy(assessment_id):
    """A person records the 7R strategy ICDEV proposes for an assessed application, or declines to.

    Body: ``{decision: record|decline, strategy, reason}``. The step is the person's, through the declared template
    ``decl-wft-mdz-7r-strategy`` (a held role, a reason always), and the decided step is the record. It is a proposal
    to ICDEV[OS]: there the mission owner accepts a strategy through the signed migration-assessment workflow, and a
    migration may be planned only when ``icos_decisions.py may-plan`` allows it. Nothing is planned or approved here.
    """
    from tools.modernization import decisions
    from tools.workflow_hitl import declared

    data = request.get_json(force=True, silent=True) or {}
    decision = str(data.get("decision") or "").strip().lower()
    strategy = str(data.get("strategy") or "").strip().lower()
    reason = str(data.get("reason") or "").strip()
    if decision == "record" and strategy not in decisions.STRATEGIES:
        return jsonify({"error": f"strategy must be one of {', '.join(decisions.STRATEGIES)}"}), 400
    conn = None
    try:
        conn = _get_db()
        row = conn.execute(
            "SELECT id, legacy_app_id, recommended_strategy, evidence FROM migration_assessments WHERE id = %s",
            (assessment_id,),
        ).fetchone() if _table_exists(conn, "migration_assessments") else None
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 500
    finally:
        if conn:
            conn.close()
    if row is None:
        return jsonify({"error": f"no assessment {assessment_id}"}), 404
    from tools.modernization.seven_r_assessor import summarise

    seen = summarise({"id": row[0], "legacy_app_id": row[1], "recommended_strategy": row[2], "evidence": row[3]})
    # icx-mdz-02: the step binds what the person saw -- the recommendation's confidence and what was not assessable
    payload = {"assessment_id": row[0], "legacy_app_id": row[1], "recommended_strategy": row[2],
               "confidence": seen["confidence"], "not_assessable": seen["not_assessable"],
               "strategy": strategy if decision == "record" else None}
    try:
        step = declared.take_step(decisions.TEMPLATE_7R, surface=request.endpoint, decision=decision,
                                  subject=str(row[0]), reason=reason, payload=payload)
    except declared.StepRefused as exc:
        return jsonify(exc.to_dict()), exc.status
    return jsonify({"assessment_id": row[0], "legacy_app_id": row[1], "decision_step": step,
                    "strategy_record": {**payload, "decision": decision, "binding": False,
                                        "means": decisions.SEVEN_R_BINDING}})
