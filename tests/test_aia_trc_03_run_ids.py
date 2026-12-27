# CUI // SP-CTI
"""aia-trc-03: ONE run id, end to end — agent loop, MCP, team workflow, A2A.

``attribution.attribute(id)`` can only name the broken step of a run whose parts
carry the same id. Measured on the live board before this change: 0 of 7,175
``runtime_invocations`` rows and 0 of 1,163 spans carried a correlation id, and
the A2A / team-orchestrator path used a different id altogether
(``tools.resilience.correlation``) with no column on ``agent_subtasks``.

Every row here is written by the REAL writer into a temp SQLite database built
from the shipped DDL: ``SQLiteTracer`` (via the router's own span helpers and
``TurnTracer``), ``invocation_recorder.record`` (in the exact shape
``agent_runtime/dispatch.py`` and ``mcp/unified_server.py`` call it),
``LLMRouter._log_telemetry`` -> ``AITelemetryLogger`` and
``TeamOrchestrator._persist_workflow``. Only the model provider and the HTTP
transport are stubbed.
"""
from __future__ import annotations

import contextvars
import importlib
import importlib.util
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
HEX32 = re.compile(r"^[0-9a-f]{32}$")


def _shipped_ddl(table: str) -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    return re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)


def _mod(dotted):
    return importlib.import_module(dotted)


@pytest.fixture
def run_db(tmp_path, monkeypatch):
    db_path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript("\n".join(_shipped_ddl(t) for t in (
        "otel_spans", "ai_telemetry", "agent_workflows", "agent_subtasks", "a2a_tasks")))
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


# --- a router whose provider is stubbed; spans + telemetry are real ----------
class _Provider:
    def __init__(self, script):
        self.script = list(script)

    def invoke(self, request, model_id, model_config):
        from tools.llm.provider import LLMResponse

        nxt = self.script.pop(0) if self.script else {"content": "ok"}
        return LLMResponse(model_id=model_id, provider="fake", input_tokens=3,
                           output_tokens=2, **nxt)


class _RL:
    def record_outcome(self, *a, **k):
        pass


def _router(monkeypatch, script=()):
    """A real LLMRouter whose provider, ledger and unrelated side effects are stubbed.

    Its chain walk, span helpers and ``_log_telemetry`` (-> ai_telemetry) are real.
    """
    LLMRouter = _mod("tools.llm.router").LLMRouter
    r = LLMRouter.__new__(LLMRouter)
    r._config = {"routing": {"f": {"chain": ["m"]}}}
    r._availability_cache = {}
    provider = _Provider(script)
    stub = {
        "_get_model_config": lambda m: {"provider": "fake", "model_id": "fake-1"},
        "_get_provider": lambda name: provider,
        "_provider_invoke": lambda p, request, model_id, model_cfg, function="":
            p.invoke(request, model_id, model_cfg),
        "_cache_store": lambda *a, **k: None,
        "_post_invoke_deanonymize": lambda response, session: response,
        "_get_rl_router": lambda: _RL(),
        "_pre_invoke_redaction": lambda *a, **k: None,
        "_apply_anthropic_billing": lambda chain, fn: chain,
        "is_no_llm_mode": lambda: False,
        "_enforce_ai_suspension": lambda f: None,
        "_apply_prompt_layers": lambda f, req: req,
        "get_effort": lambda f: "medium",
        "_get_chain_for_function": lambda f: ["m"],
    }
    for name, fn in stub.items():
        monkeypatch.setattr(r, name, fn, raising=False)
    return r


def _ask(router, text="summarise"):
    """An LLM call that carries NO correlation id of its own — a tool's own call."""
    from tools.llm.provider import LLMRequest

    return router._invoke_chain("f", LLMRequest(messages=[{"role": "user", "content": text}]), ["m"])


def _rows(db_path, sql, params=()):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _spans(db_path, tracer):
    tracer.flush()
    out = []
    for r in _rows(db_path, "SELECT name, status_code, attributes FROM otel_spans ORDER BY start_time"):
        r["attributes"] = json.loads(r["attributes"] or "{}")
        out.append(r)
    return out


def _span_ids(db_path, tracer, name):
    return [s["attributes"].get("icdev.correlation_id") for s in _spans(db_path, tracer) if s["name"] == name]


def _record(surface, name, args, fn):
    rec = _mod("tools.observability.invocation_recorder")
    with rec.record(getattr(rec, surface), name, arg_keys=args):
        return fn()


# --- 1. an agent loop run ---------------------------------------------------
class _LoopRouter:
    """What run_agent_loop sees: ``invoke`` goes through the real chain walk."""

    def __init__(self, real):
        self.real = real

    def get_provider_for_function(self, function):
        class P:
            provider_name = "anthropic"
        return P(), "fake-model", {"supports_tools": True}

    def invoke(self, function, request):
        return self.real._invoke_chain(function, request, ["m"])


def test_agent_loop_run_shares_one_id_across_span_invocation_and_telemetry(run_db, monkeypatch):
    db_path, tracer = run_db
    real = _router(monkeypatch, script=[
        {"content": "Looking it up.", "stop_reason": "tool_use",
         "tool_calls": [{"id": "a", "name": "lookup", "input": {"q": "x"}}]},
        {"content": "the tool's own summary"},           # the call the TOOL makes
        {"content": "done", "stop_reason": "end_turn"},
    ])

    def lookup(tool_input: Any, _stop: Any = None):
        # dispatch.py's recorder call shape: no correlation_id passed — it is ambient.
        return _record("SURFACE_AGENT", "lookup", tool_input, lambda: _ask(real).content)

    from icdev.tools.llm.agent_loop import run_agent_loop

    tools = [{"type": "function", "function": {"name": "lookup", "parameters": {}}}]
    result = run_agent_loop(_LoopRouter(real), system_prompt="s", user_prompt="u", tools=tools,
                            tool_handlers={"lookup": lookup}, memory_enabled=False,
                            max_iterations=4, approval_gate=False)
    rid = result.trace_id
    assert rid and result.final_content == "done"

    gen_ai = _span_ids(db_path, tracer, "gen_ai.invoke")
    assert gen_ai == [rid, rid, rid], "the tool's own LLM call must carry the run id on its span"
    assert set(_span_ids(db_path, tracer, "agent.turn")) == {rid}
    inv = _rows(db_path, "SELECT name, correlation_id FROM runtime_invocations")
    assert inv == [{"name": "lookup", "correlation_id": rid}]
    tel = _rows(db_path, "SELECT correlation_id FROM ai_telemetry")
    assert [t["correlation_id"] for t in tel] == [rid, rid, rid]

    report = _mod("tools.observability.attribution").attribute(rid, db_path=db_path)
    kinds = [s["kind"] for s in report["steps"]]
    assert {"agent", "tool", "llm_call"} <= set(kinds) and len(kinds) >= 5
    assert report["verdict"] == "no_failure_found"
    assert report["sources"]["runtime_invocations"] == 1 and report["sources"]["ai_telemetry"] == 3


# --- 2. an MCP tool call ----------------------------------------------------
def _mcp_server(monkeypatch, handler):
    unified = _mod("tools.mcp.unified_server")
    monkeypatch.setattr(unified.UnifiedMCPServer, "_register_all", lambda self: None)
    srv = unified.UnifiedMCPServer()
    srv._handler_cache["probe_tool"] = handler
    srv._register_lazy_tool("probe_tool", {"module": "unused", "handler": "unused",
                                           "description": "probe", "input_schema": {"type": "object"}})
    return srv


def test_mcp_tool_call_outside_a_run_gets_its_own_id_on_span_and_invocation(run_db, monkeypatch):
    db_path, tracer = run_db
    real = _router(monkeypatch)
    srv = _mcp_server(monkeypatch, lambda args: {"answer": _ask(real).content})
    agent_trace = _mod("tools.observability.agent_trace")
    assert agent_trace.current_correlation_id() == ""

    first = srv._handle_tools_call({"name": "probe_tool", "arguments": {"q": 1}})
    second = srv._handle_tools_call({"name": "probe_tool", "arguments": {"q": 2}})
    assert first["isError"] is False and second["isError"] is False
    assert agent_trace.current_correlation_id() == "", "the scope must not leak past the call"

    mcp_ids = _span_ids(db_path, tracer, "mcp.tool_call")
    assert len(mcp_ids) == 2 and all(HEX32.match(i or "") for i in mcp_ids)
    assert mcp_ids[0] != mcp_ids[1], "each call outside a run is a run of its own"
    inv = _rows(db_path, "SELECT surface, name, correlation_id FROM runtime_invocations "
                         "ORDER BY started_at")
    assert [(r["surface"], r["correlation_id"]) for r in inv] == [("mcp", mcp_ids[0]), ("mcp", mcp_ids[1])]
    # the tool's LLM call joins the same id, so attribution reads one timeline per call
    assert _span_ids(db_path, tracer, "gen_ai.invoke") == mcp_ids
    report = _mod("tools.observability.attribution").attribute(mcp_ids[0], db_path=db_path)
    assert len(report["steps"]) >= 3 and report["verdict"] == "no_failure_found"


def test_mcp_tool_call_inside_a_run_keeps_the_run_id(run_db, monkeypatch):
    db_path, tracer = run_db
    srv = _mcp_server(monkeypatch, lambda args: {"ok": True})
    with _mod("tools.observability.agent_trace").correlation_scope("outer-run-1"):
        srv._handle_tools_call({"name": "probe_tool", "arguments": {}})
    assert _span_ids(db_path, tracer, "mcp.tool_call") == ["outer-run-1"]
    assert _rows(db_path, "SELECT correlation_id FROM runtime_invocations") == [
        {"correlation_id": "outer-run-1"}]


# --- 3. a team workflow -----------------------------------------------------
class _Resp:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self._body


class _CapturingSession:
    """The A2A transport: records each payload and answers 'completed'."""

    def __init__(self):
        self.payloads = []

    def post(self, url, json=None, timeout=None):  # noqa: A002 — requests' signature
        self.payloads.append(json)
        return _Resp({"result": {"id": json["params"]["id"], "status": "completed",
                                 "artifacts": {"ok": True}}})


def _orchestrator(monkeypatch, db_path):
    team = _mod("tools.agent.team_orchestrator")
    monkeypatch.setattr(_mod("tools.a2a.agent_registry"), "get_agent",
                        lambda agent_id, db_path=None: {"id": agent_id, "url": "https://agent.test"})
    try:
        monkeypatch.setattr(_mod("tools.agent.dispatcher_mode"), "is_dispatcher_mode",
                            lambda **k: False)
    except ImportError:
        pass
    orch = team.TeamOrchestrator(max_workers=2, db_path=db_path)
    client = _mod("tools.a2a.agent_client").A2AAgentClient(verify_ssl=False)
    session = _CapturingSession()
    client.session = session
    orch._agent_client = client
    monkeypatch.setattr(orch, "_auto_review", lambda st, wf: st)
    wf = team.Workflow(id="wf-aiatrc03", name="two agents", subtasks={
        "s1": team.Subtask(id="s1", agent_id="builder-agent", skill_id="build"),
        "s2": team.Subtask(id="s2", agent_id="security-agent", skill_id="scan", depends_on=["s1"]),
    })
    return orch, wf, session


def test_team_workflow_subtasks_carry_the_workflow_id(run_db, monkeypatch):
    db_path, _tracer = run_db
    orch, wf, session = _orchestrator(monkeypatch, db_path)
    out = orch.execute_workflow(wf, timeout=30)
    assert out.correlation_id == "wf-aiatrc03"
    assert {st.status for st in out.subtasks.values()} == {"completed"}

    rows = _rows(db_path, "SELECT id, correlation_id FROM agent_subtasks ORDER BY id")
    assert rows == [{"id": "s1", "correlation_id": "wf-aiatrc03"},
                    {"id": "s2", "correlation_id": "wf-aiatrc03"}]
    # each subtask's worker thread inherited the scope, so the A2A call carries it
    assert [p["params"]["metadata"]["correlation_id"] for p in session.payloads] == [
        "wf-aiatrc03", "wf-aiatrc03"]

    report = _mod("tools.observability.attribution").attribute("wf-aiatrc03", db_path=db_path)
    assert report["sources"]["agent_subtasks"] == 2
    names = [s["name"] for s in report["steps"]]
    assert "subtask builder-agent:build" in names and "subtask security-agent:scan" in names


def test_a_workflow_started_inside_a_run_joins_that_run(run_db, monkeypatch):
    db_path, _tracer = run_db
    orch, wf, session = _orchestrator(monkeypatch, db_path)
    with _mod("tools.observability.agent_trace").correlation_scope("parent-run-9"):
        orch.execute_workflow(wf, timeout=30)
    assert {r["correlation_id"] for r in _rows(db_path, "SELECT correlation_id FROM agent_subtasks")} == {
        "parent-run-9"}


def test_a_failed_subtask_is_named_by_attribution(run_db, monkeypatch):
    db_path, _tracer = run_db
    orch, wf, session = _orchestrator(monkeypatch, db_path)

    def refuse(url, json=None, timeout=None):  # noqa: A002
        return _Resp({"result": {"id": json["params"]["id"], "status": "failed",
                                 "error": "scanner unavailable"}})

    session.post = refuse
    orch.execute_workflow(wf, timeout=30)
    report = _mod("tools.observability.attribution").attribute("wf-aiatrc03", db_path=db_path)
    assert report["verdict"] == "failed_at_agent"
    assert report["first_failure"]["name"] == "subtask builder-agent:build"
    assert "scanner unavailable" in report["first_failure"]["reason"]


# --- 4. an A2A request, server side ----------------------------------------
def _a2a_server(monkeypatch, db_path, real):
    server_mod = _mod("tools.a2a.agent_server")
    srv = server_mod.A2AAgentServer(agent_id="remote-agent", name="remote", description="d",
                                    db_path=db_path)

    def skill(task):
        # what a remote skill does: run a tool, ask a model — no id passed to either
        _record("SURFACE_AGENT", "remote_tool", {"k": 1}, lambda: _ask(real))
        return task

    srv.register_skill("work", skill)
    return srv


def _payload(metadata, sync=True):
    return {"jsonrpc": "2.0", "id": "rpc-1", "method": "tasks/send",
            "params": {"id": "task-1", "skill_id": "work", "input_data": {},
                       "metadata": metadata, "sync": sync}}


def _post_in_fresh_context(srv, payload):
    """Serve the request in an EMPTY context — nothing inherited from the caller."""
    client = srv.app.test_client()
    return contextvars.Context().run(lambda: client.post("/tasks/send", json=payload))


@pytest.mark.parametrize("sync", [True, False])
def test_a2a_request_with_an_incoming_id_is_joined_server_side(run_db, monkeypatch, sync):
    db_path, tracer = run_db
    real = _router(monkeypatch)
    srv = _a2a_server(monkeypatch, db_path, real)
    resp = _post_in_fresh_context(srv, _payload({"correlation_id": "caller-run-7"}, sync=sync))
    assert resp.status_code == 200
    srv._executor.shutdown(wait=True)   # the async path runs on a worker thread

    assert _rows(db_path, "SELECT name, correlation_id FROM runtime_invocations") == [
        {"name": "remote_tool", "correlation_id": "caller-run-7"}]
    assert _span_ids(db_path, tracer, "gen_ai.invoke") == ["caller-run-7"]
    assert [t["correlation_id"] for t in _rows(db_path, "SELECT correlation_id FROM ai_telemetry")] == [
        "caller-run-7"]


def test_a2a_request_with_only_a_traceparent_joins_on_its_trace_id(run_db, monkeypatch):
    db_path, tracer = run_db
    real = _router(monkeypatch)
    srv = _a2a_server(monkeypatch, db_path, real)
    run_id = "4bf92f3577b34da6a3ce929d0e0e4736"   # a uuid-hex run id IS its trace id
    assert _mod("tools.observability.agent_trace").trace_id_for(run_id) == run_id
    _post_in_fresh_context(srv, _payload({"traceparent": f"00-{run_id}-00f067aa0ba902b7-01"}))
    assert _rows(db_path, "SELECT correlation_id FROM runtime_invocations") == [{"correlation_id": run_id}]
    assert _span_ids(db_path, tracer, "gen_ai.invoke") == [run_id]


# --- the two id modules agree ----------------------------------------------
def test_resilience_correlation_and_agent_trace_are_one_id():
    agent_trace = _mod("tools.observability.agent_trace")
    corr = _mod("tools.resilience.correlation")

    def body():
        with agent_trace.correlation_scope("scope-id"):
            assert corr.get_correlation_id() == "scope-id"   # the scope is the source
        corr.set_correlation_id("header-id")                 # and a set writes through
        assert agent_trace.current_correlation_id() == "header-id"
        corr.clear_correlation_id()
        assert agent_trace.current_correlation_id() == ""
        assert corr.get_correlation_id() is None

    contextvars.Context().run(body)
