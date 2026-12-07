# CUI // SP-CTI
"""Migration 20261207041047 -- append-only batch 2: the security audit tables (shape (b)).

The append-only census found these with NOTHING at the database stopping an UPDATE
or DELETE -- only the PreToolUse hook's list, which never sees the application's own
SQL: the AAC audit log, RLS / column-mask / field-filter decisions, OSINT privacy,
ACE (audit, step audit, trust ledger), Cortex (audit, search history), the LLM
gateway and prompt-registry audits, redaction, egress policy, encryption key
history, ZTA LAC. This adds triggers refusing UPDATE and DELETE (SQLite
RAISE(ABORT); PostgreSQL a trigger function, plus TRUNCATE).

aac_audit_log.scan_id was ``REFERENCES aac_scans ON DELETE SET NULL`` -- deleting
a scan UPDATEd audit rows (rewriting which scan a row was about), and with the
trigger it would make scan deletion fail. The FK is dropped first: scan_id becomes
a plain recorded id (PostgreSQL: DROP CONSTRAINT; SQLite: the table is rebuilt
without it, every row copied).

Modules that create these tables lazily (in canvas databases this migration never
reaches) call tools.db.append_only.guard after their CREATE TABLE; this migration
covers the shared database. Literal statements, one per table: a migration is
frozen and the census reads them. A table absent from the database is skipped.
"""
from __future__ import annotations

TABLES = ['aac_audit_log', 'rls_audit', 'column_mask_audit', 'field_filter_audit', 'osint_privacy_audit', 'ace_audit_log', 'ace_step_audit_log', 'ace_trust_ledger', 'cortex_audit', 'cortex_search_history', 'llm_gateway_audit', 'prompt_audit_log', 'redaction_audit', 'egress_policy_audit', 'encryption_key_history', 'zta_lac_audit']

SQLITE = (
    ("aac_audit_log", "CREATE TRIGGER IF NOT EXISTS aac_audit_log_no_update BEFORE UPDATE ON aac_audit_log BEGIN SELECT RAISE(ABORT, 'aac_audit_log is append-only'); END"),
    ("aac_audit_log", "CREATE TRIGGER IF NOT EXISTS aac_audit_log_no_delete BEFORE DELETE ON aac_audit_log BEGIN SELECT RAISE(ABORT, 'aac_audit_log is append-only'); END"),
    ("rls_audit", "CREATE TRIGGER IF NOT EXISTS rls_audit_no_update BEFORE UPDATE ON rls_audit BEGIN SELECT RAISE(ABORT, 'rls_audit is append-only'); END"),
    ("rls_audit", "CREATE TRIGGER IF NOT EXISTS rls_audit_no_delete BEFORE DELETE ON rls_audit BEGIN SELECT RAISE(ABORT, 'rls_audit is append-only'); END"),
    ("column_mask_audit", "CREATE TRIGGER IF NOT EXISTS column_mask_audit_no_update BEFORE UPDATE ON column_mask_audit BEGIN SELECT RAISE(ABORT, 'column_mask_audit is append-only'); END"),
    ("column_mask_audit", "CREATE TRIGGER IF NOT EXISTS column_mask_audit_no_delete BEFORE DELETE ON column_mask_audit BEGIN SELECT RAISE(ABORT, 'column_mask_audit is append-only'); END"),
    ("field_filter_audit", "CREATE TRIGGER IF NOT EXISTS field_filter_audit_no_update BEFORE UPDATE ON field_filter_audit BEGIN SELECT RAISE(ABORT, 'field_filter_audit is append-only'); END"),
    ("field_filter_audit", "CREATE TRIGGER IF NOT EXISTS field_filter_audit_no_delete BEFORE DELETE ON field_filter_audit BEGIN SELECT RAISE(ABORT, 'field_filter_audit is append-only'); END"),
    ("osint_privacy_audit", "CREATE TRIGGER IF NOT EXISTS osint_privacy_audit_no_update BEFORE UPDATE ON osint_privacy_audit BEGIN SELECT RAISE(ABORT, 'osint_privacy_audit is append-only'); END"),
    ("osint_privacy_audit", "CREATE TRIGGER IF NOT EXISTS osint_privacy_audit_no_delete BEFORE DELETE ON osint_privacy_audit BEGIN SELECT RAISE(ABORT, 'osint_privacy_audit is append-only'); END"),
    ("ace_audit_log", "CREATE TRIGGER IF NOT EXISTS ace_audit_log_no_update BEFORE UPDATE ON ace_audit_log BEGIN SELECT RAISE(ABORT, 'ace_audit_log is append-only'); END"),
    ("ace_audit_log", "CREATE TRIGGER IF NOT EXISTS ace_audit_log_no_delete BEFORE DELETE ON ace_audit_log BEGIN SELECT RAISE(ABORT, 'ace_audit_log is append-only'); END"),
    ("ace_step_audit_log", "CREATE TRIGGER IF NOT EXISTS ace_step_audit_log_no_update BEFORE UPDATE ON ace_step_audit_log BEGIN SELECT RAISE(ABORT, 'ace_step_audit_log is append-only'); END"),
    ("ace_step_audit_log", "CREATE TRIGGER IF NOT EXISTS ace_step_audit_log_no_delete BEFORE DELETE ON ace_step_audit_log BEGIN SELECT RAISE(ABORT, 'ace_step_audit_log is append-only'); END"),
    ("ace_trust_ledger", "CREATE TRIGGER IF NOT EXISTS ace_trust_ledger_no_update BEFORE UPDATE ON ace_trust_ledger BEGIN SELECT RAISE(ABORT, 'ace_trust_ledger is append-only'); END"),
    ("ace_trust_ledger", "CREATE TRIGGER IF NOT EXISTS ace_trust_ledger_no_delete BEFORE DELETE ON ace_trust_ledger BEGIN SELECT RAISE(ABORT, 'ace_trust_ledger is append-only'); END"),
    ("cortex_audit", "CREATE TRIGGER IF NOT EXISTS cortex_audit_no_update BEFORE UPDATE ON cortex_audit BEGIN SELECT RAISE(ABORT, 'cortex_audit is append-only'); END"),
    ("cortex_audit", "CREATE TRIGGER IF NOT EXISTS cortex_audit_no_delete BEFORE DELETE ON cortex_audit BEGIN SELECT RAISE(ABORT, 'cortex_audit is append-only'); END"),
    ("cortex_search_history", "CREATE TRIGGER IF NOT EXISTS cortex_search_history_no_update BEFORE UPDATE ON cortex_search_history BEGIN SELECT RAISE(ABORT, 'cortex_search_history is append-only'); END"),
    ("cortex_search_history", "CREATE TRIGGER IF NOT EXISTS cortex_search_history_no_delete BEFORE DELETE ON cortex_search_history BEGIN SELECT RAISE(ABORT, 'cortex_search_history is append-only'); END"),
    ("llm_gateway_audit", "CREATE TRIGGER IF NOT EXISTS llm_gateway_audit_no_update BEFORE UPDATE ON llm_gateway_audit BEGIN SELECT RAISE(ABORT, 'llm_gateway_audit is append-only'); END"),
    ("llm_gateway_audit", "CREATE TRIGGER IF NOT EXISTS llm_gateway_audit_no_delete BEFORE DELETE ON llm_gateway_audit BEGIN SELECT RAISE(ABORT, 'llm_gateway_audit is append-only'); END"),
    ("prompt_audit_log", "CREATE TRIGGER IF NOT EXISTS prompt_audit_log_no_update BEFORE UPDATE ON prompt_audit_log BEGIN SELECT RAISE(ABORT, 'prompt_audit_log is append-only'); END"),
    ("prompt_audit_log", "CREATE TRIGGER IF NOT EXISTS prompt_audit_log_no_delete BEFORE DELETE ON prompt_audit_log BEGIN SELECT RAISE(ABORT, 'prompt_audit_log is append-only'); END"),
    ("redaction_audit", "CREATE TRIGGER IF NOT EXISTS redaction_audit_no_update BEFORE UPDATE ON redaction_audit BEGIN SELECT RAISE(ABORT, 'redaction_audit is append-only'); END"),
    ("redaction_audit", "CREATE TRIGGER IF NOT EXISTS redaction_audit_no_delete BEFORE DELETE ON redaction_audit BEGIN SELECT RAISE(ABORT, 'redaction_audit is append-only'); END"),
    ("egress_policy_audit", "CREATE TRIGGER IF NOT EXISTS egress_policy_audit_no_update BEFORE UPDATE ON egress_policy_audit BEGIN SELECT RAISE(ABORT, 'egress_policy_audit is append-only'); END"),
    ("egress_policy_audit", "CREATE TRIGGER IF NOT EXISTS egress_policy_audit_no_delete BEFORE DELETE ON egress_policy_audit BEGIN SELECT RAISE(ABORT, 'egress_policy_audit is append-only'); END"),
    ("encryption_key_history", "CREATE TRIGGER IF NOT EXISTS encryption_key_history_no_update BEFORE UPDATE ON encryption_key_history BEGIN SELECT RAISE(ABORT, 'encryption_key_history is append-only'); END"),
    ("encryption_key_history", "CREATE TRIGGER IF NOT EXISTS encryption_key_history_no_delete BEFORE DELETE ON encryption_key_history BEGIN SELECT RAISE(ABORT, 'encryption_key_history is append-only'); END"),
    ("zta_lac_audit", "CREATE TRIGGER IF NOT EXISTS zta_lac_audit_no_update BEFORE UPDATE ON zta_lac_audit BEGIN SELECT RAISE(ABORT, 'zta_lac_audit is append-only'); END"),
    ("zta_lac_audit", "CREATE TRIGGER IF NOT EXISTS zta_lac_audit_no_delete BEFORE DELETE ON zta_lac_audit BEGIN SELECT RAISE(ABORT, 'zta_lac_audit is append-only'); END"),
)

PG_FUNCTION = """CREATE OR REPLACE FUNCTION icdev_append_only()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = TG_TABLE_NAME || ' is append-only';
END;
$$ LANGUAGE plpgsql"""

PG = (
    ("aac_audit_log", "DROP TRIGGER IF EXISTS aac_audit_log_no_update ON aac_audit_log"),
    ("aac_audit_log", "CREATE TRIGGER aac_audit_log_no_update BEFORE UPDATE ON aac_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("aac_audit_log", "DROP TRIGGER IF EXISTS aac_audit_log_no_delete ON aac_audit_log"),
    ("aac_audit_log", "CREATE TRIGGER aac_audit_log_no_delete BEFORE DELETE ON aac_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("aac_audit_log", "DROP TRIGGER IF EXISTS aac_audit_log_no_truncate ON aac_audit_log"),
    ("aac_audit_log", "CREATE TRIGGER aac_audit_log_no_truncate BEFORE TRUNCATE ON aac_audit_log FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("rls_audit", "DROP TRIGGER IF EXISTS rls_audit_no_update ON rls_audit"),
    ("rls_audit", "CREATE TRIGGER rls_audit_no_update BEFORE UPDATE ON rls_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("rls_audit", "DROP TRIGGER IF EXISTS rls_audit_no_delete ON rls_audit"),
    ("rls_audit", "CREATE TRIGGER rls_audit_no_delete BEFORE DELETE ON rls_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("rls_audit", "DROP TRIGGER IF EXISTS rls_audit_no_truncate ON rls_audit"),
    ("rls_audit", "CREATE TRIGGER rls_audit_no_truncate BEFORE TRUNCATE ON rls_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("column_mask_audit", "DROP TRIGGER IF EXISTS column_mask_audit_no_update ON column_mask_audit"),
    ("column_mask_audit", "CREATE TRIGGER column_mask_audit_no_update BEFORE UPDATE ON column_mask_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("column_mask_audit", "DROP TRIGGER IF EXISTS column_mask_audit_no_delete ON column_mask_audit"),
    ("column_mask_audit", "CREATE TRIGGER column_mask_audit_no_delete BEFORE DELETE ON column_mask_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("column_mask_audit", "DROP TRIGGER IF EXISTS column_mask_audit_no_truncate ON column_mask_audit"),
    ("column_mask_audit", "CREATE TRIGGER column_mask_audit_no_truncate BEFORE TRUNCATE ON column_mask_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("field_filter_audit", "DROP TRIGGER IF EXISTS field_filter_audit_no_update ON field_filter_audit"),
    ("field_filter_audit", "CREATE TRIGGER field_filter_audit_no_update BEFORE UPDATE ON field_filter_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("field_filter_audit", "DROP TRIGGER IF EXISTS field_filter_audit_no_delete ON field_filter_audit"),
    ("field_filter_audit", "CREATE TRIGGER field_filter_audit_no_delete BEFORE DELETE ON field_filter_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("field_filter_audit", "DROP TRIGGER IF EXISTS field_filter_audit_no_truncate ON field_filter_audit"),
    ("field_filter_audit", "CREATE TRIGGER field_filter_audit_no_truncate BEFORE TRUNCATE ON field_filter_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("osint_privacy_audit", "DROP TRIGGER IF EXISTS osint_privacy_audit_no_update ON osint_privacy_audit"),
    ("osint_privacy_audit", "CREATE TRIGGER osint_privacy_audit_no_update BEFORE UPDATE ON osint_privacy_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("osint_privacy_audit", "DROP TRIGGER IF EXISTS osint_privacy_audit_no_delete ON osint_privacy_audit"),
    ("osint_privacy_audit", "CREATE TRIGGER osint_privacy_audit_no_delete BEFORE DELETE ON osint_privacy_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("osint_privacy_audit", "DROP TRIGGER IF EXISTS osint_privacy_audit_no_truncate ON osint_privacy_audit"),
    ("osint_privacy_audit", "CREATE TRIGGER osint_privacy_audit_no_truncate BEFORE TRUNCATE ON osint_privacy_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("ace_audit_log", "DROP TRIGGER IF EXISTS ace_audit_log_no_update ON ace_audit_log"),
    ("ace_audit_log", "CREATE TRIGGER ace_audit_log_no_update BEFORE UPDATE ON ace_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("ace_audit_log", "DROP TRIGGER IF EXISTS ace_audit_log_no_delete ON ace_audit_log"),
    ("ace_audit_log", "CREATE TRIGGER ace_audit_log_no_delete BEFORE DELETE ON ace_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("ace_audit_log", "DROP TRIGGER IF EXISTS ace_audit_log_no_truncate ON ace_audit_log"),
    ("ace_audit_log", "CREATE TRIGGER ace_audit_log_no_truncate BEFORE TRUNCATE ON ace_audit_log FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("ace_step_audit_log", "DROP TRIGGER IF EXISTS ace_step_audit_log_no_update ON ace_step_audit_log"),
    ("ace_step_audit_log", "CREATE TRIGGER ace_step_audit_log_no_update BEFORE UPDATE ON ace_step_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("ace_step_audit_log", "DROP TRIGGER IF EXISTS ace_step_audit_log_no_delete ON ace_step_audit_log"),
    ("ace_step_audit_log", "CREATE TRIGGER ace_step_audit_log_no_delete BEFORE DELETE ON ace_step_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("ace_step_audit_log", "DROP TRIGGER IF EXISTS ace_step_audit_log_no_truncate ON ace_step_audit_log"),
    ("ace_step_audit_log", "CREATE TRIGGER ace_step_audit_log_no_truncate BEFORE TRUNCATE ON ace_step_audit_log FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("ace_trust_ledger", "DROP TRIGGER IF EXISTS ace_trust_ledger_no_update ON ace_trust_ledger"),
    ("ace_trust_ledger", "CREATE TRIGGER ace_trust_ledger_no_update BEFORE UPDATE ON ace_trust_ledger FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("ace_trust_ledger", "DROP TRIGGER IF EXISTS ace_trust_ledger_no_delete ON ace_trust_ledger"),
    ("ace_trust_ledger", "CREATE TRIGGER ace_trust_ledger_no_delete BEFORE DELETE ON ace_trust_ledger FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("ace_trust_ledger", "DROP TRIGGER IF EXISTS ace_trust_ledger_no_truncate ON ace_trust_ledger"),
    ("ace_trust_ledger", "CREATE TRIGGER ace_trust_ledger_no_truncate BEFORE TRUNCATE ON ace_trust_ledger FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("cortex_audit", "DROP TRIGGER IF EXISTS cortex_audit_no_update ON cortex_audit"),
    ("cortex_audit", "CREATE TRIGGER cortex_audit_no_update BEFORE UPDATE ON cortex_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("cortex_audit", "DROP TRIGGER IF EXISTS cortex_audit_no_delete ON cortex_audit"),
    ("cortex_audit", "CREATE TRIGGER cortex_audit_no_delete BEFORE DELETE ON cortex_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("cortex_audit", "DROP TRIGGER IF EXISTS cortex_audit_no_truncate ON cortex_audit"),
    ("cortex_audit", "CREATE TRIGGER cortex_audit_no_truncate BEFORE TRUNCATE ON cortex_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("cortex_search_history", "DROP TRIGGER IF EXISTS cortex_search_history_no_update ON cortex_search_history"),
    ("cortex_search_history", "CREATE TRIGGER cortex_search_history_no_update BEFORE UPDATE ON cortex_search_history FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("cortex_search_history", "DROP TRIGGER IF EXISTS cortex_search_history_no_delete ON cortex_search_history"),
    ("cortex_search_history", "CREATE TRIGGER cortex_search_history_no_delete BEFORE DELETE ON cortex_search_history FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("cortex_search_history", "DROP TRIGGER IF EXISTS cortex_search_history_no_truncate ON cortex_search_history"),
    ("cortex_search_history", "CREATE TRIGGER cortex_search_history_no_truncate BEFORE TRUNCATE ON cortex_search_history FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("llm_gateway_audit", "DROP TRIGGER IF EXISTS llm_gateway_audit_no_update ON llm_gateway_audit"),
    ("llm_gateway_audit", "CREATE TRIGGER llm_gateway_audit_no_update BEFORE UPDATE ON llm_gateway_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("llm_gateway_audit", "DROP TRIGGER IF EXISTS llm_gateway_audit_no_delete ON llm_gateway_audit"),
    ("llm_gateway_audit", "CREATE TRIGGER llm_gateway_audit_no_delete BEFORE DELETE ON llm_gateway_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("llm_gateway_audit", "DROP TRIGGER IF EXISTS llm_gateway_audit_no_truncate ON llm_gateway_audit"),
    ("llm_gateway_audit", "CREATE TRIGGER llm_gateway_audit_no_truncate BEFORE TRUNCATE ON llm_gateway_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("prompt_audit_log", "DROP TRIGGER IF EXISTS prompt_audit_log_no_update ON prompt_audit_log"),
    ("prompt_audit_log", "CREATE TRIGGER prompt_audit_log_no_update BEFORE UPDATE ON prompt_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("prompt_audit_log", "DROP TRIGGER IF EXISTS prompt_audit_log_no_delete ON prompt_audit_log"),
    ("prompt_audit_log", "CREATE TRIGGER prompt_audit_log_no_delete BEFORE DELETE ON prompt_audit_log FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("prompt_audit_log", "DROP TRIGGER IF EXISTS prompt_audit_log_no_truncate ON prompt_audit_log"),
    ("prompt_audit_log", "CREATE TRIGGER prompt_audit_log_no_truncate BEFORE TRUNCATE ON prompt_audit_log FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("redaction_audit", "DROP TRIGGER IF EXISTS redaction_audit_no_update ON redaction_audit"),
    ("redaction_audit", "CREATE TRIGGER redaction_audit_no_update BEFORE UPDATE ON redaction_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("redaction_audit", "DROP TRIGGER IF EXISTS redaction_audit_no_delete ON redaction_audit"),
    ("redaction_audit", "CREATE TRIGGER redaction_audit_no_delete BEFORE DELETE ON redaction_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("redaction_audit", "DROP TRIGGER IF EXISTS redaction_audit_no_truncate ON redaction_audit"),
    ("redaction_audit", "CREATE TRIGGER redaction_audit_no_truncate BEFORE TRUNCATE ON redaction_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("egress_policy_audit", "DROP TRIGGER IF EXISTS egress_policy_audit_no_update ON egress_policy_audit"),
    ("egress_policy_audit", "CREATE TRIGGER egress_policy_audit_no_update BEFORE UPDATE ON egress_policy_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("egress_policy_audit", "DROP TRIGGER IF EXISTS egress_policy_audit_no_delete ON egress_policy_audit"),
    ("egress_policy_audit", "CREATE TRIGGER egress_policy_audit_no_delete BEFORE DELETE ON egress_policy_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("egress_policy_audit", "DROP TRIGGER IF EXISTS egress_policy_audit_no_truncate ON egress_policy_audit"),
    ("egress_policy_audit", "CREATE TRIGGER egress_policy_audit_no_truncate BEFORE TRUNCATE ON egress_policy_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("encryption_key_history", "DROP TRIGGER IF EXISTS encryption_key_history_no_update ON encryption_key_history"),
    ("encryption_key_history", "CREATE TRIGGER encryption_key_history_no_update BEFORE UPDATE ON encryption_key_history FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("encryption_key_history", "DROP TRIGGER IF EXISTS encryption_key_history_no_delete ON encryption_key_history"),
    ("encryption_key_history", "CREATE TRIGGER encryption_key_history_no_delete BEFORE DELETE ON encryption_key_history FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("encryption_key_history", "DROP TRIGGER IF EXISTS encryption_key_history_no_truncate ON encryption_key_history"),
    ("encryption_key_history", "CREATE TRIGGER encryption_key_history_no_truncate BEFORE TRUNCATE ON encryption_key_history FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
    ("zta_lac_audit", "DROP TRIGGER IF EXISTS zta_lac_audit_no_update ON zta_lac_audit"),
    ("zta_lac_audit", "CREATE TRIGGER zta_lac_audit_no_update BEFORE UPDATE ON zta_lac_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("zta_lac_audit", "DROP TRIGGER IF EXISTS zta_lac_audit_no_delete ON zta_lac_audit"),
    ("zta_lac_audit", "CREATE TRIGGER zta_lac_audit_no_delete BEFORE DELETE ON zta_lac_audit FOR EACH ROW EXECUTE FUNCTION icdev_append_only()"),
    ("zta_lac_audit", "DROP TRIGGER IF EXISTS zta_lac_audit_no_truncate ON zta_lac_audit"),
    ("zta_lac_audit", "CREATE TRIGGER zta_lac_audit_no_truncate BEFORE TRUNCATE ON zta_lac_audit FOR EACH STATEMENT EXECUTE FUNCTION icdev_append_only()"),
)

AAC_SQLITE_REBUILD = (
    "ALTER TABLE aac_audit_log RENAME TO aac_audit_log__fk",
    """CREATE TABLE aac_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    scan_id INTEGER,
    actor TEXT NOT NULL DEFAULT 'system',
    detail TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
)""",
    "INSERT INTO aac_audit_log (id, event_type, scan_id, actor, detail, created_at) "
    "SELECT id, event_type, scan_id, actor, detail, created_at FROM aac_audit_log__fk",
    "DROP TABLE aac_audit_log__fk",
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


def _drop_aac_fk(conn, pg: bool) -> None:
    if pg:
        conn.execute("ALTER TABLE aac_audit_log DROP CONSTRAINT IF EXISTS aac_audit_log_scan_id_fkey")
    elif conn.execute("PRAGMA foreign_key_list(aac_audit_log)").fetchall():
        # One transaction: as separate autocommitted statements, a failure after
        # the rename stranded every row in aac_audit_log__fk (review round 17).
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            for stmt in AAC_SQLITE_REBUILD:
                conn.execute(stmt)
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def up(conn) -> dict:
    pg = _is_pg(conn)
    present = {t for t in TABLES if _exists(conn, t, pg)}
    if "aac_audit_log" in present:
        _drop_aac_fk(conn, pg)
    if pg and present:
        conn.execute(PG_FUNCTION)
    for table, stmt in (PG if pg else SQLITE):
        if table in present:
            conn.execute(stmt)
    conn.commit()
    return {"status": "applied", "guarded": sorted(present), "absent": sorted(set(TABLES) - present)}
