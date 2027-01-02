# CUI // SP-CTI
"""Row labels and other missing columns on existing SQLite databases (cnvopt-small-05).

``get_connection`` adds a ``classification`` predicate to reads made under a
login; see ``tools/db/row_labels.py`` for the tables and columns. Access
rules are unchanged.
"""
from tools.db.row_labels import ensure_columns


def up(conn=None) -> None:
    if conn is None or getattr(conn, "_backend", "sqlite") == "postgresql":
        return
    ensure_columns(conn)
    conn.commit()
