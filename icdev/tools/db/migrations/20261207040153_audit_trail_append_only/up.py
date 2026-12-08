# CUI // SP-CTI
"""Migration 20261207040153 -- append-only batch 1: the platform audit trail (shape (b)).

The append-only census (args/append_only_census.yaml) found the platform audit
trail -- audit_trail (the hash-chained NIST AU log), audit, audit_chain_genesis,
audit_trail_archive -- with NOTHING at the database stopping an UPDATE or DELETE;
only the PreToolUse hook's APPEND_ONLY_TABLES list, which sees an agent's tool
calls and never the application's own SQL. This adds triggers refusing UPDATE and
DELETE (SQLite RAISE(ABORT); PostgreSQL a trigger function, plus TRUNCATE).

Surveyed first, as approved: the same triggers were put in the test schema and
the 227 test files that touch the audit trail were run -- no failure came from
them (every failure also fails without the triggers; none raised append-only).
No production code UPDATEs or DELETEs these tables.

Literal statements, one per table, on purpose: a migration is a frozen statement,
and the census reads them. A table that does not exist in this database is skipped.
"""
from __future__ import annotations

TABLES = ['audit_trail', 'audit', 'audit_chain_genesis', 'audit_trail_archive']

SQLITE = (
    ("audit_trail", "CREATE TRIGGER IF NOT EXISTS audit_trail_no_update BEFORE UPDATE ON audit_trail BEGIN SELECT RAISE(ABORT, 'audit_trail is append-only'); END"),
    ("audit_trail", "CREATE TRIGGER IF NOT EXISTS audit_trail_no_delete BEFORE DELETE ON audit_trail BEGIN SELECT RAISE(ABORT, 'audit_trail is append-only'); END"),
    ("audit", "CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END"),
    ("audit", "CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END"),
    ("audit_chain_genesis", "CREATE TRIGGER IF NOT EXISTS audit_chain_genesis_no_update BEFORE UPDATE ON audit_chain_genesis BEGIN SELECT RAISE(ABORT, 'audit_chain_genesis is append-only'); END"),
    ("audit_chain_genesis", "CREATE TRIGGER IF NOT EXISTS audit_chain_genesis_no_delete BEFORE DELETE ON audit_chain_genesis BEGIN SELECT RAISE(ABORT, 'audit_chain_genesis is append-only'); END"),
    ("audit_trail_archive", "CREATE TRIGGER IF NOT EXISTS audit_trail_archive_no_update BEFORE UPDATE ON audit_trail_archive BEGIN SELECT RAISE(ABORT, 'audit_trail_archive is append-only'); END"),
    ("audit_trail_archive", "CREATE TRIGGER IF NOT EXISTS audit_trail_archive_no_delete BEFORE DELETE ON audit_trail_archive BEGIN SELECT RAISE(ABORT, 'audit_trail_archive is append-only'); END"),
)

PG_FUNCTION = """CREATE OR REPLACE FUNCTION icdev_append_only()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = TG_TABLE_NAME || ' is append-only';
END;
$$ LANGUAGE plpgsql"""

PG = (
    ("audit_trail", "DROP TRIGGER IF EXISTS audit_trail_no_update ON audit_trail"),
    ("audit_trail", "CREATE TRIGGER audit_trail_no_update BEFORE UPDATE ON audit_trail FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("audit_trail", "DROP TRIGGER IF EXISTS audit_trail_no_delete ON audit_trail"),
    ("audit_trail", "CREATE TRIGGER audit_trail_no_delete BEFORE DELETE ON audit_trail FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("audit_trail", "DROP TRIGGER IF EXISTS audit_trail_no_truncate ON audit_trail"),
    ("audit_trail", "CREATE TRIGGER audit_trail_no_truncate BEFORE TRUNCATE ON audit_trail FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("audit", "DROP TRIGGER IF EXISTS audit_no_update ON audit"),
    ("audit", "CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("audit", "DROP TRIGGER IF EXISTS audit_no_delete ON audit"),
    ("audit", "CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("audit", "DROP TRIGGER IF EXISTS audit_no_truncate ON audit"),
    ("audit", "CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("audit_chain_genesis", "DROP TRIGGER IF EXISTS audit_chain_genesis_no_update ON audit_chain_genesis"),
    ("audit_chain_genesis", "CREATE TRIGGER audit_chain_genesis_no_update BEFORE UPDATE ON audit_chain_genesis FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("audit_chain_genesis", "DROP TRIGGER IF EXISTS audit_chain_genesis_no_delete ON audit_chain_genesis"),
    ("audit_chain_genesis", "CREATE TRIGGER audit_chain_genesis_no_delete BEFORE DELETE ON audit_chain_genesis FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("audit_chain_genesis", "DROP TRIGGER IF EXISTS audit_chain_genesis_no_truncate ON audit_chain_genesis"),
    ("audit_chain_genesis", "CREATE TRIGGER audit_chain_genesis_no_truncate BEFORE TRUNCATE ON audit_chain_genesis FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("audit_trail_archive", "DROP TRIGGER IF EXISTS audit_trail_archive_no_update ON audit_trail_archive"),
    ("audit_trail_archive", "CREATE TRIGGER audit_trail_archive_no_update BEFORE UPDATE ON audit_trail_archive FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("audit_trail_archive", "DROP TRIGGER IF EXISTS audit_trail_archive_no_delete ON audit_trail_archive"),
    ("audit_trail_archive", "CREATE TRIGGER audit_trail_archive_no_delete BEFORE DELETE ON audit_trail_archive FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("audit_trail_archive", "DROP TRIGGER IF EXISTS audit_trail_archive_no_truncate ON audit_trail_archive"),
    ("audit_trail_archive", "CREATE TRIGGER audit_trail_archive_no_truncate BEFORE TRUNCATE ON audit_trail_archive FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
)


def _is_pg(conn) -> bool:
    from tools.db.storage import is_pg

    return is_pg(conn)


def _exists(conn, table: str, pg: bool) -> bool:
    if pg:
        row = conn.execute("SELECT 1 FROM information_schema.tables WHERE table_schema='public' AND table_name=?",
                           (table,)).fetchone()
    else:
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    return row is not None


def up(conn) -> dict:
    pg = _is_pg(conn)
    present = {t for t in TABLES if _exists(conn, t, pg)}
    if pg and present:
        conn.execute(PG_FUNCTION)
    for table, stmt in (PG if pg else SQLITE):
        if table in present:
            conn.execute(stmt)
    conn.commit()
    return {"status": "applied", "guarded": sorted(present), "absent": sorted(set(TABLES) - present)}
