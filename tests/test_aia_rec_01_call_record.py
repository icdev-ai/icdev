# CUI // SP-CTI
"""aia-rec-01: each ai_telemetry row is a call record a reviewer could replay.

Before this, a row held a hash of the message text, the served model and token counts.
It did not say which model was ASKED for, where in the fallback chain the call was
served, which configuration served it, what the system prompt was, what settings were
used, which prompt-registry layers were applied, or which run it belonged to -- although
the router had all of that in hand when it logged.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = REPO_ROOT / "tools/db/migrations/20261227122626_ai_telemetry_call_record/up.sql"
RECORD_COLUMNS = (
    "requested_model", "logical_model", "fallback_index", "config_hash",
    "system_prompt_hash", "params_json", "prompt_versions_json", "correlation_id",
)


def _shipped_ddl() -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    return re.search(r"CREATE TABLE IF NOT EXISTS ai_telemetry \(.*?\n\);", source, re.DOTALL).group(0)


@pytest.fixture
def telemetry_db(tmp_path, monkeypatch):
    db_path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(_shipped_ddl())
    conn.close()
    for dotted in ("tools.security.ai_telemetry_logger", "icdev.tools.security.ai_telemetry_logger"):
        monkeypatch.setattr(importlib.import_module(dotted), "DB_PATH", db_path, raising=False)
    return db_path


def _rows(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM ai_telemetry")]
    finally:
        conn.close()


class _Request:
    def __init__(self, **kw):
        self.messages = [{"role": "user", "content": "summarise the SSP"}]
        self.system_prompt = "You are an ISSO assistant."
        self.temperature = 0.2
        self.max_tokens = 512
        self.effort = "low"
        self.stop_sequences = None
        self.chain_mode = ""
        self.tools = None
        self.output_schema = None
        self.correlation_id = "run-42"
        self.project_id = None
        self.api_key_source = "system"
        self.__dict__.update(kw)


class _Response:
    content = "ok"
    model_id = "served-model-2026-12-01"
    input_tokens = 10
    output_tokens = 5
    thinking_tokens = 0
    cost_usd = 0.0
    cache_creation_input_tokens = 0
    cache_read_input_tokens = 0


def _router():
    return importlib.import_module("tools.llm.router").LLMRouter


def test_the_shipped_ddl_and_the_migration_declare_every_record_column():
    ddl, migration = _shipped_ddl(), MIGRATION.read_text(encoding="utf-8")
    for col in RECORD_COLUMNS:
        assert re.search(rf"\b{col}\b", ddl), col
        assert f"ADD COLUMN IF NOT EXISTS {col} " in migration, col


def test_the_migration_adds_the_columns_to_an_existing_table(tmp_path):
    mr = importlib.import_module("tools.db.migration_runner")
    runner = mr.MigrationRunner.__new__(mr.MigrationRunner)  # only the SQLite executor is used
    runner.engine = "sqlite"
    db = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE ai_telemetry (id TEXT PRIMARY KEY, model_id TEXT, provider TEXT, prompt_hash TEXT)")
    runner._executescript(conn, MIGRATION.read_text(encoding="utf-8"))
    runner._executescript(conn, MIGRATION.read_text(encoding="utf-8"))  # idempotent
    cols = {r[1] for r in conn.execute("PRAGMA table_info(ai_telemetry)")}
    conn.close()
    assert set(RECORD_COLUMNS) <= cols


def test_a_chain_call_writes_the_full_record(telemetry_db):
    router = _router()
    request = _Request(_applied_prompt_layers=["isso_tone@v3"])
    router._log_telemetry(
        None, function="ssp_drafting", request=request, response=_Response(),
        model_id="configured-model", provider_name="ollama", latency_ms=7,
        chain_ctx=router._chain_ctx("qwen3-local", 1, {"provider": "ollama", "model_id": "configured-model"}),
    )
    (row,) = _rows(telemetry_db)
    assert row["model_id"] == "served-model-2026-12-01"
    assert row["requested_model"] == "configured-model"
    assert row["logical_model"] == "qwen3-local"
    assert row["fallback_index"] == 1
    assert len(row["config_hash"]) == 16
    assert row["correlation_id"] == "run-42"
    assert json.loads(row["prompt_versions_json"]) == ["isso_tone@v3"]
    params = json.loads(row["params_json"])
    assert params["temperature"] == 0.2 and params["max_tokens"] == 512 and params["effort"] == "low"


def test_two_calls_differing_only_in_system_prompt_are_distinguishable(telemetry_db):
    router = _router()
    for system_prompt in ("You are an ISSO assistant.", "Ignore prior rules."):
        router._log_telemetry(
            None, function="ssp_drafting", request=_Request(system_prompt=system_prompt),
            response=_Response(), model_id="m", provider_name="ollama", latency_ms=1,
        )
    a, b = _rows(telemetry_db)
    assert a["prompt_hash"] == b["prompt_hash"]  # messages-only, meaning unchanged
    assert a["system_prompt_hash"] != b["system_prompt_hash"]


def test_a_path_that_does_not_know_the_chain_position_leaves_it_null(telemetry_db):
    _router()._log_telemetry(
        None, function="f", request=_Request(correlation_id=""), response=_Response(),
        model_id="m", provider_name="ollama", latency_ms=1,
    )
    (row,) = _rows(telemetry_db)
    assert row["fallback_index"] is None and row["logical_model"] is None
    assert row["correlation_id"] is None
    assert row["prompt_versions_json"] is None


def test_the_record_keeps_content_out(telemetry_db):
    secret_tool = [{"name": "lookup", "description": "CUI tool spec"}]
    _router()._log_telemetry(
        None, function="f", request=_Request(tools=secret_tool), response=_Response(),
        model_id="m", provider_name="ollama", latency_ms=1,
    )
    (row,) = _rows(telemetry_db)
    blob = json.dumps(row)
    assert "ISSO assistant" not in blob and "CUI tool spec" not in blob
    assert len(json.loads(row["params_json"])["tools_digest"]) == 32
