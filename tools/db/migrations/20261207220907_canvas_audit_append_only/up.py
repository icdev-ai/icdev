# CUI // SP-CTI
"""Migration 20261207220907 -- append-only batch 3: the design-canvas audit tables (shape (b)).

The append-only census listed these 14 with nothing at the database stopping an
UPDATE or DELETE: the audit tables of the agentic-AI, AI-ify, AI/ML, CCC, DSOC, NOC,
PMC, quality, slides, migration, observability, pipeline and infrastructure canvases,
and the network canvas's NQE audit log. This adds triggers refusing UPDATE and DELETE
(SQLite RAISE(ABORT); PostgreSQL a trigger function, plus TRUNCATE).

No foreign key rewrites audit rows here (slides_audit's deck FK has no ON DELETE
action). The code that DELETED them -- design deletion in the infra and agentic
canvases, four demo seeders' resets -- no longer does, in the same change.

Each canvas's init_db calls tools.db.append_only.guard after its schema (canvas
SQLite files this migration never reaches); this migration covers the shared
database. Literal statements, one per table: a migration is frozen and the census
reads them. A table absent from the database is skipped.
"""
from __future__ import annotations

TABLES = ['aadc_audit', 'aiify_audit_log', 'aiml_audit', 'ccc_audit', 'dsoc_audit', 'noc_audit', 'pmc_audit', 'qdc_audit', 'slides_audit', 'mc_audit', 'od_audit', 'pc_audit', 'idc_audit', 'nc_nqe_audit_log']

SQLITE = (
    ('aadc_audit', "CREATE TRIGGER IF NOT EXISTS aadc_audit_no_update BEFORE UPDATE ON aadc_audit BEGIN SELECT RAISE(ABORT, 'aadc_audit is append-only'); END"),
    ('aadc_audit', "CREATE TRIGGER IF NOT EXISTS aadc_audit_no_delete BEFORE DELETE ON aadc_audit BEGIN SELECT RAISE(ABORT, 'aadc_audit is append-only'); END"),
    ('aiify_audit_log', "CREATE TRIGGER IF NOT EXISTS aiify_audit_log_no_update BEFORE UPDATE ON aiify_audit_log BEGIN SELECT RAISE(ABORT, 'aiify_audit_log is append-only'); END"),
    ('aiify_audit_log', "CREATE TRIGGER IF NOT EXISTS aiify_audit_log_no_delete BEFORE DELETE ON aiify_audit_log BEGIN SELECT RAISE(ABORT, 'aiify_audit_log is append-only'); END"),
    ('aiml_audit', "CREATE TRIGGER IF NOT EXISTS aiml_audit_no_update BEFORE UPDATE ON aiml_audit BEGIN SELECT RAISE(ABORT, 'aiml_audit is append-only'); END"),
    ('aiml_audit', "CREATE TRIGGER IF NOT EXISTS aiml_audit_no_delete BEFORE DELETE ON aiml_audit BEGIN SELECT RAISE(ABORT, 'aiml_audit is append-only'); END"),
    ('ccc_audit', "CREATE TRIGGER IF NOT EXISTS ccc_audit_no_update BEFORE UPDATE ON ccc_audit BEGIN SELECT RAISE(ABORT, 'ccc_audit is append-only'); END"),
    ('ccc_audit', "CREATE TRIGGER IF NOT EXISTS ccc_audit_no_delete BEFORE DELETE ON ccc_audit BEGIN SELECT RAISE(ABORT, 'ccc_audit is append-only'); END"),
    ('dsoc_audit', "CREATE TRIGGER IF NOT EXISTS dsoc_audit_no_update BEFORE UPDATE ON dsoc_audit BEGIN SELECT RAISE(ABORT, 'dsoc_audit is append-only'); END"),
    ('dsoc_audit', "CREATE TRIGGER IF NOT EXISTS dsoc_audit_no_delete BEFORE DELETE ON dsoc_audit BEGIN SELECT RAISE(ABORT, 'dsoc_audit is append-only'); END"),
    ('noc_audit', "CREATE TRIGGER IF NOT EXISTS noc_audit_no_update BEFORE UPDATE ON noc_audit BEGIN SELECT RAISE(ABORT, 'noc_audit is append-only'); END"),
    ('noc_audit', "CREATE TRIGGER IF NOT EXISTS noc_audit_no_delete BEFORE DELETE ON noc_audit BEGIN SELECT RAISE(ABORT, 'noc_audit is append-only'); END"),
    ('pmc_audit', "CREATE TRIGGER IF NOT EXISTS pmc_audit_no_update BEFORE UPDATE ON pmc_audit BEGIN SELECT RAISE(ABORT, 'pmc_audit is append-only'); END"),
    ('pmc_audit', "CREATE TRIGGER IF NOT EXISTS pmc_audit_no_delete BEFORE DELETE ON pmc_audit BEGIN SELECT RAISE(ABORT, 'pmc_audit is append-only'); END"),
    ('qdc_audit', "CREATE TRIGGER IF NOT EXISTS qdc_audit_no_update BEFORE UPDATE ON qdc_audit BEGIN SELECT RAISE(ABORT, 'qdc_audit is append-only'); END"),
    ('qdc_audit', "CREATE TRIGGER IF NOT EXISTS qdc_audit_no_delete BEFORE DELETE ON qdc_audit BEGIN SELECT RAISE(ABORT, 'qdc_audit is append-only'); END"),
    ('slides_audit', "CREATE TRIGGER IF NOT EXISTS slides_audit_no_update BEFORE UPDATE ON slides_audit BEGIN SELECT RAISE(ABORT, 'slides_audit is append-only'); END"),
    ('slides_audit', "CREATE TRIGGER IF NOT EXISTS slides_audit_no_delete BEFORE DELETE ON slides_audit BEGIN SELECT RAISE(ABORT, 'slides_audit is append-only'); END"),
    ('mc_audit', "CREATE TRIGGER IF NOT EXISTS mc_audit_no_update BEFORE UPDATE ON mc_audit BEGIN SELECT RAISE(ABORT, 'mc_audit is append-only'); END"),
    ('mc_audit', "CREATE TRIGGER IF NOT EXISTS mc_audit_no_delete BEFORE DELETE ON mc_audit BEGIN SELECT RAISE(ABORT, 'mc_audit is append-only'); END"),
    ('od_audit', "CREATE TRIGGER IF NOT EXISTS od_audit_no_update BEFORE UPDATE ON od_audit BEGIN SELECT RAISE(ABORT, 'od_audit is append-only'); END"),
    ('od_audit', "CREATE TRIGGER IF NOT EXISTS od_audit_no_delete BEFORE DELETE ON od_audit BEGIN SELECT RAISE(ABORT, 'od_audit is append-only'); END"),
    ('pc_audit', "CREATE TRIGGER IF NOT EXISTS pc_audit_no_update BEFORE UPDATE ON pc_audit BEGIN SELECT RAISE(ABORT, 'pc_audit is append-only'); END"),
    ('pc_audit', "CREATE TRIGGER IF NOT EXISTS pc_audit_no_delete BEFORE DELETE ON pc_audit BEGIN SELECT RAISE(ABORT, 'pc_audit is append-only'); END"),
    ('idc_audit', "CREATE TRIGGER IF NOT EXISTS idc_audit_no_update BEFORE UPDATE ON idc_audit BEGIN SELECT RAISE(ABORT, 'idc_audit is append-only'); END"),
    ('idc_audit', "CREATE TRIGGER IF NOT EXISTS idc_audit_no_delete BEFORE DELETE ON idc_audit BEGIN SELECT RAISE(ABORT, 'idc_audit is append-only'); END"),
    ('nc_nqe_audit_log', "CREATE TRIGGER IF NOT EXISTS nc_nqe_audit_log_no_update BEFORE UPDATE ON nc_nqe_audit_log BEGIN SELECT RAISE(ABORT, 'nc_nqe_audit_log is append-only'); END"),
    ('nc_nqe_audit_log', "CREATE TRIGGER IF NOT EXISTS nc_nqe_audit_log_no_delete BEFORE DELETE ON nc_nqe_audit_log BEGIN SELECT RAISE(ABORT, 'nc_nqe_audit_log is append-only'); END"),
)

PG_FUNCTION = """CREATE OR REPLACE FUNCTION icdev_append_only()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = TG_TABLE_NAME || ' is append-only';
END;
$$ LANGUAGE plpgsql"""

PG = (
    ('aadc_audit', 'DROP TRIGGER IF EXISTS aadc_audit_no_update ON aadc_audit'),
    ('aadc_audit', 'CREATE TRIGGER aadc_audit_no_update BEFORE UPDATE ON aadc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('aadc_audit', 'DROP TRIGGER IF EXISTS aadc_audit_no_delete ON aadc_audit'),
    ('aadc_audit', 'CREATE TRIGGER aadc_audit_no_delete BEFORE DELETE ON aadc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('aadc_audit', 'DROP TRIGGER IF EXISTS aadc_audit_no_truncate ON aadc_audit'),
    ('aadc_audit', 'CREATE TRIGGER aadc_audit_no_truncate BEFORE TRUNCATE ON aadc_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('aiify_audit_log', 'DROP TRIGGER IF EXISTS aiify_audit_log_no_update ON aiify_audit_log'),
    ('aiify_audit_log', 'CREATE TRIGGER aiify_audit_log_no_update BEFORE UPDATE ON aiify_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('aiify_audit_log', 'DROP TRIGGER IF EXISTS aiify_audit_log_no_delete ON aiify_audit_log'),
    ('aiify_audit_log', 'CREATE TRIGGER aiify_audit_log_no_delete BEFORE DELETE ON aiify_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('aiify_audit_log', 'DROP TRIGGER IF EXISTS aiify_audit_log_no_truncate ON aiify_audit_log'),
    ('aiify_audit_log', 'CREATE TRIGGER aiify_audit_log_no_truncate BEFORE TRUNCATE ON aiify_audit_log FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('aiml_audit', 'DROP TRIGGER IF EXISTS aiml_audit_no_update ON aiml_audit'),
    ('aiml_audit', 'CREATE TRIGGER aiml_audit_no_update BEFORE UPDATE ON aiml_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('aiml_audit', 'DROP TRIGGER IF EXISTS aiml_audit_no_delete ON aiml_audit'),
    ('aiml_audit', 'CREATE TRIGGER aiml_audit_no_delete BEFORE DELETE ON aiml_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('aiml_audit', 'DROP TRIGGER IF EXISTS aiml_audit_no_truncate ON aiml_audit'),
    ('aiml_audit', 'CREATE TRIGGER aiml_audit_no_truncate BEFORE TRUNCATE ON aiml_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('ccc_audit', 'DROP TRIGGER IF EXISTS ccc_audit_no_update ON ccc_audit'),
    ('ccc_audit', 'CREATE TRIGGER ccc_audit_no_update BEFORE UPDATE ON ccc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('ccc_audit', 'DROP TRIGGER IF EXISTS ccc_audit_no_delete ON ccc_audit'),
    ('ccc_audit', 'CREATE TRIGGER ccc_audit_no_delete BEFORE DELETE ON ccc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('ccc_audit', 'DROP TRIGGER IF EXISTS ccc_audit_no_truncate ON ccc_audit'),
    ('ccc_audit', 'CREATE TRIGGER ccc_audit_no_truncate BEFORE TRUNCATE ON ccc_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('dsoc_audit', 'DROP TRIGGER IF EXISTS dsoc_audit_no_update ON dsoc_audit'),
    ('dsoc_audit', 'CREATE TRIGGER dsoc_audit_no_update BEFORE UPDATE ON dsoc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('dsoc_audit', 'DROP TRIGGER IF EXISTS dsoc_audit_no_delete ON dsoc_audit'),
    ('dsoc_audit', 'CREATE TRIGGER dsoc_audit_no_delete BEFORE DELETE ON dsoc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('dsoc_audit', 'DROP TRIGGER IF EXISTS dsoc_audit_no_truncate ON dsoc_audit'),
    ('dsoc_audit', 'CREATE TRIGGER dsoc_audit_no_truncate BEFORE TRUNCATE ON dsoc_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('noc_audit', 'DROP TRIGGER IF EXISTS noc_audit_no_update ON noc_audit'),
    ('noc_audit', 'CREATE TRIGGER noc_audit_no_update BEFORE UPDATE ON noc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('noc_audit', 'DROP TRIGGER IF EXISTS noc_audit_no_delete ON noc_audit'),
    ('noc_audit', 'CREATE TRIGGER noc_audit_no_delete BEFORE DELETE ON noc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('noc_audit', 'DROP TRIGGER IF EXISTS noc_audit_no_truncate ON noc_audit'),
    ('noc_audit', 'CREATE TRIGGER noc_audit_no_truncate BEFORE TRUNCATE ON noc_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('pmc_audit', 'DROP TRIGGER IF EXISTS pmc_audit_no_update ON pmc_audit'),
    ('pmc_audit', 'CREATE TRIGGER pmc_audit_no_update BEFORE UPDATE ON pmc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('pmc_audit', 'DROP TRIGGER IF EXISTS pmc_audit_no_delete ON pmc_audit'),
    ('pmc_audit', 'CREATE TRIGGER pmc_audit_no_delete BEFORE DELETE ON pmc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('pmc_audit', 'DROP TRIGGER IF EXISTS pmc_audit_no_truncate ON pmc_audit'),
    ('pmc_audit', 'CREATE TRIGGER pmc_audit_no_truncate BEFORE TRUNCATE ON pmc_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('qdc_audit', 'DROP TRIGGER IF EXISTS qdc_audit_no_update ON qdc_audit'),
    ('qdc_audit', 'CREATE TRIGGER qdc_audit_no_update BEFORE UPDATE ON qdc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('qdc_audit', 'DROP TRIGGER IF EXISTS qdc_audit_no_delete ON qdc_audit'),
    ('qdc_audit', 'CREATE TRIGGER qdc_audit_no_delete BEFORE DELETE ON qdc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('qdc_audit', 'DROP TRIGGER IF EXISTS qdc_audit_no_truncate ON qdc_audit'),
    ('qdc_audit', 'CREATE TRIGGER qdc_audit_no_truncate BEFORE TRUNCATE ON qdc_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('slides_audit', 'DROP TRIGGER IF EXISTS slides_audit_no_update ON slides_audit'),
    ('slides_audit', 'CREATE TRIGGER slides_audit_no_update BEFORE UPDATE ON slides_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('slides_audit', 'DROP TRIGGER IF EXISTS slides_audit_no_delete ON slides_audit'),
    ('slides_audit', 'CREATE TRIGGER slides_audit_no_delete BEFORE DELETE ON slides_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('slides_audit', 'DROP TRIGGER IF EXISTS slides_audit_no_truncate ON slides_audit'),
    ('slides_audit', 'CREATE TRIGGER slides_audit_no_truncate BEFORE TRUNCATE ON slides_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('mc_audit', 'DROP TRIGGER IF EXISTS mc_audit_no_update ON mc_audit'),
    ('mc_audit', 'CREATE TRIGGER mc_audit_no_update BEFORE UPDATE ON mc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('mc_audit', 'DROP TRIGGER IF EXISTS mc_audit_no_delete ON mc_audit'),
    ('mc_audit', 'CREATE TRIGGER mc_audit_no_delete BEFORE DELETE ON mc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('mc_audit', 'DROP TRIGGER IF EXISTS mc_audit_no_truncate ON mc_audit'),
    ('mc_audit', 'CREATE TRIGGER mc_audit_no_truncate BEFORE TRUNCATE ON mc_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('od_audit', 'DROP TRIGGER IF EXISTS od_audit_no_update ON od_audit'),
    ('od_audit', 'CREATE TRIGGER od_audit_no_update BEFORE UPDATE ON od_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('od_audit', 'DROP TRIGGER IF EXISTS od_audit_no_delete ON od_audit'),
    ('od_audit', 'CREATE TRIGGER od_audit_no_delete BEFORE DELETE ON od_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('od_audit', 'DROP TRIGGER IF EXISTS od_audit_no_truncate ON od_audit'),
    ('od_audit', 'CREATE TRIGGER od_audit_no_truncate BEFORE TRUNCATE ON od_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('pc_audit', 'DROP TRIGGER IF EXISTS pc_audit_no_update ON pc_audit'),
    ('pc_audit', 'CREATE TRIGGER pc_audit_no_update BEFORE UPDATE ON pc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('pc_audit', 'DROP TRIGGER IF EXISTS pc_audit_no_delete ON pc_audit'),
    ('pc_audit', 'CREATE TRIGGER pc_audit_no_delete BEFORE DELETE ON pc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('pc_audit', 'DROP TRIGGER IF EXISTS pc_audit_no_truncate ON pc_audit'),
    ('pc_audit', 'CREATE TRIGGER pc_audit_no_truncate BEFORE TRUNCATE ON pc_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('idc_audit', 'DROP TRIGGER IF EXISTS idc_audit_no_update ON idc_audit'),
    ('idc_audit', 'CREATE TRIGGER idc_audit_no_update BEFORE UPDATE ON idc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('idc_audit', 'DROP TRIGGER IF EXISTS idc_audit_no_delete ON idc_audit'),
    ('idc_audit', 'CREATE TRIGGER idc_audit_no_delete BEFORE DELETE ON idc_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('idc_audit', 'DROP TRIGGER IF EXISTS idc_audit_no_truncate ON idc_audit'),
    ('idc_audit', 'CREATE TRIGGER idc_audit_no_truncate BEFORE TRUNCATE ON idc_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
    ('nc_nqe_audit_log', 'DROP TRIGGER IF EXISTS nc_nqe_audit_log_no_update ON nc_nqe_audit_log'),
    ('nc_nqe_audit_log', 'CREATE TRIGGER nc_nqe_audit_log_no_update BEFORE UPDATE ON nc_nqe_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('nc_nqe_audit_log', 'DROP TRIGGER IF EXISTS nc_nqe_audit_log_no_delete ON nc_nqe_audit_log'),
    ('nc_nqe_audit_log', 'CREATE TRIGGER nc_nqe_audit_log_no_delete BEFORE DELETE ON nc_nqe_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()'),
    ('nc_nqe_audit_log', 'DROP TRIGGER IF EXISTS nc_nqe_audit_log_no_truncate ON nc_nqe_audit_log'),
    ('nc_nqe_audit_log', 'CREATE TRIGGER nc_nqe_audit_log_no_truncate BEFORE TRUNCATE ON nc_nqe_audit_log FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()'),
)


def _is_pg(conn) -> bool:
    from tools.db.storage import is_pg

    return is_pg(conn)


def _exists(conn, table: str, pg: bool) -> bool:
    if pg:
        row = conn.execute("SELECT 1 FROM information_schema.tables WHERE table_schema='public' AND table_name=?",
                           (table,)).fetchone()
    else:
        # pg-portability: sqlite-only path -- the SQLite branch of the pg check above.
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
