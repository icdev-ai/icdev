-- Migration: 20261227211101_restore_data_canvas_mapping_tables
-- CUI // SP-CTI
--
-- Four Data Design Canvas tables (tools/data_canvas/, blueprint registered in
-- args/component_registry.yaml) -- the AI data-mapping trio and the data-mesh OPA policy
-- audit log -- are declared in tools/db/schema/pg_consolidated.sql but were absent from the
-- live PostgreSQL database (measured 2026-12-27): it predates the snapshot's addition of
-- them, and tools/db/bootstrap_pg.py STAMPED migration 273 applied without running it.
-- tools/data_canvas/db/init_db.py creates them on first use, so the canvas degraded instead of
-- failing, but the schema is declared and belongs in the migration chain. (svc-fu-23)
--
-- Copied VERBATIM from 273_data_canvas_core.sql (only these four of its tables were missing).
-- Portable DDL; every statement is CREATE ... IF NOT EXISTS, so on SQLite -- where 273 ran --
-- this is a no-op. dd_mapping_sessions precedes the two tables that reference it.

-- ── Data-mesh OPA policy decisions (273) ─────────────────────────────────────
CREATE TABLE IF NOT EXISTS dm_policy_audit_log (
    id              TEXT PRIMARY KEY,
    policy_id       TEXT,
    "user"          TEXT DEFAULT 'system',
    resource        TEXT DEFAULT '{}',
    decision        INTEGER DEFAULT 0,
    reason          TEXT DEFAULT '',
    method          TEXT DEFAULT 'local',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_dm_policy_audit_created ON dm_policy_audit_log(created_at DESC);

-- ── AI Data Mapping (273) ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dd_mapping_sessions (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL DEFAULT 'Untitled Mapping',
    source_format       TEXT NOT NULL DEFAULT 'json_schema',
    target_format       TEXT NOT NULL DEFAULT 'sql_ddl',
    source_schema_json  TEXT DEFAULT '{}',
    target_schema_json  TEXT DEFAULT '{}',
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','ingested','suggested','complete','error')),
    field_count         INTEGER DEFAULT 0,
    confirmed_count     INTEGER DEFAULT 0,
    rejected_count      INTEGER DEFAULT 0,
    classification      TEXT NOT NULL DEFAULT 'CUI',
    tenant_id           TEXT NOT NULL DEFAULT 'default',
    created_by          TEXT DEFAULT '',
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_dd_ms_tenant  ON dd_mapping_sessions(tenant_id);
CREATE INDEX IF NOT EXISTS idx_dd_ms_status  ON dd_mapping_sessions(status);
CREATE INDEX IF NOT EXISTS idx_dd_ms_created ON dd_mapping_sessions(created_at DESC);

CREATE TABLE IF NOT EXISTS dd_field_mappings (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL REFERENCES dd_mapping_sessions(id) ON DELETE CASCADE,
    source_field    TEXT NOT NULL,
    source_type     TEXT DEFAULT '',
    source_path     TEXT DEFAULT '',
    target_field    TEXT NOT NULL,
    target_type     TEXT DEFAULT '',
    target_path     TEXT DEFAULT '',
    confidence      REAL NOT NULL DEFAULT 0.0,
    match_method    TEXT DEFAULT 'name'
                    CHECK (match_method IN ('name','semantic','type','combined','manual')),
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','confirmed','rejected','needs_review')),
    transform_expr  TEXT DEFAULT '',
    notes           TEXT DEFAULT '',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_dd_fm_session    ON dd_field_mappings(session_id);
CREATE INDEX IF NOT EXISTS idx_dd_fm_status     ON dd_field_mappings(status);
CREATE INDEX IF NOT EXISTS idx_dd_fm_confidence ON dd_field_mappings(confidence DESC);

CREATE TABLE IF NOT EXISTS dd_mapping_transforms (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL REFERENCES dd_mapping_sessions(id),
    artifact_type   TEXT NOT NULL DEFAULT 'sql'
                    CHECK (artifact_type IN ('sql','python','dbt','xslt')),
    artifact_text   TEXT NOT NULL DEFAULT '',
    field_count     INTEGER DEFAULT 0,
    generated_by    TEXT DEFAULT 'ai',
    model_used      TEXT DEFAULT '',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_dd_mt_session ON dd_mapping_transforms(session_id);
CREATE INDEX IF NOT EXISTS idx_dd_mt_created ON dd_mapping_transforms(created_at DESC);
