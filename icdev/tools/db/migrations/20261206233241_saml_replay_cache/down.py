# CUI // SP-CTI
"""Down for 20261206233241: drop the SAML replay cache (it holds no durable data)."""
from __future__ import annotations


def down(conn=None) -> dict:
    conn.execute("DROP TABLE IF EXISTS saml_replay_cache")
    conn.commit()
    return {"status": "applied", "actions": ["saml_replay_cache: dropped"]}
