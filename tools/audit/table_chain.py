# CUI // SP-CTI
"""A hash chain for any append-only table whose ids are not sequential (aia-rec-02).

``audit_trail``'s chain (:mod:`tools.audit.chain`) links each row to the row at
``id - 1``, which needs integer ids. ``cortex_audit`` (icx-cnf-06,
:mod:`tools.cortex.db.audit_chain`) has text ids, so it carries its own
``chain_seq`` / ``prev_hash`` / ``row_hash`` columns, a genesis row covering the
rows written before the chain, and database triggers refusing UPDATE and DELETE.
This module is that design with the table made a parameter, so a second table --
``ai_telemetry``, the per-call LLM ledger -- does not get a third copy of it.
``cortex_audit`` still uses its own module; folding it onto this one is follow-up
work, not done here so its eight dependent test files are not churned in passing.

**The chain.** Every row written through :meth:`TableChain.next_link` carries
``chain_seq`` (1, 2, 3, ... no gaps), ``prev_hash`` (the previous row's
``row_hash``) and ``row_hash`` (a digest of the row's fields, its ``chain_seq``
and its ``prev_hash``). Writes are serialized -- an advisory lock on PostgreSQL,
``BEGIN IMMEDIATE`` on SQLite -- and a UNIQUE index on ``chain_seq`` refuses a
fork. Digests go through :func:`tools.audit.row_hash.compute_payload_hash`, the
repo's one canonical-JSON digest.

**Rendering.** A field must digest the same at write time and when read back,
on either engine. Integer fields are rendered as integers (a writer may pass
``7.0`` for an INTEGER column that returns ``7``); float fields to six
significant digits, because PostgreSQL ``real`` is single precision and does not
return the double the writer had; timestamps as ``YYYY-MM-DD HH:MM:SS`` text.

**Genesis, not backfill.** Rows written before the chain keep NULL chain columns
and are never rewritten. One genesis row records how many there were and a
digest over them; the first chained row's ``prev_hash`` is the genesis hash, so
altering an old row, removing one, or adding an unchained row later all show.

Usage:
    python -m tools.audit.table_chain --table ai_telemetry --verify
    python -m tools.audit.table_chain --table ai_telemetry --ensure
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

CHAIN_COLUMNS = (("chain_seq", "INTEGER"), ("prev_hash", "TEXT"), ("row_hash", "TEXT"))
MAX_BREAKS = 20

_SQLITE_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t} "
    "BEGIN SELECT RAISE(ABORT, '{t} is append-only (NIST AU-9)'); END",
    "CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t} "
    "BEGIN SELECT RAISE(ABORT, '{t} is append-only (NIST AU-9)'); END",
)
# One statement each: a ';' split would cut the $$ body in two.
_PG_TRIGGERS = (
    "CREATE OR REPLACE FUNCTION {t}_immutable() RETURNS TRIGGER AS $$\n"
    "BEGIN\n    RAISE EXCEPTION '{t} is append-only (NIST AU-9)';\nEND;\n$$ LANGUAGE plpgsql",
    "DROP TRIGGER IF EXISTS {t}_no_update ON {t}",
    "CREATE TRIGGER {t}_no_update BEFORE UPDATE ON {t} FOR EACH ROW EXECUTE FUNCTION {t}_immutable()",
    "DROP TRIGGER IF EXISTS {t}_no_delete ON {t}",
    "CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION {t}_immutable()",
)


def now_text() -> str:
    """UTC in the shape CURRENT_TIMESTAMP writes (``YYYY-MM-DD HH:MM:SS``)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _cursor(conn):
    from tools.audit.chain import unfiltered_cursor

    return unfiltered_cursor(conn)


def _dicts(cur, columns) -> list[dict]:
    return [dict(zip(columns, tuple(r))) for r in cur.fetchall()]


def _db_identity(conn) -> tuple:
    if getattr(conn, "_backend", "sqlite") == "postgresql":
        return ("postgresql",)
    try:
        return ("sqlite", str(tuple(_cursor(conn).execute("PRAGMA database_list").fetchone())[2]))
    except Exception:  # noqa: BLE001
        return ("sqlite", "")


@dataclass(frozen=True)
class TableChain:
    """The hash chain of one append-only table."""

    table: str
    hash_fields: tuple
    note: str = ""
    int_fields: frozenset = frozenset()
    float_fields: frozenset = frozenset()
    timestamp_fields: frozenset = frozenset()
    _has_chain: dict = field(default_factory=dict, compare=False, hash=False, repr=False)

    @property
    def genesis_table(self) -> str:
        return f"{self.table}_chain_genesis"

    @property
    def lock_name(self) -> str:
        return f"{self.table}:chain"

    # ── digests ──────────────────────────────────────────────────────────────

    def _render(self, name: str, value):
        if value is None or value == "":
            return None
        if name in self.int_fields:
            return int(round(float(value)))
        if name in self.float_fields:
            return format(float(value), ".6g")
        if name in self.timestamp_fields and isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M:%S")
        return str(value)

    def _fields(self, row: dict) -> dict:
        return {f: self._render(f, row.get(f)) for f in self.hash_fields}

    def row_digest(self, row: dict) -> str:
        from tools.audit.row_hash import compute_payload_hash

        return compute_payload_hash({"fields": self._fields(row)})

    def link_hash(self, row: dict, chain_seq: int, prev_hash: str) -> str:
        from tools.audit.row_hash import compute_payload_hash

        return compute_payload_hash({"fields": self._fields(row), "chain_seq": int(chain_seq),
                                     "prev_hash": prev_hash})

    def _genesis_hash(self, prior_rows: int, prior_digest: str, created_at: str) -> str:
        from tools.audit.row_hash import compute_payload_hash

        return compute_payload_hash({"table": self.table, "prior_rows": int(prior_rows),
                                     "prior_digest": prior_digest, "created_at": created_at})

    # ── reads ────────────────────────────────────────────────────────────────

    def has_chain(self, conn) -> bool:
        """Chain columns and genesis table present. A yes is cached per database."""
        from tools.db.storage import column_exists, table_exists

        key = _db_identity(conn)
        if self._has_chain.get(key):
            return True
        try:
            present = (table_exists(conn, self.genesis_table)
                       and all(column_exists(conn, self.table, c) for c, _ in CHAIN_COLUMNS))
        except Exception:  # noqa: BLE001 — an unanswerable probe is "no chain", never a guess
            return False
        if present:
            self._has_chain[key] = True
        return present

    def _prior(self, cur) -> tuple[int, str]:
        from tools.audit.row_hash import compute_payload_hash

        cur.execute(f"SELECT {', '.join(self.hash_fields)} FROM {self.table} "  # nosec B608 — constants
                    "WHERE chain_seq IS NULL")
        # Sorted here, not by ORDER BY: a text collation differs between databases.
        rows = sorted(_dicts(cur, self.hash_fields), key=lambda r: str(r["id"]))
        return len(rows), compute_payload_hash([self.row_digest(r) for r in rows])

    def genesis(self, conn) -> Optional[dict]:
        cols = ("id", "genesis_hash", "prior_rows", "prior_digest", "hash_algorithm", "note",
                "created_at")
        try:
            cur = _cursor(conn)
            cur.execute(f"SELECT {', '.join(cols)} FROM {self.genesis_table} "  # nosec B608
                        "ORDER BY created_at, id")
            rows = _dicts(cur, cols)
        except Exception:  # noqa: BLE001 — no table is "no genesis"
            return None
        return rows[0] if rows else None

    # ── setup ────────────────────────────────────────────────────────────────

    def _serialize(self, conn) -> None:
        from tools.audit.chain import serialize_chain_writes

        serialize_chain_writes(conn, self.lock_name)

    def _record_genesis(self, conn) -> Optional[dict]:
        """Write the genesis row if the chain has not started. Caller holds the lock."""
        existing = self.genesis(conn)
        if existing:
            return existing
        cur = _cursor(conn)
        cur.execute(f"SELECT COUNT(*) FROM {self.table} WHERE chain_seq IS NOT NULL")  # nosec B608
        if int(tuple(cur.fetchone())[0] or 0):
            # Chained rows with no genesis: it was removed. Never paper over that; verify() reports it.
            return None
        prior_rows, prior_digest = self._prior(cur)
        created_at = now_text()
        ghash = self._genesis_hash(prior_rows, prior_digest, created_at)
        row = {"id": f"gen-{ghash[:16]}", "genesis_hash": ghash, "prior_rows": prior_rows,
               "prior_digest": prior_digest, "hash_algorithm": "sha256",
               "note": (f"{self.table} chain starts here. {prior_rows} earlier row(s) keep NULL "
                        f"chain columns and are covered by prior_digest. {self.note}").strip(),
               "created_at": created_at}
        cur.execute(
            f"INSERT INTO {self.genesis_table} (id, genesis_hash, prior_rows, prior_digest, "  # nosec B608
            "hash_algorithm, note, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            tuple(row[k] for k in ("id", "genesis_hash", "prior_rows", "prior_digest",
                                   "hash_algorithm", "note", "created_at")))
        return row

    def _triggers_present(self, conn, table: str) -> set:
        from tools.db.storage import is_pg

        cur = _cursor(conn)
        if is_pg(conn):
            cur.execute("SELECT trigger_name FROM information_schema.triggers "
                        "WHERE event_object_table = %s", (table,))
        else:
            # pg-portability: sqlite-only path -- SQLite branch of the is_pg() guard above.
            cur.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = %s",
                        (table,))
        return {str(tuple(r)[0]).lower() for r in cur.fetchall()}

    def ensure_chain(self, conn) -> dict:
        """Chain columns, genesis table, genesis row and append-only triggers. Idempotent; commits."""
        from tools.db.storage import column_exists, is_pg

        pg = is_pg(conn)
        added = []
        for column, dtype in CHAIN_COLUMNS:
            if not column_exists(conn, self.table, column):
                conn.execute(f"ALTER TABLE {self.table} ADD COLUMN {column} {dtype}")
                added.append(column)
        conn.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS idx_{self.table}_chain_seq "
                     f"ON {self.table}(chain_seq)")
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {self.genesis_table} (
            id              TEXT PRIMARY KEY,
            genesis_hash    TEXT NOT NULL,
            prior_rows      INTEGER NOT NULL,
            prior_digest    TEXT NOT NULL,
            hash_algorithm  TEXT NOT NULL DEFAULT 'sha256',
            note            TEXT,
            created_at      TEXT NOT NULL
        )""")
        conn.commit()

        self._serialize(conn)
        gen = self._record_genesis(conn)
        conn.commit()

        installed = []
        for table in (self.table, self.genesis_table):
            if {f"{table}_no_update", f"{table}_no_delete"} <= self._triggers_present(conn, table):
                continue
            for stmt in (_PG_TRIGGERS if pg else _SQLITE_TRIGGERS):
                conn.execute(stmt.format(t=table))
            installed.append(table)
        conn.commit()
        return {"table": self.table, "columns_added": added, "genesis": (gen or {}).get("id"),
                "triggers_installed": installed}

    # ── write ────────────────────────────────────────────────────────────────

    def next_link(self, conn, row: dict) -> Optional[tuple]:
        """``(chain_seq, prev_hash, row_hash)`` for ``row``, about to be inserted on ``conn``.

        Takes the chain lock on ``conn``; the caller's INSERT and COMMIT release it.
        None when this database has no chain -- the caller then writes the row
        unchained, because a ledger row is never dropped for want of a link.
        """
        if not self.has_chain(conn):
            return None
        self._serialize(conn)
        cur = _cursor(conn)
        cur.execute(f"SELECT chain_seq, row_hash FROM {self.table} "  # nosec B608
                    "WHERE chain_seq IS NOT NULL ORDER BY chain_seq DESC LIMIT 1")
        last = cur.fetchone()
        if last is not None:
            seq, prev = int(tuple(last)[0]) + 1, str(tuple(last)[1] or "")
        else:
            gen = self._record_genesis(conn)
            if gen is None:
                return None
            seq, prev = 1, gen["genesis_hash"]
        return seq, prev, self.link_hash(row, seq, prev)

    # ── verify ───────────────────────────────────────────────────────────────

    def verify(self, conn) -> dict:
        """Walk the chain. Reads only; never raises. Returns ids and reasons, never row content.

        ``status``: ``intact``, ``broken``, ``not_started`` (no genesis, no chained
        row) or ``absent`` (no chain columns). ``break_count`` is exact; ``breaks``
        lists the first :data:`MAX_BREAKS`.
        """
        out = {"table": self.table, "status": "absent", "chained_rows": 0, "unchained_rows": 0,
               "genesis_id": "", "prior": None, "breaks": [], "break_count": 0,
               "first_break_id": "", "latest_seq": 0}
        if not self.has_chain(conn):
            return out
        breaks: list[dict] = []
        try:
            cur = _cursor(conn)
            gen = self.genesis(conn)
            cols = self.hash_fields + ("chain_seq", "prev_hash", "row_hash")
            cur.execute(f"SELECT {', '.join(cols)} FROM {self.table} "  # nosec B608
                        "WHERE chain_seq IS NOT NULL ORDER BY chain_seq")
            rows = _dicts(cur, cols)
            prior_rows, prior_digest = self._prior(cur)
        except Exception as exc:  # noqa: BLE001
            out.update(status="broken", breaks=[{"id": "", "chain_seq": None,
                                                  "reason": f"chain unreadable: {exc}"}],
                       break_count=1)
            return out
        out.update(chained_rows=len(rows), unchained_rows=prior_rows,
                   latest_seq=int(rows[-1]["chain_seq"]) if rows else 0)
        if gen is None:
            if not rows:
                out["status"] = "not_started"
                return out
            breaks.append({"id": rows[0]["id"], "chain_seq": rows[0]["chain_seq"],
                           "reason": "chained rows exist but the genesis row is missing"})
        else:
            out["genesis_id"] = gen["id"]
            if self._genesis_hash(gen["prior_rows"], gen["prior_digest"], gen["created_at"]) != gen["genesis_hash"]:
                breaks.append({"id": gen["id"], "chain_seq": 0,
                               "reason": "genesis row does not hash to its genesis_hash"})
            out["prior"] = {"recorded_rows": int(gen["prior_rows"]), "found_rows": prior_rows,
                            "intact": prior_digest == gen["prior_digest"]}
            if prior_digest != gen["prior_digest"]:
                reason = ("rows written before the chain were altered or removed"
                          if prior_rows <= int(gen["prior_rows"]) else
                          f"{prior_rows - int(gen['prior_rows'])} row(s) written without the "
                          "chain since genesis, or earlier rows altered")
                breaks.append({"id": gen["id"], "chain_seq": 0, "reason": reason})
        prev = gen["genesis_hash"] if gen else ""
        for n, r in enumerate(rows, start=1):
            seq = int(r["chain_seq"])
            if seq != n:
                breaks.append({"id": r["id"], "chain_seq": seq,
                               "reason": f"expected chain_seq {n}: a row is missing before it"})
            if gen is not None and r["prev_hash"] != prev:
                breaks.append({"id": r["id"], "chain_seq": seq,
                               "reason": "prev_hash does not match the previous row"})
            if self.link_hash(r, seq, r["prev_hash"] or "") != r["row_hash"]:
                breaks.append({"id": r["id"], "chain_seq": seq,
                               "reason": "row does not hash to its row_hash (altered)"})
            prev = r["row_hash"]
        out["break_count"] = len(breaks)
        out["breaks"] = breaks[:MAX_BREAKS]
        out["first_break_id"] = breaks[0]["id"] if breaks else ""
        out["status"] = "broken" if breaks else "intact"
        return out


#: The per-call LLM ledger. Every column its one writer
#: (tools.security.ai_telemetry_logger) sets, including the aia-rec-01 call record.
#: created_at is left out: the database fills it, in a type that differs by engine.
AI_TELEMETRY = TableChain(
    table="ai_telemetry",
    hash_fields=("id", "project_id", "user_id", "agent_id", "model_id", "provider", "function",
                 "prompt_hash", "response_hash", "input_tokens", "output_tokens",
                 "thinking_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                 "latency_ms", "cost_usd", "classification", "api_key_source",
                 "injection_scan_result", "logged_at", "requested_model", "logical_model",
                 "fallback_index", "config_hash", "system_prompt_hash", "params_json",
                 "prompt_versions_json", "correlation_id"),
    note="aia-rec-02.",
    int_fields=frozenset({"input_tokens", "output_tokens", "thinking_tokens",
                          "cache_creation_input_tokens", "cache_read_input_tokens",
                          "latency_ms", "fallback_index"}),
    float_fields=frozenset({"cost_usd"}),
    timestamp_fields=frozenset({"logged_at"}),
)

CHAINS = {AI_TELEMETRY.table: AI_TELEMETRY}


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Hash chain of an append-only table (aia-rec-02)")
    ap.add_argument("--table", required=True, choices=sorted(CHAINS))
    ap.add_argument("--verify", action="store_true", help="walk the chain and report breaks (default)")
    ap.add_argument("--ensure", action="store_true", help="add chain columns, genesis and triggers")
    ap.add_argument("--db-path", default=None, help="SQLite database (default: the configured backend)")
    args = ap.parse_args(argv)
    from tools.db.storage import get_connection

    chain = CHAINS[args.table]
    conn = get_connection(db_path=args.db_path) if args.db_path else get_connection()
    try:
        out = chain.ensure_chain(conn) if args.ensure else chain.verify(conn)
    finally:
        conn.close()
    print(json.dumps(out, indent=2, default=str))
    return 0 if args.ensure or out["status"] in ("intact", "not_started") else 1


if __name__ == "__main__":
    sys.exit(main())
