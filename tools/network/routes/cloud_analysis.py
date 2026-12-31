# CUI // SP-CTI
"""Network Design Canvas -- cloud analysis (ndx-fix-10).

Restored from a4ff94cef: these routes were dropped from blueprint.py between
2026-03-31 and 2026-04-02 while the pages kept calling them.
"""
from __future__ import annotations

import json

from flask import jsonify, render_template, request

from tools.network.bandwidth_sim import (
    generate_report_html,
    run_bandwidth_sim,
)
from tools.network.blueprint_helpers import (
    _audit,
    _row_to_dict,
    logger,
    nc_login_required,
)
from tools.network.cloud_architecture import (
    analyze_cloud_topology,
    compare_egress_costs,
    detect_antipatterns,
    detect_connectivity_pattern,
    estimate_interconnect_monthly_cost,
    get_all_equivalents,
    get_csp_equivalent,
    get_equivalence_matrix,
    score_hybrid_resiliency,
)
from tools.network.constants import (
    BGP_CONSTANTS,
    CLOUD_ARCHITECTURE_PATTERNS,
    CLOUD_EGRESS_PRICING,
    CLOUD_NETWORKING_ANTIPATTERNS,
    CLOUD_OBJECTS_EXTENDED,
    FAILOVER_TIMERS,
    HYBRID_CONNECTIVITY_PATTERNS,
    RESILIENCY_TIERS,
    VPN_BANDWIDTH_SPECS,
    WA_HYBRID_RISK_LEVELS,
)
from tools.network.db.init_db import (
    get_connection,
)


def register_cloud_analysis_routes(bp):
    """Register the cloud analysis routes on the NDC blueprint."""

    @bp.route("/bandwidth-sim")
    @nc_login_required
    def nc_bandwidth_sim_page():
        """Bandwidth capacity planning simulation dashboard."""
        conn = get_connection()
        topos = conn.execute(
            "SELECT id, name FROM topologies ORDER BY updated_at DESC LIMIT 50"
        ).fetchall()
        recent = conn.execute(
            "SELECT s.id, s.topology_name, s.overall_health, s.bottleneck_count, "
            "s.warning_count, s.total_links, s.avg_util_pct, s.ran_at "
            "FROM nc_bw_simulations s ORDER BY s.ran_at DESC LIMIT 10"
        ).fetchall()
        conn.close()
        return render_template(
            "network/bandwidth_sim.html",
            topologies=[_row_to_dict(t) for t in topos],
            recent_sims=[_row_to_dict(r) for r in recent],
        )

    @bp.route("/api/topologies/<topo_id>/bandwidth-sim", methods=["POST"])
    @nc_login_required
    def nc_api_run_bandwidth_sim(topo_id):
        """Run bandwidth capacity planning simulation on a topology."""
        conn = get_connection()
        row = conn.execute(
            "SELECT id, name, graph_json FROM topologies WHERE id=%s", (topo_id,)
        ).fetchone()
        conn.close()
        if not row:
            return jsonify({"error": "Topology not found"}), 404
        try:
            graph = json.loads(row["graph_json"])
        except Exception:
            return jsonify({"error": "Invalid topology graph"}), 500

        params = request.get_json(force=True, silent=True) or {}
        try:
            result = run_bandwidth_sim(graph, params)
        except (TypeError, ValueError, AttributeError) as exc:
            logger.warning("bandwidth sim rejected its parameters: %s", exc)
            return jsonify({"error": "invalid simulation parameters"}), 400

        # Persist simulation result
        sim_id = result["sim_id"]
        summary = result.get("summary", {})
        try:
            with get_connection() as c:
                c.execute(
                    "INSERT INTO nc_bw_simulations "
                    "(id, topology_id, topology_name, params_json, result_json, "
                    " overall_health, bottleneck_count, warning_count, "
                    " total_links, avg_util_pct, ran_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        sim_id, topo_id, row["name"],
                        json.dumps(params), json.dumps(result),
                        summary.get("overall_health", "ok"),
                        summary.get("bottleneck_count", 0),
                        summary.get("warning_count", 0),
                        summary.get("total_links", 0),
                        summary.get("avg_utilization_pct", 0),
                        result["ran_at"],
                    ),
                )
        except Exception as exc:
            logger.warning("Failed to persist bw sim: %s", exc)

        _audit("bw_sim_run", "topology", topo_id,
               f"health={summary.get('overall_health')} bottlenecks={summary.get('bottleneck_count')}")
        return jsonify(result)

    @bp.route("/api/bandwidth-sim/<sim_id>", methods=["GET"])
    @nc_login_required
    def nc_api_get_bandwidth_sim(sim_id):
        """Return a stored bandwidth simulation result."""
        conn = get_connection()
        row = conn.execute(
            "SELECT result_json FROM nc_bw_simulations WHERE id=%s", (sim_id,)
        ).fetchone()
        conn.close()
        if not row:
            return jsonify({"error": "Simulation not found"}), 404
        try:
            return jsonify(json.loads(row["result_json"]))
        except Exception:
            return jsonify({"error": "Corrupt simulation data"}), 500

    @bp.route("/api/bandwidth-sim/<sim_id>/report", methods=["GET"])
    @nc_login_required
    def nc_api_bandwidth_sim_report(sim_id):
        """Return an exportable HTML capacity planning report."""
        conn = get_connection()
        row = conn.execute(
            "SELECT result_json, topology_name FROM nc_bw_simulations WHERE id=%s",
            (sim_id,),
        ).fetchone()
        conn.close()
        if not row:
            return jsonify({"error": "Simulation not found"}), 404
        try:
            result = json.loads(row["result_json"])
        except Exception:
            return jsonify({"error": "Corrupt simulation data"}), 500
        html = generate_report_html(result, topology_name=row["topology_name"] or "Topology")
        from flask import Response
        return Response(
            html,
            mimetype="text/html",
            headers={
                "Content-Disposition": f"attachment; filename=bw_capacity_report_{sim_id[:8]}.html"
            },
        )

    @bp.route("/api/topologies/<topo_id>/bandwidth-sim/history", methods=["GET"])
    @nc_login_required
    def nc_api_bandwidth_sim_history(topo_id):
        """Return simulation history for a topology."""
        limit = max(1, min(request.args.get("limit", 20, type=int), 100))
        conn = get_connection()
        rows = conn.execute(
            "SELECT id, overall_health, bottleneck_count, warning_count, "
            "total_links, avg_util_pct, ran_at "
            "FROM nc_bw_simulations WHERE topology_id=%s ORDER BY ran_at DESC LIMIT %s",
            (topo_id, limit),
        ).fetchall()
        conn.close()
        return jsonify([_row_to_dict(r) for r in rows])

    @bp.route("/api/cloud/objects-extended", methods=["GET"])
    @nc_login_required
    def api_cloud_objects_extended():
        """Return extended cloud networking objects (DX Gateway, PrivateLink, etc.)."""
        return jsonify(CLOUD_OBJECTS_EXTENDED)

    @bp.route("/api/cloud/equivalence", methods=["GET"])
    @nc_login_required
    def api_csp_equivalence_matrix():
        """Return full CSP service equivalence matrix."""
        return jsonify(get_equivalence_matrix())

    @bp.route("/api/cloud/equivalence/<service_key>", methods=["GET"])
    @nc_login_required
    def api_csp_equivalence_service(service_key):
        """Return equivalents for a specific service across all CSPs."""
        return jsonify(get_all_equivalents(service_key))

    @bp.route("/api/cloud/equivalence/<service_key>/<target_csp>", methods=["GET"])
    @nc_login_required
    def api_csp_equivalence_lookup(service_key, target_csp):
        """Look up equivalent service on a specific CSP."""
        return jsonify(get_csp_equivalent(service_key, target_csp))

    @bp.route("/api/cloud/resiliency-tiers", methods=["GET"])
    @nc_login_required
    def api_resiliency_tiers():
        """Return resiliency tier definitions."""
        return jsonify(RESILIENCY_TIERS)

    @bp.route("/api/cloud/connectivity-patterns", methods=["GET"])
    @nc_login_required
    def api_connectivity_patterns():
        """Return hybrid connectivity patterns catalog."""
        return jsonify(HYBRID_CONNECTIVITY_PATTERNS)

    @bp.route("/api/cloud/antipatterns", methods=["GET"])
    @nc_login_required
    def api_antipatterns_catalog():
        """Return cloud networking anti-patterns catalog."""
        return jsonify(CLOUD_NETWORKING_ANTIPATTERNS)

    @bp.route("/api/cloud/bgp-constants", methods=["GET"])
    @nc_login_required
    def api_bgp_constants():
        """Return BGP configuration constants (ASN, communities, timers)."""
        return jsonify(BGP_CONSTANTS)

    @bp.route("/api/cloud/failover-timers", methods=["GET"])
    @nc_login_required
    def api_failover_timers():
        """Return failover detection timer reference."""
        return jsonify(FAILOVER_TIMERS)

    @bp.route("/api/cloud/egress-pricing", methods=["GET"])
    @nc_login_required
    def api_egress_pricing():
        """Return cloud egress pricing model across all CSPs."""
        return jsonify(CLOUD_EGRESS_PRICING)

    @bp.route("/api/cloud/vpn-specs", methods=["GET"])
    @nc_login_required
    def api_vpn_specs():
        """Return VPN bandwidth specifications across all CSPs."""
        return jsonify(VPN_BANDWIDTH_SPECS)

    @bp.route("/api/cloud/architecture-patterns", methods=["GET"])
    @nc_login_required
    def api_architecture_patterns():
        """Return cloud architecture patterns (VGW, TGW hub, Cloud WAN, Landing Zone, etc.)."""
        return jsonify(CLOUD_ARCHITECTURE_PATTERNS)

    @bp.route("/api/cloud/wa-risk-levels", methods=["GET"])
    @nc_login_required
    def api_wa_risk_levels():
        """Return Well-Architected Hybrid Networking Lens risk level mappings."""
        return jsonify(WA_HYBRID_RISK_LEVELS)

    @bp.route("/api/cloud/egress-compare", methods=["POST"])
    @nc_login_required
    def api_egress_compare():
        """Compare egress costs across CSPs for a given volume."""
        data = request.get_json(silent=True) or {}
        try:
            monthly_gb = float(data.get("monthly_gb", 1000))
        except (TypeError, ValueError):
            return jsonify({"error": "monthly_gb must be a number"}), 400
        destination = data.get("destination", "internet")
        return jsonify(compare_egress_costs(monthly_gb, destination))

    @bp.route("/api/cloud/interconnect-cost", methods=["POST"])
    @nc_login_required
    def api_interconnect_cost():
        """Estimate monthly cost for dedicated interconnect."""
        data = request.get_json(silent=True) or {}
        csp = data.get("csp", "aws")
        try:
            speed = int(data.get("speed_gbps", 10))
            egress_gb = float(data.get("monthly_egress_gb", 0))
        except (TypeError, ValueError):
            return jsonify({"error": "speed_gbps and monthly_egress_gb must be numbers"}), 400
        return jsonify(estimate_interconnect_monthly_cost(csp, speed, egress_gb))

    @bp.route("/api/topologies/<topo_id>/cloud-analysis", methods=["POST"])
    @nc_login_required
    def api_cloud_analysis(topo_id):
        """Run comprehensive cloud architecture analysis on a topology."""
        with get_connection() as conn:
            row = conn.execute(
                "SELECT graph_json FROM topologies WHERE id=%s", (topo_id,)
            ).fetchone()
        if not row:
            return jsonify({"error": "Topology not found"}), 404
        graph = json.loads(row[0] or "{}")
        nodes = graph.get("nodes", [])
        edges = graph.get("edges", [])
        result = analyze_cloud_topology(nodes, edges)
        result["topology_id"] = topo_id
        _audit("cloud_analysis", "topology", topo_id, json.dumps({
            "score": result["cloud_health_score"],
            "rating": result["cloud_health_rating"],
        }))
        return jsonify(result)

    @bp.route("/api/topologies/<topo_id>/resiliency", methods=["POST"])
    @nc_login_required
    def api_resiliency_score(topo_id):
        """Score hybrid resiliency tier for a topology."""
        with get_connection() as conn:
            row = conn.execute(
                "SELECT graph_json FROM topologies WHERE id=%s", (topo_id,)
            ).fetchone()
        if not row:
            return jsonify({"error": "Topology not found"}), 404
        graph = json.loads(row[0] or "{}")
        nodes = graph.get("nodes", [])
        edges = graph.get("edges", [])
        return jsonify(score_hybrid_resiliency(nodes, edges))

    @bp.route("/api/topologies/<topo_id>/connectivity-patterns", methods=["POST"])
    @nc_login_required
    def api_detect_patterns(topo_id):
        """Detect hybrid connectivity patterns in a topology."""
        with get_connection() as conn:
            row = conn.execute(
                "SELECT graph_json FROM topologies WHERE id=%s", (topo_id,)
            ).fetchone()
        if not row:
            return jsonify({"error": "Topology not found"}), 404
        graph = json.loads(row[0] or "{}")
        nodes = graph.get("nodes", [])
        edges = graph.get("edges", [])
        return jsonify(detect_connectivity_pattern(nodes, edges))

    @bp.route("/api/topologies/<topo_id>/antipatterns", methods=["POST"])
    @nc_login_required
    def api_detect_antipatterns(topo_id):
        """Detect cloud networking anti-patterns in a topology."""
        with get_connection() as conn:
            row = conn.execute(
                "SELECT graph_json FROM topologies WHERE id=%s", (topo_id,)
            ).fetchone()
        if not row:
            return jsonify({"error": "Topology not found"}), 404
        graph = json.loads(row[0] or "{}")
        nodes = graph.get("nodes", [])
        edges = graph.get("edges", [])
        return jsonify(detect_antipatterns(nodes, edges))
