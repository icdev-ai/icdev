# CUI // SP-CTI
"""Hash-chain ai_telemetry, the per-call LLM ledger, and make it append-only in the database (aia-rec-02).

ai_telemetry was "append-only" by docstring: nothing stopped an UPDATE or DELETE, and no
row carried anything that would show it had been changed -- so a CDAO reviewer could not
tell a ledger that recorded every call from one that had been edited. This adds the
chain columns (chain_seq, prev_hash, row_hash), the ai_telemetry_chain_genesis table with
a genesis row covering every existing row, and BEFORE UPDATE / BEFORE DELETE triggers on
both tables. Existing rows are never rewritten. Idempotent: everything is
tools.audit.table_chain.TableChain.ensure_chain, which the writer relies on too.
"""
from __future__ import annotations

_TAG = "[ai_telemetry_hash_chain]"


def up(conn) -> dict:
    from tools.audit.table_chain import AI_TELEMETRY
    from tools.db.storage import table_exists

    if not table_exists(conn, AI_TELEMETRY.table):
        print(f"{_TAG} no ai_telemetry table here -- skipped")
        return {"status": "skipped", "reason": "no ai_telemetry table"}
    result = AI_TELEMETRY.ensure_chain(conn)
    print(f"{_TAG} columns added {result['columns_added'] or 'none (present)'}, "
          f"genesis {result['genesis'] or 'NOT recorded'}, "
          f"triggers installed on {result['triggers_installed'] or 'none (present)'}")
    return {"status": "applied", **result}
