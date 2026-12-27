-- Migration: 20261227215808_agent_subtasks_correlation_id
-- CUI // SP-CTI
--
-- aia-trc-03: one run id end to end. A team-orchestrator workflow now runs
-- inside one agent_trace correlation scope, and every subtask row records that
-- id so tools/observability/attribution.py can put a multi-agent workflow's
-- subtasks on the same timeline as its spans, tool invocations and LLM calls.
-- NULL means "written before this column existed / outside any run".
ALTER TABLE agent_subtasks ADD COLUMN IF NOT EXISTS correlation_id TEXT;
-- team_orchestrator has always written updated_at on agent_subtasks, and the
-- PostgreSQL table has it, but the SQLite DDL in init_icdev_db.py never did, so
-- every persist on a fresh SQLite build failed. No default: SQLite cannot add a
-- column with a non-constant default.
ALTER TABLE agent_subtasks ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP;
CREATE INDEX IF NOT EXISTS idx_subtask_correlation ON agent_subtasks(correlation_id);
