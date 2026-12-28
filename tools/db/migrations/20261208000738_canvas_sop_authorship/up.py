# CUI // SP-CTI
"""Migration 20261208000738 -- SOP authorship logs on four canvases, and mc_sops.rejected_by (R15-2).

R15 gave boundary, migration, observability and security SOP decisions a role gate and
the verified decider, but the stores kept no authorship, so the two-person rule could
not be checked. Each canvas now records the VERIFIED author and editors in
``<prefix>_sop_authorship`` (tools.db.sop_authorship) and refuses them as the decider.
This creates the four logs in the shared database, append-only at the DATABASE
(SQLite RAISE(ABORT); PostgreSQL a trigger function, plus TRUNCATE), and gives mc_sops
the rejected_by column its store lacked. A SQLite canvas database gets the same from
the canvas's init_db. Literal statements: a migration is frozen and the census reads
them. Idempotent.
"""
from __future__ import annotations

TABLES = ['bdc_sop_authorship', 'mc_sop_authorship', 'odc_sop_authorship', 'sdc_sop_authorship']

DDL = (
    "CREATE TABLE IF NOT EXISTS bdc_sop_authorship (\n    id              TEXT PRIMARY KEY,\n    sop_id          TEXT NOT NULL,\n    actor           TEXT NOT NULL,\n    action          TEXT NOT NULL CHECK (action IN ('created','updated')),\n    recorded_at     TEXT DEFAULT CURRENT_TIMESTAMP\n)",
    'CREATE INDEX IF NOT EXISTS idx_bdc_sop_authorship_sop ON bdc_sop_authorship(sop_id)',
    "CREATE TABLE IF NOT EXISTS mc_sop_authorship (\n    id              TEXT PRIMARY KEY,\n    sop_id          TEXT NOT NULL,\n    actor           TEXT NOT NULL,\n    action          TEXT NOT NULL CHECK (action IN ('created','updated')),\n    recorded_at     TEXT DEFAULT CURRENT_TIMESTAMP\n)",
    'CREATE INDEX IF NOT EXISTS idx_mc_sop_authorship_sop ON mc_sop_authorship(sop_id)',
    "CREATE TABLE IF NOT EXISTS odc_sop_authorship (\n    id              TEXT PRIMARY KEY,\n    sop_id          TEXT NOT NULL,\n    actor           TEXT NOT NULL,\n    action          TEXT NOT NULL CHECK (action IN ('created','updated')),\n    recorded_at     TEXT DEFAULT CURRENT_TIMESTAMP\n)",
    'CREATE INDEX IF NOT EXISTS idx_odc_sop_authorship_sop ON odc_sop_authorship(sop_id)',
    "CREATE TABLE IF NOT EXISTS sdc_sop_authorship (\n    id              TEXT PRIMARY KEY,\n    sop_id          TEXT NOT NULL,\n    actor           TEXT NOT NULL,\n    action          TEXT NOT NULL CHECK (action IN ('created','updated')),\n    recorded_at     TEXT DEFAULT CURRENT_TIMESTAMP\n)",
    'CREATE INDEX IF NOT EXISTS idx_sdc_sop_authorship_sop ON sdc_sop_authorship(sop_id)',
)

SQLITE = (
    ('bdc_sop_authorship', "CREATE TRIGGER IF NOT EXISTS bdc_sop_authorship_no_update BEFORE UPDATE ON bdc_sop_authorship BEGIN SELECT RAISE(ABORT, 'bdc_sop_authorship is append-only'); END"),
    ('bdc_sop_authorship', "CREATE TRIGGER IF NOT EXISTS bdc_sop_authorship_no_delete BEFORE DELETE ON bdc_sop_authorship BEGIN SELECT RAISE(ABORT, 'bdc_sop_authorship is append-only'); END"),
    ('mc_sop_authorship', "CREATE TRIGGER IF NOT EXISTS mc_sop_authorship_no_update BEFORE UPDATE ON mc_sop_authorship BEGIN SELECT RAISE(ABORT, 'mc_sop_authorship is append-only'); END"),
    ('mc_sop_authorship', "CREATE TRIGGER IF NOT EXISTS mc_sop_authorship_no_delete BEFORE DELETE ON mc_sop_authorship BEGIN SELECT RAISE(ABORT, 'mc_sop_authorship is append-only'); END"),
    ('odc_sop_authorship', "CREATE TRIGGER IF NOT EXISTS odc_sop_authorship_no_update BEFORE UPDATE ON odc_sop_authorship BEGIN SELECT RAISE(ABORT, 'odc_sop_authorship is append-only'); END"),
    ('odc_sop_authorship', "CREATE TRIGGER IF NOT EXISTS odc_sop_authorship_no_delete BEFORE DELETE ON odc_sop_authorship BEGIN SELECT RAISE(ABORT, 'odc_sop_authorship is append-only'); END"),
    ('sdc_sop_authorship', "CREATE TRIGGER IF NOT EXISTS sdc_sop_authorship_no_update BEFORE UPDATE ON sdc_sop_authorship BEGIN SELECT RAISE(ABORT, 'sdc_sop_authorship is append-only'); END"),
    ('sdc_sop_authorship', "CREATE TRIGGER IF NOT EXISTS sdc_sop_authorship_no_delete BEFORE DELETE ON sdc_sop_authorship BEGIN SELECT RAISE(ABORT, 'sdc_sop_authorship is append-only'); END"),
)

PG_FUNCTION = """CREATE OR REPLACE FUNCTION icdev_append_only()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = TG_TABLE_NAME || ' is append-only';
END;
$$ LANGUAGE plpgsql"""

PG = (
    ('bdc_sop_authorship', 'DROP TRIGGER IF EXISTS bdc_sop_authorship_no_update ON bdc_sop_authorship'),
    ('bdc_sop_authorship', 'CREATE TRIGGER bdc_sop_authorship_no_update BEFORE UPDATE ON bdc_sop_authorship FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('bdc_sop_authorship', 'DROP TRIGGER IF EXISTS bdc_sop_authorship_no_delete ON bdc_sop_authorship'),
    ('bdc_sop_authorship', 'CREATE TRIGGER bdc_sop_authorship_no_delete BEFORE DELETE ON bdc_sop_authorship FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('bdc_sop_authorship', 'DROP TRIGGER IF EXISTS bdc_sop_authorship_no_truncate ON bdc_sop_authorship'),
    ('bdc_sop_authorship', 'CREATE TRIGGER bdc_sop_authorship_no_truncate BEFORE TRUNCATE ON bdc_sop_authorship FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('mc_sop_authorship', 'DROP TRIGGER IF EXISTS mc_sop_authorship_no_update ON mc_sop_authorship'),
    ('mc_sop_authorship', 'CREATE TRIGGER mc_sop_authorship_no_update BEFORE UPDATE ON mc_sop_authorship FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('mc_sop_authorship', 'DROP TRIGGER IF EXISTS mc_sop_authorship_no_delete ON mc_sop_authorship'),
    ('mc_sop_authorship', 'CREATE TRIGGER mc_sop_authorship_no_delete BEFORE DELETE ON mc_sop_authorship FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('mc_sop_authorship', 'DROP TRIGGER IF EXISTS mc_sop_authorship_no_truncate ON mc_sop_authorship'),
    ('mc_sop_authorship', 'CREATE TRIGGER mc_sop_authorship_no_truncate BEFORE TRUNCATE ON mc_sop_authorship FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('odc_sop_authorship', 'DROP TRIGGER IF EXISTS odc_sop_authorship_no_update ON odc_sop_authorship'),
    ('odc_sop_authorship', 'CREATE TRIGGER odc_sop_authorship_no_update BEFORE UPDATE ON odc_sop_authorship FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('odc_sop_authorship', 'DROP TRIGGER IF EXISTS odc_sop_authorship_no_delete ON odc_sop_authorship'),
    ('odc_sop_authorship', 'CREATE TRIGGER odc_sop_authorship_no_delete BEFORE DELETE ON odc_sop_authorship FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('odc_sop_authorship', 'DROP TRIGGER IF EXISTS odc_sop_authorship_no_truncate ON odc_sop_authorship'),
    ('odc_sop_authorship', 'CREATE TRIGGER odc_sop_authorship_no_truncate BEFORE TRUNCATE ON odc_sop_authorship FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('sdc_sop_authorship', 'DROP TRIGGER IF EXISTS sdc_sop_authorship_no_update ON sdc_sop_authorship'),
    ('sdc_sop_authorship', 'CREATE TRIGGER sdc_sop_authorship_no_update BEFORE UPDATE ON sdc_sop_authorship FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('sdc_sop_authorship', 'DROP TRIGGER IF EXISTS sdc_sop_authorship_no_delete ON sdc_sop_authorship'),
    ('sdc_sop_authorship', 'CREATE TRIGGER sdc_sop_authorship_no_delete BEFORE DELETE ON sdc_sop_authorship FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('sdc_sop_authorship', 'DROP TRIGGER IF EXISTS sdc_sop_authorship_no_truncate ON sdc_sop_authorship'),
    ('sdc_sop_authorship', 'CREATE TRIGGER sdc_sop_authorship_no_truncate BEFORE TRUNCATE ON sdc_sop_authorship FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
)


def _is_pg(conn) -> bool:
    from tools.db.storage import is_pg

    return is_pg(conn)


def _has_table(conn, table: str, pg: bool) -> bool:
    if pg:
        row = conn.execute("SELECT 1 FROM information_schema.tables WHERE table_schema='public' AND table_name=?",
                           (table,)).fetchone()
    else:
        # pg-portability: sqlite-only path -- the SQLite branch of the pg check above.
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    return row is not None


def _has_column(conn, table: str, column: str, pg: bool) -> bool:
    if pg:
        row = conn.execute("SELECT 1 FROM information_schema.columns WHERE table_schema='public' "
                           "AND table_name=? AND column_name=?", (table, column)).fetchone()
        return row is not None
    # pg-portability: sqlite-only path -- the SQLite branch of the pg check above.
    return any((r[1] == column) for r in conn.execute(f"PRAGMA table_info({table})").fetchall())


def up(conn) -> dict:
    pg = _is_pg(conn)
    for stmt in DDL:
        conn.execute(stmt)
    if pg:
        conn.execute(PG_FUNCTION)
    for _table, stmt in (PG if pg else SQLITE):
        conn.execute(stmt)
    added = []
    if _has_table(conn, "mc_sops", pg) and not _has_column(conn, "mc_sops", "rejected_by", pg):
        conn.execute("ALTER TABLE mc_sops ADD COLUMN rejected_by TEXT")
        added.append("mc_sops.rejected_by")
    conn.commit()
    return {"status": "applied", "tables": TABLES, "added": added}
