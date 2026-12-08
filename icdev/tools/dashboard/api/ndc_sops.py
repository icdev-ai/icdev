# CUI // SP-CTI
"""NDC SOPs API — CRUD + approval workflow endpoints."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from tools.dashboard.auth import authenticated_user_id, require_role, security_decision_roles
from tools.network import sops as sops_mod

ndc_sops_api = Blueprint("ndc_sops_api", __name__, url_prefix="/api/ndc/sops")


#: Body fields that name a person. The caller's identity is never taken from the
#: request (R2c), so these are dropped from a PATCH; ``reviewer`` is not here because
#: it designates who should review, not who is calling.
_IDENTITY_FIELDS = frozenset({"actor", "author", "approver", "submitted_by"})


def _actor_from_request() -> str:
    """The VERIFIED caller (R2c): never the session's unset ``user`` key, a header or
    a body field, all of which this used to read. The guard below makes it non-empty
    for every write."""
    return authenticated_user_id() or ""


def _refuse_self_decision(sop_id: str, decider: str):
    """Two-person rule (R2e): anyone who authored the SOP's content -- its author, a
    submitter, or an editor (an ``updated`` entry) -- may never approve or reject it,
    whatever their role, admin included. None when allowed."""
    sop = sops_mod.get_sop(sop_id)
    if not sop:
        return jsonify({"ok": False, "error": f"SOP not found: {sop_id}"}), 404
    contributors = {h.get("actor") for h in sops_mod.get_approval_history(sop_id)
                    if h.get("action") in _CONTRIBUTING_ACTIONS}
    if decider == sop.get("author") or decider in contributors:
        return jsonify({"ok": False,
                        "error": "an author, submitter or editor of an SOP may not decide it"}), 403
    return None


#: History actions whose actor contributed content, and so may not decide it.
_CONTRIBUTING_ACTIONS = frozenset({"created", "updated", "submitted"})


@ndc_sops_api.before_request
def _require_identity_for_writes():
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and not authenticated_user_id():
        return jsonify({"ok": False, "error": "Unauthorized"}), 401
    return None


@ndc_sops_api.route("", methods=["GET"])
def list_sops_route():
    category = request.args.get("category")
    status = request.args.get("status")
    try:
        limit = int(request.args.get("limit", 50))
    except (TypeError, ValueError):
        limit = 50
    items = sops_mod.list_sops(category=category, status=status, limit=limit)
    return jsonify({"ok": True, "count": len(items), "sops": items})


@ndc_sops_api.route("/<sop_id>", methods=["GET"])
def get_sop_route(sop_id: str):
    sop = sops_mod.get_sop(sop_id)
    if not sop:
        return jsonify({"ok": False, "error": "not_found"}), 404
    return jsonify({"ok": True, "sop": sop})


@ndc_sops_api.route("", methods=["POST"])
def create_sop_route():
    data = request.get_json(silent=True) or {}
    try:
        sop = sops_mod.create_sop(
            title=data.get("title", ""),
            category=data.get("category", ""),
            description=data.get("description", ""),
            steps=data.get("steps") or [],
            prerequisites=data.get("prerequisites") or [],
            validation=data.get("validation") or [],
            rollback=data.get("rollback") or {},
            escalation=data.get("escalation") or [],
            author=_actor_from_request(),
            classification=data.get("classification", "CUI"),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "sop": sop}), 201


@ndc_sops_api.route("/<sop_id>", methods=["PATCH"])
def update_sop_route(sop_id: str):
    data = {k: v for k, v in (request.get_json(silent=True) or {}).items()
            if k not in _IDENTITY_FIELDS}
    data["actor"] = _actor_from_request()
    try:
        sop = sops_mod.update_sop(sop_id, **data)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "sop": sop})


@ndc_sops_api.route("/<sop_id>", methods=["DELETE"])
def delete_sop_route(sop_id: str):
    result = sops_mod.delete_sop(sop_id, actor=_actor_from_request())
    status = 200 if result.get("ok") else 400
    if result.get("error") == "not_found":
        status = 404
    return jsonify(result), status


@ndc_sops_api.route("/<sop_id>/submit", methods=["POST"])
def submit_route(sop_id: str):
    data = request.get_json(silent=True) or {}
    reviewer = data.get("reviewer")
    if not reviewer:
        return jsonify({"ok": False, "error": "reviewer required"}), 400
    try:
        sop = sops_mod.submit_for_review(
            sop_id, reviewer=reviewer,
            submitted_by=_actor_from_request(),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "sop": sop})


@ndc_sops_api.route("/<sop_id>/approve", methods=["POST"])
@require_role(*security_decision_roles(), jwt=True)  # R2e: args/security_decision_roles.yaml
def approve_route(sop_id: str):
    data = request.get_json(silent=True) or {}
    approver = _actor_from_request()
    refused = _refuse_self_decision(sop_id, approver)
    if refused:
        return refused
    try:
        sop = sops_mod.approve_sop(sop_id, approver=approver,
                                   comment=data.get("comment", ""))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "sop": sop})


@ndc_sops_api.route("/<sop_id>/reject", methods=["POST"])
@require_role(*security_decision_roles(), jwt=True)  # R2e: args/security_decision_roles.yaml
def reject_route(sop_id: str):
    data = request.get_json(silent=True) or {}
    comment = data.get("comment", "")
    if not comment:
        return jsonify({"ok": False, "error": "comment required"}), 400
    approver = _actor_from_request()
    refused = _refuse_self_decision(sop_id, approver)
    if refused:
        return refused
    try:
        sop = sops_mod.reject_sop(sop_id, approver=approver, comment=comment)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "sop": sop})


@ndc_sops_api.route("/<sop_id>/deprecate", methods=["POST"])
def deprecate_route(sop_id: str):
    data = request.get_json(silent=True) or {}
    try:
        sop = sops_mod.deprecate_sop(
            sop_id, actor=_actor_from_request(),
            comment=data.get("comment", ""),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "sop": sop})


@ndc_sops_api.route("/<sop_id>/history", methods=["GET"])
def history_route(sop_id: str):
    entries = sops_mod.get_approval_history(sop_id)
    return jsonify({"ok": True, "count": len(entries), "history": entries})
