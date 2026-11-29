-- Migration: 20261129164035_retire_cloudforge_finops_cost_tables
-- CUI // SP-CTI
--
-- Retire the CloudForge FinOps tables cf_cost_records (D-CF-11) and cf_budgets.
--
-- WHY. Schema with no writer and no reader, ever: measured 2026-11-29 on origin/main, every reference
-- in the tree is DDL (init_icdev_db.py + its icdev/ mirror), the PG snapshot, the ownership manifest
-- and two index-tuning entries in pg_optimize_databridge.py. The canonical database holds 0 rows in
-- both, with no foreign key or view referring to either. IT run-cost, budgets and FinOps now live in
-- the ICDEV[TBM] parent (repo icdev_tbm) -- its own ledger, read-only towards IT -- so these tables
-- would only ever be a second, empty ledger that drifts from the real one.
--
-- Irreversible only in the trivial sense: there is no data. down.sql recreates both tables exactly
-- as init_icdev_db.py declared them.
DROP INDEX IF EXISTS idx_cf_cost_zone;
DROP INDEX IF EXISTS idx_cf_cost_period;
DROP INDEX IF EXISTS idx_cf_cost_service;
DROP INDEX IF EXISTS idx_cf_budget_tenant;
DROP TABLE IF EXISTS cf_cost_records;
DROP TABLE IF EXISTS cf_budgets;
