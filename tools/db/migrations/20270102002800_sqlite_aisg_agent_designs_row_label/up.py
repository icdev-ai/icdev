# CUI // SP-CTI
"""Row label column on ``aisg_agent_designs`` (cnvopt-small-04).

``get_connection`` adds a ``classification`` predicate to reads made under a
login. PostgreSQL has the column; the table migration 100 creates on SQLite did
not, so saved designs could not be listed, reopened, updated or generated.
Same shape as 20270101150135; access rules are unchanged.
"""


def up(conn=None) -> None:
    if conn is None or getattr(conn, "_backend", "sqlite") == "postgresql":
        return
    rows = conn.execute("PRAGMA table_info(aisg_agent_designs)").fetchall()
    columns = {r[1] for r in rows}
    if columns and "classification" not in columns:
        conn.execute("ALTER TABLE aisg_agent_designs ADD COLUMN classification TEXT DEFAULT 'CUI'")
    conn.commit()
