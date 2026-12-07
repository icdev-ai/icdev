# CUI // SP-CTI
"""Migration 20261207025944 -- drop nc_users (R36).

``nc_users`` (NC-GAP-001) was created by the network canvas init_db and seeded with a
default ``admin`` / ``admin`` user (an unsalted sha256). No code ever read it: a dead
table holding a default credential is a trap the first time someone wires it up. On
PostgreSQL the canvas uses the shared icdev database, so this reaches it; the canvas
init_db drops it from an older SQLite canvas database.
"""
from __future__ import annotations


def up(conn) -> dict:
    conn.execute("DROP TABLE IF EXISTS nc_users")
    conn.commit()
    return {"status": "applied", "actions": ["nc_users: dropped (if present)"]}
