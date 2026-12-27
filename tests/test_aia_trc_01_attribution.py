# CUI // SP-CTI
"""aia-trc-01: name the step of an agent run that broke, not just that the run failed.

Every fixture is written through the REAL writers into a temp SQLite database whose
tables come from the shipped DDL: ``SQLiteTracer`` (driven through ``TurnTracer`` and
in the exact shape the router emits ``gen_ai.invoke``), ``invocation_recorder.record``
and ``LLMRouter._log_telemetry`` -> ``AITelemetryLogger``. A reader tested against
rows it wrote itself would only prove it agrees with itself.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import re
import sqlite3
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CID = "run-aia-trc-01"


def _shipped_ddl(table: str) -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    return re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)


def _mod(dotted):
    return importlib.import_module(dotted)


@pytest.fixture
def run_db(tmp_path, monkeypatch):
    db_path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(_shipped_ddl("otel_spans") + "\n" + _shipped_ddl("ai_telemetry")
                       + "\n" + _shipped_ddl("agent_subtasks"))  # joined since aia-trc-03
    conn.commit()
    conn.close()
    monkeypatch.setenv("ICDEV_DB_PATH", str(db_path))
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_OBS_INVOCATIONS", "1")
    monkeypatch.delenv("ICDEV_OBS_REPLAY", raising=False)

    # runtime_invocations is built by its migrations, not init_icdev_db.
    storage = _mod("tools.db.storage")
    mconn = storage.get_connection(db_path=str(db_path))
    for mig in ("341_runtime_invocations", "20260808161052_sag_runtime_observability_columns"):
        spec = importlib.util.spec_from_file_location(
            f"_mig_{mig}", REPO_ROOT / "tools/db/migrations" / mig / "up.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.up(mconn)
    mconn.close()

    rec = _mod("tools.observability.invocation_recorder")
    monkeypatch.setattr(rec, "_table_missing", False)
    monkeypatch.setattr(rec, "_optional_columns", None)
    monkeypatch.setattr(_mod("tools.security.ai_telemetry_logger"), "DB_PATH", db_path)

    obs = _mod("tools.observability")
    tracer = _mod("tools.observability.sqlite_tracer").SQLiteTracer(db_path=db_path)
    previous = obs.get_tracer().actual
    obs.configure_tracer(tracer)
    yield db_path, tracer
    tracer.flush()
    obs.configure_tracer(previous)


# --- writers, in the shapes production uses ---------------------------------
def _tool(name, *, raise_exc=None, result=None):
    rec = _mod("tools.observability.invocation_recorder")
    try:
        # dispatch.py records SAG tool calls under surface "agent" with the tool input.
        with rec.record(rec.SURFACE_AGENT, name, arg_keys={"q": "x"}, correlation_id=CID) as inv:
            if result is not None:
                inv.record_result(result)
            if raise_exc is not None:
                raise raise_exc
    except Exception:  # noqa: BLE001 — the recorder re-raises; the run goes on
        pass


def _llm_span(tracer, model, *, fail=None, function="code_generation"):
    """The span exactly as router.py's chain walk writes it."""
    span = tracer.start_span("gen_ai.invoke", kind="CLIENT", attributes={
        "gen_ai.operation.name": "chat", "gen_ai.system": "ollama",
        "gen_ai.request.model": model, "icdev.llm_function": function,
        "icdev.correlation_id": CID})
    if fail:
        span.set_status("ERROR", fail)
        span.add_event("provider_fallback", {"failed_provider": "ollama",
                                             "failed_model": model, "error": fail})
    else:
        span.set_status("OK")
    span.end()


class _Request:
    messages = [{"role": "user", "content": "write it"}]
    system_prompt = "sys"
    temperature = 0.1
    max_tokens = 64
    effort = "low"
    stop_sequences = None
    chain_mode = ""
    tools = None
    output_schema = None
    correlation_id = CID
    project_id = None
    api_key_source = "system"


class _Response:
    content = "ok"
    input_tokens = 3
    output_tokens = 2
    thinking_tokens = 0
    cost_usd = 0.0
    cache_creation_input_tokens = 0
    cache_read_input_tokens = 0

    def __init__(self, model_id):
        self.model_id = model_id


def _telemetry(model, index, logical="local-a"):
    router = _mod("tools.llm.router").LLMRouter
    router._log_telemetry(
        None, function="code_generation", request=_Request(), response=_Response(model),
        model_id=model, provider_name="ollama", latency_ms=4,
        chain_ctx=router._chain_ctx(logical, index, {"provider": "ollama", "model_id": model}))


def _attribute(db_path, cid=CID):
    return _mod("tools.observability.attribution").attribute(cid, db_path=db_path)


# --- tests ------------------------------------------------------------------
def test_step_three_tool_error_is_named_as_the_failure(run_db):
    db_path, tracer = run_db
    turns = _mod("tools.observability.agent_trace").TurnTracer(CID)
    turns.begin(0)                                          # 1 agent.turn
    _llm_span(tracer, "qwen-a")                             # 2 llm call (span ...
    _telemetry("qwen-a", 0)                                 #   ... and its ledger row)
    _tool("write_file", raise_exc=PermissionError("denied: /etc"))   # 3 tool error
    _tool("read_file")                                      # 4 tool ok
    turns.finish()
    tracer.flush()

    report = _attribute(db_path)
    assert [s["kind"] for s in report["steps"]] == ["agent", "llm_call", "tool", "tool"]
    assert report["verdict"] == "failed_at_tool"
    ff = report["first_failure"]
    assert ff["seq"] == 3 and ff["name"] == "write_file" and ff["rule"] == "error_status"
    assert "PermissionError" in ff["reason"] and "denied" in ff["reason"]
    # The span and its ai_telemetry row are ONE call, not two.
    assert "+ai_telemetry:" in report["steps"][1]["ref"]
    assert report["sources"] == {"otel_spans": 2, "runtime_invocations": 2, "ai_telemetry": 1,
                                 "agent_subtasks": 0}


def test_a_tool_schema_validation_failure_is_called_that(run_db):
    db_path, _ = run_db
    _tool("submit_form", raise_exc=_mod("json").JSONDecodeError("bad", "{", 0))
    ff = _attribute(db_path)["first_failure"]
    assert ff["rule"] == "validation_failure" and ff["kind"] == "tool"


def test_llm_fallback_past_index_0_is_the_anomaly(run_db):
    db_path, tracer = run_db
    _llm_span(tracer, "qwen-a", fail="connection refused")
    _llm_span(tracer, "qwen-b")
    _telemetry("qwen-b", 1, logical="local-b")
    _tool("read_file")
    tracer.flush()

    report = _attribute(db_path)
    assert report["verdict"] == "failed_at_llm_call"
    ff = report["first_failure"]
    assert ff["seq"] == 1 and ff["rule"] == "llm_fallback"
    assert "qwen-a" in ff["reason"] and "connection refused" in ff["reason"]


def test_fallback_seen_from_the_ledger_alone_when_tracing_is_off(run_db):
    db_path, _ = run_db
    _telemetry("qwen-b", 2, logical="local-b")
    report = _attribute(db_path)
    assert report["verdict"] == "failed_at_llm_call"
    assert report["first_failure"]["rule"] == "llm_fallback"
    assert "fallback index 2" in report["first_failure"]["reason"]


def test_an_exhausted_chain_is_reported_as_exhausted(run_db):
    db_path, tracer = run_db
    _llm_span(tracer, "qwen-a", fail="timeout")
    _llm_span(tracer, "qwen-b", fail="timeout")
    tracer.flush()
    ff = _attribute(db_path)["first_failure"]
    assert ff["rule"] == "llm_chain_exhausted" and ff["seq"] == 1


def test_an_empty_retrieval_is_named(run_db, monkeypatch):
    db_path, _ = run_db
    monkeypatch.setenv("ICDEV_OBS_REPLAY", "1")      # the only path that stores a result
    _tool("read_file")
    _tool("search_knowledge", result=json.dumps({"results": []}))
    _tool("write_file")
    report = _attribute(db_path)
    assert report["verdict"] == "failed_at_retrieval"
    ff = report["first_failure"]
    assert ff["seq"] == 2 and ff["name"] == "search_knowledge" and ff["rule"] == "empty_retrieval"


def test_an_empty_retrieval_span_and_low_grounding_are_anomalies(run_db):
    db_path, tracer = run_db
    span = tracer.start_span("rag.retrieve", attributes={
        "icdev.correlation_id": CID, "icdev.retrieval.result_count": 0})
    span.set_status("OK")
    span.end()
    tracer.flush()
    assert _attribute(db_path)["first_failure"]["rule"] == "empty_retrieval"

    span = tracer.start_span("gen_ai.invoke", attributes={
        "icdev.correlation_id": "run-grounding", "icdev.grounding_score": 0.2})
    span.set_status("OK")
    span.end()
    tracer.flush()
    report = _attribute(db_path, "run-grounding")
    assert report["verdict"] == "failed_at_llm_call"
    assert report["first_failure"]["rule"] == "low_grounding"


def test_a_clean_run_finds_no_failure(run_db):
    db_path, tracer = run_db
    turns = _mod("tools.observability.agent_trace").TurnTracer(CID)
    turns.begin(0)
    _llm_span(tracer, "qwen-a")
    _telemetry("qwen-a", 0)
    _tool("read_file")
    turns.finish()
    tracer.flush()
    report = _attribute(db_path)
    assert report["verdict"] == "no_failure_found"
    assert report["first_failure"] is None
    assert [s["seq"] for s in report["steps"]] == [1, 2, 3]


def test_an_unknown_id_is_no_trace_never_a_clean_run(run_db):
    db_path, _ = run_db
    _tool("read_file")
    report = _attribute(db_path, "never-recorded")
    assert report["verdict"] == "no_trace"
    assert report["steps"] == [] and report["first_failure"] is None


def test_an_agent_run_row_is_an_agent_step(run_db):
    db_path, _ = run_db
    rec = _mod("tools.observability.invocation_recorder")
    with pytest.raises(RuntimeError):
        # agent_executor records whole agent runs with no arg_keys.
        with rec.record(rec.SURFACE_AGENT, "builder-agent", correlation_id=CID):
            raise RuntimeError("agent crashed")
    assert _attribute(db_path)["verdict"] == "failed_at_agent"


def test_cli_and_traces_api_return_the_same_verdict(run_db, capsys, monkeypatch):
    db_path, _ = run_db
    _tool("write_file", raise_exc=OSError("disk full"))
    attribution = _mod("tools.observability.attribution")
    assert attribution.main(["--correlation-id", CID, "--json", "--db-path", str(db_path)]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "failed_at_tool"

    from flask import Flask

    traces = _mod("tools.dashboard.api.traces")
    monkeypatch.setattr(traces, "DB_PATH", db_path)
    app = Flask(__name__)
    app.register_blueprint(traces.traces_api)
    body = app.test_client().get(f"/api/traces/attribution/{CID}").get_json()
    assert body["verdict"] == "failed_at_tool"
    assert body["first_failure"]["name"] == "write_file"
