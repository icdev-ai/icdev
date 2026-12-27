-- Migration: 20261227211108_restore_canvas_quality_tables
-- CUI // SP-CTI
--
-- Seven tables behind reachable features never existed on the live PostgreSQL database
-- (measured 2026-12-27). Their migrations (105, 158, 229, 281, 283, 292) are <= 341, so
-- tools/db/bootstrap_pg.py STAMPED them applied without running them, and
-- tools/db/schema/pg_consolidated.sql never carried them:
--
--   dic_claims                  DocDrift claim lifecycle -- tools/doc_modernization/
--                               claim_lifecycle.py via tools/document_intelligence/
--                               modernization_routes.py (registered by the DI blueprint)
--   aadc_checkpoints,           Agentic AI Design Canvas checkpoint/fork and parallel-group
--   aadc_parallel_groups        routes (tools/agentic_ai_canvas/blueprint.py)
--   ace_colearning_suggestions  ACE co-worker loop (tools/ace/coworker_thread.py ->
--                               tools/llm/co_learning_store.py)
--   constitutional_audit_log    per-rule critique trail of tools/quality/constitutional_ai.py,
--                               called by tools/quality/trust_gate.py (docgen, DI promote)
--   conflict_predictions        STRATEGOS escalation predictor, an MCP tool in
--                               tools/mcp/tool_registry.py
--   pulse_publish_audit         Pulse force-publish override trail (tools/pulse/publish_gate.py,
--                               tools/dashboard/api/pulse.py)
--
-- (svc-fu-23) DDL copied VERBATIM from the legacy files named in each section. 158 was a
-- Python migration with one DDL per engine; both are kept, behind dialect directives.
-- Idempotent; a no-op on SQLite, where all of it already ran.

-- ── 283_dic_claims.sql ───────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dic_claims (
    claim_id        TEXT PRIMARY KEY,              -- 'clm-<uuid12>'
    doc_id          TEXT NOT NULL,                 -- FK dic_documents.doc_id
    version_id      TEXT NOT NULL,                 -- FK dic_versions.version_id (approved version the span lives in)
    section         TEXT,                          -- section heading (mirrors docmod_findings.section_heading)
    chunk_link_id   TEXT,                          -- dic_chunk_links.link_id the span came from
    page            INTEGER,

    claim_text      TEXT NOT NULL,                 -- VERBATIM slice: must equal version_text[anchor_start:anchor_end]
    anchor_start    INTEGER NOT NULL,              -- char offset into the version's reconstructed text
    anchor_end      INTEGER NOT NULL,

    subject_label   TEXT NOT NULL,                 -- e.g. 'TLS 1.2'
    subject_type    TEXT,                          -- e.g. 'protocol' (KG_ENTITY_TYPES)
    predicate       TEXT NOT NULL,                 -- controlled verb, e.g. 'requires', 'prohibits', 'references'
    object_label    TEXT,                          -- e.g. 'all API endpoints'
    object_type     TEXT,

    pack_domain     TEXT,                          -- pack that owns validity checks, e.g. 'crypto_protocols'
    linked_evidence_ids TEXT,                      -- JSON array of finding_ids / evidence source ids

    status          TEXT NOT NULL DEFAULT 'pending_review'
                    CHECK (status IN ('pending_review','active','invalidated','superseded')),
    supersedes_id   TEXT,                          -- append-only chain: a state change is a NEW row
    dedupe_key      TEXT,                          -- sha256(doc_id|subject|predicate|object) — stable across versions

    prov_model      TEXT,                          -- LLM model id, or 'no_llm_rulebook'
    prov_prompt_version TEXT,                       -- claim-extraction prompt registry version
    extracted_at    TEXT NOT NULL,                 -- ISO-8601 UTC
    confidence      REAL DEFAULT 1.0,

    tenant_id       TEXT DEFAULT 'default',        -- RLS
    classification  TEXT DEFAULT 'CUI'             -- RLS
);
CREATE INDEX IF NOT EXISTS idx_dic_claims_tenant   ON dic_claims(tenant_id);
CREATE INDEX IF NOT EXISTS idx_dic_claims_doc      ON dic_claims(doc_id, version_id);
CREATE INDEX IF NOT EXISTS idx_dic_claims_subject  ON dic_claims(subject_label);
CREATE INDEX IF NOT EXISTS idx_dic_claims_dedupe   ON dic_claims(dedupe_key);

-- ── 105_aadc_phase4.sql ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS aadc_checkpoints (
    id              TEXT PRIMARY KEY,
    design_id       TEXT NOT NULL REFERENCES aadc_designs(id) ON DELETE CASCADE,
    node_id         TEXT DEFAULT '',        -- associated checkpoint node id (optional)
    label           TEXT DEFAULT '',
    graph_json      TEXT NOT NULL,          -- full graph snapshot at this checkpoint
    created_by      TEXT DEFAULT 'user',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_aadc_checkpoints_design
    ON aadc_checkpoints(design_id);

CREATE TABLE IF NOT EXISTS aadc_parallel_groups (
    id              TEXT PRIMARY KEY,
    design_id       TEXT NOT NULL REFERENCES aadc_designs(id) ON DELETE CASCADE,
    label           TEXT DEFAULT 'Parallel Group',
    color           TEXT DEFAULT '#7e22ce',
    node_ids_json   TEXT NOT NULL DEFAULT '[]',  -- JSON array of node IDs in group
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_aadc_parallel_groups_design
    ON aadc_parallel_groups(design_id);

-- ── 229_ace_colearning_suggestions.sql ───────────────────────────────────────
CREATE TABLE IF NOT EXISTS ace_colearning_suggestions (
    id               SERIAL PRIMARY KEY,
    role             TEXT NOT NULL DEFAULT '',
    category         TEXT NOT NULL DEFAULT 'general',
    suggestion       TEXT NOT NULL DEFAULT '',
    session_id       TEXT NOT NULL DEFAULT '',
    severity         TEXT NOT NULL DEFAULT 'medium',
    applied_count    INTEGER NOT NULL DEFAULT 0,
    dismissed_count  INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL DEFAULT '',
    last_seen_at     TEXT NOT NULL DEFAULT '',
    CONSTRAINT uq_colearn_role_cat_sug UNIQUE (role, category, suggestion)
);

CREATE INDEX IF NOT EXISTS idx_cls_role
    ON ace_colearning_suggestions (role);

CREATE INDEX IF NOT EXISTS idx_cls_role_cat
    ON ace_colearning_suggestions (role, category);

CREATE INDEX IF NOT EXISTS idx_cls_last_seen
    ON ace_colearning_suggestions (last_seen_at DESC);

-- SQLite fallback note: ON CONFLICT (role, category, suggestion) DO UPDATE
-- is handled in co_learning_store.py via psycopg2 for PG; SQLite uses the same
-- UNIQUE constraint and supports INSERT OR REPLACE / ON CONFLICT identically.

-- ── 292_constitutional_audit_log.sql ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS constitutional_audit_log (
    id                 TEXT PRIMARY KEY,
    artifact_type      TEXT DEFAULT '',
    rule_id            TEXT NOT NULL,
    severity           TEXT NOT NULL DEFAULT 'warn',   -- block | warn
    verdict            TEXT NOT NULL,                  -- pass | fail | not_applicable
    offending_span     TEXT DEFAULT '',
    rationale          TEXT DEFAULT '',
    revised            INTEGER DEFAULT 0,
    vocabulary_version TEXT DEFAULT 'const-1.0',
    tenant_id          TEXT,
    classification     TEXT DEFAULT 'CUI',
    recorded_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_constitutional_audit_rule
    ON constitutional_audit_log (rule_id, verdict);
CREATE INDEX IF NOT EXISTS idx_constitutional_audit_recorded_at
    ON constitutional_audit_log (recorded_at);

-- ── 281_pulse_publish_judge_audit.sql ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pulse_publish_audit (
    id          TEXT PRIMARY KEY,
    post_id     TEXT NOT NULL,
    action      TEXT NOT NULL,       -- 'force_publish'
    verdict     TEXT,                -- judge_color at override time ('red' or 'absent')
    reviewer    TEXT,                -- admin who authorized the override
    reason      TEXT NOT NULL,       -- documented force_reason
    tenant_id   TEXT,
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pulse_publish_audit_post
    ON pulse_publish_audit(post_id);

-- ── 158_conflict_predictions/up.py ───────────────────────────────────────────
-- @pg-only
CREATE TABLE IF NOT EXISTS conflict_predictions (
    id               TEXT    PRIMARY KEY,
    event_id         TEXT    NOT NULL,
    source           TEXT,
    prediction_date  TEXT,
    escalation_risk  REAL    NOT NULL CHECK(escalation_risk >= 0.0 AND escalation_risk <= 1.0),
    signals          JSONB,
    model_version    TEXT    NOT NULL DEFAULT 'v1.0',
    confidence       REAL,
    created_at       TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cp_event_id ON conflict_predictions(event_id);
CREATE INDEX IF NOT EXISTS idx_cp_escalation_risk ON conflict_predictions(escalation_risk DESC);
CREATE INDEX IF NOT EXISTS idx_cp_prediction_date ON conflict_predictions(prediction_date);
-- @sqlite-only
CREATE TABLE IF NOT EXISTS conflict_predictions (
    id               TEXT NOT NULL PRIMARY KEY,
    event_id         TEXT NOT NULL,
    source           TEXT,
    prediction_date  TEXT,
    escalation_risk  REAL NOT NULL
                          CHECK(escalation_risk >= 0.0 AND escalation_risk <= 1.0),
    signals          TEXT,
    model_version    TEXT NOT NULL DEFAULT 'v1.0',
    confidence       REAL,
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cp_event_id ON conflict_predictions(event_id);
CREATE INDEX IF NOT EXISTS idx_cp_escalation_risk ON conflict_predictions(escalation_risk);
CREATE INDEX IF NOT EXISTS idx_cp_prediction_date ON conflict_predictions(prediction_date);
-- @all
