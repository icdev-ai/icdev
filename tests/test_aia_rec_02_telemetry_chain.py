# CUI // SP-CTI
"""aia-rec-02: the per-call LLM ledger is hash-chained and append-only in the database.

ai_telemetry was "append-only" by docstring only. Nothing refused an UPDATE or DELETE, and
no row carried anything that would show it had been changed.
"""
from __future__ import annotations

import importlib
import re
import sqlite3
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
tc = importlib.import_module("tools.audit.table_chain")
logger_mod = importlib.import_module("tools.security.ai_telemetry_logger")
storage = importlib.import_module("tools.db.storage")
CHAIN = tc.AI_TELEMETRY


def _ddl() -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    return re.search(r"CREATE TABLE IF NOT EXISTS ai_telemetry \(.*?\n\);", source, re.DOTALL).group(0)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(_ddl())
    conn.close()
    return path


def _log(db, n=1, **kw):
    lg = logger_mod.AITelemetryLogger(db_path=db)
    ids = []
    for i in range(n):
        ids.append(lg.log_ai_interaction(
            model_id="m", provider="ollama", prompt_hash=f"p{i}", input_tokens=10 + i,
            latency_ms=7.0, cost_usd=0.0012345, project_id="p1", function="f",
            call_record={"requested_model": "m", "fallback_index": 0, "correlation_id": "run-1"}, **kw))
    assert all(ids), "a telemetry row was dropped"
    return ids


def _conn(db):
    return storage.get_connection(db_path=str(db))


def _verify(db):
    conn = _conn(db)
    try:
        return CHAIN.verify(conn)
    finally:
        conn.close()


def _ensure(db):
    conn = _conn(db)
    try:
        return CHAIN.ensure_chain(conn)
    finally:
        conn.close()


def _raw(db, sql):
    conn = sqlite3.connect(str(db))
    try:
        conn.executescript(sql)
    finally:
        conn.close()


def test_ensure_adds_the_chain_columns_to_a_table_that_predates_them(tmp_path):
    db = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db))
    legacy = "\n".join(ln for ln in _ddl().splitlines()
                        if not re.match(r"\s*(chain_seq|prev_hash|row_hash) ", ln))
    conn.executescript(legacy)
    conn.close()
    assert set(_ensure(db)["columns_added"]) == {"chain_seq", "prev_hash", "row_hash"}


def test_without_a_chain_rows_are_still_written_and_verify_says_absent(db):
    _log(db, 2)
    assert _verify(db)["status"] == "absent"


def test_rows_after_the_chain_link_and_verify_intact(db):
    _log(db, 2)                       # written before the chain
    result = _ensure(db)
    conn = sqlite3.connect(str(db))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(ai_telemetry)")}
    conn.close()
    assert {"chain_seq", "prev_hash", "row_hash"} <= cols
    assert result["genesis"] and set(result["triggers_installed"]) == {"ai_telemetry", "ai_telemetry_chain_genesis"}
    _log(db, 3)
    out = _verify(db)
    assert out["status"] == "intact", out
    assert (out["chained_rows"], out["unchained_rows"], out["latest_seq"]) == (3, 2, 3)
    assert _ensure(db)["columns_added"] == []  # idempotent


def test_the_database_refuses_update_and_delete(db):
    _ensure(db)
    _log(db, 1)
    for sql in ("UPDATE ai_telemetry SET cost_usd = 0", "DELETE FROM ai_telemetry"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            _raw(db, sql)


def _drop_triggers(db):
    _raw(db, "DROP TRIGGER ai_telemetry_no_update; DROP TRIGGER ai_telemetry_no_delete;")


def test_an_altered_chained_row_is_found(db):
    _ensure(db)
    ids = _log(db, 3)
    _drop_triggers(db)
    _raw(db, f"UPDATE ai_telemetry SET input_tokens = 999 WHERE id = '{ids[1]}'")
    out = _verify(db)
    assert out["status"] == "broken"
    assert out["first_break_id"] == ids[1] and "altered" in out["breaks"][0]["reason"]


def test_a_removed_chained_row_is_found(db):
    _ensure(db)
    ids = _log(db, 3)
    _drop_triggers(db)
    _raw(db, f"DELETE FROM ai_telemetry WHERE id = '{ids[1]}'")
    reasons = " ".join(b["reason"] for b in _verify(db)["breaks"])
    assert "missing before it" in reasons and "prev_hash" in reasons


def test_altering_a_row_written_before_the_chain_is_found(db):
    ids = _log(db, 2)
    _ensure(db)
    _drop_triggers(db)
    _raw(db, f"UPDATE ai_telemetry SET model_id = 'other' WHERE id = '{ids[0]}'")
    out = _verify(db)
    assert out["status"] == "broken" and out["prior"]["intact"] is False


def test_a_value_digests_the_same_written_and_read_back():
    # A writer passes latency 7.0 to an INTEGER column that reads back 7, and PostgreSQL
    # `real` returns a single-precision approximation of the cost the writer had.
    written = {"id": "x", "latency_ms": 7.0, "cost_usd": 0.0012345, "input_tokens": 10}
    read_back = {"id": "x", "latency_ms": 7, "cost_usd": 0.00123449997045099735, "input_tokens": 10.0}
    assert CHAIN.row_digest(written) == CHAIN.row_digest(read_back)
    assert CHAIN.row_digest(written) != CHAIN.row_digest({**written, "input_tokens": 11})


def test_the_chain_covers_every_column_the_writer_sets():
    src = (REPO_ROOT / "tools/security/ai_telemetry_logger.py").read_text(encoding="utf-8")
    insert = re.search(r"INSERT INTO ai_telemetry\s*\((.*?)\)\s*VALUES", src, re.DOTALL).group(1)
    written = {c.strip() for c in insert.split(",")}
    assert written == set(CHAIN.hash_fields)


def test_the_cli_reports_a_broken_chain_as_failure(db):
    _ensure(db)
    ids = _log(db, 2)
    assert tc.main(["--table", "ai_telemetry", "--verify", "--db-path", str(db)]) == 0
    _drop_triggers(db)
    _raw(db, f"UPDATE ai_telemetry SET cost_usd = 9 WHERE id = '{ids[0]}'")
    assert tc.main(["--table", "ai_telemetry", "--verify", "--db-path", str(db)]) == 1
