# CUI // SP-CTI
"""Create missing tables and columns on an existing database (cnvopt-small-06).

Runs ``tools/db/schema_repair.py``: the ledger migrations a PostgreSQL database
may hold as applied without having run, the tables modules create on first
write, and on SQLite the canvas databases. Append-only and idempotent; there is
nothing to reverse.
"""


def up(conn=None) -> None:
    if conn is None:
        return
    from tools.db.schema_repair import init_canvas_databases, repair_platform

    if getattr(conn, "_backend", "sqlite") != "postgresql" and _is_configured_database(conn):
        init_canvas_databases()
    # Last: some canvas initialisers create platform tables too.
    result = repair_platform(conn)
    if result["failed"]:
        print(f"[20270102023559_repair] steps that failed: {result['failed']}")
    conn.commit()


def _is_configured_database(conn) -> bool:
    """Canvas files belong to the configured install, not to a scratch database."""
    import os
    from pathlib import Path

    from tools.db.storage import DB_PATH

    rows = conn.execute("PRAGMA database_list").fetchall()
    target = Path(os.environ.get("ICDEV_DB_PATH", DB_PATH)).resolve()
    return any(r[2] and Path(r[2]).resolve() == target for r in rows)
