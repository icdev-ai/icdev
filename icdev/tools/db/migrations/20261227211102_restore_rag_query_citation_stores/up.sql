-- Migration: 20261227211102_restore_rag_query_citation_stores
-- CUI // SP-CTI
--
-- rag_queries / rag_citations are read by tools/notification_service/render_handler_service.py
-- (the deterministic RAG result-card renderer) and tools/iqe/adapters/data.py. They are declared
-- in tools/db/schema/pg_consolidated.sql and tools/db/init_icdev_db.py, but were absent from the
-- live PostgreSQL database (measured 2026-12-27): it predates the snapshot's addition of them,
-- and tools/db/bootstrap_pg.py STAMPED migration 252 -- the migration written precisely to
-- materialise them on databases bootstrapped before init_icdev_db added them -- applied without
-- running it. (svc-fu-23)
--
-- Copied VERBATIM from 252_rag_queries_citations.sql. Idempotent; a no-op on SQLite, where
-- init_icdev_db.py already created both.

CREATE TABLE IF NOT EXISTS rag_queries (
    id              TEXT    PRIMARY KEY,
    query_text      TEXT    NOT NULL,
    lens            TEXT    DEFAULT 'default',
    status          TEXT    DEFAULT 'pending'
        CHECK(status IN ('pending', 'running', 'done', 'failed')),
    agent_id        TEXT,
    tenant_id       TEXT    DEFAULT '',
    classification  TEXT    DEFAULT 'CUI',
    created_at      TEXT    DEFAULT CURRENT_TIMESTAMP,
    completed_at    TEXT
);

CREATE INDEX IF NOT EXISTS idx_rag_queries_status ON rag_queries(status);
CREATE INDEX IF NOT EXISTS idx_rag_queries_agent ON rag_queries(agent_id);

CREATE TABLE IF NOT EXISTS rag_citations (
    id              BIGSERIAL PRIMARY KEY,
    query_id        TEXT    NOT NULL REFERENCES rag_queries(id),
    source_doc      TEXT    NOT NULL,
    citation_text   TEXT,
    confidence      REAL    DEFAULT 0.0,
    tenant_id       TEXT    DEFAULT '',
    classification  TEXT    DEFAULT 'CUI',
    created_at      TEXT    DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_rag_citations_query ON rag_citations(query_id);
