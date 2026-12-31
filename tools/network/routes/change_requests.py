# CUI // SP-CTI
"""Network Design Canvas -- change requests (ndx-fix-09).

Restored from a4ff94cef: these routes were dropped from blueprint.py between
2026-03-31 and 2026-04-02 while the pages kept calling them.
"""
from __future__ import annotations

import json
import uuid as _uuid

from flask import abort, jsonify, render_template, request

from tools.dashboard.auth import security_decision_roles
from tools.network.routes.crud import _signed_in_author
from tools.network.blueprint_helpers import (
    _verified_role,
    _audit,
    _now,
    _row_to_dict,
    nc_login_required,
)
from tools.network.change_request import (
    ACTION_TYPES,
    CR_STATUSES,
    generate_cr_document,
    validate_markup_item,
)
from tools.network.db.init_db import (
    get_connection,
)


def register_change_requests_routes(bp):
    """Register the change requests routes on the NDC blueprint."""

    @bp.route("/change-request/<topo_id>")
    @nc_login_required
    def nc_change_request_page(topo_id):
        conn = get_connection()
        topo = conn.execute("SELECT * FROM topologies WHERE id=%s", (topo_id,)).fetchone()
        if not topo:
            conn.close()
            abort(404)
        topo = _row_to_dict(topo)
        try:
            graph = json.loads(topo.get("graph_json") or '{"nodes":[],"edges":[]}')
            if isinstance(graph, str):  # handle double-encoded JSON
                graph = json.loads(graph)
        except Exception:
            graph = {"nodes": [], "edges": []}
        crs = [_row_to_dict(r) for r in conn.execute(
            "SELECT id, title, status, submitter_name, created_at, updated_at FROM nc_change_requests "
            "WHERE topology_id=%s ORDER BY updated_at DESC",
            (topo_id,)
        ).fetchall()]
        conn.close()
        return render_template(
            "network/change_request.html",
            topology_id=topo_id,
            topology_name=topo["name"],
            topology_classification=topo.get("classification", "CUI // SP-CTI"),
            graph_nodes=graph.get("nodes", []),
            graph_edges=graph.get("edges", []),
            change_requests=crs,
            action_types=ACTION_TYPES,
            cr_statuses=list(CR_STATUSES),
        )

    @bp.route("/api/change-request/<topo_id>/list", methods=["GET"])
    @nc_login_required
    def nc_api_cr_list(topo_id):
        conn = get_connection()
        rows = [_row_to_dict(r) for r in conn.execute(
            "SELECT id, title, status, submitter_name, created_at, updated_at FROM nc_change_requests "
            "WHERE topology_id=%s ORDER BY updated_at DESC",
            (topo_id,)
        ).fetchall()]
        conn.close()
        return jsonify({"change_requests": rows})

    @bp.route("/api/change-request/<topo_id>/create", methods=["POST"])
    @nc_login_required
    def nc_api_cr_create(topo_id):
        data = request.get_json() or {}
        title = (data.get("title") or "").strip()
        if not title:
            return jsonify({"error": "title is required"}), 400
        conn = get_connection()
        topo = conn.execute("SELECT id FROM topologies WHERE id=%s", (topo_id,)).fetchone()
        if not topo:
            conn.close()
            return jsonify({"error": "topology not found"}), 404
        cr_id = "cr-" + str(_uuid.uuid4())[:8]
        now = _now()
        conn.execute(
            "INSERT INTO nc_change_requests (id, topology_id, title, description, status, "
            "submitter_name, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (cr_id, topo_id, title, data.get("description", ""),
             "draft", _signed_in_author(), now, now),
        )
        conn.commit()
        _audit("CR_CREATE", "nc_change_requests", cr_id, f"topology={topo_id}")
        conn.close()
        return jsonify({"id": cr_id, "title": title, "status": "draft"}), 201

    @bp.route("/api/change-request/<cr_id>/items", methods=["GET"])
    @nc_login_required
    def nc_api_cr_items(cr_id):
        conn = get_connection()
        items = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_change_request_items WHERE cr_id=%s ORDER BY created_at",
            (cr_id,)
        ).fetchall()]
        conn.close()
        return jsonify({"items": items})

    @bp.route("/api/change-request/<cr_id>/markup", methods=["POST"])
    @nc_login_required
    def nc_api_cr_markup(cr_id):
        """Add or update a markup item on a change request."""
        conn = get_connection()
        cr = conn.execute("SELECT * FROM nc_change_requests WHERE id=%s", (cr_id,)).fetchone()
        if not cr:
            conn.close()
            return jsonify({"error": "change request not found"}), 404
        cr = _row_to_dict(cr)
        if cr["status"] not in ("draft",):
            conn.close()
            return jsonify({"error": f"Cannot add markup to a CR in '{cr['status']}' status"}), 409

        data = request.get_json() or {}
        errors = validate_markup_item(data)
        if errors:
            conn.close()
            return jsonify({"error": "validation failed", "details": errors}), 400

        item_id = data.get("item_id")
        now = _now()
        if item_id:
            # Update existing item
            existing = conn.execute(
                "SELECT id FROM nc_change_request_items WHERE id=%s AND cr_id=%s",
                (item_id, cr_id)
            ).fetchone()
            if not existing:
                conn.close()
                return jsonify({"error": "item not found"}), 404
            conn.execute(
                "UPDATE nc_change_request_items SET action_type=%s, entity_label=%s, "
                "before_json=%s, after_json=%s, justification=%s WHERE id=%s",
                (
                    data["action_type"],
                    data.get("entity_label", ""),
                    json.dumps(data.get("before_json") or {}),
                    json.dumps(data.get("after_json") or {}),
                    data.get("justification", ""),
                    item_id,
                ),
            )
        else:
            item_id = "cri-" + str(_uuid.uuid4())[:8]
            conn.execute(
                "INSERT INTO nc_change_request_items "
                "(id, cr_id, topology_id, action_type, entity_id, entity_type, entity_label, "
                "before_json, after_json, justification, created_by, created_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    item_id, cr_id, cr["topology_id"],
                    data["action_type"],
                    data["entity_id"],
                    data.get("entity_type", "node"),
                    data.get("entity_label", data["entity_id"]),
                    json.dumps(data.get("before_json") or {}),
                    json.dumps(data.get("after_json") or {}),
                    data.get("justification", ""),
                    _signed_in_author(),
                    now,
                ),
            )
        # Bump CR updated_at
        conn.execute(
            "UPDATE nc_change_requests SET updated_at=%s WHERE id=%s", (now, cr_id)
        )
        conn.commit()
        conn.close()
        return jsonify({"id": item_id, "action_type": data["action_type"]}), 201

    @bp.route("/api/change-request/item/<item_id>", methods=["DELETE"])
    @nc_login_required
    def nc_api_cr_item_delete(item_id):
        conn = get_connection()
        row = conn.execute(
            "SELECT cri.id, cri.cr_id, cr.status FROM nc_change_request_items cri "
            "JOIN nc_change_requests cr ON cr.id=cri.cr_id WHERE cri.id=%s",
            (item_id,)
        ).fetchone()
        if not row:
            conn.close()
            return jsonify({"error": "item not found"}), 404
        row = _row_to_dict(row)
        if row["status"] != "draft":
            conn.close()
            return jsonify({"error": "Cannot delete item from a non-draft CR"}), 409
        conn.execute("DELETE FROM nc_change_request_items WHERE id=%s", (item_id,))
        conn.execute(
            "UPDATE nc_change_requests SET updated_at=%s WHERE id=%s", (_now(), row["cr_id"])
        )
        conn.commit()
        conn.close()
        return jsonify({"deleted": item_id})

    @bp.route("/api/change-request/<cr_id>/generate", methods=["POST"])
    @nc_login_required
    def nc_api_cr_generate(cr_id):
        """Generate the CAB review document for a change request."""
        conn = get_connection()
        cr = conn.execute("SELECT * FROM nc_change_requests WHERE id=%s", (cr_id,)).fetchone()
        if not cr:
            conn.close()
            return jsonify({"error": "change request not found"}), 404
        cr = _row_to_dict(cr)
        topo = conn.execute(
            "SELECT name, classification FROM topologies WHERE id=%s", (cr["topology_id"],)
        ).fetchone()
        topo = _row_to_dict(topo) if topo else {"name": "Unknown", "classification": "CUI // SP-CTI"}
        items = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_change_request_items WHERE cr_id=%s ORDER BY action_type, created_at",
            (cr_id,)
        ).fetchall()]
        conn.close()

        doc = generate_cr_document(
            cr=cr,
            items=items,
            topology_name=topo["name"],
            topology_classification=topo.get("classification") or "CUI // SP-CTI",
        )

        # Persist document JSON back to CR row
        conn = get_connection()
        conn.execute(
            "UPDATE nc_change_requests SET document_json=%s, updated_at=%s WHERE id=%s",
            (json.dumps(doc), _now(), cr_id),
        )
        conn.commit()
        _audit("CR_GENERATE", "nc_change_requests", cr_id, f"items={len(items)}")
        conn.close()
        return jsonify(doc)

    @bp.route("/api/change-request/<cr_id>/document", methods=["GET"])
    @nc_login_required
    def nc_api_cr_document(cr_id):
        conn = get_connection()
        row = conn.execute(
            "SELECT document_json FROM nc_change_requests WHERE id=%s", (cr_id,)
        ).fetchone()
        conn.close()
        if not row:
            return jsonify({"error": "change request not found"}), 404
        try:
            doc = json.loads(row[0] or "{}")
        except Exception:
            doc = {}
        if not doc:
            return jsonify({"error": "Document not yet generated. Call /generate first."}), 404
        return jsonify(doc)

    @bp.route("/api/change-request/<cr_id>/status", methods=["PUT"])
    @nc_login_required
    def nc_api_cr_status(cr_id):
        data = request.get_json() or {}
        new_status = data.get("status", "").lower()
        if new_status not in CR_STATUSES:
            return jsonify({"error": f"status must be one of: {', '.join(CR_STATUSES)}"}), 400
        if new_status in ("approved", "rejected") and _verified_role() not in security_decision_roles():
            return jsonify({"error": "Approving or rejecting a change needs a security decision role"}), 403
        conn = get_connection()
        now = _now()
        extra = {}
        if new_status == "submitted":
            extra["submitted_at"] = now
            extra["submitter_name"] = _signed_in_author()  # never taken from the body
        set_clauses = "status=%s, updated_at=%s"
        params: list = [new_status, now]
        if extra.get("submitted_at"):
            set_clauses += ", submitted_at=%s, submitter_name=%s"
            params += [extra["submitted_at"], extra["submitter_name"]]
        params.append(cr_id)
        result = conn.execute(
            f"UPDATE nc_change_requests SET {set_clauses} WHERE id=%s", params  # nosec B608 -- table/column names are internal constants, not user input
        )
        conn.commit()
        if result.rowcount == 0:
            conn.close()
            return jsonify({"error": "change request not found"}), 404
        _audit("CR_STATUS", "nc_change_requests", cr_id, f"new_status={new_status}")
        conn.close()
        return jsonify({"id": cr_id, "status": new_status})

    @bp.route("/api/change-request/<cr_id>/delete", methods=["DELETE"])
    @nc_login_required
    def nc_api_cr_delete(cr_id):
        conn = get_connection()
        row = conn.execute(
            "SELECT id, status FROM nc_change_requests WHERE id=%s", (cr_id,)
        ).fetchone()
        if not row:
            conn.close()
            return jsonify({"error": "change request not found"}), 404
        if _row_to_dict(row)["status"] not in ("draft", "withdrawn"):
            conn.close()
            return jsonify({"error": "Only draft or withdrawn CRs can be deleted"}), 409
        conn.execute("DELETE FROM nc_change_request_items WHERE cr_id=%s", (cr_id,))
        conn.execute("DELETE FROM nc_change_requests WHERE id=%s", (cr_id,))
        conn.commit()
        conn.close()
        return jsonify({"deleted": cr_id})
