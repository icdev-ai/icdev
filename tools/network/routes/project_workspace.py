# CUI // SP-CTI
"""Network Design Canvas -- project workspace routes (ndx-fix-07).

Projects, topology links, milestones, notes, tags, risks, alternatives, BOM,
review boards, business case and case workflow. These routes were dropped from
blueprint.py between 2026-03-31 and 2026-04-02 while the pages kept calling
them; this is that code, restored from a4ff94cef.
"""
from __future__ import annotations

import json
import uuid as _uuid
from html import escape

from flask import jsonify, request

from tools.dashboard.auth import require_role, security_decision_roles
from tools.network.blueprint_helpers import (
    _NDC_LIFECYCLE,
    _audit,
    _crud_create,
    _crud_delete,
    _crud_list,
    _now,
    _row_to_dict,
    nc_login_required,
)
from tools.network.constants import BOM_COSTS
from tools.network.db.init_db import get_connection
from tools.network.routes._common import logger
from tools.network.routes.crud import _signed_in_author


# Number columns: PostgreSQL rejects the empty string the old code stored for a
# blank form field, so a blank is left out and the column default applies.
_NUMERIC = frozenset({
    "weight_pct", "sort_order", "quantity", "unit_cost", "extended_cost", "annual_maint", "license_cost",
    "lead_time_days", "phase_num", "duration_days", "parallel_run", "current_value", "year1_value",
    "year3_value", "year5_value", "growth_rate_pct", "threshold_pct", "hours", "rate_per_hour", "is_contractor",
})


# Rows that exist only as part of one project.
_PROJECT_TABLES = (
    "nc_alt_criteria", "nc_alternatives", "nc_board_reviews", "nc_bom_items", "nc_capacity_projections",
    "nc_case_workflows", "nc_lab_tests", "nc_migration_phases", "nc_project_milestones", "nc_project_notes",
    "nc_project_phases", "nc_project_topologies", "nc_resource_plan", "nc_risks", "nc_safe_bridge",
    "nc_standards_checks",
)


def _create(table, parent_id, data, fields):
    """``_crud_create`` with number fields checked and blank ones omitted."""
    row = {}
    for field in fields:
        value = data.get(field)
        if field not in _NUMERIC:
            row[field] = "" if value is None else value
            continue
        if value not in (None, ""):
            try:
                number = float(value)
            except (TypeError, ValueError):
                return jsonify({"error": f"{field} must be a number"}), 400
            row[field] = int(number) if number.is_integer() else number
    if table == "nc_migration_phases" and "phase_num" not in row:
        return jsonify({"error": "phase_num is required"}), 400
    return _crud_create(table, parent_id, row, list(row))


def register_project_workspace_routes(bp):
    """Register the project workspace routes on the NDC blueprint."""

    _STATUS_GATES = {
        "in_review": {"min_topos": 1},
        "approved": {"min_compliance_pct": 80, "max_cat1": 0},
        "deployed": {"min_compliance_pct": 80, "max_cat1": 0, "require_approved": True},
    }

    def _check_status_gate(conn, pid, old_status, new_status):
        """Check if status transition is allowed. Returns gate result dict."""
        gate = _STATUS_GATES.get(new_status)
        if not gate:
            return {"blocked": False}
        topo_ids = [r[0] for r in conn.execute(
            "SELECT topology_id FROM nc_project_topologies "
            "WHERE project_id=%s", (pid,)
        ).fetchall()]
        failures = []
        # Min topologies
        if gate.get("min_topos") and len(topo_ids) < gate["min_topos"]:
            failures.append(
                f"Need {gate['min_topos']}+ topologies, have {len(topo_ids)}"
            )
        # Compliance checks
        if gate.get("min_compliance_pct") is not None and topo_ids:
            total_p = total_f = 0
            cat1_count = 0
            for tid in topo_ids:
                row = conn.execute(
                    "SELECT passed, failed FROM nc_compliance_checks "
                    "WHERE topology_id=%s ORDER BY ran_at DESC LIMIT 1",
                    (tid,)
                ).fetchone()
                if row:
                    total_p += row[0] or 0
                    total_f += row[1] or 0
                c1 = conn.execute(
                    "SELECT COUNT(*) FROM nc_compliance_findings "
                    "WHERE topology_id=%s AND status='open' "
                    "AND severity='CAT1'", (tid,)
                ).fetchone()
                cat1_count += c1[0] if c1 else 0
            total = total_p + total_f
            pct = round(total_p * 100 / total) if total else 0
            if not total:
                failures.append("No compliance audit on record")
            elif pct < gate["min_compliance_pct"]:
                failures.append(
                    f"Compliance {pct}% < required "
                    f"{gate['min_compliance_pct']}%"
                )
            if gate.get("max_cat1") is not None and cat1_count > gate["max_cat1"]:
                failures.append(
                    f"{cat1_count} CAT1 findings open (max {gate['max_cat1']})"
                )
        # Require previous status
        if gate.get("require_approved") and old_status != "approved":
            failures.append(
                f"Must be 'approved' before deploying (currently '{old_status}')"
            )
        if failures:
            return {"blocked": True, "gate": new_status,
                    "failures": failures,
                    "error": "; ".join(failures)}
        return {"blocked": False}

    def _build_review_package(conn, pid):
        """Build a snapshot of project data for board review."""
        proj = conn.execute(
            "SELECT * FROM nc_projects WHERE id=%s", (pid,)
        ).fetchone()
        proj = _row_to_dict(proj) if proj else {}
        topo_ids = [r[0] for r in conn.execute(
            "SELECT topology_id FROM nc_project_topologies "
            "WHERE project_id=%s", (pid,)
        ).fetchall()]
        # Compliance summary
        total_p = total_f = cat1 = 0
        for tid in topo_ids:
            row = conn.execute(
                "SELECT passed, failed FROM nc_compliance_checks "
                "WHERE topology_id=%s ORDER BY ran_at DESC LIMIT 1",
                (tid,)
            ).fetchone()
            if row:
                total_p += row[0] or 0
                total_f += row[1] or 0
            c1 = conn.execute(
                "SELECT COUNT(*) FROM nc_compliance_findings "
                "WHERE topology_id=%s AND status='open' "
                "AND severity='CAT1'", (tid,)
            ).fetchone()
            cat1 += c1[0] if c1 else 0
        total = total_p + total_f
        comp_pct = round(total_p * 100 / total) if total else None
        # BOM
        total_capex = 0
        total_devices = 0
        for tid in topo_ids:
            trow = conn.execute(
                "SELECT graph_json FROM topologies WHERE id=%s", (tid,)
            ).fetchone()
            if trow:
                try:
                    g = json.loads(trow["graph_json"])
                except Exception:
                    g = {"nodes": []}
                for n in g.get("nodes", []):
                    total_capex += BOM_COSTS.get(
                        n.get("type", ""), 0)
                    total_devices += 1
        # Circuit cost
        cost_row = conn.execute(
            "SELECT COALESCE(SUM(monthly_cost_usd), 0) "
            "FROM nc_circuits WHERE topology_id IN "
            "(SELECT topology_id FROM nc_project_topologies "
            " WHERE project_id=%s)", (pid,)
        ).fetchone()
        circuit_cost = cost_row[0] if cost_row else 0
        # ROI
        bridge = conn.execute(
            "SELECT roi_json, justification, alternatives "
            "FROM nc_safe_bridge WHERE project_id=%s", (pid,)
        ).fetchone()
        roi = {}
        justification = ""
        alternatives = ""
        if bridge:
            try:
                roi = json.loads(bridge["roi_json"] or "{}")
            except Exception:
                pass
            justification = bridge["justification"] or ""
            alternatives = bridge["alternatives"] or ""
        return {
            "project_name": proj.get("name", ""),
            "status": proj.get("status", ""),
            "owner": proj.get("owner", ""),
            "topology_count": len(topo_ids),
            "total_devices": total_devices,
            "compliance_pct": comp_pct,
            "cat1_findings": cat1,
            "total_capex": total_capex,
            "monthly_circuit_cost": circuit_cost,
            "roi": roi,
            "justification": justification,
            "alternatives": alternatives,
            "generated_at": _now(),
        }

    _PROB_SCORE = {"low": 1, "medium": 2, "high": 3}

    _IMPACT_SCORE = {"low": 1, "medium": 2, "high": 3, "critical": 4}

    def _bc_to_markdown(bc):
        """Convert business case dict to Markdown string."""
        p = bc.get("project", {})
        es = bc.get("executive_summary", {})
        lines = [
            f"# Business Case: {p.get('name', 'Untitled')}",
            f"**Owner:** {p.get('owner', '—')} | "
            f"**Status:** {p.get('status', '—')}",
            "",
            p.get("description", ""),
            "",
            "## Executive Summary",
            f"- Topologies: {es.get('topology_count', 0)}",
            f"- Total Devices: {es.get('total_devices', 0)}",
            f"- Compliance: {es.get('compliance_pct', '—')}%"
            if es.get('compliance_pct') is not None else
            "- Compliance: No audits",
            f"- CAT1 Findings: {es.get('cat1_findings', 0)}",
            f"- Est. CapEx: ${es.get('total_capex', 0):,.0f}",
            f"- Monthly Circuit: ${es.get('monthly_circuit_cost', 0):,.0f}/mo",
        ]
        roi = es.get("roi", {})
        if roi.get("capex"):
            lines += [
                "",
                "## ROI Analysis",
                "| Metric | Value |",
                "|--------|-------|",
                f"| CapEx | ${roi.get('capex', 0):,.0f} |",
                f"| Annual OpEx | ${roi.get('opex_annual', 0):,.0f} |",
                f"| Annual Savings | ${roi.get('savings_annual', 0):,.0f} |",
                f"| Payback | {roi.get('payback_months', 0)} months |",
                f"| 5-Year NPV | ${roi.get('npv_5yr', 0):,.0f} |",
            ]
        if es.get("justification"):
            lines += ["", f"**Justification:** {es['justification']}"]
        if es.get("alternatives"):
            lines += [f"**Alternatives:** {es['alternatives']}"]

        # Alternatives matrix
        alt = bc.get("alternatives_analysis", {})
        if alt.get("options"):
            lines += ["", "## Alternatives Analysis"]
            criteria = alt.get("criteria", [])
            header = "| Option | " + " | ".join(
                c.get("name", "") for c in criteria) + " | Total |"
            sep = "|--------|" + "|".join(
                "------" for _ in criteria) + "|-------|"
            lines += [header, sep]
            for o in alt["options"]:
                scores = o.get("scores", {})
                row = f"| {o.get('option_name', '')} "
                for c in criteria:
                    s = scores.get(c.get("name", ""), {})
                    row += f"| {s.get('score', '—')} "
                row += f"| **{o.get('total_score', 0)}** |"
                lines.append(row)

        # Risks
        risks = bc.get("risk_register", [])
        if risks:
            lines += [
                "", "## Risk Register",
                "| Risk | Category | Prob | Impact | Score | Mitigation | Status |",
                "|------|----------|------|--------|-------|------------|--------|",
            ]
            for r in risks:
                lines.append(
                    f"| {r.get('title', '')} | {r.get('category', '')} "
                    f"| {r.get('probability', '')} | {r.get('impact', '')} "
                    f"| {r.get('risk_score', 0)} | {r.get('mitigation', '')} "
                    f"| {r.get('status', '')} |"
                )

        # BOM
        bom = bc.get("detailed_bom", {})
        if bom.get("items"):
            lines += [
                "", "## Bill of Materials",
                "| Vendor | Model | Qty | Unit $ | Ext $ | Maint/yr | Lead Days |",
                "|--------|-------|-----|--------|-------|----------|-----------|",
            ]
            for it in bom["items"]:
                lines.append(
                    f"| {it.get('vendor', '')} | {it.get('model', '')} "
                    f"| {it.get('quantity', 0)} "
                    f"| ${it.get('unit_cost', 0):,.0f} "
                    f"| ${it.get('extended_cost', 0):,.0f} "
                    f"| ${it.get('annual_maint', 0):,.0f} "
                    f"| {it.get('lead_time_days', 0)} |"
                )
            lines.append(
                f"\n**Total Hardware:** ${bom.get('hardware_total', 0):,.0f} "
                f"| **Annual Maintenance:** ${bom.get('annual_maintenance', 0):,.0f}"
            )

        # Capacity
        caps = bc.get("capacity_projections", [])
        if caps:
            lines += [
                "", "## Capacity Projections",
                "| Metric | Current | Year 1 | Year 3 | Year 5 | Growth % |",
                "|--------|---------|--------|--------|--------|----------|",
            ]
            for c in caps:
                lines.append(
                    f"| {c.get('metric_name', '')} "
                    f"| {c.get('current_value', 0)} "
                    f"| {c.get('year1_value', 0)} "
                    f"| {c.get('year3_value', 0)} "
                    f"| {c.get('year5_value', 0)} "
                    f"| {c.get('growth_rate_pct', 0)}% |"
                )

        # Migration
        mig = bc.get("migration_plan", [])
        if mig:
            lines += [
                "", "## Migration/Cutover Plan",
                "| Phase | Title | Duration | Parallel | Rollback |",
                "|-------|-------|----------|----------|----------|",
            ]
            for m in mig:
                lines.append(
                    f"| {m.get('phase_num', '')} | {m.get('title', '')} "
                    f"| {m.get('duration_days', 0)} days "
                    f"| {'Yes' if m.get('parallel_run') else 'No'} "
                    f"| {m.get('rollback_criteria', '')} |"
                )

        # Lab tests
        labs = bc.get("lab_test_results", [])
        if labs:
            lines += [
                "", "## Lab Test Results",
                "| Test | Category | Result | Tester |",
                "|------|----------|--------|--------|",
            ]
            for t in labs:
                lines.append(
                    f"| {t.get('test_name', '')} | {t.get('category', '')} "
                    f"| {t.get('result', '')} | {t.get('tested_by', '')} |"
                )

        # Standards
        stds = bc.get("standards_alignment", [])
        if stds:
            lines += [
                "", "## Standards Alignment",
                "| Standard | Check | Status |",
                "|----------|-------|--------|",
            ]
            for s in stds:
                lines.append(
                    f"| {s.get('standard', '')} | {s.get('check_item', '')} "
                    f"| {s.get('status', '')} |"
                )

        # Resources
        rp = bc.get("resource_plan", {})
        if rp.get("resources"):
            lines += [
                "", "## Resource Plan",
                "| Phase | Role | Name | Hours | Rate | Cost |",
                "|-------|------|------|-------|------|------|",
            ]
            for r in rp["resources"]:
                cost = (r.get("hours") or 0) * (r.get("rate_per_hour") or 0)
                lines.append(
                    f"| {r.get('phase', '')} | {r.get('role', '')} "
                    f"| {r.get('name', '')} | {r.get('hours', 0)} "
                    f"| ${r.get('rate_per_hour', 0):,.0f} "
                    f"| ${cost:,.0f} |"
                )
            lines.append(
                f"\n**Total Labor:** ${rp.get('total_labor_cost', 0):,.0f}"
            )

        lines += [
            "", "---",
            f"*Generated: {bc.get('generated_at', '')} — ICDEV™ Network Design Canvas*",
        ]
        return "\n".join(lines)

    def _md_to_html(md_text):
        """Simple Markdown to HTML conversion (tables + headers)."""
        html = ["<!DOCTYPE html><html><head><meta charset='utf-8'>",
                "<style>body{font-family:Segoe UI,sans-serif;max-width:900px;margin:40px auto;color:#222;line-height:1.6;}",
                "table{border-collapse:collapse;width:100%;margin:12px 0;}",
                "th,td{border:1px solid #ccc;padding:6px 10px;text-align:left;font-size:13px;}",
                "th{background:#f5f5f5;font-weight:600;}",
                "h1{color:#1a1a2e;border-bottom:2px solid #e94560;padding-bottom:8px;}",
                "h2{color:#0f3460;margin-top:24px;}",
                "strong{color:#333;}</style></head><body>"]
        in_table = False
        for line in md_text.split("\n"):
            line = escape(line, quote=False)  # names and notes are user input
            if line.startswith("# "):
                html.append(f"<h1>{line[2:]}</h1>")
            elif line.startswith("## "):
                html.append(f"<h2>{line[3:]}</h2>")
            elif line.startswith("|") and "---" in line:
                continue  # skip separator
            elif line.startswith("|"):
                if not in_table:
                    html.append("<table><tr>")
                    in_table = True
                    cells = [c.strip() for c in line.split("|")[1:-1]]
                    html.append("".join(
                        f"<th>{c}</th>" for c in cells))
                    html.append("</tr>")
                else:
                    cells = [c.strip() for c in line.split("|")[1:-1]]
                    html.append("<tr>" + "".join(
                        f"<td>{c}</td>" for c in cells) + "</tr>")
            else:
                if in_table:
                    html.append("</table>")
                    in_table = False
                if line.startswith("- "):
                    html.append(f"<li>{line[2:]}</li>")
                elif line.startswith("**") and line.endswith("**"):
                    html.append(f"<p><strong>{line[2:-2]}</strong></p>")
                elif line.strip():
                    html.append(f"<p>{line}</p>")
        if in_table:
            html.append("</table>")
        html.append("</body></html>")
        return "\n".join(html)

    def _bc_to_docx(bc):
        """Generate DOCX bytes from business case dict."""
        from docx import Document
        from docx.shared import Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        import io

        doc = Document()
        style = doc.styles['Normal']
        style.font.name = 'Calibri'
        style.font.size = Pt(11)

        p = bc.get("project", {})
        es = bc.get("executive_summary", {})

        doc.add_heading(f"Business Case: {p.get('name', '')}", 0)
        doc.add_paragraph(
            f"Owner: {p.get('owner', '—')} | "
            f"Status: {p.get('status', '—')}")
        if p.get("description"):
            doc.add_paragraph(p["description"])

        # Executive Summary
        doc.add_heading("Executive Summary", level=1)
        tbl = doc.add_table(rows=1, cols=2)
        tbl.style = 'Light Grid Accent 1'
        for label, val in [
            ("Topologies", es.get("topology_count", 0)),
            ("Devices", es.get("total_devices", 0)),
            ("Compliance", f"{es.get('compliance_pct', '—')}%"),
            ("CAT1 Findings", es.get("cat1_findings", 0)),
            ("Est. CapEx", f"${es.get('total_capex', 0):,.0f}"),
            ("Circuit OpEx", f"${es.get('monthly_circuit_cost', 0):,.0f}/mo"),
        ]:
            row = tbl.add_row().cells
            row[0].text = str(label)
            row[1].text = str(val)

        # ROI
        roi = es.get("roi", {})
        if roi.get("capex"):
            doc.add_heading("ROI Analysis", level=1)
            tbl = doc.add_table(rows=1, cols=2)
            tbl.style = 'Light Grid Accent 1'
            for label, val in [
                ("CapEx", f"${roi.get('capex', 0):,.0f}"),
                ("Annual OpEx", f"${roi.get('opex_annual', 0):,.0f}"),
                ("Annual Savings", f"${roi.get('savings_annual', 0):,.0f}"),
                ("Payback", f"{roi.get('payback_months', 0)} months"),
                ("5-Year NPV", f"${roi.get('npv_5yr', 0):,.0f}"),
            ]:
                row = tbl.add_row().cells
                row[0].text = str(label)
                row[1].text = str(val)

        # Alternatives
        alt = bc.get("alternatives_analysis", {})
        if alt.get("options"):
            doc.add_heading("Alternatives Analysis", level=1)
            criteria = alt.get("criteria", [])
            cols = ["Option"] + [c.get("name", "") for c in criteria] + ["Total"]
            tbl = doc.add_table(rows=1, cols=len(cols))
            tbl.style = 'Light Grid Accent 1'
            for i, h in enumerate(cols):
                tbl.rows[0].cells[i].text = h
            for o in alt["options"]:
                row = tbl.add_row().cells
                row[0].text = o.get("option_name", "")
                scores = o.get("scores", {})
                for j, c in enumerate(criteria):
                    s = scores.get(c.get("name", ""), {})
                    row[j + 1].text = str(s.get("score", "—"))
                row[len(cols) - 1].text = str(o.get("total_score", 0))

        # Risks
        risks = bc.get("risk_register", [])
        if risks:
            doc.add_heading("Risk Register", level=1)
            tbl = doc.add_table(rows=1, cols=5)
            tbl.style = 'Light Grid Accent 1'
            for i, h in enumerate(["Risk", "Prob", "Impact", "Score", "Mitigation"]):
                tbl.rows[0].cells[i].text = h
            for r in risks:
                row = tbl.add_row().cells
                row[0].text = r.get("title", "")
                row[1].text = r.get("probability", "")
                row[2].text = r.get("impact", "")
                row[3].text = str(r.get("risk_score", 0))
                row[4].text = r.get("mitigation", "")

        # BOM
        bom = bc.get("detailed_bom", {})
        if bom.get("items"):
            doc.add_heading("Bill of Materials", level=1)
            tbl = doc.add_table(rows=1, cols=6)
            tbl.style = 'Light Grid Accent 1'
            for i, h in enumerate(["Vendor", "Model", "Qty", "Unit $", "Ext $", "Lead Days"]):
                tbl.rows[0].cells[i].text = h
            for it in bom["items"]:
                row = tbl.add_row().cells
                row[0].text = it.get("vendor", "")
                row[1].text = it.get("model", "")
                row[2].text = str(it.get("quantity", 0))
                row[3].text = f"${it.get('unit_cost', 0):,.0f}"
                row[4].text = f"${it.get('extended_cost', 0):,.0f}"
                row[5].text = str(it.get("lead_time_days", 0))

        # Capacity
        caps = bc.get("capacity_projections", [])
        if caps:
            doc.add_heading("Capacity Projections", level=1)
            tbl = doc.add_table(rows=1, cols=5)
            tbl.style = 'Light Grid Accent 1'
            for i, h in enumerate(["Metric", "Current", "Year 1", "Year 3", "Year 5"]):
                tbl.rows[0].cells[i].text = h
            for c in caps:
                row = tbl.add_row().cells
                row[0].text = c.get("metric_name", "")
                row[1].text = str(c.get("current_value", 0))
                row[2].text = str(c.get("year1_value", 0))
                row[3].text = str(c.get("year3_value", 0))
                row[4].text = str(c.get("year5_value", 0))

        # Footer
        doc.add_paragraph("")
        footer = doc.add_paragraph()
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = footer.add_run(
            f"Generated: {bc.get('generated_at', '')} — ICDEV™")
        run.font.size = Pt(9)
        run.font.italic = True

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    @bp.route("/api/projects", methods=["POST"])
    @nc_login_required
    def nc_api_create_project():
        data = request.get_json(force=True, silent=True) or {}
        pid = str(_uuid.uuid4())
        now = _now()
        conn = get_connection()
        conn.execute(
            "INSERT INTO nc_projects (id, name, customer_id, description, status, owner, created_at, updated_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (pid, data.get("name", "Untitled Project"), data.get("customer_id"),
             data.get("description", ""), data.get("status", "draft"),
             data.get("owner", ""), now, now)
        )
        conn.commit()
        conn.close()
        _audit("CREATE", "project", pid, data.get("name", ""))
        return jsonify({"id": pid}), 201

    @bp.route("/api/projects/<pid>", methods=["PUT"])
    @nc_login_required
    def nc_api_update_project(pid):
        data = request.get_json(force=True, silent=True) or {}
        conn = get_connection()

        # P3: Gate-checked status transitions
        new_status = data.get("status")
        if new_status:
            old_row = conn.execute(
                "SELECT status FROM nc_projects WHERE id=%s", (pid,)
            ).fetchone()
            old_status = old_row[0] if old_row else "draft"
            gate_result = _check_status_gate(
                conn, pid, old_status, new_status
            )
            if gate_result.get("blocked"):
                conn.close()
                return jsonify(gate_result), 422

        allowed = ["name", "customer_id", "description", "status", "owner"]
        fields, values = [], []
        for k in allowed:
            if k in data:
                fields.append(f"{k}=%s")
                values.append(data[k])
        if not fields:
            conn.close()
            return jsonify({"error": "No fields"}), 400
        fields.append("updated_at=%s")
        values.append(_now())
        values.append(pid)
        conn.execute(f"UPDATE nc_projects SET {', '.join(fields)} WHERE id=%s", values)  # nosec B608 -- table/column names are internal constants, not user input
        conn.commit()
        conn.close()
        _audit("UPDATE", "project", pid)
        return jsonify({"ok": True})

    @bp.route("/api/projects/<pid>", methods=["DELETE"])
    @require_role("admin", jwt=True)  # removes a project shared by every user
    def nc_api_delete_project(pid):
        conn = get_connection()
        try:
            # Records in their own right: the project must be detached from them first.
            linked = [
                label for table, label in (
                    ("nc_peering_agreements", "peering agreements"),
                    ("nc_lessons_learned", "lessons learned"),
                    ("nc_innovation_ideas", "innovation ideas"),
                )
                if conn.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id=%s", (pid,)).fetchone()[0]  # nosec B608
            ]
            if linked:
                return jsonify({"error": "Project is still referenced by " + ", ".join(linked)}), 409
            conn.execute(
                "DELETE FROM nc_case_history WHERE workflow_id IN "
                "(SELECT id FROM nc_case_workflows WHERE project_id=%s)", (pid,))
            conn.execute("DELETE FROM nc_interconnects WHERE src_project_id=%s OR dst_project_id=%s", (pid, pid))
            conn.execute("DELETE FROM nc_tags WHERE entity_type='project' AND entity_id=%s", (pid,))
            for table in _PROJECT_TABLES:
                conn.execute(f"DELETE FROM {table} WHERE project_id=%s", (pid,))  # nosec B608 -- constant names
            conn.execute("DELETE FROM nc_projects WHERE id=%s", (pid,))
            conn.commit()
        finally:
            conn.close()
        _audit("DELETE", "project", pid)
        return jsonify({"deleted": pid})

    @bp.route("/api/projects/<pid>/topologies", methods=["POST"])
    @nc_login_required
    def nc_api_link_topology(pid):
        data = request.get_json(force=True, silent=True) or {}
        topo_id = data.get("topology_id")
        if not topo_id:
            return jsonify({"error": "topology_id required"}), 400
        conn = get_connection()
        try:
            conn.execute("INSERT OR IGNORE INTO nc_project_topologies (project_id, topology_id) VALUES (%s,%s)", (pid, topo_id))
            conn.commit()
        except Exception as exc:
            logger.warning("linking topology %s to project %s failed: %s", topo_id, pid, exc)
            return jsonify({"error": "Could not link that topology to the project"}), 400
        finally:
            conn.close()
        _audit("LINK", "project_topology", pid, topo_id)
        return jsonify({"ok": True})

    @bp.route("/api/projects/<pid>/topologies/<topo_id>", methods=["DELETE"])
    @nc_login_required
    def nc_api_unlink_topology(pid, topo_id):
        conn = get_connection()
        conn.execute("DELETE FROM nc_project_topologies WHERE project_id=%s AND topology_id=%s", (pid, topo_id))
        conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @bp.route("/api/projects/<pid>/milestones", methods=["GET"])
    @nc_login_required
    def nc_api_list_milestones(pid):
        conn = get_connection()
        rows = conn.execute(
            "SELECT * FROM nc_project_milestones "
            "WHERE project_id=%s ORDER BY due_date", (pid,)
        ).fetchall()
        conn.close()
        return jsonify([_row_to_dict(r) for r in rows])

    @bp.route("/api/projects/<pid>/milestones", methods=["POST"])
    @nc_login_required
    def nc_api_create_milestone(pid):
        data = request.get_json(force=True, silent=True) or {}
        mid = str(_uuid.uuid4())
        conn = get_connection()
        conn.execute(
            "INSERT INTO nc_project_milestones "
            "(id, project_id, title, due_date, status, notes, created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (mid, pid, data.get("title", "Milestone"),
             data.get("due_date"), data.get("status", "pending"),
             data.get("notes", ""), _now())
        )
        conn.commit()
        conn.close()
        _audit("CREATE", "milestone", mid, data.get("title", ""))
        return jsonify({"id": mid}), 201

    @bp.route("/api/milestones/<mid>", methods=["PUT"])
    @nc_login_required
    def nc_api_update_milestone(mid):
        data = request.get_json(force=True, silent=True) or {}
        conn = get_connection()
        allowed = ["title", "due_date", "status", "notes"]
        fields, values = [], []
        for k in allowed:
            if k in data:
                fields.append(f"{k}=%s")
                values.append(data[k])
        if fields:
            values.append(mid)
            conn.execute(
                f"UPDATE nc_project_milestones "  # nosec B608
                f"SET {', '.join(fields)} WHERE id=%s", values
            )
            conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @bp.route("/api/milestones/<mid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_milestone(mid):
        conn = get_connection()
        conn.execute("DELETE FROM nc_project_milestones WHERE id=%s", (mid,))
        conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @bp.route("/api/projects/<pid>/notes", methods=["GET"])
    @nc_login_required
    def nc_api_list_notes(pid):
        conn = get_connection()
        rows = conn.execute(
            "SELECT * FROM nc_project_notes "
            "WHERE project_id=%s ORDER BY created_at DESC", (pid,)
        ).fetchall()
        conn.close()
        return jsonify([_row_to_dict(r) for r in rows])

    @bp.route("/api/projects/<pid>/notes", methods=["POST"])
    @nc_login_required
    def nc_api_create_note(pid):
        data = request.get_json(force=True, silent=True) or {}
        nid = str(_uuid.uuid4())
        author = _signed_in_author()  # never taken from the body
        conn = get_connection()
        conn.execute(
            "INSERT INTO nc_project_notes "
            "(id, project_id, author, body, created_at) VALUES (%s,%s,%s,%s,%s)",
            (nid, pid, author, data.get("body", ""), _now())
        )
        conn.commit()
        conn.close()
        _audit("CREATE", "note", nid)
        return jsonify({"id": nid}), 201

    @bp.route("/api/notes/<nid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_note(nid):
        conn = get_connection()
        conn.execute("DELETE FROM nc_project_notes WHERE id=%s", (nid,))
        conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @bp.route("/api/tags/<entity_type>/<entity_id>", methods=["GET"])
    @nc_login_required
    def nc_api_list_tags(entity_type, entity_id):
        conn = get_connection()
        rows = conn.execute(
            "SELECT tag FROM nc_tags "
            "WHERE entity_type=%s AND entity_id=%s ORDER BY tag",
            (entity_type, entity_id)
        ).fetchall()
        conn.close()
        return jsonify([r[0] for r in rows])

    @bp.route("/api/tags/<entity_type>/<entity_id>", methods=["POST"])
    @nc_login_required
    def nc_api_add_tag(entity_type, entity_id):
        data = request.get_json(force=True, silent=True) or {}
        tag = (data.get("tag") or "").strip().lower()
        if not tag:
            return jsonify({"error": "tag required"}), 400
        conn = get_connection()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO nc_tags "
                "(id, entity_type, entity_id, tag, created_at) "
                "VALUES (%s,%s,%s,%s,%s)",
                (str(_uuid.uuid4()), entity_type, entity_id, tag, _now())
            )
            conn.commit()
        except Exception as exc:
            logger.warning("adding a tag to %s %s failed: %s", entity_type, entity_id, exc)
            return jsonify({"error": "Could not add the tag"}), 400
        finally:
            conn.close()
        return jsonify({"ok": True}), 201

    @bp.route("/api/tags/<entity_type>/<entity_id>/<tag>",
              methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_tag(entity_type, entity_id, tag):
        conn = get_connection()
        conn.execute(
            "DELETE FROM nc_tags "
            "WHERE entity_type=%s AND entity_id=%s AND tag=%s",
            (entity_type, entity_id, tag)
        )
        conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @bp.route("/api/search", methods=["GET"])
    @nc_login_required
    def nc_api_search():
        q = request.args.get("q", "").strip()
        if not q or len(q) < 2:
            return jsonify({"results": []})
        like = f"%{q}%"
        conn = get_connection()
        results = []
        # Projects
        for r in conn.execute(
            "SELECT id, name, 'project' AS type FROM nc_projects "
            "WHERE LOWER(name) LIKE LOWER(%s)", (like,)
        ).fetchall():
            results.append(_row_to_dict(r))
        # Topologies
        for r in conn.execute(
            "SELECT id, name, 'topology' AS type FROM topologies "
            "WHERE LOWER(name) LIKE LOWER(%s)", (like,)
        ).fetchall():
            results.append(_row_to_dict(r))
        # Circuits
        for r in conn.execute(
            "SELECT id, circuit_id AS name, 'circuit' AS type "
            "FROM nc_circuits WHERE LOWER(circuit_id) LIKE LOWER(%s) OR LOWER(carrier) LIKE LOWER(%s)",
            (like, like)
        ).fetchall():
            results.append(_row_to_dict(r))
        # Tags
        for r in conn.execute(
            "SELECT DISTINCT entity_type, entity_id, tag AS name "
            "FROM nc_tags WHERE LOWER(tag) LIKE LOWER(%s)", (like,)
        ).fetchall():
            results.append({
                "type": f"tag:{r[0]}", "id": r[1], "name": r[2]
            })
        conn.close()
        return jsonify({"results": results[:50], "query": q})

    @bp.route("/api/projects/<pid>/topologies/<topo_id>/assignee",
              methods=["PUT"])
    @nc_login_required
    def nc_api_set_assignee(pid, topo_id):
        data = request.get_json(force=True, silent=True) or {}
        conn = get_connection()
        conn.execute(
            "UPDATE nc_project_topologies SET assignee=%s "
            "WHERE project_id=%s AND topology_id=%s",
            (data.get("assignee", ""), pid, topo_id)
        )
        conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @bp.route("/api/projects/<pid>/gate-check", methods=["POST"])
    @nc_login_required
    def nc_api_gate_check(pid):
        data = request.get_json(force=True, silent=True) or {}
        target = data.get("target_status", "approved")
        conn = get_connection()
        old_row = conn.execute(
            "SELECT status FROM nc_projects WHERE id=%s", (pid,)
        ).fetchone()
        old_status = old_row[0] if old_row else "draft"
        result = _check_status_gate(conn, pid, old_status, target)
        conn.close()
        return jsonify(result)

    @bp.route("/api/project-templates", methods=["GET"])
    @nc_login_required
    def nc_api_list_project_templates():
        conn = get_connection()
        rows = conn.execute(
            "SELECT id, name, description, created_by, created_at "
            "FROM nc_project_templates ORDER BY name"
        ).fetchall()
        conn.close()
        return jsonify([_row_to_dict(r) for r in rows])

    @bp.route("/api/project-templates", methods=["POST"])
    @nc_login_required
    def nc_api_save_project_template():
        """Save current project structure as reusable template."""
        data = request.get_json(force=True, silent=True) or {}
        pid = data.get("project_id")
        tpl_name = data.get("name", "Untitled Template")
        if not pid:
            return jsonify({"error": "project_id required"}), 400
        conn = get_connection()
        proj = conn.execute(
            "SELECT * FROM nc_projects WHERE id=%s", (pid,)
        ).fetchone()
        if not proj:
            conn.close()
            return jsonify({"error": "Project not found"}), 404
        proj = _row_to_dict(proj)
        topos = []
        for r in conn.execute(
            "SELECT t.name, t.description, t.classification, "
            "t.graph_json FROM topologies t "
            "JOIN nc_project_topologies pt ON pt.topology_id=t.id "
            "WHERE pt.project_id=%s", (pid,)
        ).fetchall():
            topos.append(_row_to_dict(r))
        structure = {
            "project_name": proj["name"],
            "description": proj.get("description", ""),
            "topologies": topos,
        }
        tid = str(_uuid.uuid4())
        conn.execute(
            "INSERT INTO nc_project_templates "
            "(id, name, description, structure_json, created_by, "
            " created_at) VALUES (%s,%s,%s,%s,%s,%s)",
            (tid, tpl_name, data.get("description", ""),
             json.dumps(structure), data.get("created_by", ""), _now())
        )
        conn.commit()
        conn.close()
        _audit("CREATE", "project_template", tid, tpl_name)
        return jsonify({"id": tid}), 201

    @bp.route("/api/project-templates/<tid>/load", methods=["POST"])
    @nc_login_required
    def nc_api_load_project_template(tid):
        """Create a new project from a saved template."""
        data = request.get_json(force=True, silent=True) or {}
        conn = get_connection()
        tpl = conn.execute(
            "SELECT * FROM nc_project_templates WHERE id=%s", (tid,)
        ).fetchone()
        if not tpl:
            conn.close()
            return jsonify({"error": "Template not found"}), 404
        tpl = _row_to_dict(tpl)
        try:
            structure = json.loads(tpl["structure_json"])
        except Exception:
            conn.close()
            return jsonify({"error": "Bad template data"}), 500
        now = _now()
        new_pid = str(_uuid.uuid4())
        proj_name = data.get("name") or structure.get(
            "project_name", "From Template"
        )
        conn.execute(
            "INSERT INTO nc_projects "
            "(id, name, description, status, owner, "
            " created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (new_pid, proj_name,
             structure.get("description", ""), "draft",
             data.get("owner", ""), now, now)
        )
        topo_count = 0
        for t in structure.get("topologies", []):
            new_tid = str(_uuid.uuid4())
            conn.execute(
                "INSERT INTO topologies "
                "(id, name, description, graph_json, classification, "
                " created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (new_tid, t.get("name", "Untitled"),
                 t.get("description", ""),
                 t.get("graph_json", '{"nodes":[],"edges":[]}'),
                 t.get("classification", "public"), now, now)
            )
            conn.execute(
                "INSERT INTO nc_project_topologies "
                "(project_id, topology_id) VALUES (%s,%s)",
                (new_pid, new_tid)
            )
            topo_count += 1
        conn.commit()
        conn.close()
        _audit("CREATE", "project", new_pid,
               f"From template {tpl['name']}")
        return jsonify({
            "id": new_pid, "name": proj_name,
            "topologies_created": topo_count
        }), 201

    @bp.route("/api/project-templates/<tid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_project_template(tid):
        conn = get_connection()
        conn.execute(
            "DELETE FROM nc_project_templates WHERE id=%s", (tid,)
        )
        conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @bp.route("/api/review-boards", methods=["GET"])
    @nc_login_required
    def nc_api_list_review_boards():
        conn = get_connection()
        rows = conn.execute(
            "SELECT * FROM nc_review_boards ORDER BY sort_order"
        ).fetchall()
        conn.close()
        return jsonify([_row_to_dict(r) for r in rows])

    @bp.route("/api/projects/<pid>/reviews", methods=["GET"])
    @nc_login_required
    def nc_api_list_reviews(pid):
        conn = get_connection()
        rows = conn.execute(
            "SELECT br.*, rb.name AS board_name, rb.short_name "
            "FROM nc_board_reviews br "
            "JOIN nc_review_boards rb ON rb.id=br.board_id "
            "WHERE br.project_id=%s ORDER BY rb.sort_order, br.phase",
            (pid,)
        ).fetchall()
        conn.close()
        return jsonify([_row_to_dict(r) for r in rows])

    @bp.route("/api/projects/<pid>/reviews", methods=["POST"])
    @nc_login_required
    def nc_api_create_review(pid):
        data = request.get_json(force=True, silent=True) or {}
        board_id = data.get("board_id")
        if not board_id:
            return jsonify({"error": "board_id required"}), 400
        conn = get_connection()
        rid = str(_uuid.uuid4())
        now = _now()

        # Auto-generate review package from project data
        package = _build_review_package(conn, pid)

        conn.execute(
            "INSERT INTO nc_board_reviews "
            "(id, project_id, board_id, phase, status, "
            " scheduled_date, reviewer_names, package_json, "
            " created_at, updated_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (rid, pid, board_id,
             data.get("phase", 1), "pending",
             data.get("scheduled_date"),
             json.dumps(data.get("reviewers", [])),
             json.dumps(package), now, now)
        )
        conn.commit()
        conn.close()
        _audit("CREATE", "board_review", rid,
               f"board={board_id} phase={data.get('phase', 1)}")
        return jsonify({"id": rid, "package": package}), 201

    @bp.route("/api/reviews/<rid>/decide", methods=["POST"])
    @require_role(*security_decision_roles(), jwt=True)  # a board decision is a security decision
    def nc_api_review_decide(rid):
        data = request.get_json(force=True, silent=True) or {}
        decision = data.get("decision")
        if decision not in ("approved", "rejected", "deferred",
                            "conditional"):
            return jsonify({"error": "Invalid decision"}), 400
        conn = get_connection()
        now = _now()
        conn.execute(
            "UPDATE nc_board_reviews SET decision=%s, "
            "decision_notes=%s, conditions=%s, status=%s, "
            "presented_date=%s, updated_at=%s WHERE id=%s",
            (decision, data.get("notes", ""),
             json.dumps(data.get("conditions", [])),
             decision, now, now, rid)
        )
        conn.commit()
        conn.close()
        _audit("REVIEW_DECISION", "board_review", rid,
               f"decision={decision}")
        return jsonify({"ok": True, "decision": decision})

    @bp.route("/api/projects/<pid>/pipeline", methods=["GET"])
    @nc_login_required
    def nc_api_project_pipeline(pid):
        """Full pipeline view: phases + board reviews + SAFe bridge."""
        conn = get_connection()
        boards = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_review_boards ORDER BY sort_order"
        ).fetchall()]
        reviews = [_row_to_dict(r) for r in conn.execute(
            "SELECT br.*, rb.name AS board_name, rb.short_name "
            "FROM nc_board_reviews br "
            "JOIN nc_review_boards rb ON rb.id=br.board_id "
            "WHERE br.project_id=%s ORDER BY rb.sort_order, br.phase",
            (pid,)
        ).fetchall()]
        phases = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_project_phases WHERE project_id=%s "
            "ORDER BY phase_num", (pid,)
        ).fetchall()]
        bridge = conn.execute(
            "SELECT * FROM nc_safe_bridge WHERE project_id=%s", (pid,)
        ).fetchone()
        bridge = _row_to_dict(bridge) if bridge else None
        conn.close()
        return jsonify({
            "boards": boards, "reviews": reviews,
            "phases": phases, "bridge": bridge,
        })

    @bp.route("/api/projects/<pid>/roi", methods=["PUT"])
    @nc_login_required
    def nc_api_update_roi(pid):
        data = request.get_json(force=True, silent=True) or {}
        conn = get_connection()
        bridge = conn.execute(
            "SELECT id FROM nc_safe_bridge WHERE project_id=%s", (pid,)
        ).fetchone()
        now = _now()
        capex = data.get("capex", 0)
        opex = data.get("opex_annual", 0)
        savings = data.get("savings_annual", 0)
        net_annual = savings - opex
        payback = round(capex / net_annual * 12) if net_annual > 0 else 0
        # Simple 5-year NPV at 7% discount
        npv = -capex
        for yr in range(1, 6):
            npv += net_annual / (1.07 ** yr)
        npv = round(npv)
        roi_json = json.dumps({
            "capex": capex, "opex_annual": opex,
            "savings_annual": savings,
            "payback_months": payback, "npv_5yr": npv,
        })
        if bridge:
            conn.execute(
                "UPDATE nc_safe_bridge SET roi_json=%s, "
                "justification=%s, alternatives=%s, updated_at=%s "
                "WHERE project_id=%s",
                (roi_json, data.get("justification", ""),
                 data.get("alternatives", ""), now, pid)
            )
        else:
            conn.execute(
                "INSERT INTO nc_safe_bridge "
                "(id, project_id, roi_json, justification, "
                " alternatives, created_at, updated_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (str(_uuid.uuid4()), pid, roi_json,
                 data.get("justification", ""),
                 data.get("alternatives", ""), now, now)
            )
        conn.commit()
        conn.close()
        return jsonify({"roi": json.loads(roi_json)})

    @bp.route("/api/projects/<pid>/init-phases", methods=["POST"])
    @nc_login_required
    def nc_api_init_phases(pid):
        conn = get_connection()
        existing = conn.execute(
            "SELECT COUNT(*) FROM nc_project_phases WHERE project_id=%s",
            (pid,)
        ).fetchone()[0]
        if existing:
            conn.close()
            return jsonify({"error": "Phases already initialized"}), 409
        now = _now()
        phase_defs = [
            (1, "Concept"), (2, "Design"),
            (3, "Approval"), (4, "Post-Deploy"),
        ]
        for num, name in phase_defs:
            conn.execute(
                "INSERT INTO nc_project_phases "
                "(id, project_id, phase_num, phase_name, status, "
                " entered_at, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (str(_uuid.uuid4()), pid, num, name,
                 "active" if num == 1 else "pending",
                 now if num == 1 else None, now)
            )
        conn.commit()
        conn.close()
        _audit("INIT_PHASES", "project", pid)
        return jsonify({"ok": True, "phases": 4}), 201

    @bp.route("/api/interconnects", methods=["GET"])
    @nc_login_required
    def nc_api_list_interconnects():
        conn = get_connection()
        rows = conn.execute(
            "SELECT ic.*, "
            "sp.name AS src_project_name, "
            "dp.name AS dst_project_name, "
            "st.name AS src_topology_name, "
            "dt.name AS dst_topology_name "
            "FROM nc_interconnects ic "
            "LEFT JOIN nc_projects sp ON sp.id=ic.src_project_id "
            "LEFT JOIN nc_projects dp ON dp.id=ic.dst_project_id "
            "LEFT JOIN topologies st ON st.id=ic.src_topology_id "
            "LEFT JOIN topologies dt ON dt.id=ic.dst_topology_id "
            "ORDER BY ic.created_at"
        ).fetchall()
        conn.close()
        return jsonify([_row_to_dict(r) for r in rows])

    @bp.route("/api/projects/<pid>/impact", methods=["GET"])
    @nc_login_required
    def nc_api_impact_analysis(pid):
        """Analyze which projects are affected if this project changes,
        via interconnect graph traversal."""
        conn = get_connection()
        proj = conn.execute(
            "SELECT id, name, status FROM nc_projects WHERE id=%s",
            (pid,)
        ).fetchone()
        if not proj:
            conn.close()
            return jsonify({"error": "Not found"}), 404
        proj = _row_to_dict(proj)

        # Build interconnect graph (adjacency list)
        all_ics = conn.execute(
            "SELECT ic.*, "
            "sp.name AS src_name, dp.name AS dst_name "
            "FROM nc_interconnects ic "
            "LEFT JOIN nc_projects sp ON sp.id=ic.src_project_id "
            "LEFT JOIN nc_projects dp ON dp.id=ic.dst_project_id"
        ).fetchall()

        adj = {}  # project_id -> [{peer_id, circuit, protocol, bw}]
        for ic in all_ics:
            ic = _row_to_dict(ic)
            src = ic.get("src_project_id")
            dst = ic.get("dst_project_id")
            if src and dst:
                adj.setdefault(src, []).append({
                    "peer_id": dst,
                    "peer_name": ic.get("dst_name", ""),
                    "circuit_id": ic.get("circuit_id", ""),
                    "protocol": ic.get("protocol", ""),
                    "bandwidth": ic.get("bandwidth", ""),
                    "direction": "outbound",
                })
                adj.setdefault(dst, []).append({
                    "peer_id": src,
                    "peer_name": ic.get("src_name", ""),
                    "circuit_id": ic.get("circuit_id", ""),
                    "protocol": ic.get("protocol", ""),
                    "bandwidth": ic.get("bandwidth", ""),
                    "direction": "inbound",
                })

        # BFS from this project to find all affected
        visited = {pid}
        queue = [pid]
        affected = []
        depth_map = {pid: 0}
        while queue:
            current = queue.pop(0)
            for link in adj.get(current, []):
                peer = link["peer_id"]
                if peer not in visited:
                    visited.add(peer)
                    queue.append(peer)
                    depth_map[peer] = depth_map[current] + 1
                    affected.append({
                        "project_id": peer,
                        "project_name": link["peer_name"],
                        "via_circuit": link["circuit_id"],
                        "protocol": link["protocol"],
                        "bandwidth": link["bandwidth"],
                        "hop_distance": depth_map[peer],
                        "impact": "direct" if depth_map[peer] == 1
                                  else "indirect",
                    })

        # Shared resources (IPAM/circuits that overlap)
        topo_ids = [r[0] for r in conn.execute(
            "SELECT topology_id FROM nc_project_topologies "
            "WHERE project_id=%s", (pid,)
        ).fetchall()]
        shared = []
        if topo_ids:
            placeholders = ",".join("%s" for _ in topo_ids)
            # IPAM blocks used by this project
            my_nets = [r[0] for r in conn.execute(
                f"SELECT DISTINCT network FROM nc_ipam_blocks "  # nosec B608
                f"WHERE topology_id IN ({placeholders})",
                topo_ids
            ).fetchall()]
            for net in my_nets:
                others = conn.execute(
                    "SELECT DISTINCT p.id, p.name "
                    "FROM nc_ipam_blocks ib "
                    "JOIN nc_project_topologies pt "
                    "  ON pt.topology_id=ib.topology_id "
                    "JOIN nc_projects p ON p.id=pt.project_id "
                    "WHERE ib.network=%s AND p.id!=%s",
                    (net, pid)
                ).fetchall()
                for o in others:
                    shared.append({
                        "type": "ipam",
                        "resource": net,
                        "project_id": o[0],
                        "project_name": o[1],
                    })

        conn.close()
        return jsonify({
            "project": proj,
            "affected_projects": affected,
            "total_affected": len(affected),
            "direct": sum(1 for a in affected if a["impact"] == "direct"),
            "indirect": sum(
                1 for a in affected if a["impact"] == "indirect"
            ),
            "shared_resources": shared,
            "interconnect_count": len(adj.get(pid, [])),
        })

    @bp.route("/api/projects/<pid>/alternatives", methods=["GET"])
    @nc_login_required
    def nc_api_list_alternatives(pid):
        conn = get_connection()
        criteria = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_alt_criteria WHERE project_id=%s "
            "ORDER BY sort_order", (pid,)
        ).fetchall()]
        options = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_alternatives WHERE project_id=%s "
            "ORDER BY total_score DESC", (pid,)
        ).fetchall()]
        for o in options:
            try:
                o["scores"] = json.loads(o.get("scores_json") or "{}")
            except Exception:
                o["scores"] = {}
        conn.close()
        return jsonify({"criteria": criteria, "options": options})

    @bp.route("/api/projects/<pid>/alternatives/criteria",
              methods=["POST"])
    @nc_login_required
    def nc_api_add_criterion(pid):
        data = request.get_json(force=True, silent=True) or {}
        return _create("nc_alt_criteria", pid, data,
                            ["name", "weight_pct", "sort_order"])

    @bp.route("/api/projects/<pid>/alternatives/options",
              methods=["POST"])
    @nc_login_required
    def nc_api_add_alternative(pid):
        data = request.get_json(force=True, silent=True) or {}
        scores = data.get("scores", {})
        # Compute weighted total
        conn = get_connection()
        criteria = {r[0]: r[1] for r in conn.execute(
            "SELECT name, weight_pct FROM nc_alt_criteria "
            "WHERE project_id=%s", (pid,)
        ).fetchall()}
        conn.close()
        total = 0
        for cname, weight in criteria.items():
            s = scores.get(cname, {})
            total += float(s.get("score") or 0) * float(weight or 0) / 100
        rid = str(_uuid.uuid4())
        conn = get_connection()
        conn.execute(
            "INSERT INTO nc_alternatives "
            "(id, project_id, option_name, description, "
            " is_recommended, scores_json, total_score, created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (rid, pid, data.get("option_name", ""),
             data.get("description", ""),
             1 if data.get("is_recommended") else 0,
             json.dumps(scores), round(total, 2), _now())
        )
        conn.commit()
        conn.close()
        return jsonify({"id": rid, "total_score": round(total, 2)}), 201

    @bp.route("/api/alternatives/<aid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_alternative(aid):
        return _crud_delete("nc_alternatives", aid)

    @bp.route("/api/alt-criteria/<cid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_criterion(cid):
        return _crud_delete("nc_alt_criteria", cid)

    @bp.route("/api/projects/<pid>/risks", methods=["GET"])
    @nc_login_required
    def nc_api_list_risks(pid):
        conn = get_connection()
        rows = conn.execute("SELECT * FROM nc_risks WHERE project_id=%s ORDER BY risk_score DESC", (pid,)).fetchall()
        conn.close()
        return jsonify([_row_to_dict(r) for r in rows])

    @bp.route("/api/projects/<pid>/risks", methods=["POST"])
    @nc_login_required
    def nc_api_create_risk(pid):
        data = request.get_json(force=True, silent=True) or {}
        prob = _PROB_SCORE.get(data.get("probability", "medium"), 2)
        imp = _IMPACT_SCORE.get(data.get("impact", "medium"), 2)
        data["risk_score"] = str(prob * imp)
        return _create("nc_risks", pid, data,
                            ["title", "category", "probability", "impact",
                             "risk_score", "mitigation", "owner", "status"])

    @bp.route("/api/risks/<rid>", methods=["PUT"])
    @nc_login_required
    def nc_api_update_risk(rid):
        data = request.get_json(force=True, silent=True) or {}
        conn = get_connection()
        allowed = ["title", "category", "probability", "impact",
                   "mitigation", "owner", "status"]
        fields, values = [], []
        for k in allowed:
            if k in data:
                fields.append(f"{k}=%s")
                values.append(data[k])
        if "probability" in data or "impact" in data:
            row = conn.execute(
                "SELECT probability, impact FROM nc_risks WHERE id=%s",
                (rid,)
            ).fetchone()
            p = data.get("probability", row[0] if row else "medium")
            i = data.get("impact", row[1] if row else "medium")
            score = _PROB_SCORE.get(p, 2) * _IMPACT_SCORE.get(i, 2)
            fields.append("risk_score=%s")
            values.append(score)
        if fields:
            values.append(rid)
            conn.execute(
                f"UPDATE nc_risks SET {', '.join(fields)} "  # nosec B608
                f"WHERE id=%s", values
            )
            conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @bp.route("/api/risks/<rid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_risk(rid):
        return _crud_delete("nc_risks", rid)

    @bp.route("/api/projects/<pid>/bom-items", methods=["GET"])
    @nc_login_required
    def nc_api_list_bom_items(pid):
        conn = get_connection()
        rows = conn.execute(
            "SELECT * FROM nc_bom_items WHERE project_id=%s "
            "ORDER BY category, vendor, model", (pid,)
        ).fetchall()
        items = [_row_to_dict(r) for r in rows]
        totals = {
            "hardware": 0, "software": 0, "circuit": 0,
            "labor": 0, "other": 0, "annual_maint": 0,
            "license": 0, "grand_total": 0,
        }
        for it in items:
            cat = it.get("category", "other")
            ext = it.get("extended_cost", 0) or 0
            totals[cat] = totals.get(cat, 0) + ext
            totals["grand_total"] += ext
            totals["annual_maint"] += it.get("annual_maint", 0) or 0
            totals["license"] += it.get("license_cost", 0) or 0
        conn.close()
        return jsonify({"items": items, "totals": totals})

    @bp.route("/api/projects/<pid>/bom-items", methods=["POST"])
    @nc_login_required
    def nc_api_create_bom_item(pid):
        data = request.get_json(force=True, silent=True) or {}
        qty = int(data.get("quantity", 1) or 1)
        unit = float(data.get("unit_cost", 0) or 0)
        data["extended_cost"] = str(round(qty * unit, 2))
        data["quantity"] = str(qty)
        data["unit_cost"] = str(unit)
        data["annual_maint"] = str(data.get("annual_maint", 0) or 0)
        data["license_cost"] = str(data.get("license_cost", 0) or 0)
        data["lead_time_days"] = str(data.get("lead_time_days", 0) or 0)
        return _create("nc_bom_items", pid, data,
                            ["category", "vendor", "model", "part_number",
                             "description", "quantity", "unit_cost",
                             "extended_cost", "annual_maint",
                             "license_cost", "lead_time_days",
                             "contract_vehicle", "notes"])

    @bp.route("/api/bom-items/<bid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_bom_item(bid):
        return _crud_delete("nc_bom_items", bid)

    @bp.route("/api/projects/<pid>/lab-tests", methods=["GET"])
    @nc_login_required
    def nc_api_list_lab_tests(pid):
        return _crud_list("nc_lab_tests", pid)

    @bp.route("/api/projects/<pid>/lab-tests", methods=["POST"])
    @nc_login_required
    def nc_api_create_lab_test(pid):
        data = request.get_json(force=True, silent=True) or {}
        m = data.get("measurements", {})
        if isinstance(m, dict):
            data["measurements"] = json.dumps(m)
        fv = data.get("firmware_versions", {})
        if isinstance(fv, dict):
            data["firmware_versions"] = json.dumps(fv)
        return _create("nc_lab_tests", pid, data,
                            ["test_name", "category", "methodology",
                             "result", "measurements",
                             "firmware_versions", "notes",
                             "tested_by", "tested_at"])

    @bp.route("/api/lab-tests/<tid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_lab_test(tid):
        return _crud_delete("nc_lab_tests", tid)

    @bp.route("/api/projects/<pid>/migration-phases", methods=["GET"])
    @nc_login_required
    def nc_api_list_migration_phases(pid):
        return _crud_list("nc_migration_phases", pid, "phase_num")

    @bp.route("/api/projects/<pid>/migration-phases", methods=["POST"])
    @nc_login_required
    def nc_api_create_migration_phase(pid):
        data = request.get_json(force=True, silent=True) or {}
        deps = data.get("dependencies", [])
        if isinstance(deps, list):
            data["dependencies"] = json.dumps(deps)
        data["duration_days"] = str(data.get("duration_days", 0) or 0)
        data["parallel_run"] = str(
            1 if data.get("parallel_run") else 0)
        return _create("nc_migration_phases", pid, data,
                            ["phase_num", "title", "description",
                             "duration_days", "parallel_run",
                             "rollback_criteria", "maintenance_window",
                             "dependencies", "status"])

    @bp.route("/api/migration-phases/<mid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_migration_phase(mid):
        return _crud_delete("nc_migration_phases", mid)

    @bp.route("/api/projects/<pid>/capacity-projections",
              methods=["GET"])
    @nc_login_required
    def nc_api_list_capacity_projections(pid):
        return _crud_list("nc_capacity_projections", pid)

    @bp.route("/api/projects/<pid>/capacity-projections",
              methods=["POST"])
    @nc_login_required
    def nc_api_create_capacity_projection(pid):
        data = request.get_json(force=True, silent=True) or {}
        cur = float(data.get("current_value", 0) or 0)
        rate = float(data.get("growth_rate_pct", 20) or 20)
        data["current_value"] = str(cur)
        data["year1_value"] = str(round(cur * (1 + rate / 100), 2))
        data["year3_value"] = str(
            round(cur * (1 + rate / 100) ** 3, 2))
        data["year5_value"] = str(
            round(cur * (1 + rate / 100) ** 5, 2))
        data["growth_rate_pct"] = str(rate)
        data["threshold_pct"] = str(
            data.get("threshold_pct", 80) or 80)
        return _create("nc_capacity_projections", pid, data,
                            ["metric_name", "current_value",
                             "year1_value", "year3_value",
                             "year5_value", "growth_rate_pct",
                             "threshold_pct", "notes"])

    @bp.route("/api/capacity-projections/<cid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_capacity_projection(cid):
        return _crud_delete("nc_capacity_projections", cid)

    @bp.route("/api/projects/<pid>/standards-checks", methods=["GET"])
    @nc_login_required
    def nc_api_list_standards_checks(pid):
        return _crud_list("nc_standards_checks", pid)

    @bp.route("/api/projects/<pid>/standards-checks", methods=["POST"])
    @nc_login_required
    def nc_api_create_standards_check(pid):
        data = request.get_json(force=True, silent=True) or {}
        return _create("nc_standards_checks", pid, data,
                            ["standard", "check_item", "status",
                             "deviation_reason", "waiver_ref"])

    @bp.route("/api/standards-checks/<sid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_standards_check(sid):
        return _crud_delete("nc_standards_checks", sid)

    @bp.route("/api/projects/<pid>/resource-plan", methods=["GET"])
    @nc_login_required
    def nc_api_list_resource_plan(pid):
        conn = get_connection()
        rows = conn.execute(
            "SELECT * FROM nc_resource_plan WHERE project_id=%s "
            "ORDER BY phase, role", (pid,)
        ).fetchall()
        items = [_row_to_dict(r) for r in rows]
        total_hours = sum(it.get("hours", 0) or 0 for it in items)
        total_cost = sum(
            (it.get("hours", 0) or 0) * (it.get("rate_per_hour", 0) or 0)
            for it in items
        )
        conn.close()
        return jsonify({
            "resources": items,
            "total_hours": total_hours,
            "total_labor_cost": round(total_cost, 2),
        })

    @bp.route("/api/projects/<pid>/resource-plan", methods=["POST"])
    @nc_login_required
    def nc_api_create_resource(pid):
        data = request.get_json(force=True, silent=True) or {}
        data["hours"] = str(data.get("hours", 0) or 0)
        data["rate_per_hour"] = str(
            data.get("rate_per_hour", 0) or 0)
        data["is_contractor"] = str(
            1 if data.get("is_contractor") else 0)
        return _create("nc_resource_plan", pid, data,
                            ["phase", "role", "name", "hours",
                             "rate_per_hour", "is_contractor",
                             "skill_requirements", "notes"])

    @bp.route("/api/resource-plan/<rid>", methods=["DELETE"])
    @nc_login_required
    def nc_api_delete_resource(rid):
        return _crud_delete("nc_resource_plan", rid)

    @bp.route("/api/projects/<pid>/business-case", methods=["GET"])
    @nc_login_required
    def nc_api_business_case(pid):
        """Generate complete business case pulling all ARB/ERB data."""
        conn = get_connection()
        proj = conn.execute(
            "SELECT * FROM nc_projects WHERE id=%s", (pid,)
        ).fetchone()
        if not proj:
            conn.close()
            return jsonify({"error": "Not found"}), 404
        proj = _row_to_dict(proj)
        package = _build_review_package(conn, pid)

        # Alternatives
        alt_criteria = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_alt_criteria WHERE project_id=%s "
            "ORDER BY sort_order", (pid,)
        ).fetchall()]
        alt_options = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_alternatives WHERE project_id=%s "
            "ORDER BY total_score DESC", (pid,)
        ).fetchall()]
        for o in alt_options:
            try:
                o["scores"] = json.loads(o.get("scores_json") or "{}")
            except Exception:
                o["scores"] = {}

        # Risks
        risks = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_risks WHERE project_id=%s "
            "ORDER BY risk_score DESC", (pid,)
        ).fetchall()]

        # BOM
        bom_items = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_bom_items WHERE project_id=%s "
            "ORDER BY category", (pid,)
        ).fetchall()]
        bom_total = sum(
            (it.get("extended_cost") or 0) for it in bom_items)
        maint_total = sum(
            (it.get("annual_maint") or 0) for it in bom_items)

        # Capacity
        capacity = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_capacity_projections "
            "WHERE project_id=%s", (pid,)
        ).fetchall()]

        # Migration
        migration = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_migration_phases WHERE project_id=%s "
            "ORDER BY phase_num", (pid,)
        ).fetchall()]

        # Lab tests
        lab_tests = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_lab_tests WHERE project_id=%s "
            "ORDER BY created_at", (pid,)
        ).fetchall()]

        # Standards
        standards = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_standards_checks WHERE project_id=%s",
            (pid,)
        ).fetchall()]

        # Resources
        resources = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_resource_plan WHERE project_id=%s "
            "ORDER BY phase", (pid,)
        ).fetchall()]
        labor_cost = sum(
            (r.get("hours") or 0) * (r.get("rate_per_hour") or 0)
            for r in resources
        )

        conn.close()
        return jsonify({
            "project": {
                "name": proj.get("name"),
                "owner": proj.get("owner"),
                "status": proj.get("status"),
                "description": proj.get("description"),
            },
            "executive_summary": package,
            "alternatives_analysis": {
                "criteria": alt_criteria,
                "options": alt_options,
            },
            "risk_register": risks,
            "detailed_bom": {
                "items": bom_items,
                "hardware_total": bom_total,
                "annual_maintenance": maint_total,
            },
            "capacity_projections": capacity,
            "migration_plan": migration,
            "lab_test_results": lab_tests,
            "standards_alignment": standards,
            "resource_plan": {
                "resources": resources,
                "total_labor_cost": round(labor_cost, 2),
            },
            "generated_at": _now(),
        })

    @bp.route("/api/projects/<pid>/business-case/export",
              methods=["POST"])
    @nc_login_required
    def nc_api_export_business_case(pid):
        """Export business case in markdown, html, or docx format."""
        data = request.get_json(force=True, silent=True) or {}
        fmt = data.get("format", "markdown")

        # Reuse business case generator logic
        conn = get_connection()
        # Build the same data as business-case GET
        proj = conn.execute(
            "SELECT * FROM nc_projects WHERE id=%s", (pid,)
        ).fetchone()
        if not proj:
            conn.close()
            return jsonify({"error": "Not found"}), 404
        proj = _row_to_dict(proj)
        package = _build_review_package(conn, pid)
        bc = {
            "project": {
                "name": proj.get("name"),
                "owner": proj.get("owner"),
                "status": proj.get("status"),
                "description": proj.get("description"),
            },
            "executive_summary": package,
            "alternatives_analysis": {
                "criteria": [_row_to_dict(r) for r in conn.execute(
                    "SELECT * FROM nc_alt_criteria WHERE project_id=%s "
                    "ORDER BY sort_order", (pid,)).fetchall()],
                "options": [],
            },
            "risk_register": [_row_to_dict(r) for r in conn.execute(
                "SELECT * FROM nc_risks WHERE project_id=%s "
                "ORDER BY risk_score DESC", (pid,)).fetchall()],
            "detailed_bom": {"items": [], "hardware_total": 0,
                             "annual_maintenance": 0},
            "capacity_projections": [_row_to_dict(r) for r in conn.execute(
                "SELECT * FROM nc_capacity_projections "
                "WHERE project_id=%s", (pid,)).fetchall()],
            "migration_plan": [_row_to_dict(r) for r in conn.execute(
                "SELECT * FROM nc_migration_phases WHERE project_id=%s "
                "ORDER BY phase_num", (pid,)).fetchall()],
            "lab_test_results": [_row_to_dict(r) for r in conn.execute(
                "SELECT * FROM nc_lab_tests WHERE project_id=%s",
                (pid,)).fetchall()],
            "standards_alignment": [_row_to_dict(r) for r in conn.execute(
                "SELECT * FROM nc_standards_checks WHERE project_id=%s",
                (pid,)).fetchall()],
            "resource_plan": {"resources": [], "total_labor_cost": 0},
            "generated_at": _now(),
        }
        # Alternatives options
        for o in conn.execute(
            "SELECT * FROM nc_alternatives WHERE project_id=%s "
            "ORDER BY total_score DESC", (pid,)
        ).fetchall():
            od = _row_to_dict(o)
            try:
                od["scores"] = json.loads(od.get("scores_json") or "{}")
            except Exception:
                od["scores"] = {}
            bc["alternatives_analysis"]["options"].append(od)
        # BOM
        bom_items = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_bom_items WHERE project_id=%s",
            (pid,)).fetchall()]
        bc["detailed_bom"]["items"] = bom_items
        bc["detailed_bom"]["hardware_total"] = sum(
            it.get("extended_cost", 0) or 0 for it in bom_items)
        bc["detailed_bom"]["annual_maintenance"] = sum(
            it.get("annual_maint", 0) or 0 for it in bom_items)
        # Resources
        resources = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_resource_plan WHERE project_id=%s",
            (pid,)).fetchall()]
        bc["resource_plan"]["resources"] = resources
        bc["resource_plan"]["total_labor_cost"] = round(sum(
            (r.get("hours") or 0) * (r.get("rate_per_hour") or 0)
            for r in resources), 2)
        conn.close()

        proj_name = proj.get("name", "business-case").replace(" ", "-")

        if fmt == "markdown":
            md = _bc_to_markdown(bc)
            return jsonify({
                "format": "markdown",
                "filename": f"{proj_name}.md",
                "content": md,
            })
        elif fmt == "html":
            md = _bc_to_markdown(bc)
            html = _md_to_html(md)
            return jsonify({
                "format": "html",
                "filename": f"{proj_name}.html",
                "content": html,
            })
        elif fmt == "docx":
            import base64
            docx_bytes = _bc_to_docx(bc)
            return jsonify({
                "format": "docx",
                "filename": f"{proj_name}.docx",
                "content_b64": base64.b64encode(
                    docx_bytes).decode("ascii"),
                "size_bytes": len(docx_bytes),
            })
        else:
            return jsonify({"error": f"Unknown format: {fmt}"}), 400

    @bp.route("/api/projects/<pid>/case-workflow", methods=["GET"])
    @nc_login_required
    def nc_api_get_case_workflow(pid):
        conn = get_connection()
        row = conn.execute(
            "SELECT * FROM nc_case_workflows WHERE project_id=%s",
            (pid,)
        ).fetchone()
        if not row:
            conn.close()
            return jsonify({"exists": False,
                            "lifecycle": _NDC_LIFECYCLE})
        wf = _row_to_dict(row)
        history = [_row_to_dict(r) for r in conn.execute(
            "SELECT * FROM nc_case_history WHERE workflow_id=%s "
            "ORDER BY changed_at", (wf["id"],)
        ).fetchall()]
        conn.close()
        try:
            wf["lifecycle"] = json.loads(wf.get("lifecycle_json", "{}"))
        except Exception:
            wf["lifecycle"] = _NDC_LIFECYCLE
        checklist = wf["lifecycle"].get(
            "checklists", {}).get(wf["current_state"], [])
        allowed = wf["lifecycle"].get(
            "transitions", {}).get(wf["current_state"], [])
        return jsonify({
            "exists": True,
            "workflow_id": wf["id"],
            "current_state": wf["current_state"],
            "checklist": checklist,
            "allowed_transitions": allowed,
            "history": history,
            "lifecycle": wf["lifecycle"],
        })

    @bp.route("/api/projects/<pid>/case-workflow", methods=["POST"])
    @nc_login_required
    def nc_api_init_case_workflow(pid):
        conn = get_connection()
        existing = conn.execute(
            "SELECT id FROM nc_case_workflows WHERE project_id=%s",
            (pid,)
        ).fetchone()
        if existing:
            conn.close()
            return jsonify({"error": "Workflow already exists"}), 409
        wid = str(_uuid.uuid4())
        now = _now()
        conn.execute(
            "INSERT INTO nc_case_workflows "
            "(id, project_id, current_state, lifecycle_json, "
            " created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s)",
            (wid, pid, "concept",
             json.dumps(_NDC_LIFECYCLE), now, now)
        )
        conn.execute(
            "INSERT INTO nc_case_history "
            "(workflow_id, from_state, to_state, comment, changed_at) "
            "VALUES (%s,%s,%s,%s,%s)",
            (wid, "", "concept", "Workflow initialized", now)
        )
        conn.commit()
        conn.close()
        _audit("INIT_WORKFLOW", "project", pid)
        return jsonify({"workflow_id": wid,
                        "current_state": "concept"}), 201

    @bp.route("/api/projects/<pid>/case-transition", methods=["POST"])
    @nc_login_required
    def nc_api_case_transition(pid):
        data = request.get_json(force=True, silent=True) or {}
        to_state = data.get("to_state")
        conn = get_connection()
        row = conn.execute(
            "SELECT * FROM nc_case_workflows WHERE project_id=%s",
            (pid,)
        ).fetchone()
        if not row:
            conn.close()
            return jsonify({"error": "No workflow"}), 404
        wf = _row_to_dict(row)
        try:
            lifecycle = json.loads(wf.get("lifecycle_json", "{}"))
        except Exception:
            lifecycle = _NDC_LIFECYCLE
        current = wf["current_state"]
        allowed = lifecycle.get("transitions", {}).get(current, [])
        if to_state not in allowed:
            conn.close()
            return jsonify({
                "error": f"Cannot transition from '{current}' "
                         f"to '{to_state}'",
                "allowed": allowed,
            }), 422
        now = _now()
        conn.execute(
            "UPDATE nc_case_workflows SET current_state=%s, "
            "updated_at=%s WHERE project_id=%s",
            (to_state, now, pid)
        )
        conn.execute(
            "INSERT INTO nc_case_history "
            "(workflow_id, from_state, to_state, changed_by, "
            " comment, changed_at) VALUES (%s,%s,%s,%s,%s,%s)",
            (wf["id"], current, to_state,
             data.get("changed_by", ""),
             data.get("comment", ""), now)
        )
        conn.commit()
        conn.commit()
        conn.close()
        _audit("CASE_TRANSITION", "project", pid,
               f"{current} -> {to_state}")
        checklist = lifecycle.get("checklists", {}).get(to_state, [])
        return jsonify({
            "from": current, "to": to_state,
            "checklist": checklist,
        })
