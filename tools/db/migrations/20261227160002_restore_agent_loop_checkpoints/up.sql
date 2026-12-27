-- Migration: 20261227160002_restore_agent_loop_checkpoints
-- CUI // SP-CTI
--
-- agent_loop_checkpoints (tools/llm/session_store.py) never existed on a PostgreSQL database
-- built by tools/db/bootstrap_pg.py: legacy migrations <= 341 are STAMPED applied
-- ('squashed-227', 'squashed-228') without running, on the promise that
-- tools/db/schema/pg_consolidated.sql carries their effect -- and the snapshot had no CREATE
-- TABLE for it. Every save_checkpoint was swallowed as a WARNING, so run_agent_loop could never
-- resume a session and replay.py found nothing to replay. Measured on the live database
-- 2026-12-27: table absent, both versions stamped. (svc-fu-21; same class as svc-fu-11.)
--
-- The table exactly as migration 227 defines it, plus the two columns and indexes migration 228
-- adds to it (228 was stamped too, so its ALTERs never ran either). Dialect-neutral DDL; every
-- statement is idempotent, so on SQLite -- where 227 and 228 already ran -- this is a no-op.

CREATE TABLE IF NOT EXISTS agent_loop_checkpoints (
    session_id        TEXT    PRIMARY KEY,
    parent_session_id TEXT    NOT NULL DEFAULT '',
    turn_number       INTEGER NOT NULL DEFAULT 0,
    messages_json     TEXT    NOT NULL DEFAULT '[]',
    model_id          TEXT    NOT NULL DEFAULT '',
    provider          TEXT    NOT NULL DEFAULT '',
    input_tokens      INTEGER NOT NULL DEFAULT 0,
    output_tokens     INTEGER NOT NULL DEFAULT 0,
    cost_usd          REAL    NOT NULL DEFAULT 0.0,
    updated_at        TEXT    NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_alc_parent_session
    ON agent_loop_checkpoints (parent_session_id)
    WHERE parent_session_id != '';

CREATE INDEX IF NOT EXISTS idx_alc_updated_at
    ON agent_loop_checkpoints (updated_at DESC);

-- migration 228 (cost attribution)
ALTER TABLE agent_loop_checkpoints
  ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT '';

ALTER TABLE agent_loop_checkpoints
  ADD COLUMN IF NOT EXISTS user_id TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_alc_tenant_id
    ON agent_loop_checkpoints (tenant_id)
    WHERE tenant_id != '';

CREATE INDEX IF NOT EXISTS idx_alc_user_id
    ON agent_loop_checkpoints (user_id)
    WHERE user_id != '';
