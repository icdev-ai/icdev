#!/usr/bin/env python3
# CUI // SP-CTI
"""Genesis cATO Monitor Reflex — 6-hour continuous compliance monitoring.

Discovers all compliance/* IQE seed queries, runs them via importlib-loaded
parser/executor, and calls poam_generator for any new violations.

Also sweeps cATO evidence freshness and AI reassessment deadlines on the same
cadence (aia-mon-03): ``expire_old_evidence`` + ``check_evidence_freshness`` for
every project holding ``cato_evidence``, and ``check_overdue`` for every project
with an ``ai_reassessment_schedule``. Before this nothing scheduled recomputed
the stored ``is_fresh``/``status`` flags, so evidence never re-collected kept
counting as current past its expiry. Riding this reflex (already dispatched from
``REFLEX_NAMES``) is what makes it run -- a ``reflex_registry`` entry alone
schedules nothing.

AI drift and eval regression ride the same cadence (aia-mon-02), behind two flags
read from this reflex's ``args/genesis_config.yaml`` block (both off when absent):
``ai_drift_sweep`` runs ``model_monitor.detect_drift`` over every (model, function)
pair and files each new drift as CA-7 ``cato_evidence``; ``ai_eval_regression``
re-measures every use case with an ``args/ai_mission_metrics`` spec whose evidence is
older than ``ai_eval_stale_ratio`` of its window, skipping (with the reason) when no
LLM is reachable. The work lives in ``tools.compliance.ai_continuous_monitoring``.
And, after that sweep, notifies each AI use case's named owner of a mission-metric
breach, stale evidence, model drift or a forecast threshold crossing
(aia-act-03, ``tools.compliance.ai_owner_notifications.sweep``; flag
``owner_notifications``) -- after the freshness sweep so expiries it just recorded
are seen in the same cycle.

Scanner-tier only (zero Claude tokens by default).  Air-gap safe.
LLM anomaly assessment is opt-in via aiify_config.yaml
(cato_monitor.llm_anomaly_detection.enabled) — aiify-rm-ff651-phase-5259.
"""
IMPLEMENTATION_STATUS = "full"

import importlib
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(BASE_DIR))

_IQE_DIR = BASE_DIR / "context" / "iqe" / "queries" / "compliance"
_CONFIG_PATH = BASE_DIR / "args" / "aiify_config.yaml"

# ---------------------------------------------------------------------------
# Config — cato_monitor section from args/aiify_config.yaml
# ---------------------------------------------------------------------------
_FALLBACK_CATO_CFG: Dict[str, Any] = {
    "violation_threshold": 1,
    "llm_anomaly_detection": {
        "enabled": False,
        "model": "claude-haiku-4-5-20251001",
        "max_tokens": 256,
    },
}


def _load_cato_config() -> Dict[str, Any]:
    try:
        import yaml
        with open(_CONFIG_PATH, "r", encoding="utf-8") as fh:
            cfg = yaml.safe_load(fh)
        if isinstance(cfg, dict) and "cato_monitor" in cfg:
            return cfg["cato_monitor"]
    except Exception:
        pass
    return dict(_FALLBACK_CATO_CFG)


_cato_cfg: Dict[str, Any] = _load_cato_config()
_VIOLATION_THRESHOLD: int = int(_cato_cfg.get("violation_threshold", 1))
_llm_cfg: Dict[str, Any] = _cato_cfg.get("llm_anomaly_detection", {})
_LLM_ENABLED: bool = bool(_llm_cfg.get("enabled", False))
_LLM_MODEL: str = str(_llm_cfg.get("model", "claude-haiku-4-5-20251001"))
_LLM_MAX_TOKENS: int = int(_llm_cfg.get("max_tokens", 256))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _collect_iqe_files() -> List[Path]:
    """Return all .iqe files under context/iqe/queries/compliance/."""
    if not _IQE_DIR.exists():
        return []
    return sorted(_IQE_DIR.rglob("*.iqe"))


def _run_iqe_query(query_file: Path, conn: Any) -> Dict[str, Any]:
    """Parse and execute one IQE file against the real compliance tables.

    The seed queries reference the ``compliance.*`` collections
    (``compliance.controls`` / ``.snapshots`` / ``.violations``). Those are
    registered on the module-level *default* Executor by
    ``tools.iqe.adapters.compliance`` and resolve to the real tables:
    ``project_controls`` LEFT JOIN ``compliance_controls`` (controls),
    ``pi_compliance_tracking`` (snapshots), and ``poam_items`` (violations).

    A previous version instantiated a *fresh* ``Executor()`` whose registry was
    empty and never imported the adapter, so every ``compliance.X`` fell through
    to the executor's bare-table fallback — which strips the namespace and runs
    ``SELECT * FROM controls`` (etc.), a relation that does not exist. That was
    the pre-existing "missing controls table" failure (bdt-mon-1). Using the
    default Executor (via ``execute_query``) with the adapter imported repoints
    the queries at the real tables; an empty table is a healthy 0-row no-op.

    Returns {name, rows, error}; a genuine execution failure is surfaced
    explicitly in ``error`` — never a silent success.
    """
    name = f"{query_file.parent.name}/{query_file.stem}"
    try:
        parser = importlib.import_module("tools.iqe.parser")
        executor_mod = importlib.import_module("tools.iqe.executor")
        # Registers compliance.* collections on the module-level default Executor.
        importlib.import_module("tools.iqe.adapters.compliance")
        text = query_file.read_text(encoding="utf-8")
        ast = parser.parse(text)
        rows = executor_mod.execute_query(ast, conn)
        return {"name": name, "rows": rows, "error": None}
    except Exception as exc:
        # On PostgreSQL a failed statement aborts the surrounding transaction, so
        # every subsequent seed query in this cycle would otherwise fail with
        # "current transaction is aborted". Roll back to de-poison the shared
        # connection (mirrors cato_twin._pull_framework_controls). The error is
        # reported explicitly in the returned dict, not swallowed.
        try:
            conn.rollback()
        except Exception:
            pass
        return {"name": name, "rows": [], "error": str(exc)}


def _call_poam_generator(project_id: str) -> Dict[str, Any]:
    """Invoke poam_generator.generate_poam(). Returns {success, path, error}."""
    try:
        gen = importlib.import_module("tools.compliance.poam_generator")
        path = gen.generate_poam(project_id)
        return {"success": True, "path": str(path)}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


def _llm_assess_anomaly(
    total_violations: int,
    scanned: int,
    query_results: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """LLM anomaly assessment for violation pattern (opt-in only).

    Returns {anomaly_score, anomaly_label, rationale}.
    anomaly_score 0.0 = nominal, 1.0 = severe anomaly.
    """
    try:
        from tools.llm.router import LLMRouter
        from tools.llm.provider import LLMRequest

        violation_summary = "\n".join(
            f"- {r['name']}: {len(r['rows'])} violation(s)"
            + (f" [ERR: {r['error']}]" if r["error"] else "")
            for r in query_results
        )
        prompt = (
            f"cATO compliance scan results: {total_violations} total violation(s) "
            f"across {scanned} IQE queries.\n\nPer-query breakdown:\n{violation_summary}\n\n"
            "Assess whether this pattern is anomalous. Return JSON only:\n"
            '{"anomaly_score": <0.0-1.0>, '
            '"anomaly_label": "nominal|elevated|anomalous|critical", '
            '"rationale": "<one sentence>"}'
        )
        req = LLMRequest(
            system_prompt=(
                "You are a compliance anomaly detector. "
                "Evaluate cATO scan results and classify the violation pattern. "
                "Return ONLY the JSON object requested."
            ),
            messages=[{"role": "user", "content": prompt}],
            model=_LLM_MODEL,
            max_tokens=_LLM_MAX_TOKENS,
            temperature=0.0,
            skip_injection_scan=True,
            classification="CUI",
        )
        resp = LLMRouter().invoke("anomaly_detection", req)
        if resp and resp.content:
            import json as _json
            raw = resp.content.strip()
            if raw.startswith("```"):
                raw = raw.split("```")[1].lstrip("json").strip()
            data = _json.loads(raw)
            return {
                "anomaly_score": float(data.get("anomaly_score", 0.0)),
                "anomaly_label": str(data.get("anomaly_label", "unknown")),
                "rationale": str(data.get("rationale", "")),
            }
    except Exception as exc:
        return {"anomaly_score": 0.0, "anomaly_label": "unknown", "rationale": f"LLM error: {exc}"}
    return {"anomaly_score": 0.0, "anomaly_label": "unknown", "rationale": "no response"}


def _distinct_projects(conn: Any, table: str) -> List[str]:
    """Project ids present in ``table``; an absent table is an empty list."""
    try:
        rows = conn.execute(f"SELECT DISTINCT project_id FROM {table}").fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return []
    return sorted({(r["project_id"] if hasattr(r, "keys") else r[0]) for r in rows if r})


def _ai_monitoring(config: Dict[str, Any]) -> Dict[str, Any]:
    """aia-mon-02: drift sweep + eval regression, each only when its flag is on."""
    out: Dict[str, Any] = {}
    try:
        acm = importlib.import_module("tools.compliance.ai_continuous_monitoring")
    except Exception as exc:
        return {"errors": [{"stage": "import", "error": str(exc)}]}
    db_path = config.get("db_path")
    drift = regression = None
    if config.get("ai_drift_sweep", False):
        drift = acm.drift_sweep(db_path, window_days=int(config.get("ai_drift_window_days", 7)),
                                baseline_days=int(config.get("ai_drift_baseline_days", 30)))
        out["drift"] = drift
    if config.get("ai_eval_regression", False):
        max_uc = config.get("ai_eval_max_use_cases")
        regression = acm.eval_regression(
            db_path, stale_ratio=float(config.get("ai_eval_stale_ratio", acm.DEFAULT_STALE_RATIO)),
            max_use_cases=int(max_uc) if max_uc is not None else None)
        out["eval_regression"] = regression
    if out:
        out["summary"] = acm.summarize(drift, regression)
    return out


def _freshness_sweep(db_path: Optional[str] = None) -> Dict[str, Any]:
    """Recompute evidence freshness/expiry and AI reassessment overdue counts.

    Every per-project failure is recorded in ``errors`` -- never swallowed into
    a zero that reads as "nothing expired".
    """
    out: Dict[str, Any] = {
        "projects_swept": 0,
        "expired": 0,
        "newly_expired": 0,
        "stale": 0,
        "current": 0,
        "overdue_reassessments": 0,
        "reassessment_projects": 0,
        "errors": [],
    }
    try:
        cm = importlib.import_module("tools.compliance.cato_monitor")
        ars = importlib.import_module("tools.compliance.ai_reassessment_scheduler")
        conn = cm._get_connection(db_path)
    except Exception as exc:
        out["errors"].append({"stage": "connect", "error": str(exc)})
        return out
    try:
        evidence_projects = _distinct_projects(conn, "cato_evidence")
        reassess_projects = _distinct_projects(conn, "ai_reassessment_schedule")
    finally:
        try:
            conn.close()
        except Exception:
            pass

    for pid in evidence_projects:
        try:
            exp = cm.expire_old_evidence(pid, db_path=db_path)
            fresh = cm.check_evidence_freshness(pid, db_path=db_path)
            out["projects_swept"] += 1
            # check_evidence_freshness re-derives every row, so its tally is the
            # post-sweep truth; expire_old_evidence's count is the transitions.
            out["expired"] += int(fresh.get("expired", 0))
            out["stale"] += int(fresh.get("stale", 0))
            out["current"] += int(fresh.get("current", 0))
            out["newly_expired"] += int(exp.get("expired_count", 0))
        except Exception as exc:
            out["errors"].append({"stage": "freshness", "project_id": pid, "error": str(exc)})

    for pid in reassess_projects:
        try:
            kwargs = {"db_path": Path(db_path)} if db_path else {}
            res = ars.check_overdue(pid, **kwargs)
            out["reassessment_projects"] += 1
            out["overdue_reassessments"] += int(res.get("total_overdue", 0))
        except Exception as exc:
            out["errors"].append({"stage": "overdue", "project_id": pid, "error": str(exc)})

    return out


def _owner_notification_sweep(config: Dict[str, Any]) -> Dict[str, Any]:
    """Run the AI owner-notification sweep (aia-act-03); a failure is reported, not raised."""
    try:
        aon = importlib.import_module("tools.compliance.ai_owner_notifications")
        res = aon.sweep(
            db_path=config.get("db_path"),
            reminder_days=int(config.get("owner_notification_reminder_days", aon.DEFAULT_REMINDER_DAYS)),
        )
    except Exception as exc:
        return {"sent": 0, "suppressed": 0, "cleared": 0, "errors": [{"stage": "sweep", "error": str(exc)}]}
    return {"use_cases": res["use_cases"], "unowned": res["unowned"], "sent": len(res["sent"]),
            "suppressed": len(res["suppressed"]), "cleared": len(res["cleared"]), "errors": res["errors"]}


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run(config: Dict[str, Any], trust: Any) -> Dict[str, Any]:
    """Execute the cATO Monitor Reflex.

    Returns {success, scanned, violations, poam_created, metric_value, details}.
    config keys:
      project_id         — project slug (default: "sparkpilot")
      violation_threshold — override the yaml-configured threshold for this run
    """
    project_id = config.get("project_id", "sparkpilot")
    freshness: Optional[Dict[str, Any]] = None
    if config.get("freshness_sweep", True):
        freshness = _freshness_sweep(config.get("db_path"))
    ai_monitoring = _ai_monitoring(config)
    violation_threshold = int(config.get("violation_threshold", _VIOLATION_THRESHOLD))
    iqe_files = _collect_iqe_files()

    try:
        from tools.db.storage import get_connection
        conn = get_connection()
    except Exception as exc:
        return {
            "success": False,
            "scanned": 0,
            "violations": 0,
            "poam_created": 0,
            "metric_value": 0.0,
            "error": f"DB connection failed: {exc}",
        }

    query_results: List[Dict[str, Any]] = []
    total_violations = 0
    try:
        for qf in iqe_files:
            result = _run_iqe_query(qf, conn)
            query_results.append(result)
            total_violations += len(result["rows"])
    finally:
        try:
            conn.close()
        except Exception:
            pass

    # aia-act-03: after the freshness sweep (expiries it just recorded are seen this
    # cycle) and after the IQE half has released its connection.
    owner_notices: Optional[Dict[str, Any]] = None
    if config.get("owner_notifications", True):
        owner_notices = _owner_notification_sweep(config)

    # POAM generation triggered when violations meet or exceed the configurable threshold
    poam_created = 0
    poam_detail: Dict[str, Any] = {}
    if total_violations >= violation_threshold:
        poam_detail = _call_poam_generator(project_id)
        if poam_detail.get("success"):
            poam_created = 1

    # Optional LLM anomaly assessment (zero Claude tokens when disabled)
    anomaly: Optional[Dict[str, Any]] = None
    if _LLM_ENABLED and total_violations > 0:
        anomaly = _llm_assess_anomaly(total_violations, len(iqe_files), query_results)

    detail_block: Dict[str, Any] = {
        "project_id": project_id,
        "violation_threshold": violation_threshold,
        "queries_run": len(iqe_files),
        "queries_failed": sum(1 for r in query_results if r["error"]),
        "query_results": [
            {
                "name": r["name"],
                "violations": len(r["rows"]),
                "error": r["error"],
            }
            for r in query_results
        ],
        "poam": poam_detail,
        "timestamp": _utcnow_iso(),
    }
    if anomaly is not None:
        detail_block["anomaly"] = anomaly
    if freshness is not None:
        detail_block["evidence_freshness"] = freshness
    if ai_monitoring:
        detail_block["ai_monitoring"] = ai_monitoring
    if owner_notices is not None:
        detail_block["owner_notifications"] = owner_notices

    return {
        "success": True,
        "scanned": len(iqe_files),
        "violations": total_violations,
        "poam_created": poam_created,
        "metric_value": float(total_violations),
        "details": detail_block,
    }
