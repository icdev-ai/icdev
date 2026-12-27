#!/usr/bin/env python3
# CUI // SP-CTI
"""Tracing must not go silent while LLM calls happen (svc-fu-25).

Measured on the live board 2026-12-27: otel_spans held 1,162 rows, newest
2026-10-19, while ai_telemetry kept recording router calls. Three causes, each
pinned here:

  1. Tracing was activated only by three process entry points. Any other
     process that made an LLM call (the OWUI gateway, a CLI-run reflex) kept the
     global proxy on its NullTracer, so every ``gen_ai.invoke`` span was a no-op.
     The router now activates tracing at the emission site.
  2. Only the chain walk opened a span. The streaming door (OWUI ``stream=true``),
     the direct door (two-tier / CoT) and ``invoke_for_role`` wrote telemetry
     rows and no span.
  3. SQLiteTracer flushed only every 10 spans or at exit; a quiet long-lived
     process held its spans in memory and a supervisor SIGTERM skips atexit.

Plus the health signal: the standing claim
``tracing_records_while_llm_calls_happen`` reports the silence.

Providers are stubbed (no model calls). Spans land in a temp SQLite database
built from the shipped DDL in tools/db/init_icdev_db.py.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import tools.observability.sqlite_tracer as sqlite_tracer_mod
from tools.awareness import claims
from tools.awareness.claim_verifier import AGREES, DISAGREES, UNMEASURABLE, verify
from tools.llm.provider import LLMRequest, LLMResponse
from tools.llm.router import LLMRouter
from tools.observability import configure_tracer, get_tracer
from tools.observability.tracer import NullTracer

REPO = Path(__file__).resolve().parent.parent
CLAIM_ID = "tracing_records_while_llm_calls_happen"


def _ddl(table: str) -> str:
    src = (REPO / "tools" / "db" / "init_icdev_db.py").read_text(encoding="utf-8")
    m = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", src, re.DOTALL)
    assert m, f"{table} DDL not found in init_icdev_db.py"
    return m.group(0)


@pytest.fixture
def span_db(tmp_path, monkeypatch):
    """A temp SQLite DB with the shipped otel_spans + ai_telemetry DDL, wired as
    the default target of any SQLiteTracer the code under test constructs."""
    db = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(_ddl("otel_spans") + "\n" + _ddl("ai_telemetry"))
    conn.close()
    monkeypatch.setattr(sqlite_tracer_mod, "DEFAULT_DB_PATH", db)
    monkeypatch.delenv("ICDEV_TRACING_ENABLED", raising=False)
    monkeypatch.delenv("ICDEV_MLFLOW_TRACKING_URI", raising=False)
    configure_tracer(NullTracer())  # the state a fresh, un-enabled process is in
    yield db
    configure_tracer(NullTracer())


def _spans(db: Path, name: str = "gen_ai.invoke"):
    get_tracer().flush()
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM otel_spans WHERE name = ?", (name,)).fetchall()
    conn.close()
    return [dict(r) | {"attributes": json.loads(r["attributes"] or "{}")} for r in rows]


class _Provider:
    def invoke(self, request, model_id, model_config):
        return LLMResponse(content="ok", model_id=model_id, provider="fake",
                           input_tokens=3, output_tokens=2)

    def invoke_streaming(self, request, model_id, model_config):
        yield {"type": "text", "text": "ok"}
        yield {"type": "message_stop", "model_id": model_id, "input_tokens": 3,
               "output_tokens": 2, "duration_ms": 4}


class _RL:
    def record_outcome(self, *a, **k):
        pass


@pytest.fixture
def router(monkeypatch):
    """A router with the provider, ledger and side effects stubbed; its door
    logic, span helpers and the global tracer are real."""
    r = LLMRouter.__new__(LLMRouter)
    r._config = {"routing": {"f": {"chain": ["m"]}}}
    r._availability_cache = {}
    stub = {
        "_get_model_config": lambda m: {"provider": "fake", "model_id": "fake-1"},
        "_get_provider": lambda name: _Provider(),
        "_provider_invoke": lambda provider, request, model_id, model_cfg, function="":
            provider.invoke(request, model_id, model_cfg),
        "_provider_invoke_streaming": lambda provider, request, model_id, model_cfg, function="":
            provider.invoke_streaming(request, model_id, model_cfg),
        "_log_telemetry": lambda *a, **k: None,
        "_chain_ctx": lambda *a, **k: {},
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


def _req():
    return LLMRequest(messages=[{"role": "user", "content": "hi"}])


# --------------------------------------------------------------------------- #
# 1 + 2. Every provider door, in a process no entry point enabled tracing in
# --------------------------------------------------------------------------- #
def test_a_chain_call_activates_tracing_and_writes_a_span(span_db, router):
    assert isinstance(get_tracer().actual, NullTracer)
    router._invoke_chain("f", _req(), ["m"])
    assert not isinstance(get_tracer().actual, NullTracer), "the router must activate tracing"
    rows = _spans(span_db)
    assert len(rows) == 1
    assert rows[0]["status_code"] == "OK"
    assert rows[0]["attributes"]["icdev.llm_function"] == "f"
    assert rows[0]["attributes"]["gen_ai.request.model"] == "fake-1"


def test_a_streamed_call_writes_a_span(span_db, router):
    events = list(router.invoke_streaming("f", _req()))
    assert any(e.get("type") == "text" for e in events)
    rows = _spans(span_db)
    assert len(rows) == 1
    assert rows[0]["attributes"]["gen_ai.usage.output_tokens"] == 2


def test_a_direct_call_writes_a_span(span_db, router):
    resp = router._invoke_model_direct("m", _req(), function="f")
    assert resp is not None and resp.content == "ok"
    rows = _spans(span_db)
    assert len(rows) == 1
    assert rows[0]["attributes"]["icdev.llm_function"] == "f"


def test_a_failed_direct_call_closes_its_span_as_error(span_db, router, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(router, "_provider_invoke", boom, raising=False)
    assert router._invoke_model_direct("m", _req(), function="f") is None
    rows = _spans(span_db)
    assert [r["status_code"] for r in rows] == ["ERROR"]


def test_the_off_switch_is_still_honoured(span_db, router, monkeypatch):
    monkeypatch.setenv("ICDEV_TRACING_ENABLED", "false")
    router._invoke_chain("f", _req(), ["m"])
    assert isinstance(get_tracer().actual, NullTracer)
    assert _spans(span_db) == []


def test_an_agent_turn_span_is_recorded_without_an_entry_point(span_db):
    from tools.observability.agent_trace import TurnTracer

    t = TurnTracer("run-svc-fu-25")
    t.begin(0)
    t.finish()
    rows = _spans(span_db, "agent.turn")
    assert len(rows) == 1
    assert rows[0]["attributes"]["icdev.correlation_id"] == "run-svc-fu-25"


# --------------------------------------------------------------------------- #
# 3. A quiet process still persists its spans
# --------------------------------------------------------------------------- #
def test_a_lone_span_is_flushed_on_an_interval_not_held_until_exit(span_db):
    tracer = sqlite_tracer_mod.SQLiteTracer(db_path=span_db)
    tracer._flush_interval_s = 0.05
    with tracer.start_span("quiet.one"):
        pass
    assert len(tracer._buffer) == 1, "below the count threshold the span is buffered"
    # Poll the TABLE, not the buffer: flush() empties the buffer before it
    # writes, so an empty buffer does not yet mean a committed row.
    def _count():
        conn = sqlite3.connect(str(span_db))
        try:
            return conn.execute("SELECT COUNT(*) FROM otel_spans WHERE name='quiet.one'").fetchone()[0]
        finally:
            conn.close()

    deadline = time.monotonic() + 10
    n = _count()
    while n == 0 and time.monotonic() < deadline:
        time.sleep(0.05)
        n = _count()
    assert n == 1, "the interval timer must write the span without an explicit flush"


def test_a_span_after_an_idle_interval_is_written_immediately(span_db):
    tracer = sqlite_tracer_mod.SQLiteTracer(db_path=span_db)
    tracer._last_flush -= tracer._flush_interval_s + 1  # the process has been quiet
    with tracer.start_span("after.idle"):
        pass
    assert tracer._buffer == []


# --------------------------------------------------------------------------- #
# The health signal: a standing claim over the live tables
# --------------------------------------------------------------------------- #
def _claim():
    return next(c for c in claims.REGISTRY if c.claim_id == CLAIM_ID)


def test_the_claim_is_registered_with_its_incident():
    c = _claim()
    assert c.tier == "propose"
    assert c.incident is not None and "svc-fu-25" in c.incident.task_ids
    assert c.reported.__code__ is not c.derived.__code__


def _iso(dt):
    return dt.isoformat()


@pytest.mark.parametrize("call_ago_h, span_ago_h, expected", [
    (0, 1, True),            # spans keep up
    (0, 5, True),            # within the window
    (0, 24 * 69, False),     # the live shape: calls today, spans 69 days ago
    (24 * 30, 24 * 30, True),  # an idle platform: nothing to trace
])
def test_agreement_is_relative_to_the_newest_call(call_ago_h, span_ago_h, expected):
    now = datetime.now(timezone.utc)
    got = claims._spans_keep_up_with_llm_calls(
        _iso(now - timedelta(hours=call_ago_h)), _iso(now - timedelta(hours=span_ago_h)))
    assert got is expected


def test_calls_with_no_span_ever_disagree():
    assert claims._spans_keep_up_with_llm_calls(_iso(datetime.now(timezone.utc)), "") is False


def _seed(db: Path, call_ts, span_ts, provider="ollama"):
    conn = sqlite3.connect(str(db))
    if call_ts:
        conn.execute(
            "INSERT INTO ai_telemetry (model_id, provider, prompt_hash, created_at) VALUES (?,?,?,?)",
            ("m", provider, "h", call_ts))
    if span_ts:
        conn.execute(
            "INSERT INTO otel_spans (id, trace_id, name, start_time) VALUES (?,?,?,?)",
            ("s1", "t1", "gen_ai.invoke", span_ts))
    conn.commit()
    conn.close()


@pytest.fixture
def claim_db(span_db, monkeypatch):
    from tools.db.storage import get_connection

    monkeypatch.setattr(claims, "_conn", lambda: get_connection(str(span_db)))
    return span_db


def test_the_claim_disagrees_on_the_live_shape(claim_db):
    now = datetime.now(timezone.utc)
    # mixed TEXT forms, as on the live board
    _seed(claim_db, (now - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S.%f+00"),
          (now - timedelta(days=69)).isoformat())
    assert verify(_claim()).verdict == DISAGREES


def test_the_claim_agrees_when_spans_keep_up(claim_db):
    now = datetime.now(timezone.utc)
    _seed(claim_db, (now - timedelta(minutes=5)).isoformat(), now.isoformat())
    assert verify(_claim()).verdict == AGREES


def test_no_router_call_is_unmeasurable_not_agreement(claim_db):
    _seed(claim_db, datetime.now(timezone.utc).isoformat(), None, provider="probe")
    assert verify(_claim()).verdict == UNMEASURABLE
