# CUI // SP-CTI
"""Network Design Canvas -- security advisory wizard (ndx-page-02).

The page shipped without these routes: extract, assess, check reboots, approve.
"""
from __future__ import annotations

import io
import json
import tempfile
import uuid
import zipfile
from pathlib import Path

from flask import jsonify, redirect, render_template, request, url_for

from tools.dashboard.auth import security_decision_roles
from tools.network import advisory_impact as impact
from tools.network.advisory import create_advisory, get_advisory, insert_row
from tools.network.advisory_extractor import extract_advisory
from tools.network.blueprint_helpers import _audit, _now, _verified_role, logger, nc_login_required
from tools.network.db.constants import SEVERITY_LEVELS
from tools.network.db.init_db import get_connection
from tools.network.routes.crud import _signed_in_author

MAX_BYTES = 20 * 1024 * 1024
MAX_UNZIPPED_BYTES = 100 * 1024 * 1024
# The page's choices, in the words both database schemas accept.
ACTIONS = {"patch": "patch", "upgrade": "firmware_update", "replace": "replace", "mitigate": "config_change"}


def _words(value: object) -> list[str]:
    return [str(v).strip() for v in value if str(v).strip()] if isinstance(value, list) else []


def _devices(assessment: dict) -> list:
    stored = assessment["impacted_devices_json"] or []  # jsonb arrives already parsed
    return json.loads(stored) if isinstance(stored, str) else stored


def _latest_assessment(advisory_id: str) -> dict | None:
    """Newest assessment of an advisory that is known to exist."""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM nc_advisory_assessments WHERE advisory_id=%s ORDER BY created_at DESC LIMIT 1",
        (advisory_id,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def _verdicts(devices: list[dict]) -> list[dict]:
    """Reboot verdict per assessed device, from the topologies as they are now."""
    conn = get_connection()
    graphs: dict = {}
    for topology_id in {d["topology_id"] for d in devices}:
        row = conn.execute("SELECT graph_json FROM topologies WHERE id=%s", (topology_id,)).fetchone()
        graphs[topology_id] = row["graph_json"] if row else None
    conn.close()
    results = []
    for device in devices:
        found = impact.reboot_impact(graphs[device["topology_id"]], device["node_id"])
        results.append({
            "hostname": device["hostname"], "node_id": device["node_id"], "topology_id": device["topology_id"],
            "ndc_verdict": found["verdict"], "ndc_blast_radius": found["cut_off"], "reason": found["reason"],
            "fwd_connected": False,
        })
    return results


def register_advisory_wizard_routes(bp):
    """Register the advisory wizard routes on the NDC blueprint."""

    @bp.route("/advisory")
    @nc_login_required
    def nc_advisory_wizard():
        return render_template("network/advisory.html")

    @bp.route("/advisory-history/<advisory_id>/assessment")
    @nc_login_required
    def nc_advisory_view_assessment(advisory_id):
        return redirect(url_for("network_canvas.nc_advisory_wizard", advisory=advisory_id))

    @bp.route("/api/advisory/upload", methods=["POST"])
    @nc_login_required
    def nc_api_advisory_upload():
        """Extract the advisory fields from an uploaded PDF, DOCX or .eml."""
        upload = request.files.get("file")
        if not upload or not upload.filename:
            return jsonify({"error": "file required"}), 400
        suffix = Path(upload.filename).suffix.lower()
        if suffix not in (".pdf", ".docx", ".eml"):
            return jsonify({"error": "use a PDF, DOCX or .eml file (save Outlook .msg as .eml)"}), 400
        data = upload.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return jsonify({"error": "file is larger than 20 MB"}), 413
        if suffix == ".docx":
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    if sum(i.file_size for i in archive.infolist()) > MAX_UNZIPPED_BYTES:
                        return jsonify({"error": "document is too large when unpacked"}), 400
            except zipfile.BadZipFile:
                return jsonify({"error": "not a Word document"}), 400
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"advisory{suffix}"
            path.write_bytes(data)
            found = extract_advisory(str(path), suffix)
        cves = _words(found.get("cve_ids"))
        if not (cves or _words(found.get("affected_models"))):
            return jsonify({"error": "no fields could be read from that file; enter them manually"}), 422
        return jsonify({
            "cve_id": cves[0] if cves else "",
            "vendor": found.get("vendor") or "",
            "affected_models": _words(found.get("affected_models")),
            "affected_versions": _words(found.get("affected_versions")),
            "severity": str(found.get("severity") or "high").capitalize(),
            "advisory_text": found.get("summary") or found.get("title") or "",
        })

    @bp.route("/api/advisory/assess", methods=["POST"])
    @nc_login_required
    def nc_api_advisory_assess():
        """Record the advisory and find the drawn devices it touches."""
        data = request.get_json(force=True, silent=True) or {}
        cve = str(data.get("cve_id") or "").strip()
        vendor = str(data.get("vendor") or "").strip()
        models = _words(data.get("affected_models"))
        versions = _words(data.get("affected_versions"))
        severity = str(data.get("severity") or "medium").lower()
        if not cve:
            return jsonify({"error": "CVE ID is required"}), 400
        if not (models or (vendor and vendor.lower() != "other")):
            return jsonify({"error": "give a vendor or at least one affected model"}), 400
        if severity not in SEVERITY_LEVELS:
            return jsonify({"error": "unknown severity"}), 400

        conn = get_connection()
        topologies = [dict(r) for r in conn.execute("SELECT id, name, graph_json FROM topologies").fetchall()]
        conn.close()
        found = impact.find_impacted(topologies, vendor, models, versions)
        advisory_id = str(data.get("advisory_id") or "")
        advisory = get_advisory(advisory_id) if advisory_id else None
        if not advisory or advisory["cve_id"] != cve:
            advisory = create_advisory({"cve_id": cve, "vendor": vendor, "severity": severity,
                                        "description": str(data.get("advisory_text") or "")})
        advisory_id = str(advisory["id"])

        conn = get_connection()
        conn.execute(
            "UPDATE nc_advisories SET total_devices=%s, impacted_devices=%s, updated_at=%s WHERE id=%s",
            (found["total"], len(found["devices"]), _now(), advisory_id),
        )
        insert_row(conn, "nc_advisory_assessments", {
            "advisory_id": advisory_id, "data_source": "icdev-internal", "total_devices": found["total"],
            "impacted_count": len(found["devices"]), "impacted_devices_json": json.dumps(found["devices"]),
            "created_at": _now(),
        })
        conn.commit()
        conn.close()
        _audit("ADVISORY_ASSESS", "advisory", advisory_id, f"cve={cve} impacted={len(found['devices'])}")
        return jsonify(_assessment_body(advisory_id, found["devices"], found["total"], found["unchecked"]))

    @bp.route("/api/advisory/<advisory_id>/assessment", methods=["GET"])
    @nc_login_required
    def nc_api_advisory_assessment(advisory_id):
        advisory = get_advisory(advisory_id)
        stored = _latest_assessment(advisory_id) if advisory else None
        if not stored:
            return jsonify({"error": "no assessment for that advisory"}), 404
        devices = _devices(stored)
        body = _assessment_body(advisory_id, devices, stored["total_devices"], 0)
        body.update(cve_id=advisory["cve_id"], vendor=advisory["vendor"], advisory_text=advisory["description"],
                    severity=str(advisory["severity"]).capitalize(), hitl_status=advisory["hitl_status"])
        return jsonify(body)

    @bp.route("/api/advisory/twin-simulate", methods=["POST"])
    @nc_login_required
    def nc_api_advisory_twin_simulate():
        """Reboot check for every assessed device (the client's list is not trusted)."""
        data = request.get_json(force=True, silent=True) or {}
        advisory = get_advisory(str(data.get("advisory_id") or ""))
        stored = _latest_assessment(str(advisory["id"])) if advisory else None
        if not stored:
            return jsonify({"error": "assess the advisory first"}), 404
        return jsonify({"results": _verdicts(_devices(stored))})

    @bp.route("/api/advisory/approve", methods=["POST"])
    @nc_login_required
    def nc_api_advisory_approve():
        """Record the remediation plan. Nothing is changed on any device."""
        if _verified_role() not in security_decision_roles():
            return jsonify({"error": "approving a remediation plan needs a security decision role"}), 403
        data = request.get_json(force=True, silent=True) or {}
        advisory_id = str(data.get("advisory_id") or "")
        advisory = get_advisory(advisory_id)
        stored = _latest_assessment(advisory_id) if advisory else None
        if not stored:
            return jsonify({"error": "assess the advisory first"}), 404
        if advisory["hitl_status"] == "approved":
            return jsonify({"error": "this advisory already has an approved plan"}), 409
        verdicts = _verdicts(_devices(stored))
        risky = [v for v in verdicts if v["ndc_verdict"] != "PASS"]
        if risky and data.get("acknowledged") is not True:
            return jsonify({"error": f"acknowledge the {len(risky)} device(s) that did not pass"}), 409

        plan = data.get("plan") if isinstance(data.get("plan"), list) else []
        by_name: dict = {}
        for verdict in verdicts:
            by_name.setdefault(verdict["hostname"], []).append(verdict)
        rows = []
        for entry in plan:
            matches = by_name.get(entry.get("device")) if isinstance(entry, dict) else None
            if not matches or entry.get("action") not in ACTIONS:
                return jsonify({"error": "the plan names a device or action that was not assessed"}), 400
            verdict = matches.pop(0)  # two devices may share a hostname
            target = str(entry.get("target_version") or "")[:100]
            notes = (f"owner={entry.get('owner', '')}; due={entry.get('due_date', '')}; "
                     f"target={target}; reboot check={verdict['ndc_verdict']}")[:1000]
            rows.append({
                "advisory_id": advisory_id, "device_id": verdict["node_id"], "device_name": verdict["hostname"],
                "action_type": ACTIONS[entry["action"]], "target_version": target, "performed_by": _signed_in_author(),
                "notes": notes, "result": "pending", "status": "pending", "created_at": _now(), "updated_at": _now(),
            })
        if not rows:
            return jsonify({"error": "the plan has no devices"}), 400

        conn = get_connection()
        for row in rows:
            insert_row(conn, "nc_remediation_actions", row)
        conn.execute(
            "UPDATE nc_advisories SET hitl_status='approved', hitl_approved_by=%s, hitl_approved_at=%s, "
            "status='in-progress', updated_at=%s WHERE id=%s",
            (_signed_in_author(), _now(), _now(), advisory_id),
        )
        conn.execute("UPDATE nc_advisory_assessments SET approved_by=%s, approved_at=%s WHERE id=%s",
                     (_signed_in_author(), _now(), stored["id"]))
        conn.commit()
        conn.close()
        logger.info("advisory %s plan approved with %d actions", advisory_id, len(rows))
        _audit("ADVISORY_APPROVE", "advisory", advisory_id,
               f"actions={len(rows)} acknowledged_not_passing={len(risky)}")
        return jsonify({"work_items_created": len(rows)})


def _assessment_body(advisory_id: str, devices: list, total: int, unchecked: int) -> dict:
    return {
        "advisory_id": advisory_id, "impacted_devices": devices, "impacted_count": len(devices),
        "total_devices": total, "unchecked_count": unchecked, "source": "icdev-internal",
    }
