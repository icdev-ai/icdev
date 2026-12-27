-- Migration: 20261227220034_retire_never_created_tables
-- CUI // SP-CTI
--
-- svc-fu-26 (operator-approved "retire dead code"). Nine tables that NEVER existed on the
-- live PostgreSQL database (measured read-only 2026-12-27: information_schema.tables held
-- none of them, while schema_migrations stamped 085, 139, 184, 216 and 286 applied) and
-- whose only code was unreachable:
--
--   aadc_design_versions      085_aadc_versions.sql; no reader or writer anywhere in tools/
--   cwk_coworkers             184_coworkers_canvas_tables.sql; no reader or writer
--   cwk_sessions              184; named only in gdpr_eraser's erase list and the
--                             APPEND_ONLY_TABLES hook list (both entries removed)
--   disa_threat_signatures    139_fisma_ir/up.py; no reader or writer
--   fisma_ir_incidents        139_fisma_ir/up.py; no reader or writer
--   ir_notifications          139_fisma_ir/up.py; no reader or writer
--   ir_tabletop_exercises     139_fisma_ir/up.py; no reader or writer
--   notification_escalations  286; only tools/notifications/escalation.py, imported by nothing
--   webhook_deliveries        216; only tools/api/webhook_engine.py, imported by nothing
--
-- The two modules were deleted with this migration. A fresh SQLite build runs the legacy
-- migrations and DOES create these tables; dropping them converges it with PostgreSQL.
-- Idempotent: a no-op on PostgreSQL, where none of them exists. Children before parents.

DROP TABLE IF EXISTS cwk_sessions;
DROP TABLE IF EXISTS cwk_coworkers;
DROP TABLE IF EXISTS ir_notifications;
DROP TABLE IF EXISTS ir_tabletop_exercises;
DROP TABLE IF EXISTS fisma_ir_incidents;
DROP TABLE IF EXISTS disa_threat_signatures;
DROP TABLE IF EXISTS aadc_design_versions;
DROP TABLE IF EXISTS notification_escalations;
DROP TABLE IF EXISTS webhook_deliveries;
