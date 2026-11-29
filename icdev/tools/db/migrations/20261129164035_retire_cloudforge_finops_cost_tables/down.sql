-- Rollback: 20261129164035_retire_cloudforge_finops_cost_tables
-- CUI // SP-CTI
-- Recreates both tables exactly as tools/db/init_icdev_db.py declared them before retirement.
CREATE TABLE IF NOT EXISTS cf_cost_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zone_id TEXT,
    cloud_type TEXT NOT NULL,
    service_name TEXT NOT NULL,
    cost_usd REAL NOT NULL,
    usage_quantity REAL,
    usage_unit TEXT,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    tags_json TEXT,
    classification TEXT DEFAULT 'CUI // SP-CTI',
    collected_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_cf_cost_zone ON cf_cost_records(zone_id);
CREATE INDEX IF NOT EXISTS idx_cf_cost_period ON cf_cost_records(period_start, period_end);
CREATE TABLE IF NOT EXISTS cf_budgets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    zone_id TEXT,
    monthly_limit_usd REAL NOT NULL,
    alert_threshold_pct REAL DEFAULT 80.0,
    current_spend_usd REAL DEFAULT 0.0,
    period TEXT NOT NULL,
    status TEXT DEFAULT 'active' CHECK(status IN ('active','exceeded','closed')),
    classification TEXT DEFAULT 'CUI // SP-CTI',
    tenant_id TEXT NOT NULL DEFAULT 'default',
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_cf_budget_tenant ON cf_budgets(tenant_id);
