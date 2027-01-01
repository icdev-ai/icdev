# CUI // SP-CTI
"""Row label column on the HITL tables of existing SQLite databases (cnvopt-app-02).

``get_connection`` adds a ``classification`` predicate to reads made under a
security context. PostgreSQL has the column on ``wf_*``; SQLite did not, so the
whole ``/api/wf`` surface raised "no such column". Same default as PostgreSQL.
"""

_TABLES = (
    "wf_approvals",
    "wf_citations",
    "wf_document_submissions",
    "wf_document_templates",
    "wf_external_steps",
    "wf_feedback",
    "wf_feedback_insights",
    "wf_generated_reports",
    "wf_ingested_files",
    "wf_instances",
    "wf_report_section_chunks",
    "wf_report_section_defs",
    "wf_team_assignments",
    "wf_team_members",
    "wf_teams",
    "wf_templates",
)


def up(conn=None) -> None:
    if conn is None or getattr(conn, "_backend", "sqlite") == "postgresql":
        return
    for table in _TABLES:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        columns = {r[1] for r in rows}
        if columns and "classification" not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN classification TEXT DEFAULT 'CUI'")
    conn.commit()
