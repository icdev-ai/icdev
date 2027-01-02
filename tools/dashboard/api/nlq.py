# [TEMPLATE: CUI // SP-CTI]
"""NLQ (Natural Language Query) API blueprint — compliance database queries.

Endpoints:
    POST /api/nlq/query   — Execute NLQ against ICDEV™ database
    GET  /api/nlq/schema  — Return database schema for context
    GET  /api/nlq/history — Query history (audit trail)

Decision D30: Bedrock for NLQ→SQL (air-gap safe, GovCloud available).
Decision D34: Read-only SQL enforcement (append-only audit must not be compromised).
"""

from tools.compat.db_utils import get_icdev_db_path  # noqa: E402
from tools.db.storage import get_connection
from pathlib import Path

from flask import Blueprint, jsonify, request

from tools.dashboard.config import DEFAULT_CLASSIFICATION

nlq_bp = Blueprint("nlq_api", __name__)

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
DB_PATH = get_icdev_db_path()


def _get_db():
    conn = get_connection(db_path=str(DB_PATH))
    return conn


@nlq_bp.route("/api/nlq/query", methods=["POST"])
def execute_nlq():
    """Execute a natural language query against the ICDEV™ database."""
    from tools.dashboard.nlq_processor import process_nlq_query

    data = request.get_json(force=True)
    query_text = data.get("query", "").strip()
    actor = data.get("actor", "dashboard-user")

    if not query_text:
        return jsonify({"error": "Query text is required"}), 400

    result = process_nlq_query(query_text, actor=actor)
    return jsonify(result)


@nlq_bp.route("/api/nlq/schema", methods=["GET"])
def get_schema():
    """Return the database schema for NLQ context."""
    from tools.dashboard.nlq_processor import extract_schema

    schema = extract_schema(DB_PATH)
    return jsonify({"schema": schema, "classification": DEFAULT_CLASSIFICATION})


@nlq_bp.route("/api/nlq/history", methods=["GET"])
def get_history():
    """Return NLQ query history."""
    limit = min(int(request.args.get("limit", 20)), 100)

    conn = _get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM nlq_queries ORDER BY created_at DESC LIMIT %s",
            (limit,),
        ).fetchall()
        return jsonify(
            {
                "queries": [dict(r) for r in rows],
                "classification": DEFAULT_CLASSIFICATION,
            }
        )
    finally:
        conn.close()
