-- Migration: 20261227211103_restore_agent_evals_cost_attribution
-- CUI // SP-CTI
--
-- Migration 228 (agent-loop cost attribution) adds tenant_id / user_id to agent_evals. It is
-- <= 341, so tools/db/bootstrap_pg.py STAMPED it applied ('squashed-228') without running it,
-- and tools/db/schema/pg_consolidated.sql never carried the two columns: measured 2026-12-27,
-- live agent_evals has 26 columns and neither of these. svc-fu-21 restored 228's half on
-- agent_loop_checkpoints; this is the agent_evals half. (svc-fu-23)
--
-- Copied VERBATIM from 228_agent_loop_cost_attribution.sql. ADD COLUMN IF NOT EXISTS is
-- PostgreSQL syntax; the migration runner makes it a column-presence check on SQLite, where
-- 228 already ran, so there this is a no-op.

ALTER TABLE agent_evals
  ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT '';

ALTER TABLE agent_evals
  ADD COLUMN IF NOT EXISTS user_id TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_ae_tenant_id
    ON agent_evals (tenant_id)
    WHERE tenant_id != '';

CREATE INDEX IF NOT EXISTS idx_ae_user_id
    ON agent_evals (user_id)
    WHERE user_id != '';
