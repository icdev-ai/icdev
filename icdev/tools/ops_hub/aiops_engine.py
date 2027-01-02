# CUI // SP-CTI
"""OHC — AIOps Engine.

Delegates to Phase 70 tools/sre/* and tools/agent/topology.
Surfaces a unified API for /ops/slos, /ops/incidents, /ops/runbooks,
/ops/topology, and /ops/self-healing.
"""

from __future__ import annotations

from typing import Any


# ── SLOs ──────────────────────────────────────────────────────────────────────

# sre_slos.status -> the words the /ops/slos page counts and colours.
_SLO_STATUS = {"healthy": "met", "warning": "at_risk", "critical": "breached", "exhausted": "breached"}


def get_slo_dashboard() -> dict:
    """Return SLO dashboard — all SLOs with current status and burn rate."""
    try:
        from tools.sre.slo_manager import get_slo_dashboard as list_slos
        slos = list_slos()
    except Exception as exc:
        return {"error": str(exc), "available": False, "slos": []}
    for slo in slos:
        slo["service"] = slo.get("service_name")
        # A SLO nobody has measured is not a met one.
        slo["status"] = ("unmeasured" if slo.get("current_value") is None
                         else _SLO_STATUS.get(slo.get("status"), slo.get("status")))
    return {"slos": slos, "available": True}


def get_slo_details(slo_id: str) -> dict:
    """Return a single SLO."""
    for slo in get_slo_dashboard()["slos"]:
        if slo.get("id") == slo_id:
            return slo
    return {"error": f"SLO not found: {slo_id}"}


def define_slo(service: str, slo_type: str, target: float,
               window_days: int = 30, classification: str = "CUI") -> dict:
    """Create a Service-Level Objective (named after its type)."""
    try:
        from tools.sre.slo_manager import create_slo
        return create_slo(service, slo_type, slo_type, target, window_days)
    except Exception as exc:
        return {"error": str(exc)}


# ── Incidents ─────────────────────────────────────────────────────────────────

# sre_incidents.status -> the page's open / investigating buckets.
_INCIDENT_STATUS = {"detected": "open", "triaging": "investigating", "mitigating": "investigating",
                    "postmortem": "resolved", "closed": "resolved"}


def get_incidents(status: str = "", limit: int = 20) -> list[dict]:
    """Return incidents, optionally filtered by status."""
    try:
        from tools.sre.incident_commander import list_incidents
        incidents = list_incidents(status_filter=status or None)[:limit]
    except Exception as exc:
        return [{"error": str(exc)}]
    for inc in incidents:
        inc["incident_id"] = inc.get("id")
        inc["service"] = inc.get("service_name")
        inc["status"] = _INCIDENT_STATUS.get(inc.get("status"), inc.get("status"))
    return incidents


def get_incident_dashboard() -> dict:
    """Return incident summary — open count and MTTR by severity."""
    try:
        from tools.sre.incident_commander import get_mttr_stats, list_incidents
        return {
            "open_count": len(list_incidents(status_filter="open")),
            "mttr": get_mttr_stats()["mttr_by_severity"],
            "available": True,
        }
    except Exception as exc:
        return {"error": str(exc), "available": False}


def create_incident(title: str, severity: str, description: str = "",
                    classification: str = "CUI", service: str = "unspecified") -> dict:
    """Open a new incident."""
    try:
        from tools.sre.incident_commander import create_incident as open_incident
        return open_incident(title, severity, service)
    except Exception as exc:
        return {"error": str(exc)}


# ── Runbooks ──────────────────────────────────────────────────────────────────

def get_runbooks(limit: int = 50) -> list[dict]:
    """Return all registered runbooks."""
    try:
        from tools.sre.runbook_executor import list_runbooks
        runbooks = list_runbooks()[:limit]
    except Exception as exc:
        return [{"error": str(exc)}]
    for rb in runbooks:
        rb["auto_executable"] = bool(rb.get("auto_execute"))
    return runbooks


def get_runbook_executions(runbook_id: str = "", limit: int = 20) -> list[dict]:
    """Return runbook execution history."""
    try:
        from tools.sre.runbook_executor import get_execution_history
        executions = get_execution_history(limit=limit)
    except Exception as exc:
        return [{"error": str(exc)}]
    for ex in executions:
        ex["executed_at"] = ex.get("created_at")
    return [e for e in executions if not runbook_id or e.get("runbook_id") == runbook_id]


# ── Agent Topology ────────────────────────────────────────────────────────────

def get_topology() -> dict:
    """Return full agent dependency graph with SPOF analysis."""
    try:
        from tools.agent.topology import build_topology, find_single_points_of_failure
        graph = build_topology()
        spofs = find_single_points_of_failure(graph)
    except Exception as exc:
        return {"error": str(exc), "available": False, "graph": {}, "spofs": []}
    by_id = {n.get("id"): n for n in graph.get("nodes", [])}
    return {
        "graph": graph,
        "spofs": spofs,
        "topology": {**graph, "spof_nodes": [by_id.get(i, {"id": i}) for i in spofs]},
        "node_count": len(graph.get("nodes", [])),
        "edge_count": len(graph.get("edges", [])),
        "spof_count": len(spofs),
    }


def get_airgap_paths() -> dict:
    """Return air-gap-safe execution paths in the topology."""
    try:
        from tools.agent.topology import find_air_gap_paths
        return find_air_gap_paths()
    except Exception as exc:
        return {"error": str(exc)}


# ── Self-Healing ──────────────────────────────────────────────────────────────

# auto_resolution_log.resolution_status values (tools/monitor/auto_resolver.py)
_RESOLVED = ("completed", "pr_created")
_RESOLVED_SQL = "resolution_status IN ('completed', 'pr_created')"


def _outcome(row: dict) -> str:
    status = row.get("resolution_status")
    if status in _RESOLVED:
        return "auto_resolved"
    if status in ("suggested", "failed", "escalated"):
        return status
    return "pending"


def get_self_healing_log(limit: int = 30) -> list[dict]:
    """Return auto-resolution history from the self-healing subsystem."""
    try:
        from tools.db.storage import get_connection
        conn = get_connection()
        conn.set_security_context(None)  # rls-bypass: auto_resolution_log lacks tenant_id/classification
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM auto_resolution_log ORDER BY created_at DESC LIMIT %s", (limit,)
            ).fetchall()]
        finally:
            conn.close()
    except Exception:
        return []  # no log table yet
    for row in rows:
        row["outcome"] = _outcome(row)
        row["issue_type"] = row.get("alert_type")
    return rows


def get_self_healing_summary() -> dict:
    """Counts over the WHOLE log -- the listing above is only its newest rows.

    Every value is None when the log cannot be read: unmeasured is not zero.
    """
    keys = ("total_events", "auto_resolved", "suggested", "failed", "avg_confidence")
    try:
        from tools.db.storage import get_connection
        conn = get_connection()
        conn.set_security_context(None)  # rls-bypass: auto_resolution_log lacks tenant_id/classification
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS total_events, "
                f"SUM(CASE WHEN {_RESOLVED_SQL} THEN 1 ELSE 0 END) AS auto_resolved, "
                "SUM(CASE WHEN resolution_status = 'suggested' THEN 1 ELSE 0 END) AS suggested, "
                "SUM(CASE WHEN resolution_status = 'failed' THEN 1 ELSE 0 END) AS failed, "
                "AVG(confidence) AS avg_confidence FROM auto_resolution_log"
            ).fetchone()
        finally:
            conn.close()
    except Exception:
        return dict.fromkeys(keys)
    out = {k: row[k] for k in keys}
    for k in ("auto_resolved", "suggested", "failed"):
        out[k] = int(out[k] or 0)
    return out


def get_self_healing_stats() -> dict:
    """Return self-healing success rate and recent activity."""
    summary = get_self_healing_summary()
    finished = (summary["auto_resolved"] or 0) + (summary["failed"] or 0)
    return {
        "total_resolutions": summary["total_events"],
        "success_rate_pct": round(summary["auto_resolved"] / finished * 100, 1) if finished else None,
        "recent": get_self_healing_log(limit=5),
    }


# ── Prometheus Adapter (if available) ─────────────────────────────────────────

def get_prometheus_metrics(query: str, step: str = "5m") -> dict:
    """Query Prometheus for a metric expression."""
    try:
        from tools.ops_hub.adapter_registry import get_adapter
        adapter = get_adapter("prometheus")
        if adapter and adapter.available():
            metrics = adapter.get_metrics(query, step=step)
            return metrics.to_dict()
    except Exception:
        pass
    return {"error": "Prometheus adapter unavailable", "values": []}


# ── Unified Summary ───────────────────────────────────────────────────────────

def get_aiops_summary() -> dict[str, Any]:
    """Roll-up for /ops AIOps domain card."""
    slo_data = get_slo_dashboard()
    incident_data = get_incident_dashboard()
    topology_data = get_topology()
    healing_stats = get_self_healing_stats()

    # Count degraded SLOs
    degraded_slos = sum(
        1 for s in slo_data.get("slos", [])
        if s.get("status") == "breached"
    )
    open_incidents = incident_data.get("open_count", 0)
    spof_count = topology_data.get("spof_count", 0)

    status = "healthy"
    if degraded_slos > 0 or open_incidents > 0:
        status = "degraded"
    if open_incidents > 2 or spof_count > 3:
        status = "critical"

    return {
        "status": status,
        "degraded_slos": degraded_slos,
        "open_incidents": open_incidents,
        "spof_count": spof_count,
        "healing_success_rate": healing_stats.get("success_rate_pct"),
        "domain": "aiops",
    }
