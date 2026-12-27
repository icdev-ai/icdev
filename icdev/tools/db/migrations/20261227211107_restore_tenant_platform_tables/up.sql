-- Migration: 20261227211107_restore_tenant_platform_tables
-- CUI // SP-CTI
--
-- Five tenant-platform tables with live readers/writers never existed on the live PostgreSQL
-- database (measured 2026-12-27). Their migrations (212, 216, 265, 286) are <= 341, so
-- tools/db/bootstrap_pg.py STAMPED them applied without running them, and
-- tools/db/schema/pg_consolidated.sql never carried them:
--
--   notification_preferences  /portal/notifications (tools/saas/portal/app.py) and
--                             tools/notifications/preferences.py (digest_service.py)
--   webhook_endpoints         GET/POST /api/admin/tenants/<id>/webhooks (tools/admin/blueprint.py)
--   cortex_service_keys       Cortex external-caller API keys: tools/cortex/service_keys.py,
--                             used by tools/dashboard/auth.py, the Cortex console/blueprint and
--                             the MCP gateway (tools/mcp/tool_registry.py + gap_handlers.py)
--   data_residency_zones +    tools/db/zone_router.py, reached from storage.get_connection()
--   tenant_zone_assignments   whenever ICDEV_DATA_RESIDENCY_ENABLED is on, and from
--                             tools/compliance/gdpr_eraser.py
--
-- (svc-fu-23) Columns and types exactly as the legacy migrations define them, with two
-- portability changes that keep the SAME semantics on both engines:
--   * 212's DEFAULT (datetime('now')) is written DEFAULT CURRENT_TIMESTAMP -- on SQLite both
--     yield 'YYYY-MM-DD HH:MM:SS' UTC; datetime() does not exist on PostgreSQL -- and its
--     INSERT OR IGNORE seed is written INSERT ... ON CONFLICT (id) DO NOTHING.
--   * 216 declared webhook_endpoints.enabled BOOLEAN on PostgreSQL and INTEGER on SQLite. It is
--     INTEGER here on both: the only writer (api_create_webhook) inserts the literal 1, which
--     PostgreSQL refuses for a boolean column, so the BOOLEAN branch would have made the admin
--     route fail the moment the table existed.
-- 286's notification_escalations and 216's webhook_deliveries are deliberately NOT restored:
-- nothing reachable calls their only users (tools/notifications/escalation.py,
-- tools/api/webhook_engine.py) -- retire candidates, listed in the PR. Idempotent; a no-op on
-- SQLite, where all of these already exist.

-- ── 286_notification_routing_escalation.sql (preferences) ────────────────────
CREATE TABLE IF NOT EXISTS notification_preferences (
    user_id TEXT NOT NULL,
    tenant_id TEXT DEFAULT '',
    classification TEXT DEFAULT 'CUI',
    channels TEXT DEFAULT '[]',
    quiet_hours_start INTEGER,
    quiet_hours_end INTEGER,
    timezone TEXT DEFAULT 'UTC',
    digest_opt_in INTEGER DEFAULT 0,
    digest_frequency TEXT DEFAULT 'daily',
    updated_at TEXT,
    PRIMARY KEY (user_id, tenant_id)
);

-- ── 216_webhooks/up.py (endpoints) ───────────────────────────────────────────
CREATE TABLE IF NOT EXISTS webhook_endpoints (
    id          TEXT PRIMARY KEY,
    tenant_id   TEXT NOT NULL,
    url         TEXT NOT NULL,
    event_types TEXT NOT NULL,
    secret      TEXT NOT NULL,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wh_ep_tenant ON webhook_endpoints(tenant_id);

-- ── 265_cortex_service_keys.sql ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS cortex_service_keys (
    id                       TEXT PRIMARY KEY,
    label                    TEXT NOT NULL,
    key_hash                 TEXT NOT NULL UNIQUE,
    key_prefix               TEXT,
    tenant_id                TEXT NOT NULL DEFAULT 'default',
    classification_ceiling   TEXT NOT NULL DEFAULT 'CUI',
    scopes                   JSONB,
    status                   TEXT NOT NULL DEFAULT 'active',
    created_by               TEXT,
    created_at               TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_used_at             TIMESTAMP,
    revoked_at               TIMESTAMP,
    revoked_by               TEXT
);
CREATE INDEX IF NOT EXISTS idx_cortex_service_keys_tenant ON cortex_service_keys(tenant_id);
CREATE INDEX IF NOT EXISTS idx_cortex_service_keys_status ON cortex_service_keys(status);

-- ── 212_data_residency/up.py ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS data_residency_zones (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    region      TEXT NOT NULL,
    pg_dsn_env  TEXT NOT NULL,
    description TEXT,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tenant_zone_assignments (
    tenant_id   TEXT PRIMARY KEY,
    zone_id     TEXT NOT NULL REFERENCES data_residency_zones(id),
    assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    assigned_by TEXT
);

CREATE INDEX IF NOT EXISTS idx_tenant_zone_assignments_zone
    ON tenant_zone_assignments(zone_id);

INSERT INTO data_residency_zones (id, name, region, pg_dsn_env, description)
VALUES (
    'us-default',
    'US Default',
    'us-east-1',
    'ICDEV_DATABASE_URL',
    'Default US data residency zone — routes to the primary ICDEV database'
)
ON CONFLICT (id) DO NOTHING;
