# CUI // SP-CTI
"""Network Design Canvas -- design patterns (ndx-fix-13).

Restored from a4ff94cef: these routes were dropped from blueprint.py between
2026-03-31 and 2026-04-02 while the pages kept calling them.
"""
from __future__ import annotations

import json
import uuid as _uuid

from flask import jsonify, request

from tools.network.blueprint_helpers import (
    _audit,
    _now,
    _row_to_dict,
    logger,
    nc_login_required,
)
from tools.network.db.init_db import (
    get_connection,
)
from tools.network.routes._common import _ICDEV_ROOT
from tools.network.routes.crud import _signed_in_author


def register_design_patterns_routes(bp):
    """Register the design patterns routes on the NDC blueprint."""

    @bp.route("/api/design-rules/best-practices", methods=["GET"])
    @nc_login_required
    def nc_api_best_practices():
        import yaml

        path = _ICDEV_ROOT / "args" / "network_design_rules.yaml"
        try:
            with open(path, encoding="utf-8") as fh:
                rules = yaml.safe_load(fh) or {}
        except (OSError, yaml.YAMLError) as exc:
            logger.warning("network design rules unavailable: %s", exc)
            return jsonify({"error": "design rules unavailable"}), 503
        return jsonify(rules.get("best_practices", {}))

    @bp.route("/api/design-patterns", methods=["GET"])
    @nc_login_required
    def nc_api_list_design_patterns():
        category = request.args.get("category", "")
        conn = get_connection()
        if category:
            rows = conn.execute(
                "SELECT id, name, category, description, is_builtin, "
                "tags, created_by, created_at "
                "FROM nc_design_patterns WHERE category=%s "
                "ORDER BY is_builtin DESC, name", (category,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, name, category, description, is_builtin, "
                "tags, created_by, created_at "
                "FROM nc_design_patterns "
                "ORDER BY category, is_builtin DESC, name"
            ).fetchall()
        conn.close()
        patterns = []
        for r in rows:
            p = _row_to_dict(r)
            try:
                p["tags"] = json.loads(p.get("tags") or "[]")
            except Exception:
                p["tags"] = []
            patterns.append(p)
        return jsonify(patterns)

    @bp.route("/api/design-patterns/<pat_id>", methods=["GET"])
    @nc_login_required
    def nc_api_get_design_pattern(pat_id):
        conn = get_connection()
        row = conn.execute(
            "SELECT * FROM nc_design_patterns WHERE id=%s", (pat_id,)
        ).fetchone()
        conn.close()
        if not row:
            return jsonify({"error": "Not found"}), 404
        p = _row_to_dict(row)
        try:
            p["tags"] = json.loads(p.get("tags") or "[]")
            p["graph_json"] = json.loads(
                p.get("graph_json") or '{"nodes":[],"edges":[]}')
        except Exception:
            pass
        return jsonify(p)

    @bp.route("/api/design-patterns", methods=["POST"])
    @nc_login_required
    def nc_api_create_design_pattern():
        """Create a user-defined design pattern."""
        data = request.get_json(force=True, silent=True) or {}
        pid = str(_uuid.uuid4())
        conn = get_connection()
        graph = data.get("graph_json")
        if isinstance(graph, dict):
            graph = json.dumps(graph)
        elif not graph:
            graph = '{"nodes":[],"edges":[]}'
        tags = data.get("tags", [])
        if isinstance(tags, list):
            tags = json.dumps(tags)
        conn.execute(
            "INSERT INTO nc_design_patterns "
            "(id, name, category, description, graph_json, "
            " is_builtin, tags, created_by, created_at) "
            "VALUES (%s,%s,%s,%s,%s,0,%s,%s,%s)",
            (pid, data.get("name", "Custom Pattern"),
             data.get("category", "custom"),
             data.get("description", ""), graph, tags,
             _signed_in_author(), _now())
        )
        conn.commit()
        conn.close()
        _audit("CREATE", "design_pattern", pid,
               data.get("name", ""))
        return jsonify({"id": pid}), 201

    @bp.route("/api/design-patterns/<pat_id>", methods=["PUT"])
    @nc_login_required
    def nc_api_update_design_pattern(pat_id):
        data = request.get_json(force=True, silent=True) or {}
        conn = get_connection()
        row = conn.execute(
            "SELECT is_builtin FROM nc_design_patterns WHERE id=%s",
            (pat_id,)
        ).fetchone()
        if not row:
            conn.close()
            return jsonify({"error": "Not found"}), 404
        if row[0]:
            conn.close()
            return jsonify({"error": "Cannot change built-in pattern"}), 403
        allowed = ["name", "category", "description", "tags", "graph_json"]
        fields, values = [], []
        for k in allowed:
            if k in data:
                v = data[k]
                if k == "tags" and isinstance(v, list):
                    v = json.dumps(v)
                if k == "graph_json" and isinstance(v, dict):
                    v = json.dumps(v)
                fields.append(f"{k}=%s")
                values.append(v)
        if fields:
            values.append(pat_id)
            conn.execute(
                f"UPDATE nc_design_patterns "  # nosec B608
                f"SET {', '.join(fields)} WHERE id=%s", values
            )
            conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @bp.route("/api/design-patterns/<pat_id>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_design_pattern(pat_id):
        conn = get_connection()
        row = conn.execute(
            "SELECT is_builtin FROM nc_design_patterns WHERE id=%s",
            (pat_id,)
        ).fetchone()
        if row and row[0]:
            conn.close()
            return jsonify(
                {"error": "Cannot delete built-in pattern"}), 403
        conn.execute(
            "DELETE FROM nc_design_patterns WHERE id=%s", (pat_id,))
        conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @bp.route("/api/design-patterns/save-from-selection",
              methods=["POST"])
    @nc_login_required
    def nc_api_save_pattern_from_selection():
        """Save selected canvas nodes/edges as a user-defined pattern."""
        data = request.get_json(force=True, silent=True) or {}
        graph_json = data.get("graph_json")
        if not isinstance(graph_json, dict) or not graph_json.get("nodes"):
            return jsonify(
                {"error": "Select nodes on canvas first"}), 400
        pid = str(_uuid.uuid4())
        conn = get_connection()
        conn.execute(
            "INSERT INTO nc_design_patterns "
            "(id, name, category, description, graph_json, "
            " is_builtin, tags, created_by, created_at) "
            "VALUES (%s,%s,%s,%s,%s,0,%s,%s,%s)",
            (pid, data.get("name", "My Pattern"),
             data.get("category", "custom"),
             data.get("description", ""),
             json.dumps(graph_json),
             json.dumps(data.get("tags", [])),
             _signed_in_author(), _now())
        )
        conn.commit()
        conn.close()
        _audit("CREATE", "design_pattern", pid, "from selection")
        return jsonify({"id": pid}), 201

    @bp.route("/api/design-scorecard/<topo_id>", methods=["GET"])
    @nc_login_required
    def nc_api_design_scorecard(topo_id):
        """Analyze topology and return design completeness scorecard."""
        conn = get_connection()
        row = conn.execute(
            "SELECT graph_json FROM topologies WHERE id=%s", (topo_id,)
        ).fetchone()
        conn.close()
        if not row:
            return jsonify({"error": "Not found"}), 404
        try:
            graph = json.loads(row["graph_json"])
        except Exception:
            graph = {"nodes": [], "edges": []}

        nodes = graph.get("nodes", [])
        edges = graph.get("edges", [])
        types = [n.get("type", "") for n in nodes]
        type_set = set(types)

        # Build adjacency for analysis
        adj = {}
        for e in edges:
            adj.setdefault(e.get("source"), set()).add(e.get("target"))
            adj.setdefault(e.get("target"), set()).add(e.get("source"))

        checks = []

        def check(cat, name, passed, detail=""):
            checks.append({
                "category": cat, "name": name,
                "passed": passed, "detail": detail,
            })

        # ── Routing ───────────────────────────────────────────────────
        has_router = bool(type_set & {"router", "mpls-pe", "mpls-p"})
        check("routing", "At least one router present",
              has_router)
        has_routing_proto = any(
            n.get("config", {}).get("protocol") or
            any(e.get("protocol") in ("ospf", "bgp", "eigrp", "isis")
                for e in edges
                if e.get("source") == n.get("id") or
                e.get("target") == n.get("id"))
            for n in nodes if n.get("type") in ("router", "mpls-pe")
        ) if has_router else False
        check("routing", "Routing protocol configured",
              has_routing_proto,
              "OSPF/BGP/EIGRP on at least one router")

        # ── Redundancy ────────────────────────────────────────────────
        router_count = sum(1 for t in types if t in (
            "router", "mpls-pe"))
        check("redundancy", "Redundant routers (2+)",
              router_count >= 2, f"{router_count} routers")
        fw_count = sum(1 for t in types if t == "firewall")
        check("redundancy", "Firewall HA pair",
              fw_count >= 2, f"{fw_count} firewalls")
        # Check for nodes with single connection
        single_conn = []
        for n in nodes:
            if n.get("type") in ("router", "switch-l3", "firewall"):
                conns = len(adj.get(n.get("id"), set()))
                if conns <= 1:
                    single_conn.append(n.get("label", n.get("id")))
        check("redundancy", "No single-uplink critical devices",
              len(single_conn) == 0,
              f"SPOF: {', '.join(single_conn[:3])}" if single_conn
              else "All critical devices have 2+ links")

        # ── Security ──────────────────────────────────────────────────
        has_fw = "firewall" in type_set
        check("security", "Firewall present", has_fw)
        enc_types = {"type1-encryptor", "fips-140-l2", "fips-140-l3",
                     "macsec", "hsm"}
        has_enc = bool(type_set & enc_types)
        wan_types = {"cloud", "aws-dx", "az-er", "gcp-ic"}
        has_wan = bool(type_set & wan_types)
        check("security", "WAN encryption present",
              has_enc or not has_wan,
              "Encrypted" if has_enc else
              "No WAN links" if not has_wan else "Missing encryption")
        check("security", "Management plane separation",
              any(n.get("type") == "siem" for n in nodes) or
              any(n.get("config", {}).get("vrf") == "mgmt"
                  for n in nodes),
              "SIEM or mgmt VRF detected")

        # ── Capacity ──────────────────────────────────────────────────
        check("capacity", "Sufficient device count",
              len(nodes) >= 3,
              f"{len(nodes)} devices")
        check("capacity", "Link diversity",
              len(edges) >= len(nodes),
              f"{len(edges)} links for {len(nodes)} nodes")

        # ── Fault tolerance ───────────────────────────────────────────
        check("fault_tolerance", "Monitoring device present",
              bool(type_set & {"siem", "network-tap", "wlc"}))
        check("fault_tolerance", "Power redundancy considered",
              any(n.get("label", "").lower() in (
                  "ups", "pdu", "pdu-a", "pdu-b", "generator")
                  for n in nodes) or len(nodes) < 5,
              "UPS/PDU found" if any(
                  "ups" in n.get("label", "").lower() or
                  "pdu" in n.get("label", "").lower()
                  for n in nodes) else "Consider adding")

        # Score per category
        categories = {}
        for c in checks:
            cat = c["category"]
            if cat not in categories:
                categories[cat] = {"total": 0, "passed": 0}
            categories[cat]["total"] += 1
            if c["passed"]:
                categories[cat]["passed"] += 1

        overall_total = sum(v["total"] for v in categories.values())
        overall_passed = sum(v["passed"] for v in categories.values())
        overall_pct = round(
            overall_passed * 100 / overall_total
        ) if overall_total else 0

        return jsonify({
            "topology_id": topo_id,
            "checks": checks,
            "categories": {
                k: {**v, "pct": round(
                    v["passed"] * 100 / v["total"]
                ) if v["total"] else 0}
                for k, v in categories.items()
            },
            "overall_score": overall_pct,
            "overall_passed": overall_passed,
            "overall_total": overall_total,
        })

    @bp.route("/api/design-patterns/categories", methods=["GET"])
    @nc_login_required
    def nc_api_pattern_categories():
        conn = get_connection()
        rows = conn.execute(
            "SELECT DISTINCT category, COUNT(*) AS cnt "
            "FROM nc_design_patterns GROUP BY category "
            "ORDER BY category"
        ).fetchall()
        conn.close()
        return jsonify([
            {"category": r[0], "count": r[1]} for r in rows
        ])
