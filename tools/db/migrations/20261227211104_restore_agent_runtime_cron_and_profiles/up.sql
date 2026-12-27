-- Migration: 20261227211104_restore_agent_runtime_cron_and_profiles
-- CUI // SP-CTI
--
-- Three standalone-agent tables that never existed on the live PostgreSQL database (measured
-- 2026-12-27). Migrations 289 and 290 are <= 341, so tools/db/bootstrap_pg.py STAMPED them
-- applied without running them, and tools/db/schema/pg_consolidated.sql never carried them:
--
--   agent_cron_jobs / agent_cron_runs  tools/agent_runtime/cron.py, drained by the
--       agent_cron_reflex Genesis reflex (REFLEX_NAMES in tools/genesis/daemon.py) and the
--       `icdev cron` CLI. cron.py self-creates both via _ensure_schema, and yet the live
--       database still has neither, so the reflex has never had a job store there.
--   sag_profiles  tools/agent_runtime/profiles.py (`icdev profile`, runtime.py).
--
-- (svc-fu-23) DDL copied VERBATIM from 289_agent_cron_jobs.sql and 290_sag_profiles.sql, plus
-- the agent_cron_jobs.unattended column that 20260809213046_agov_unattended_sessions adds --
-- that migration DID run on live, found no agent_cron_jobs, and skipped its half by design, so
-- creating the table now without the column would leave it behind for good. 290's ALTER of
-- sag_user_profiles is not repeated: live already has that column. TEXT-only, dialect-neutral,
-- idempotent; a no-op on SQLite, where all of it already ran.

-- ── 289_agent_cron_jobs.sql ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS agent_cron_jobs (
    id                    TEXT PRIMARY KEY,
    name                  TEXT NOT NULL,
    user_id               TEXT NOT NULL DEFAULT 'default',
    tenant_id             TEXT DEFAULT '',
    classification        TEXT DEFAULT 'CUI',
    mode                  TEXT NOT NULL,          -- 'agent' | 'script'
    payload               TEXT NOT NULL,          -- agent prompt or allowlisted command
    schedule_kind         TEXT NOT NULL,          -- 'interval' | 'cron'
    schedule_expr         TEXT NOT NULL,          -- '900' seconds or '*/5 * * * *'
    delivery              TEXT DEFAULT 'log',     -- 'log' | 'email' | 'gateway:<ch>:<chat>'
    status                TEXT DEFAULT 'active',  -- 'active' | 'paused'
    max_retries           INTEGER DEFAULT 0,
    retry_backoff_seconds INTEGER DEFAULT 60,
    attempt               INTEGER DEFAULT 0,      -- current retry attempt (0 = fresh)
    next_run_at           TEXT,
    last_run_at           TEXT,
    last_status           TEXT,
    run_count             INTEGER DEFAULT 0,
    created_at            TEXT,
    updated_at            TEXT
);

CREATE INDEX IF NOT EXISTS idx_agent_cron_jobs_due
    ON agent_cron_jobs (status, next_run_at);
CREATE INDEX IF NOT EXISTS idx_agent_cron_jobs_user
    ON agent_cron_jobs (user_id);

CREATE TABLE IF NOT EXISTS agent_cron_runs (
    id              TEXT PRIMARY KEY,
    job_id          TEXT NOT NULL,
    started_at      TEXT,
    finished_at     TEXT,
    success         INTEGER,
    attempt         INTEGER DEFAULT 0,
    mode            TEXT,
    output          TEXT,
    error           TEXT,
    delivered       INTEGER DEFAULT 0,
    delivery_target TEXT,
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT
);

CREATE INDEX IF NOT EXISTS idx_agent_cron_runs_job
    ON agent_cron_runs (job_id, started_at);

-- ── 20260809213046_agov_unattended_sessions (its agent_cron_jobs half) ──────
ALTER TABLE agent_cron_jobs ADD COLUMN IF NOT EXISTS unattended INTEGER DEFAULT 0;

-- ── 290_sag_profiles.sql ─────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS sag_profiles (
    name           TEXT PRIMARY KEY,
    state_dir      TEXT,
    description    TEXT DEFAULT '',
    classification TEXT DEFAULT 'CUI',
    created_at     TEXT,
    updated_at     TEXT
);
