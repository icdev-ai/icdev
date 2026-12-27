-- Migration: 20261227122626_ai_telemetry_call_record
-- CUI // SP-CTI
--
-- aia-rec-01: make each ai_telemetry row a record a CDAO reviewer could replay.
-- The row held a hash of the message text, the served model and token counts --
-- not which model was ASKED for, where in the fallback chain it was served, the
-- configuration it was served under, the system prompt, the generation settings,
-- the prompt-registry layers applied, or the run it belonged to. All of those
-- were in hand inside LLMRouter at the moment it logged, and were dropped.
--
-- prompt_hash keeps its historical meaning (messages only); system_prompt_hash
-- is a separate column so the series is not silently redefined mid-history.
-- Every column is nullable: NULL means "this router path did not know", which
-- is what it means on the rows that predate this migration as well.
ALTER TABLE ai_telemetry ADD COLUMN IF NOT EXISTS requested_model TEXT;
ALTER TABLE ai_telemetry ADD COLUMN IF NOT EXISTS logical_model TEXT;
ALTER TABLE ai_telemetry ADD COLUMN IF NOT EXISTS fallback_index INTEGER;
ALTER TABLE ai_telemetry ADD COLUMN IF NOT EXISTS config_hash TEXT;
ALTER TABLE ai_telemetry ADD COLUMN IF NOT EXISTS system_prompt_hash TEXT;
ALTER TABLE ai_telemetry ADD COLUMN IF NOT EXISTS params_json TEXT;
ALTER TABLE ai_telemetry ADD COLUMN IF NOT EXISTS prompt_versions_json TEXT;
ALTER TABLE ai_telemetry ADD COLUMN IF NOT EXISTS correlation_id TEXT;
CREATE INDEX IF NOT EXISTS idx_ai_telemetry_correlation ON ai_telemetry(correlation_id);
