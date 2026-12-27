-- CUI // SP-CTI
--
-- aia-fit-01: an AI use case declares what it is FOR, who answers for it, and how its
-- M-25-21 impact was determined. Before this the inventory held a free-text purpose,
-- a self-declared risk_level defaulting to 'minimal_risk' (which satisfied the CLS-1
-- check by existing), and a free-text responsible_official linked to nobody.
--
--   mission, operational_context, out_of_scope_uses   the declared purpose
--   decision_role        how far the output drives a decision (ai_inventory_manager.DECISION_ROLES)
--   impact_areas_json    the M25-CLS-1 areas it affects; NULL = never assessed, [] = assessed, none
--   rights_impacting, safety_impacting   CLS-3 / CLS-2 designations, derived by rule
--   classification_rationale   why the rule landed where it did
--   owner_user_id        the named accountable official: a dashboard_users id
--   llm_functions_json   the router functions that serve this use case
ALTER TABLE ai_use_case_inventory ADD COLUMN IF NOT EXISTS mission TEXT;
ALTER TABLE ai_use_case_inventory ADD COLUMN IF NOT EXISTS operational_context TEXT;
ALTER TABLE ai_use_case_inventory ADD COLUMN IF NOT EXISTS out_of_scope_uses TEXT;
ALTER TABLE ai_use_case_inventory ADD COLUMN IF NOT EXISTS decision_role TEXT;
ALTER TABLE ai_use_case_inventory ADD COLUMN IF NOT EXISTS impact_areas_json TEXT;
ALTER TABLE ai_use_case_inventory ADD COLUMN IF NOT EXISTS rights_impacting INTEGER DEFAULT 0;
ALTER TABLE ai_use_case_inventory ADD COLUMN IF NOT EXISTS safety_impacting INTEGER DEFAULT 0;
ALTER TABLE ai_use_case_inventory ADD COLUMN IF NOT EXISTS classification_rationale TEXT;
ALTER TABLE ai_use_case_inventory ADD COLUMN IF NOT EXISTS owner_user_id TEXT;
ALTER TABLE ai_use_case_inventory ADD COLUMN IF NOT EXISTS llm_functions_json TEXT;
