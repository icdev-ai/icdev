# CUI // SP-CTI
"""Network Design Canvas -- diagram analysis upload, report and exports (ndx-page-01).

The page shipped without these routes; the engine is tools/network/diagram_analysis.py.
"""
from __future__ import annotations

import io
import json
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from defusedxml.ElementTree import fromstring as safe_fromstring
from flask import Response, jsonify, request
from werkzeug.utils import secure_filename

from tools.network import diagram_analysis as engine
from tools.network.blueprint_helpers import _audit, _now, logger, nc_login_required
from tools.network.constants import DIAGRAM_ANALYSIS_INDUSTRIES
from tools.network.db.init_db import get_connection
from tools.network.routes._common import _ICDEV_ROOT

UPLOAD_DIR = _ICDEV_ROOT / engine.UPLOAD_DIR
MAX_BYTES = 20 * 1024 * 1024
MAX_UNZIPPED_BYTES = 100 * 1024 * 1024
_EXTENSIONS = {"png": ".png", "jpg": ".jpg", "pdf": ".pdf", "drawio": ".drawio", "docx": ".docx"}


def _content_error(fmt: str, data: bytes) -> str | None:
    """Why ``data`` is not a safe file of format ``fmt``, or None."""
    if fmt == "png" and not data.startswith(b"\x89PNG"):
        return "not a PNG image"
    if fmt == "jpg" and not data.startswith(b"\xff\xd8"):
        return "not a JPEG image"
    if fmt == "pdf" and not data.startswith(b"%PDF"):
        return "not a PDF"
    if fmt == "drawio":
        try:
            safe_fromstring(data.decode("utf-8", errors="ignore"))
        except (ET.ParseError, ValueError):  # ValueError: defusedxml refusals
            return "not a valid draw.io file"
    if fmt == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if sum(i.file_size for i in archive.infolist()) > MAX_UNZIPPED_BYTES:
                    return "document is too large when unpacked"
        except zipfile.BadZipFile:
            return "not a Word document"
    return None


def _load(analysis_id: str) -> tuple | None:
    """(analysis, upload, result) for a stored analysis, or None."""
    conn = get_connection()
    analysis = conn.execute("SELECT * FROM nc_diagram_analyses WHERE id=%s", (analysis_id,)).fetchone()
    upload = None
    if analysis:
        upload = conn.execute("SELECT * FROM nc_diagram_uploads WHERE id=%s", (analysis["upload_id"],)).fetchone()
    conn.close()
    if not analysis or not upload:
        return None
    return dict(analysis), dict(upload), json.loads(analysis["result_json"])


def _attachment(body: str, mimetype: str, filename: str) -> Response:
    return Response(body, mimetype=mimetype, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def register_diagram_uploads_routes(bp):
    """Register the diagram analysis routes on the NDC blueprint."""

    @bp.route("/api/diagram-upload", methods=["POST"])
    @nc_login_required
    def nc_api_diagram_upload():
        """Store an uploaded diagram and analyse it."""
        upload = request.files.get("file")
        if not upload or not upload.filename:
            return jsonify({"error": "file required"}), 400
        industry = request.form.get("industry", "commercial")
        if industry not in DIAGRAM_ANALYSIS_INDUSTRIES:
            return jsonify({"error": "unknown industry"}), 400
        data = upload.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return jsonify({"error": "file is larger than 20 MB"}), 413
        fmt = engine.detect_format(upload.filename, data)
        if fmt not in _EXTENSIONS:
            return jsonify({"error": "use PNG, JPG, PDF, draw.io or DOCX"}), 400
        problem = _content_error(fmt, data)
        if problem:
            return jsonify({"error": problem}), 400

        upload_id, analysis_id = uuid.uuid4().hex, uuid.uuid4().hex
        name = secure_filename(upload.filename) or f"diagram{_EXTENSIONS[fmt]}"
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        path = UPLOAD_DIR / f"{upload_id}{_EXTENSIONS[fmt]}"  # never the client's name
        path.write_bytes(data)

        conn = get_connection()
        try:
            conn.execute(
                "INSERT INTO nc_diagram_uploads (id, filename, format, file_path, file_hash, page_count, uploaded_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (upload_id, name, fmt, str(path), engine.compute_file_hash(data),
                 engine.get_pdf_page_count(path) if fmt == "pdf" else 1, _now()),
            )
            conn.commit()
            try:
                result = engine.run_analysis(upload_id, industry, conn)
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 422
            cloud = result["cloud_context"]
            conn.execute(
                "INSERT INTO nc_diagram_analyses (id, upload_id, industry, frameworks_json, cloud_providers_json, "
                "topology_mode, status, result_json, created_at, updated_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (analysis_id, upload_id, industry,
                 json.dumps(DIAGRAM_ANALYSIS_INDUSTRIES[industry].get("frameworks", [])),
                 json.dumps(cloud.get("providers", [])), cloud.get("mode", "unknown"),
                 "degraded" if result["degraded"] else "complete", json.dumps(result), _now(), _now()),
            )
            if not result["degraded"]:  # placeholder text is not a finding
                engine.save_findings(conn, analysis_id, result["tabs"])
            conn.commit()
        finally:
            conn.close()
        _audit("DIAGRAM_ANALYSIS", "diagram_upload", upload_id, f"file={name} industry={industry}")
        return jsonify({"upload_id": upload_id, "analysis_id": analysis_id, **result})

    @bp.route("/api/diagram-analysis/<analysis_id>/report.html", methods=["GET"])
    @nc_login_required
    def nc_api_diagram_report(analysis_id):
        stored = _load(analysis_id)
        if not stored:
            return jsonify({"error": "analysis not found"}), 404
        analysis, upload, result = stored
        html = engine.generate_html_report(result, {
            "filename": upload["filename"], "industry": analysis["industry"], "analysis_id": analysis_id,
            "topology_mode": analysis["topology_mode"], "created_at": analysis["created_at"],
        })
        return _attachment(html, "text/html", f"diagram_report_{analysis_id[:8]}.html")

    @bp.route("/api/diagram-analysis/<analysis_id>/export-drawio", methods=["POST"])
    @nc_login_required
    def nc_api_diagram_export_drawio(analysis_id):
        stored = _load(analysis_id)
        if not stored:
            return jsonify({"error": "analysis not found"}), 404
        analysis, upload, result = stored
        original = None
        path = Path(upload["file_path"])
        if upload["format"] == "drawio" and path.is_file():
            original = engine.parse_drawio_file(path)["graph"]
        stem = Path(upload["filename"]).stem
        xml = engine.generate_drawio_export(result, original, result.get("cloud_context"),
                                            analysis["industry"], stem)
        return _attachment(xml, "application/xml", f"{stem}_remediated.drawio")

    @bp.route("/api/diagram-analysis/<analysis_id>/open-in-canvas", methods=["POST"])
    @nc_login_required
    def nc_api_diagram_open_in_canvas(analysis_id):
        """Create a topology from the analysis and return its canvas URL."""
        stored = _load(analysis_id)
        if not stored:
            return jsonify({"error": "analysis not found"}), 404
        _, upload, result = stored
        if result.get("degraded"):
            return jsonify({"error": "the analysis did not complete, so there is nothing to draw"}), 409
        built = engine.generate_ndc_topology(result["tabs"], result.get("cloud_context", {}))
        if not built["graph_json"]["nodes"]:
            return jsonify({"error": "the analysis found no components to draw"}), 409
        topology_id = str(uuid.uuid4())
        conn = get_connection()
        try:
            conn.execute(
                "INSERT INTO topologies (id, name, description, graph_json, created_at, updated_at) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (topology_id, f"From {upload['filename']}", "Generated by diagram analysis",
                 json.dumps(built["graph_json"]), _now(), _now()),
            )
            for zone in built.get("boundaries", []):
                conn.execute(
                    "INSERT INTO nc_boundaries (id, topology_id, label, classification, color, fill_opacity, "
                    "node_ids, pos_x, pos_y, width, height, notes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (str(uuid.uuid4()), topology_id, zone["label"], zone["classification"], zone["color"],
                     zone["fill_opacity"], json.dumps(zone["node_ids"]), zone["pos_x"], zone["pos_y"],
                     zone["width"], zone["height"], zone["notes"]),
                )
            conn.execute("UPDATE nc_diagram_uploads SET topology_id=%s WHERE id=%s", (topology_id, upload["id"]))
            conn.commit()
        finally:
            conn.close()
        logger.info("diagram analysis %s opened as topology %s", analysis_id, topology_id)
        _audit("DIAGRAM_TO_CANVAS", "topology", topology_id, f"analysis={analysis_id}")
        return jsonify({"topology_id": topology_id, "canvas_url": f"/network/canvas/{topology_id}"})
