# CUI // SP-CTI
"""saml_replay_cache: one-time SAML assertion IDs and outstanding AuthnRequest IDs (R9b).

A verified SAML assertion is a bearer credential until its NotOnOrAfter: without a
record of the ones already used, the same signed assertion logs in again and again.
Each consumed assertion ID is stored until its NotOnOrAfter; each AuthnRequest this SP
sends is stored until it expires, and a response's InResponseTo must consume one.
Rows are a cache, not an audit trail -- expired rows are purged on write.

Same DDL on SQLite and PostgreSQL; idempotent (CREATE ... IF NOT EXISTS).
"""
from __future__ import annotations

DDL = (
    "CREATE TABLE IF NOT EXISTS saml_replay_cache ("
    " id TEXT PRIMARY KEY,"
    " kind TEXT NOT NULL CHECK (kind IN ('assertion', 'request')),"
    " expires_at TEXT NOT NULL,"
    " created_at TEXT NOT NULL"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_saml_replay_cache_expires ON saml_replay_cache(expires_at)",
)


def up(conn) -> dict:
    for stmt in DDL:
        conn.execute(stmt)
    conn.commit()
    return {"status": "applied", "actions": ["saml_replay_cache: created"]}
