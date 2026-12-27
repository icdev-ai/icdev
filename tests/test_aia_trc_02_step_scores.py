# CUI // SP-CTI
"""aia-trc-02: per-step scores on spans, so a run's breakdown says WHICH step was weak.

Every span is written through the REAL ``SQLiteTracer`` into a temp SQLite database
whose ``otel_spans`` table comes from the shipped DDL, and read back through
``attribution.attribute`` — the same reader the traces API serves.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CID = "run-aia-trc-02"


def _shipped_ddl(table: str) -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    return re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)


def _mod(dotted):
    return importlib.import_module(dotted)


@pytest.fixture
def span_db(tmp_path, monkeypatch):
    db_path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(_shipped_ddl("otel_spans"))
    conn.commit()
    conn.close()
    monkeypatch.setenv("ICDEV_DB_PATH", str(db_path))
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    obs = _mod("tools.observability")
    tracer = _mod("tools.observability.sqlite_tracer").SQLiteTracer(db_path=db_path)
    previous = obs.get_tracer().actual
    obs.configure_tracer(tracer)
    yield db_path, tracer
    tracer.flush()
    obs.configure_tracer(previous)


def _spans(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT name, status_code, attributes FROM otel_spans "
                                          "ORDER BY start_time")]
    conn.close()
    for r in rows:
        r["attributes"] = json.loads(r["attributes"])
    return rows


def _attribute(db_path, cid=CID):
    return _mod("tools.observability.attribution").attribute(cid, db_path=db_path)


# --- a retriever whose pipeline stages are stubbed, nothing else ------------
class _Provider:
    model_id = "stub-embed"


class _Store:
    def __init__(self, hits):
        self._hits = hits

    def search(self, embedding, top_k=10, filters=None):
        return list(self._hits)


def _retriever(monkeypatch, hits):
    retriever = _mod("tools.rag.retriever")
    monkeypatch.setattr(retriever, "_get_embedding_provider", lambda: _Provider())
    monkeypatch.setattr(retriever, "_embed_query", lambda provider, q: [0.1, 0.2])
    monkeypatch.setattr(retriever.VectorStoreFactory, "create",
                        staticmethod(lambda tenant_id="": _Store(hits)))
    config = {"rag": {"retrieval": {"fusion_method": "rrf"}, "rerank": {"enabled": False},
                      "provenance": {"enabled": False}}}
    r = retriever.RAGRetriever(tenant_id="t1", config=config)
    monkeypatch.setattr(r, "_log_retrieval", lambda *a, **k: None)
    return r


def _hit(i):
    from tools.rag.vector_store_provider import SearchResult

    return SearchResult(chunk_id=f"c{i}", content=f"policy text {i}", score=0.9 - i * 0.1)


# --- tests ------------------------------------------------------------------
def test_retrieval_writes_result_count_on_a_span(span_db, monkeypatch):
    db_path, tracer = span_db
    agent_trace = _mod("tools.observability.agent_trace")
    r = _retriever(monkeypatch, [_hit(0), _hit(1)])
    with agent_trace.correlation_scope(CID):
        assert len(r.search("access control policy", surface="chat_rag")) == 2
    tracer.flush()
    span = next(s for s in _spans(db_path) if s["name"] == "rag.retrieve")
    assert span["attributes"]["icdev.retrieval.result_count"] == 2
    assert span["attributes"]["icdev.correlation_id"] == CID
    step = _attribute(db_path)["steps"][0]
    assert step["kind"] == "retrieval" and step["scores"]["retrieval_count"] == 2


def test_an_empty_retrieval_is_a_recorded_zero_and_the_failure(span_db, monkeypatch):
    db_path, tracer = span_db
    agent_trace = _mod("tools.observability.agent_trace")
    r = _retriever(monkeypatch, [])
    with agent_trace.correlation_scope(CID):
        assert r.search("nothing matches this") == []
    tracer.flush()
    report = _attribute(db_path)
    assert report["verdict"] == "failed_at_retrieval"
    assert report["first_failure"]["rule"] == "empty_retrieval"
    assert report["first_failure"]["scores"] == {"retrieval_count": 0}


def test_a_retrieval_that_raises_is_an_error_span_and_still_raises(span_db, monkeypatch):
    db_path, tracer = span_db
    retriever = _mod("tools.rag.retriever")
    r = _retriever(monkeypatch, [])
    monkeypatch.setattr(retriever, "_get_embedding_provider", lambda: None)
    with pytest.raises(retriever.EmbeddingUnavailableError):
        r.search("q")
    tracer.flush()
    span = next(s for s in _spans(db_path) if s["name"] == "rag.retrieve")
    assert span["status_code"] == "ERROR"


def test_grounding_lands_on_the_generating_span(span_db):
    db_path, tracer = span_db
    step_scores = _mod("tools.observability.step_scores")
    with tracer.start_span("gen_ai.invoke", attributes={"icdev.correlation_id": CID,
                                                        "gen_ai.request.model": "qwen-a"}) as gen:
        assert step_scores.record_grounding_score(0.2, llm_function="docmod_redline") is True
        gen.set_status("OK")
    tracer.flush()
    spans = _spans(db_path)
    assert [s["name"] for s in spans] == ["gen_ai.invoke"]    # no extra span
    assert spans[0]["attributes"]["icdev.grounding_score"] == 0.2
    report = _attribute(db_path)
    assert report["verdict"] == "failed_at_llm_call"
    assert report["first_failure"]["rule"] == "low_grounding"
    assert "grounding score 0.2" in report["first_failure"]["reason"]
    assert report["first_failure"]["scores"]["grounding"] == 0.2


def test_grounding_after_the_call_ended_gets_its_own_llm_step(span_db):
    db_path, tracer = span_db
    agent_trace = _mod("tools.observability.agent_trace")
    step_scores = _mod("tools.observability.step_scores")
    with agent_trace.correlation_scope(CID):
        assert step_scores.record_grounding_score(0.9, llm_function="cortex_summarize",
                                                  surface="cortex.analyst")
    tracer.flush()
    report = _attribute(db_path)
    assert report["verdict"] == "no_failure_found"
    (step,) = report["steps"]
    assert step["kind"] == "llm_call" and step["name"] == "gen_ai.grounding"
    assert step["scores"] == {"grounding": 0.9}


def test_the_real_call_sites_record_their_grounding_score(span_db):
    """cortex: the score _label_llm_result computes is the one on the span; redline calls the same helper."""
    db_path, tracer = span_db
    src = (REPO_ROOT / "tools/doc_modernization/redline_drafter.py").read_text(encoding="utf-8")
    assert "record_grounding_score(attribution" in src
    src = (REPO_ROOT / "tools/cortex/analyst.py").read_text(encoding="utf-8")
    assert "record_grounding_score(score" in src
    analyst = _mod("tools.cortex.analyst")
    models = _mod("tools.cortex.schemas")
    agent_trace = _mod("tools.observability.agent_trace")
    result = models.CortexResult(text="Encryption is required [source: s1].",
                                 citations=[models.Citation(source_id="s1", source_table="t",
                                                            snippet="Encryption is required")])
    with agent_trace.correlation_scope(CID):
        analyst._label_llm_result(result)
    tracer.flush()
    (step,) = _attribute(db_path)["steps"]
    assert step["scores"]["grounding"] == pytest.approx(result.metadata["confidence_score"], abs=1e-4)


# --- per-turn agent metrics -------------------------------------------------
TURN0 = [
    {"role": "assistant", "content": [
        {"type": "text", "text": "I will read the file first to see its structure."},
        {"type": "tool_use", "id": "a", "name": "read_file", "input": {"p": "x"}}]},
    {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a",
                                  "content": [{"type": "text", "text": "boom"}], "is_error": True}]},
]
TURN1 = [
    {"role": "assistant", "content": [
        {"type": "tool_use", "id": "b", "name": "read_file", "input": {"p": "y"}}]},
    {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "b",
                                  "content": [{"type": "text", "text": "ok"}]}]},
]


def test_turn_scores_use_the_session_parsers_and_leave_score_session_unchanged():
    ev = _mod("tools.ace.evaluator")
    assert ev.score_turn(TURN0) == {"tool_calls": 1, "tool_errors": 1, "tool_error": True,
                                    "tool_error_rate": 1.0, "scope_violations": 0,
                                    "trust_denials": 0, "reasoning_coverage": 1.0,
                                    "reasoning_chars": 48.0}
    assert ev.score_turn(TURN1)["tool_error"] is False
    assert ev.score_turn(TURN1)["reasoning_coverage"] == 0.0
    attrs = ev.turn_span_attributes(TURN0)
    assert attrs["icdev.step.tool_error"] is True and all(k.startswith("icdev.step.") for k in attrs)

    class _Result:  # the aggregate contract, unchanged
        session_id, turns, done, result_subtype = "s", 2, True, "success"
        messages = TURN0 + TURN1
        tool_call_log = [{"name": "read_file", "error": "boom"}, {"name": "read_file", "error": None}]

    agg = ev._score_from_result(_Result(), max_iterations=12, reasoning_style="")
    assert (agg.total_tool_calls, agg.error_tool_calls, agg.tool_error_rate) == (2, 1, 0.5)
    assert (agg.reasoning_coverage, agg.plan_stated) == (0.5, False)


class _Router:
    """Scripted: turn 0 calls a failing tool, turn 1 a working one, turn 2 answers."""

    def __init__(self):
        self.n = 0

    def get_provider_for_function(self, function):
        class P:
            provider_name = "anthropic"
        return P(), "fake-model", {"supports_tools": True}

    def invoke(self, function, request):
        from icdev.tools.llm.provider import LLMResponse

        self.n += 1
        if self.n == 1:
            return LLMResponse(content="Reading the config before changing anything.",
                               tool_calls=[{"id": "a", "name": "broken", "input": {}}],
                               stop_reason="tool_use", provider="fake")
        if self.n == 2:
            return LLMResponse(content="", tool_calls=[{"id": "b", "name": "works", "input": {}}],
                               stop_reason="tool_use", provider="fake")
        return LLMResponse(content="done", stop_reason="end_turn", provider="fake")


def _run_loop():
    from icdev.tools.llm.agent_loop import run_agent_loop

    def broken(_input: Any, _stop: Any = None):
        raise RuntimeError("tool exploded")

    tools = [{"type": "function", "function": {"name": n, "parameters": {}}} for n in ("broken", "works")]
    return run_agent_loop(_Router(), system_prompt="s", user_prompt="u", tools=tools,
                          tool_handlers={"broken": broken, "works": lambda _i, _s=None: "fine"},
                          memory_enabled=False, max_iterations=5, correlation_id=CID,
                          approval_gate=False)  # scoring under test, not gating


def test_per_turn_attributes_appear_on_turn_spans(span_db):
    db_path, tracer = span_db
    result = _run_loop()
    tracer.flush()
    turns = [s for s in _spans(db_path) if s["name"] == "agent.turn"]
    assert len(turns) == 3
    t0, t1, t2 = (t["attributes"] for t in turns)
    assert t0["icdev.step.tool_error"] is True and t0["icdev.step.tool_errors"] == 1
    assert t0["icdev.step.reasoning_coverage"] == 1.0
    assert t1["icdev.step.tool_error"] is False, result.tool_call_log and t1["icdev.step.reasoning_coverage"] == 0.0
    assert not any(k.startswith("icdev.step.") for k in t2)   # final answer: no tool step
    steps = _attribute(db_path, result.trace_id)["steps"]
    assert steps[0]["scores"]["tool_error"] is True
    # The aggregate is computed from the same run exactly as before.
    agg = _mod("tools.ace.evaluator").score_session(result)
    assert (agg.total_tool_calls, agg.error_tool_calls) == (2, 1)


def test_tracing_disabled_writes_nothing_and_raises_nothing(span_db, monkeypatch):
    db_path, tracer = span_db
    obs = _mod("tools.observability")
    obs.configure_tracer(obs.NullTracer())
    step_scores = _mod("tools.observability.step_scores")
    agent_trace = _mod("tools.observability.agent_trace")
    with agent_trace.correlation_scope(CID):
        assert step_scores.record_grounding_score(0.1) is False
        assert len(_retriever(monkeypatch, [_hit(0)]).search("q")) == 1
        _run_loop()
    tracer.flush()
    assert _spans(db_path) == []


def test_a_broken_tracer_never_fails_the_caller(span_db, monkeypatch):
    db_path, tracer = span_db

    def boom(*a, **k):
        raise RuntimeError("tracer down")

    monkeypatch.setattr(tracer, "start_span", boom)
    monkeypatch.setattr(tracer, "get_active_span", boom)
    step_scores = _mod("tools.observability.step_scores")
    assert step_scores.record_grounding_score(0.3) is False
    assert len(_retriever(monkeypatch, [_hit(0)]).search("q")) == 1


def test_traces_api_returns_step_scores(span_db, monkeypatch):
    db_path, tracer = span_db
    step_scores = _mod("tools.observability.step_scores")
    agent_trace = _mod("tools.observability.agent_trace")
    with agent_trace.correlation_scope(CID):
        with step_scores.retrieval_step(surface="chat_rag") as step:
            step.result_count(3)
        step_scores.record_grounding_score(0.35, llm_function="cortex_summarize")
    tracer.flush()

    from flask import Flask

    traces = _mod("tools.dashboard.api.traces")
    monkeypatch.setattr(traces, "DB_PATH", db_path)
    app = Flask(__name__)
    app.register_blueprint(traces.traces_api)
    body = app.test_client().get(f"/api/traces/attribution/{CID}").get_json()
    assert [s["scores"] for s in body["steps"]] == [{"retrieval_count": 3}, {"grounding": 0.35}]
    assert body["first_failure"]["rule"] == "low_grounding"
