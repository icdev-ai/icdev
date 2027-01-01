# CUI // SP-CTI
"""Row label columns on canvas tables a SQLite database lacks (cnvopt-small-01).

``get_connection`` adds a ``classification`` predicate to reads made under a
login. PostgreSQL has the column on these tables; SQLite did not, so the AI
League pages, the docgen conflict/artifact routes and the reflex explainer
raised "no such column".
Same shape as 20261231150722; access rules are unchanged.
"""

_TABLES = (
    "genesis_audit",
    "gd_ai_artifacts",
    "gd_ai_judge_evals",
    "gd_ai_leaderboard",
    "gd_ai_llmops_events",
    "gd_ai_rounds",
    "gd_ai_teams",
    "gd_ai_tournaments",
    "gd_ai_training_pairs",
    "idr_analyses",
    "idr_artifacts",
    "idr_conflicts",
    "idr_uploads",
    "knowledge_patterns",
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
