# CUI // SP-CTI
"""Network Design Canvas -- NetBox sync (ndx-fix-08).

Restored from a4ff94cef: these routes were dropped from blueprint.py between
2026-03-31 and 2026-04-02 while the pages kept calling them.
"""
from __future__ import annotations

import json
import uuid as _uuid

from flask import jsonify, request

from tools.dashboard.auth import require_role
from tools.network import netbox_token
from tools.network.blueprint_helpers import (
    _audit,
    _now,
    _row_to_dict,
    nc_login_required,
)
from tools.network.db.init_db import (
    get_connection,
)


def register_netbox_routes(bp):
    """Register the NetBox sync routes on the NDC blueprint."""

    def _log_netbox_sync(direction, resource, topology_id, status, records_in, records_out, error_msg=None):
        conn = get_connection()
        conn.execute(
            "INSERT INTO nc_netbox_sync_log (id, direction, resource, topology_id, status, records_in, records_out, error_msg) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (_uuid.uuid4().hex, direction, resource, topology_id, status, records_in, records_out, error_msg),
        )
        conn.commit()
        conn.close()

    def _netbox_client_from_db():
        """Build a NetBoxClient from stored config. Raises ValueError if not configured."""
        from tools.network.netbox_client import NetBoxClient
        conn = get_connection()
        row = conn.execute(
            "SELECT url, token, site_filter, timeout_sec FROM nc_netbox_config WHERE id='default'"
        ).fetchone()
        conn.close()
        if not row or not row[0] or not row[1]:
            raise ValueError("NetBox not configured. POST /api/netbox/configure first.")
        cfg = _row_to_dict(row)
        token = netbox_token.unseal(cfg["token"])
        if not netbox_token.is_sealed(cfg["token"]):  # stored before ndx-sec-01
            conn = get_connection()
            conn.execute("UPDATE nc_netbox_config SET token=%s WHERE id='default'", (netbox_token.seal(token),))
            conn.commit()
            conn.close()
        return NetBoxClient(url=cfg["url"], token=token, timeout=cfg.get("timeout_sec") or 15), cfg.get("site_filter") or None

    @bp.route("/api/netbox/configure", methods=["POST"])
    @require_role("admin", jwt=True)  # chooses the server this host calls and stores its token
    def nc_api_netbox_configure():
        """Save NetBox connection settings."""
        data = request.get_json() or {}
        url = (data.get("url") or "").rstrip("/")
        token = data.get("token") or ""
        if not url or not token:
            return jsonify({"error": "url and token are required"}), 400
        if not url.lower().startswith(("http://", "https://")):
            return jsonify({"error": "url must start with http:// or https://"}), 400
        site_filter = data.get("site_filter", "")
        timeout_sec = int(data.get("timeout_sec") or 15)
        auto_sync = 1 if data.get("auto_sync") else 0
        conn = get_connection()
        conn.execute(
            "INSERT OR REPLACE INTO nc_netbox_config (id, url, token, site_filter, timeout_sec, auto_sync, updated_at) "
            "VALUES ('default',%s,%s,%s,%s,%s,%s)",
            (url, netbox_token.seal(token), site_filter, timeout_sec, auto_sync, _now()),
        )
        conn.commit()
        _audit("NETBOX_CONFIGURE", "nc_netbox_config", "default", f"url={url}")
        conn.close()
        return jsonify({"ok": True, "url": url})

    @bp.route("/api/netbox/config", methods=["GET"])
    @nc_login_required
    def nc_api_netbox_config_get():
        """Return current NetBox config (token redacted)."""
        conn = get_connection()
        row = conn.execute(
            "SELECT url, site_filter, timeout_sec, auto_sync, last_tested FROM nc_netbox_config WHERE id='default'"
        ).fetchone()
        conn.close()
        if not row:
            return jsonify({"configured": False})
        cfg = _row_to_dict(row)
        cfg["configured"] = bool(cfg.get("url"))
        return jsonify(cfg)

    @bp.route("/api/netbox/status", methods=["GET"])
    @nc_login_required
    def nc_api_netbox_status():
        """Test NetBox connectivity and return version info."""
        try:
            client, _ = _netbox_client_from_db()
            result = client.test_connection()
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:  # noqa: BLE001
            return jsonify({"ok": False, "error": str(exc)}), 502
        # Record last successful test timestamp
        conn = get_connection()
        conn.execute("UPDATE nc_netbox_config SET last_tested=%s WHERE id='default'", (_now(),))
        conn.commit()
        conn.close()
        return jsonify(result)

    @bp.route("/api/netbox/pull/devices", methods=["GET"])
    @nc_login_required
    def nc_api_netbox_pull_devices():
        """Pull device inventory from NetBox."""
        try:
            client, site = _netbox_client_from_db()
            devices = client.get_devices(site=site)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:  # noqa: BLE001
            _log_netbox_sync("pull", "devices", None, "error", 0, 0, str(exc))
            return jsonify({"error": str(exc)}), 502
        _log_netbox_sync("pull", "devices", None, "ok", len(devices), len(devices))
        return jsonify({"devices": devices, "count": len(devices)})

    @bp.route("/api/netbox/pull/ips", methods=["GET"])
    @nc_login_required
    def nc_api_netbox_pull_ips():
        """Pull IP address allocations from NetBox."""
        try:
            client, _ = _netbox_client_from_db()
            ips = client.get_ip_addresses()
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:  # noqa: BLE001
            _log_netbox_sync("pull", "ip-addresses", None, "error", 0, 0, str(exc))
            return jsonify({"error": str(exc)}), 502
        _log_netbox_sync("pull", "ip-addresses", None, "ok", len(ips), len(ips))
        return jsonify({"ip_addresses": ips, "count": len(ips)})

    @bp.route("/api/netbox/pull/vlans", methods=["GET"])
    @nc_login_required
    def nc_api_netbox_pull_vlans():
        """Pull VLANs from NetBox."""
        try:
            client, site = _netbox_client_from_db()
            vlans = client.get_vlans(site=site)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:  # noqa: BLE001
            _log_netbox_sync("pull", "vlans", None, "error", 0, 0, str(exc))
            return jsonify({"error": str(exc)}), 502
        _log_netbox_sync("pull", "vlans", None, "ok", len(vlans), len(vlans))
        return jsonify({"vlans": vlans, "count": len(vlans)})

    @bp.route("/api/netbox/pull/prefixes", methods=["GET"])
    @nc_login_required
    def nc_api_netbox_pull_prefixes():
        """Pull IP prefixes/subnets from NetBox."""
        try:
            client, _ = _netbox_client_from_db()
            prefixes = client.get_prefixes()
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:  # noqa: BLE001
            _log_netbox_sync("pull", "prefixes", None, "error", 0, 0, str(exc))
            return jsonify({"error": str(exc)}), 502
        _log_netbox_sync("pull", "prefixes", None, "ok", len(prefixes), len(prefixes))
        return jsonify({"prefixes": prefixes, "count": len(prefixes)})

    @bp.route("/api/netbox/pull/racks", methods=["GET"])
    @nc_login_required
    def nc_api_netbox_pull_racks():
        """Pull rack layouts from NetBox."""
        try:
            client, site = _netbox_client_from_db()
            racks = client.get_racks(site=site)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:  # noqa: BLE001
            _log_netbox_sync("pull", "racks", None, "error", 0, 0, str(exc))
            return jsonify({"error": str(exc)}), 502
        _log_netbox_sync("pull", "racks", None, "ok", len(racks), len(racks))
        return jsonify({"racks": racks, "count": len(racks)})

    @bp.route("/api/netbox/pull/circuits", methods=["GET"])
    @nc_login_required
    def nc_api_netbox_pull_circuits():
        """Pull circuits from NetBox."""
        try:
            client, _ = _netbox_client_from_db()
            circuits = client.get_circuits()
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:  # noqa: BLE001
            _log_netbox_sync("pull", "circuits", None, "error", 0, 0, str(exc))
            return jsonify({"error": str(exc)}), 502
        _log_netbox_sync("pull", "circuits", None, "ok", len(circuits), len(circuits))
        return jsonify({"circuits": circuits, "count": len(circuits)})

    @bp.route("/api/netbox/import/<topo_id>", methods=["POST"])
    @nc_login_required
    def nc_api_netbox_import(topo_id):
        """Full NetBox import: pull all resources and merge into topology graph.

        Body (JSON, all optional):
          resource: "devices" | "ips" | "vlans" | "racks" | "circuits" | "all" (default "all")
          merge: true | false — if false, replaces existing graph (default true)
        """
        from tools.network.netbox_client import (
            circuits_to_nc_circuits,
            devices_to_canvas_nodes,
            prefixes_to_ipam_blocks,
        )
        data = request.get_json() or {}
        resource = data.get("resource", "all")
        merge = data.get("merge", True)

        conn = get_connection()
        topo_row = conn.execute("SELECT graph_json FROM topologies WHERE id=%s", (topo_id,)).fetchone()
        conn.close()
        if not topo_row:
            return jsonify({"error": "topology not found"}), 404

        try:
            client, site = _netbox_client_from_db()
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        try:
            if resource == "all":
                pulled = client.pull_all(site=site)
            elif resource == "devices":
                pulled = {"devices": client.get_devices(site=site)}
            elif resource == "ips":
                pulled = {"ip_addresses": client.get_ip_addresses()}
            elif resource == "vlans":
                pulled = {"vlans": client.get_vlans(site=site)}
            elif resource == "prefixes":
                pulled = {"prefixes": client.get_prefixes()}
            elif resource == "racks":
                pulled = {"racks": client.get_racks(site=site)}
            elif resource == "circuits":
                pulled = {"circuits": client.get_circuits()}
            else:
                return jsonify({"error": f"unknown resource: {resource}"}), 400
        except Exception as exc:  # noqa: BLE001
            _log_netbox_sync("pull", resource, topo_id, "error", 0, 0, str(exc))
            return jsonify({"error": str(exc)}), 502

        # Merge/replace graph nodes
        existing_graph = json.loads(topo_row[0] or '{"nodes":[],"edges":[]}')
        new_nodes = devices_to_canvas_nodes(pulled.get("devices", []))
        if merge:
            # Keep existing nodes that are NOT from NetBox; append new ones
            existing_nb_ids = {n.get("netbox_id") for n in existing_graph.get("nodes", []) if n.get("netbox_id")}
            filtered_existing = [n for n in existing_graph.get("nodes", []) if not n.get("netbox_id")]
            deduped_new = [n for n in new_nodes if n.get("netbox_id") not in existing_nb_ids]
            merged_nodes = filtered_existing + [n for n in existing_graph.get("nodes", []) if n.get("netbox_id")] + deduped_new
            existing_graph["nodes"] = merged_nodes
        else:
            existing_graph["nodes"] = new_nodes
            existing_graph["edges"] = []

        # Persist updated graph
        conn = get_connection()
        conn.execute(
            "UPDATE topologies SET graph_json=%s, updated_at=%s WHERE id=%s",
            (json.dumps(existing_graph), _now(), topo_id),
        )

        # Persist IPAM blocks from prefixes
        prefixes = pulled.get("prefixes", [])
        if prefixes:
            blocks = prefixes_to_ipam_blocks(prefixes)
            for blk in blocks:
                conn.execute(
                    "INSERT OR IGNORE INTO nc_ipam_blocks (id, topology_id, network, vlan_id, vrf, description) "
                    "VALUES (%s,%s,%s,%s,%s,%s)",
                    (blk["id"], topo_id, blk["network"], blk.get("vlan_id"), blk.get("vrf", "global"), blk.get("description", "")),
                )

        # Persist circuits
        circuits = pulled.get("circuits", [])
        if circuits:
            nc_circs = circuits_to_nc_circuits(circuits, topo_id)
            for c in nc_circs:
                conn.execute(
                    "INSERT OR IGNORE INTO nc_circuits (id, topology_id, circuit_id, carrier, circuit_type, bandwidth, handoff_a, handoff_z, install_status) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (c["id"], c["topology_id"], c["circuit_id"], c.get("carrier", ""), c.get("circuit_type", ""),
                     c.get("bandwidth", ""), c.get("handoff_a", ""), c.get("handoff_z", ""), c.get("install_status", "active")),
                )

        # Record object ID mappings
        for node in new_nodes:
            nb_id = node.get("netbox_id")
            if nb_id:
                existing_map = conn.execute(
                    "SELECT id FROM nc_netbox_objects WHERE topology_id=%s AND netbox_id=%s AND netbox_resource='device'",
                    (topo_id, nb_id),
                ).fetchone()
                if not existing_map:
                    conn.execute(
                        "INSERT INTO nc_netbox_objects (id, topology_id, netbox_id, netbox_resource, canvas_node_id) "
                        "VALUES (%s,%s,%s,%s,%s)",
                        (_uuid.uuid4().hex, topo_id, nb_id, "device", node["id"]),
                    )

        conn.commit()
        _audit("NETBOX_IMPORT", "topologies", topo_id, f"resource={resource} nodes={len(new_nodes)}")
        records_out = len(new_nodes) + len(prefixes) + len(circuits)
        records_in = sum(len(v) for v in pulled.values() if isinstance(v, list))
        conn.close()
        _log_netbox_sync("pull", resource, topo_id, "ok", records_in, records_out)

        return jsonify({
            "ok": True,
            "topology_id": topo_id,
            "nodes_added": len(new_nodes),
            "ipam_blocks": len(prefixes),
            "circuits": len(circuits),
            "graph": existing_graph,
        })

    @bp.route("/api/netbox/push/<topo_id>", methods=["POST"])
    @require_role("admin", jwt=True)  # writes to the inventory of record
    def nc_api_netbox_push(topo_id):
        """Push canvas topology nodes back to NetBox as devices.

        Only pushes nodes that were NOT originally imported from NetBox
        (no netbox_id) or where the user explicitly requests a push.
        """
        data = request.get_json() or {}
        site_id = data.get("site_id")  # NetBox site numeric ID for new devices
        push_all = data.get("push_all", False)  # also push existing NetBox nodes

        conn = get_connection()
        topo_row = conn.execute("SELECT graph_json FROM topologies WHERE id=%s", (topo_id,)).fetchone()
        conn.close()
        if not topo_row:
            return jsonify({"error": "topology not found"}), 404

        try:
            client, _ = _netbox_client_from_db()
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        graph = json.loads(topo_row[0] or '{"nodes":[],"edges":[]}')
        nodes_to_push = [
            n for n in graph.get("nodes", [])
            if push_all or not n.get("netbox_id")
        ]

        pushed, errors = [], []
        for node in nodes_to_push:
            try:
                result = client.push_device(node, site_id=site_id)
                nb_id = result.get("id")
                if nb_id:
                    # Update node in graph with new NetBox ID
                    for n in graph["nodes"]:
                        if n["id"] == node["id"]:
                            n["netbox_id"] = nb_id
                            n["netbox_url"] = result.get("url", "")
                    pushed.append({"canvas_id": node["id"], "netbox_id": nb_id, "label": node.get("label")})
            except Exception as exc:  # noqa: BLE001
                errors.append({"canvas_id": node["id"], "label": node.get("label"), "error": str(exc)})

        # Persist updated graph with new netbox_ids
        if pushed:
            conn = get_connection()
            conn.execute(
                "UPDATE topologies SET graph_json=%s, updated_at=%s WHERE id=%s",
                (json.dumps(graph), _now(), topo_id),
            )
            conn.commit()
            conn.close()

        _audit("NETBOX_PUSH", "topologies", topo_id, f"pushed={len(pushed)} errors={len(errors)}")
        _log_netbox_sync("push", "devices", topo_id,
                         "ok" if not errors else "error",
                         len(nodes_to_push), len(pushed),
                         "; ".join(e["error"] for e in errors[:3]) if errors else None)

        return jsonify({
            "ok": len(errors) == 0,
            "pushed": pushed,
            "errors": errors,
            "topology_id": topo_id,
        })

    @bp.route("/api/netbox/sync-log", methods=["GET"])
    @nc_login_required
    def nc_api_netbox_sync_log():
        """Return recent NetBox sync history."""
        limit = int(request.args.get("limit", 50))
        conn = get_connection()
        rows = conn.execute(
            "SELECT * FROM nc_netbox_sync_log ORDER BY ran_at DESC LIMIT %s", (limit,)
        ).fetchall()
        conn.close()
        return jsonify({"log": [_row_to_dict(r) for r in rows]})
