# CUI // SP-CTI
"""Network Design Canvas — Project management routes."""

from tools.network.blueprint_helpers import nc_login_required


def register_projects_routes(bp, get_conn=None, helpers=None):
    """Register project CRUD routes on the NDC blueprint.

    Parameters
    ----------
    bp : Flask Blueprint
    get_conn : callable returning DB connection
    helpers : module with _now, _row_to_dict, _audit, _crud_list, etc.
    """

    @bp.route("/api/projects", methods=["GET"])
    @nc_login_required
    def ndc_list_projects():
        """Network projects, newest first, as the array the canvas and global pages read."""
        from flask import jsonify

        from tools.network.db.init_db import get_connection

        conn = get_connection()
        try:
            rows = conn.execute(
                "SELECT p.*, c.name AS customer_name FROM nc_projects p "
                "LEFT JOIN nc_customers c ON c.id=p.customer_id ORDER BY p.updated_at DESC"
            ).fetchall()
            return jsonify([dict(r) for r in rows])
        finally:
            conn.close()
