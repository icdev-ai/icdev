#!/usr/bin/env python3
# CUI // SP-CTI
"""Keep the drawn graph with a Workflow Builder submission (cnvopt-small-02).

The Academy creates ``fa_workflow_submissions`` itself on first use, so a database
that does not have the table yet is left alone.
"""


def up(conn=None) -> None:
    if conn is None:
        return
    if getattr(conn, "_backend", "sqlite") == "postgresql":
        conn.execute("ALTER TABLE IF EXISTS fa_workflow_submissions ADD COLUMN IF NOT EXISTS canvas_json TEXT")
    else:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(fa_workflow_submissions)").fetchall()}
        if columns and "canvas_json" not in columns:
            conn.execute("ALTER TABLE fa_workflow_submissions ADD COLUMN canvas_json TEXT")
    conn.commit()
