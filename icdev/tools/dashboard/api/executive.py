#!/usr/bin/env python3
# CUI // SP-CTI
"""Dashboard API: Executive Migration Metrics.

High-level aggregate endpoints for executive dashboards.
Pulls from migration_assessments, migration_plans, migration_tasks,
migration_progress, and migration_intelligence tables.

Who sees what (icx-sec-03): every figure is computed over the assessments and plans the signed-in reader may see --
their legacy application's project's tenant, within the reader's clearance (``tools/modernization/visibility``) --
and a task or a progress snapshot is its plan's. The rows are filtered BEFORE anything is counted, summed or averaged,
so no figure reflects another tenant's records. No reader (signed out, a service key) sees zeroes.
"""

import sys
from pathlib import Path

from flask import Blueprint, jsonify

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from tools.db.storage import get_connection, table_exists  # noqa: E402

DB_PATH = BASE_DIR / "data" / "icdev.db"

executive_api = Blueprint("executive_api", __name__, url_prefix="/api/executive")


def _get_db():
    conn = get_connection(db_path=str(DB_PATH))
    return conn


def _visible(kind, ids):
    from tools.modernization import visibility
    from tools.twin_core.governance import thread_reader

    return visibility.visible_ids(kind, ids, thread_reader())


def _rows(conn, sql, kind):
    """The rows of ``sql`` (first column the row's id) the reader may see."""
    rows = conn.execute(sql).fetchall()
    seen = _visible(kind, [r[0] for r in rows])
    return [tuple(r) for r in rows if str(r[0]) in seen]


def _avg(values):
    vals = [float(v) for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def _table_exists(conn, name):
    """Check if a table exists (works for both SQLite and PostgreSQL)."""
    return table_exists(conn, name)


# ---------------------------------------------------------------------------
# GET /api/executive/migration-summary
# ---------------------------------------------------------------------------
@executive_api.route("/migration-summary", methods=["GET"])
def migration_summary():
    """High-level migration KPIs for executive dashboard, over the reader's own records."""
    conn = None
    try:
        conn = _get_db()
        result = {
            "total_assessments": 0,
            "total_plans": 0,
            "active_plans": 0,
            "completed_plans": 0,
            "total_tasks": 0,
            "completed_tasks": 0,
            "completion_pct": 0.0,
            "avg_risk_score": 0.0,
            "avg_timeline_weeks": 0.0,
            "total_estimated_hours": 0,
            "total_actual_hours": 0,
            "ato_high_critical": 0,
            "strategy_distribution": {},
            "plans_by_status": {},
            "monthly_trend": [],
        }

        # Assessments
        if _table_exists(conn, "migration_assessments"):
            rows = _rows(conn, "SELECT id, risk_score, ato_impact, recommended_strategy FROM migration_assessments",
                         "assessment")
            result["total_assessments"] = len(rows)
            avg = _avg(r[1] for r in rows)
            result["avg_risk_score"] = round(avg, 2) if avg else 0.0
            result["ato_high_critical"] = sum(1 for r in rows if r[2] in ("high", "critical"))
            for r in rows:
                if r[3] is not None:
                    result["strategy_distribution"][r[3]] = result["strategy_distribution"].get(r[3], 0) + 1

        # Plans
        plans_seen = set()
        if _table_exists(conn, "migration_plans"):
            rows = _rows(conn, "SELECT id, status, estimated_hours, actual_hours, created_at FROM migration_plans",
                         "plan")
            plans_seen = {str(r[0]) for r in rows}
            result["total_plans"] = len(rows)
            for r in rows:
                result["plans_by_status"][r[1]] = result["plans_by_status"].get(r[1], 0) + 1
            result["active_plans"] = result["plans_by_status"].get("in_progress", 0)
            result["completed_plans"] = result["plans_by_status"].get("completed", 0)
            result["total_estimated_hours"] = int(sum(float(r[2] or 0) for r in rows))
            result["total_actual_hours"] = int(sum(float(r[3] or 0) for r in rows))
            try:
                weeks = conn.execute("SELECT id, timeline_weeks FROM migration_plans").fetchall()
                avg = _avg(w[1] for w in weeks if str(w[0]) in plans_seen)
                result["avg_timeline_weeks"] = round(avg, 1) if avg else 0.0
            except Exception:  # noqa: BLE001 — a schema with no timeline_weeks on plans: none to average
                conn.rollback()
            months: dict = {}
            for r in rows:
                if r[4]:
                    m = str(r[4])[:7]
                    months[m] = months.get(m, 0) + 1
            result["monthly_trend"] = [{"month": m, "plans": n} for m, n in sorted(months.items(), reverse=True)[:12]]

        # Tasks (a task is its plan's)
        if _table_exists(conn, "migration_tasks"):
            tasks = [r for r in conn.execute("SELECT plan_id, status FROM migration_tasks").fetchall()
                     if str(r[0]) in plans_seen]
            result["total_tasks"] = len(tasks)
            result["completed_tasks"] = sum(1 for r in tasks if r[1] == "completed")
            if result["total_tasks"] > 0:
                result["completion_pct"] = round(
                    result["completed_tasks"] / result["total_tasks"] * 100, 1
                )

        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        if conn:
            conn.close()


# ---------------------------------------------------------------------------
# GET /api/executive/migration-trend
# ---------------------------------------------------------------------------
@executive_api.route("/migration-trend", methods=["GET"])
def migration_trend():
    """Time-series trend of migration progress, over the reader's own plans."""
    conn = None
    try:
        conn = _get_db()
        result = {"snapshots": [], "plans": []}

        plans = []
        if _table_exists(conn, "migration_plans"):
            plans = _rows(conn, "SELECT id, plan_name, status, total_tasks, completed_tasks, target_date, "
                                "completion_date, created_at FROM migration_plans", "plan")
            plans.sort(key=lambda r: str(r[7] or ""), reverse=True)
        plans_seen = {str(r[0]) for r in plans}

        if _table_exists(conn, "migration_progress"):
            days: dict = {}
            for r in conn.execute(
                "SELECT plan_id, created_at, tasks_completed, tasks_total, components_migrated, apis_migrated, "
                "tables_migrated FROM migration_progress WHERE created_at IS NOT NULL"
            ).fetchall():
                if str(r[0]) not in plans_seen:
                    continue
                d = days.setdefault((r[0], str(r[1])[:10]), {"pct": [], "comps": 0, "apis": 0, "tables": 0})
                if r[3]:
                    d["pct"].append((r[2] or 0) * 100.0 / r[3])
                d["comps"] += r[4] or 0
                d["apis"] += r[5] or 0
                d["tables"] += r[6] or 0
            ordered = sorted(days.items(), key=lambda kv: kv[0][1], reverse=True)[:90]
            result["snapshots"] = [
                {
                    "plan_id": plan_id,
                    "day": day,
                    "completion_pct": round(_avg(d["pct"]) or 0, 1),
                    "components_migrated": d["comps"],
                    "apis_migrated": d["apis"],
                    "tables_migrated": d["tables"],
                }
                for (plan_id, day), d in ordered
            ]

        result["plans"] = [
            {
                "id": r[0],
                "name": r[1],
                "status": r[2],
                "total_tasks": r[3] or 0,
                "completed_tasks": r[4] or 0,
                "target_date": r[5],
                "completion_date": r[6],
            }
            for r in plans[:20]
        ]

        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        if conn:
            conn.close()


# ---------------------------------------------------------------------------
# GET /api/executive/strategy-summary
# ---------------------------------------------------------------------------
@executive_api.route("/strategy-summary", methods=["GET"])
def strategy_summary():
    """7R strategy breakdown with cost and risk averages, over the reader's own assessments."""
    conn = None
    try:
        conn = _get_db()
        result = {"strategies": [], "total_assessed": 0}

        if _table_exists(conn, "migration_assessments"):
            rows = _rows(conn, "SELECT id, recommended_strategy, cost_estimate_hours, risk_score, timeline_weeks "
                               "FROM migration_assessments WHERE recommended_strategy IS NOT NULL", "assessment")
            by: dict = {}
            for r in rows:
                by.setdefault(r[1], []).append(r)
            result["strategies"] = sorted((
                {
                    "strategy": k,
                    "count": len(v),
                    "avg_cost_hours": round(_avg(x[2] for x in v) or 0, 0),
                    "avg_risk": round(_avg(x[3] for x in v) or 0, 2),
                    "avg_weeks": round(_avg(x[4] for x in v) or 0, 1),
                }
                for k, v in by.items()), key=lambda x: (-x["count"], str(x["strategy"])))
            result["total_assessed"] = sum(s["count"] for s in result["strategies"])

        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        if conn:
            conn.close()
