-- Migration: 20261227211106_restore_strategos_grounding_audits
-- CUI // SP-CTI
--
-- The STRATEGOS OPORD / INTSUM TRUST invariant (nav-strat-01/02): promoting ungrounded LLM prose
-- requires an audited HITL override, written to an append-only grounding audit. Both audit
-- tables were absent from the live PostgreSQL database (measured 2026-12-27), while the routes
-- that write them -- /api/strategos/opord/<id>/approve and /api/strategos/intsum/generate in
-- apps/strategos/blueprint.py, registered by tools/dashboard/app.py -- are live. Migrations
-- 279 and 280 are <= 341, so tools/db/bootstrap_pg.py STAMPED them applied without running
-- them, and tools/db/schema/pg_consolidated.sql never carried the tables. (svc-fu-23)
--
-- Also restored: 279's sg_opords.grounding / grounding_status, absent on live for the same
-- reason (opord.py persists the per-paragraph verdict there). 280's ALTERs of sg_intsums /
-- sg_intsum_paragraphs are NOT repeated: live already has those columns, and on SQLite those
-- tables do not exist, so the bare ADD COLUMNs 280 uses would fail this migration there.
--
-- DDL copied VERBATIM from 279_sg_opord_grounding.sql and 280_sg_intsum_grounding.sql. Both
-- audit tables are already in APPEND_ONLY_TABLES. Idempotent. On SQLite 279 ran (a no-op
-- there); 280 failed (no sg_intsums), so this is what first creates sg_intsum_grounding_audit
-- on a fresh SQLite build.

-- ── 279_sg_opord_grounding.sql ───────────────────────────────────────────────
ALTER TABLE sg_opords ADD COLUMN IF NOT EXISTS grounding TEXT;
ALTER TABLE sg_opords ADD COLUMN IF NOT EXISTS grounding_status TEXT DEFAULT 'pending';

CREATE TABLE IF NOT EXISTS sg_opord_grounding_audit (
    id                TEXT PRIMARY KEY,
    opord_id          TEXT NOT NULL,
    action            TEXT NOT NULL,
    grounding_status  TEXT,
    actor             TEXT,
    reason            TEXT,
    created_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sg_opord_grounding_audit_opord
    ON sg_opord_grounding_audit(opord_id);

-- ── 280_sg_intsum_grounding.sql (the audit table) ────────────────────────────
CREATE TABLE IF NOT EXISTS sg_intsum_grounding_audit (
    id          TEXT PRIMARY KEY,
    intsum_id   TEXT NOT NULL,
    findings    TEXT,                    -- JSON array of the overridden citation defects
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sg_intsum_grounding_audit_intsum
    ON sg_intsum_grounding_audit(intsum_id);
