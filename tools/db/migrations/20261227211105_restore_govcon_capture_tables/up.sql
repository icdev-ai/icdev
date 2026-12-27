-- Migration: 20261227211105_restore_govcon_capture_tables
-- CUI // SP-CTI
--
-- Three RFI/capture tables read and written by the RFI canvas (tools/govcon/
-- rfi_canvas_blueprint.py, registered in args/component_registry.yaml) never existed on the
-- live PostgreSQL database (measured 2026-12-27). Migrations 240, 255 and 256 are <= 341, so
-- tools/db/bootstrap_pg.py STAMPED them applied without running them, and
-- tools/db/schema/pg_consolidated.sql never carried them:
--
--   capture_strategy          tools/govcon/capture_strategy.py (win themes / golden thread),
--                             read by response_drafter.py, rfi_workbench.py, cortex/rest_v1.py
--   govcon_prior_submissions  tools/govcon/evidence_corpus.py (the canvas's evidence corpus
--                             page) and tools/rag/source_registry.py
--   rfi_section_history       tools/govcon/rfi_workbench.py (per-section save history)
--
-- 255 also adds rfi_workbench_sessions.opportunity_id, which live lacks for the same reason;
-- it is restored here with the IF NOT EXISTS form 255 itself uses for PostgreSQL. (svc-fu-23)
--
-- DDL copied VERBATIM from 240_rfi_section_history.sql, 255_capture_strategy.sql and
-- 256_govcon_prior_submissions.sql. Idempotent; a no-op on SQLite, where all of it ran.

-- ── 240_rfi_section_history.sql ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rfi_section_history (
    id TEXT PRIMARY KEY,
    section_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    content TEXT NOT NULL,
    saved_at TEXT NOT NULL,
    save_type TEXT NOT NULL DEFAULT 'manual'
);

CREATE INDEX IF NOT EXISTS idx_rfi_history_section ON rfi_section_history(section_id);
CREATE INDEX IF NOT EXISTS idx_rfi_history_session ON rfi_section_history(session_id);

-- ── 255_capture_strategy.sql ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS capture_strategy (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL DEFAULT 'default',
    is_active       INTEGER NOT NULL DEFAULT 1,
    golden_thread   TEXT NOT NULL DEFAULT '',
    win_themes      TEXT NOT NULL DEFAULT '[]',
    discriminators  TEXT NOT NULL DEFAULT '[]',
    proof_points    TEXT NOT NULL DEFAULT '[]',
    ghosting        TEXT NOT NULL DEFAULT '[]',
    hot_buttons     TEXT NOT NULL DEFAULT '[]',
    updated_by      TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    tenant_id       TEXT,
    classification  TEXT DEFAULT 'CUI'
);

CREATE INDEX IF NOT EXISTS idx_capture_strategy_active ON capture_strategy(is_active);

ALTER TABLE rfi_workbench_sessions ADD COLUMN IF NOT EXISTS opportunity_id TEXT;

-- ── 256_govcon_prior_submissions.sql ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS govcon_prior_submissions (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    doc_type        TEXT NOT NULL DEFAULT 'proposal'
        CHECK(doc_type IN ('rfi', 'proposal', 'award', 'cpars')),
    outcome         TEXT NOT NULL DEFAULT 'unknown'
        CHECK(outcome IN ('won', 'lost', 'no_award', 'cancelled', 'unknown')),
    opportunity_id  TEXT,
    solicitation_number TEXT,
    file_name       TEXT NOT NULL,
    file_path       TEXT NOT NULL DEFAULT '',
    file_hash       TEXT NOT NULL,
    file_size       INTEGER DEFAULT 0,
    extracted_text  TEXT,
    extraction_method TEXT DEFAULT '',
    chunk_count     INTEGER DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending', 'extracting', 'extracted', 'failed', 'ingested')),
    uploaded_by     TEXT DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    tenant_id       TEXT,
    classification  TEXT DEFAULT 'CUI'
);

-- file_hash answers the user's actual question on drop: "already in the library?"
CREATE UNIQUE INDEX IF NOT EXISTS idx_govcon_prior_sub_hash
    ON govcon_prior_submissions(file_hash);
CREATE INDEX IF NOT EXISTS idx_govcon_prior_sub_status
    ON govcon_prior_submissions(status);
CREATE INDEX IF NOT EXISTS idx_govcon_prior_sub_outcome
    ON govcon_prior_submissions(outcome);
CREATE INDEX IF NOT EXISTS idx_govcon_prior_sub_tenant
    ON govcon_prior_submissions(tenant_id);
