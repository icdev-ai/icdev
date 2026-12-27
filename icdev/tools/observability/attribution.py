# CUI // SP-CTI
"""Name the step that broke — component-level attribution for one agent run (aia-trc-01).

Agentic systems fail in ways that only show up when components interact, and a
score on the final answer hides which part broke. ICDEV already RECORDS the
parts of a run under one correlation id:

  * ``otel_spans``          — ``agent.turn`` spans (``agent_trace.TurnTracer``) and
                              ``gen_ai.invoke`` spans (the router; a failed model
                              carries a ``provider_fallback`` event naming it);
  * ``runtime_invocations`` — one row per tool / agent / persona / role call
                              (``invocation_recorder.record``);
  * ``ai_telemetry``        — one row per SERVED LLM call, with the fallback index
                              it was served at (aia-rec-01);
  * ``agent_subtasks``      — one row per team-orchestrator subtask, joined on the
                              ``correlation_id`` column aia-trc-03 added.

Nothing read them together. :func:`attribute` does: it merges the four into one
ordered timeline and names the FIRST failing or anomalous step, its kind
(``agent`` / ``tool`` / ``llm_call`` / ``retrieval``) and why.

What counts as a failure or anomaly — every rule reads a recorded value, never a
guess:

  * an explicit error: span ``status_code = ERROR``, an ``exception`` span event,
    or an invocation ``status = error``;
  * a tool result that is a schema/validation failure — the invocation errored
    with a validation-shaped exception, or (replay on) its recorded result is a
    JSON error object about a schema / validation;
  * an empty retrieval — a retrieval step that reported zero results;
  * an LLM call that fell back past index 0, or exhausted its chain;
  * low grounding, when a grounding score is attached to a span.

``verdict`` is ``no_trace`` when nothing at all was recorded for the id. That is
reported as such and never as "no failure": an absent record is not a clean run.

One run id (aia-trc-03): ``agent_trace.correlation_scope`` is the single source.
``tools.resilience.correlation`` reads and writes through to it, the MCP
``tools/call`` door and ``team_orchestrator.execute_workflow`` open a scope when
none is set, and the A2A server binds the caller's id before a skill runs — so a
multi-agent workflow's subtasks, its remote agents' spans and its LLM calls all
land under the id passed here.

Read-only. Every source is read independently; a source that cannot be read is
reported under ``sources`` as ``unavailable`` rather than silently counted as zero.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from tools.logging.icdev_logger import get_logger

logger = get_logger(__name__)

KIND_AGENT = "agent"
KIND_TOOL = "tool"
KIND_LLM = "llm_call"
KIND_RETRIEVAL = "retrieval"
KINDS = (KIND_AGENT, KIND_TOOL, KIND_LLM, KIND_RETRIEVAL)

VERDICT_NO_TRACE = "no_trace"
VERDICT_CLEAN = "no_failure_found"

#: A grounding score strictly below this on a span is an anomaly.
GROUNDING_FLOOR = 0.5
#: Span attributes read as a grounding score, first present wins.
GROUNDING_ATTRS = ("icdev.grounding_score", "gen_ai.grounding.score", "grounding_score")
#: Span attributes read as a retrieval's result count, first present wins.
RESULT_COUNT_ATTRS = ("icdev.retrieval.result_count", "retrieval.result_count",
                      "db.response.returned_rows")
#: Keys of a JSON tool result that hold the retrieved items.
_RESULT_LIST_KEYS = ("results", "documents", "hits", "chunks", "matches", "items")
_RESULT_COUNT_KEYS = ("count", "total", "result_count")

#: Exception class names that mean "the input or output did not match its schema".
VALIDATION_ERROR_CLASSES = frozenset({
    "ValidationError", "SchemaError", "JSONDecodeError", "SchemaValidationError",
    "OutputSchemaError", "ValidationFailed",
})
_VALIDATION_TEXT = re.compile(r"schema|validat|invalid", re.IGNORECASE)
_RETRIEVAL_NAME = re.compile(
    r"retriev|search|vector|knowledge|(?:^|[._\-\s])rag(?:$|[._\-\s])", re.IGNORECASE)

#: How long after a gen_ai.invoke span ends its ai_telemetry row may be logged
#: and still be taken as the record of THAT call.
_MERGE_WINDOW = timedelta(seconds=5)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _parse_ts(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def _json(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _empty_result(result: Any) -> bool:
    """True only when a parsed result positively reports zero items."""
    if isinstance(result, list):
        return len(result) == 0
    if not isinstance(result, dict):
        return False
    for key in _RESULT_LIST_KEYS:
        if key in result and isinstance(result[key], list):
            return len(result[key]) == 0
    for key in _RESULT_COUNT_KEYS:
        if key in result and isinstance(result[key], (int, float)) and not isinstance(result[key], bool):
            return result[key] == 0
    return False


def _validation_error_in(result: Any) -> Optional[str]:
    """The error text of a JSON result that is a schema/validation failure."""
    if not isinstance(result, dict):
        return None
    for key in ("error", "errors", "validation_error"):
        text = result.get(key)
        if text and _VALIDATION_TEXT.search(json.dumps(text, default=str)):
            return json.dumps(text, default=str)[:300]
    return None


def _span_kind(name: str, attrs: Dict[str, Any]) -> str:
    if name.startswith("gen_ai."):
        return KIND_LLM
    op = str(attrs.get("gen_ai.operation.name") or "")
    if op in ("retrieval", "search") or _RETRIEVAL_NAME.search(name):
        return KIND_RETRIEVAL
    if name.startswith("agent."):
        return KIND_AGENT
    return KIND_TOOL


def _invocation_kind(row: Dict[str, Any]) -> str:
    """Map a runtime_invocations row to a step kind.

    ``surface = agent`` has two writers: ``agent_runtime/dispatch.py`` records each
    SAG TOOL call under it and always passes the tool input as ``arg_keys`` (so the
    column holds at least ``[]``), while ``agent_executor`` and the kanban runner
    record whole AGENT runs and pass no ``arg_keys`` (NULL). That recorded
    difference is the discriminator; a name is never guessed from.
    """
    surface = row.get("surface") or ""
    name = row.get("name") or ""
    if surface in ("persona", "role"):
        return KIND_AGENT
    if surface == "agent" and row.get("arg_keys") is None:
        return KIND_AGENT
    if _RETRIEVAL_NAME.search(name):
        return KIND_RETRIEVAL
    return KIND_TOOL


# ---------------------------------------------------------------------------
# Readers — each returns (steps, source_status)
# ---------------------------------------------------------------------------
def _read_spans(correlation_id: str, conn: Any) -> tuple:
    from tools.observability.agent_trace import spans_for_correlation

    try:
        spans = spans_for_correlation(correlation_id, limit=2000, conn=conn)
    except Exception as exc:  # noqa: BLE001
        return [], f"unavailable: {exc}"
    steps = []
    for span in spans:
        attrs = span.get("attributes") or {}
        name = span.get("name") or ""
        started = _parse_ts(span.get("start_time"))
        model = attrs.get("gen_ai.request.model")
        steps.append({
            "kind": _span_kind(name, attrs),
            "name": f"{name} {model}" if model else name,
            "status": str(span.get("status_code") or "UNSET").lower(),
            "_started": started,
            "_ended": _parse_ts(span.get("end_time")),
            "duration_ms": span.get("duration_ms"),
            "ref": f"otel_spans:{span.get('id')}",
            "_src": "span",
            "_span_name": name,
            "_attrs": attrs,
            "_events": span.get("events") or [],
            "_message": span.get("status_message") or "",
        })
    return steps, len(steps)


def _query(conn: Any, sql: str, params: tuple) -> List[Dict[str, Any]]:
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except Exception:
        # A failed statement aborts the transaction on PostgreSQL; roll back so the
        # next source can still be read on the same connection.
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise


def _read_invocations(correlation_id: str, conn: Any) -> tuple:
    try:
        rows = _query(conn, "SELECT * FROM runtime_invocations WHERE correlation_id = %s "
                            "ORDER BY started_at ASC", (correlation_id,))
    except Exception as exc:  # noqa: BLE001
        return [], f"unavailable: {exc}"
    steps = []
    for row in rows:
        steps.append({
            "kind": _invocation_kind(row),
            "name": row.get("name") or "",
            "status": str(row.get("status") or "").lower(),
            "_started": _parse_ts(row.get("started_at")),
            "duration_ms": row.get("duration_ms"),
            "ref": f"runtime_invocations:{row.get('id')}",
            "_src": "invocation",
            "_row": row,
        })
    return steps, len(steps)


def _read_telemetry(correlation_id: str, conn: Any) -> tuple:
    try:
        rows = _query(conn, "SELECT id, model_id, provider, function, latency_ms, requested_model, "
                            "logical_model, fallback_index, logged_at FROM ai_telemetry "
                            "WHERE correlation_id = %s ORDER BY logged_at ASC", (correlation_id,))
    except Exception as exc:  # noqa: BLE001
        return [], f"unavailable: {exc}"
    steps = []
    for row in rows:
        logged = _parse_ts(row.get("logged_at"))
        latency = int(row.get("latency_ms") or 0)
        # The row is written AFTER the call returns; its start is logged - latency.
        started = logged - timedelta(milliseconds=latency) if logged else None
        steps.append({
            "kind": KIND_LLM,
            "name": f"{row.get('function') or 'llm'} {row.get('model_id') or ''}".strip(),
            "status": "ok",
            "_started": started,
            "_logged": logged,
            "duration_ms": latency,
            "ref": f"ai_telemetry:{row.get('id')}",
            "_src": "telemetry",
            "_row": row,
        })
    return steps, len(steps)


def _read_subtasks(correlation_id: str, conn: Any) -> tuple:
    """Team-orchestrator subtasks of the run (aia-trc-03), one ``agent`` step each.

    A subtask row is persisted when the workflow starts and updated when it ends,
    so ``created_at`` is when it was queued; that is the ordering key.
    """
    try:
        rows = _query(conn, "SELECT id, workflow_id, agent_id, skill_id, status, error_message, "
                            "duration_ms, created_at FROM agent_subtasks "
                            "WHERE correlation_id = %s ORDER BY created_at ASC", (correlation_id,))
    except Exception as exc:  # noqa: BLE001
        return [], f"unavailable: {exc}"
    steps = []
    for row in rows:
        steps.append({
            "kind": KIND_AGENT,
            "name": f"subtask {row.get('agent_id') or ''}:{row.get('skill_id') or ''}",
            "status": str(row.get("status") or "").lower(),
            "_started": _parse_ts(row.get("created_at")),
            "duration_ms": row.get("duration_ms"),
            "ref": f"agent_subtasks:{row.get('id')}",
            "_src": "subtask",
            "_row": row,
        })
    return steps, len(steps)


def _merge_telemetry(span_steps: List[Dict], tel_steps: List[Dict]) -> List[Dict]:
    """Fold each ai_telemetry row into the OK gen_ai.invoke span of the same call.

    The router writes BOTH for one served call (the span when tracing is on, the
    row always). Listing both would read as two calls. A row is folded only into
    an OK span for the same requested model whose end it was logged within
    ``_MERGE_WINDOW`` of; anything else stays a step of its own.
    """
    leftovers = []
    used = set()
    for tel in tel_steps:
        row = tel["_row"]
        wanted = {row.get("requested_model"), row.get("model_id")} - {None, ""}
        match = None
        for i, span in enumerate(span_steps):
            if i in used or span["_span_name"] != "gen_ai.invoke" or span["status"] != "ok":
                continue
            if span["_attrs"].get("gen_ai.request.model") not in wanted:
                continue
            start, end, logged = span["_started"], span["_ended"] or span["_started"], tel["_logged"]
            if start and logged and start <= logged <= end + _MERGE_WINDOW:
                match = i
                break
        if match is None:
            leftovers.append(tel)
            continue
        used.add(match)
        span_steps[match]["ref"] += f"+{tel['ref']}"
        span_steps[match]["_telemetry"] = row
    return leftovers


# ---------------------------------------------------------------------------
# Judging one step
# ---------------------------------------------------------------------------
def _fallback_reason(row: Dict[str, Any]) -> Optional[str]:
    idx = row.get("fallback_index")
    if isinstance(idx, int) and idx > 0:
        return (f"served at fallback index {idx} (logical model {row.get('logical_model')!r}, "
                f"requested {row.get('requested_model')!r}) — every earlier chain entry was "
                "skipped or failed")
    return None


def _judge(step: Dict[str, Any], later: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Why *step* is the failure, or None when it is not anomalous."""
    src = step["_src"]
    if src == "span":
        attrs, events = step["_attrs"], step["_events"]
        fallback = next((e for e in events if isinstance(e, dict)
                         and e.get("name") == "provider_fallback"), None)
        if fallback is not None:
            ev = fallback.get("attributes") or {}
            function = attrs.get("icdev.llm_function")
            recovered = any(s["_src"] == "span" and s["_span_name"] == "gen_ai.invoke"
                            and s["status"] == "ok"
                            and s["_attrs"].get("icdev.llm_function") == function
                            for s in later)
            what = "fell back past it" if recovered else "exhausted its fallback chain"
            return {"reason": f"model {ev.get('failed_model')!r} ({ev.get('failed_provider')}) "
                              f"failed: {ev.get('error') or step['_message']}; the call {what}",
                    "rule": "llm_fallback" if recovered else "llm_chain_exhausted"}
        exc_event = next((e for e in events if isinstance(e, dict)
                          and e.get("name") == "exception"), None)
        if step["status"] == "error" or exc_event is not None:
            detail = step["_message"]
            if exc_event is not None:
                ev = exc_event.get("attributes") or {}
                detail = detail or f"{ev.get('exception.type', '')}: {ev.get('exception.message', '')}"
            return {"reason": f"span status ERROR: {detail}".rstrip(": "), "rule": "error_status"}
        if step["kind"] == KIND_RETRIEVAL:
            for key in RESULT_COUNT_ATTRS:
                if key in attrs:
                    if attrs[key] == 0:
                        return {"reason": f"retrieval returned zero results ({key}=0)",
                                "rule": "empty_retrieval"}
                    break
        for key in GROUNDING_ATTRS:
            score = attrs.get(key)
            if isinstance(score, (int, float)) and not isinstance(score, bool):
                if score < GROUNDING_FLOOR:
                    return {"reason": f"grounding score {score} below {GROUNDING_FLOOR} ({key})",
                            "rule": "low_grounding"}
                break
        tel = step.get("_telemetry")
        if tel:
            reason = _fallback_reason(tel)
            if reason:
                return {"reason": reason, "rule": "llm_fallback"}
        return None

    row = step["_row"]
    if src == "subtask":
        if step["status"] in ("failed", "blocked"):
            return {"reason": f"subtask {step['status']}: {row.get('error_message') or ''}".rstrip(": "),
                    "rule": "error_status"}
        return None
    if src == "telemetry":
        reason = _fallback_reason(row)
        return {"reason": reason, "rule": "llm_fallback"} if reason else None

    # invocation
    result = _json(row.get("result_preview"))
    if step["status"] == "error":
        cls = row.get("error_class") or ""
        msg = row.get("error_message") or ""
        if cls in VALIDATION_ERROR_CLASSES or _VALIDATION_TEXT.search(msg):
            return {"reason": f"schema/validation failure: {cls}: {msg}".rstrip(": "),
                    "rule": "validation_failure"}
        return {"reason": f"error: {cls}: {msg}".rstrip(": "), "rule": "error_status"}
    validation = _validation_error_in(result)
    if validation:
        return {"reason": f"result is a schema/validation failure: {validation}",
                "rule": "validation_failure"}
    if step["kind"] == KIND_RETRIEVAL and _empty_result(result):
        return {"reason": "retrieval returned zero results", "rule": "empty_retrieval"}
    return None


# ---------------------------------------------------------------------------
# Step scores (aia-trc-02)
# ---------------------------------------------------------------------------
#: Span-attribute prefix the per-turn agent metrics are written under
#: (``tools/ace/evaluator.py::turn_span_attributes``).
STEP_SCORE_PREFIX = "icdev.step."


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _step_scores(step: Dict[str, Any]) -> Dict[str, Any]:
    """The recorded per-step scores of *step*. Only what was recorded — never a default.

    ``grounding`` / ``retrieval_count`` come from the same attribute lists the judge
    reads; every ``icdev.step.<name>`` attribute becomes ``<name>``; a tool or
    retrieval invocation carries ``tool_error``; an LLM call carries the fallback
    index it was served at.
    """
    scores: Dict[str, Any] = {}
    src = step["_src"]
    if src == "span":
        attrs = step["_attrs"]
        for key in GROUNDING_ATTRS:
            if _number(attrs.get(key)) is not None:
                scores["grounding"] = attrs[key]
                break
        for key in RESULT_COUNT_ATTRS:
            if _number(attrs.get(key)) is not None:
                scores["retrieval_count"] = attrs[key]
                break
        for key, value in attrs.items():
            if isinstance(key, str) and key.startswith(STEP_SCORE_PREFIX):
                scores[key[len(STEP_SCORE_PREFIX):]] = value
        tel = step.get("_telemetry")
        if tel and isinstance(tel.get("fallback_index"), int):
            scores["fallback_index"] = tel["fallback_index"]
    elif src == "invocation":
        if step["kind"] in (KIND_TOOL, KIND_RETRIEVAL):
            scores["tool_error"] = step["status"] == "error"
    elif src == "telemetry":
        if isinstance(step["_row"].get("fallback_index"), int):
            scores["fallback_index"] = step["_row"]["fallback_index"]
    return scores


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def attribute(correlation_id: str, db_path: Any = None, conn: Any = None) -> Dict[str, Any]:
    """One ordered timeline for *correlation_id*, and the first step that broke.

    Args:
        correlation_id: the run id shared by its spans, invocations and LLM calls.
        db_path: SQLite file to read (ignored under PostgreSQL). Default: the
            ambient ``get_connection()`` target.
        conn: an open connection to read through instead; the caller owns it.

    Returns:
        ``{correlation_id, steps, first_failure, verdict, sources}`` where verdict is
        ``failed_at_<kind>`` / ``no_failure_found`` / ``no_trace``. Each step carries
        ``scores`` (aia-trc-02): the per-step scores recorded for it — grounding,
        retrieval_count, tool_error, fallback_index and the turn's ``icdev.step.*``
        metrics — and ``{}`` when none were recorded.
    """
    result: Dict[str, Any] = {"correlation_id": correlation_id, "steps": [],
                              "first_failure": None, "verdict": VERDICT_NO_TRACE,
                              "sources": {}}
    if not correlation_id:
        return result

    own = conn is None
    if own:
        try:
            from tools.db.storage import get_connection

            conn = get_connection(db_path=str(db_path)) if db_path else get_connection()
        except Exception as exc:  # noqa: BLE001
            result["sources"] = {"database": f"unavailable: {exc}"}
            return result
        # rls-bypass: otel_spans, runtime_invocations, ai_telemetry and agent_subtasks are
        # platform-wide telemetry with no tenant_id column; an injected tenant
        # predicate makes every read fail and the failure would read as no_trace.
        try:
            conn.set_security_context(None)  # rls-bypass: telemetry tables have no tenant_id
        except AttributeError:
            pass
    try:
        span_steps, result["sources"]["otel_spans"] = _read_spans(correlation_id, conn)
        inv_steps, result["sources"]["runtime_invocations"] = _read_invocations(correlation_id, conn)
        tel_steps, result["sources"]["ai_telemetry"] = _read_telemetry(correlation_id, conn)
        sub_steps, result["sources"]["agent_subtasks"] = _read_subtasks(correlation_id, conn)
    finally:
        if own:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    tel_steps = _merge_telemetry(span_steps, tel_steps)
    far_future = datetime.max.replace(tzinfo=timezone.utc)
    # sorted() is stable: equal timestamps keep source order
    # (subtasks, spans, invocations, telemetry) — a subtask is queued before it runs.
    steps = sorted(sub_steps + span_steps + inv_steps + tel_steps,
                   key=lambda s: s["_started"] or far_future)
    if not steps:
        return result

    first = None
    for i, step in enumerate(steps):
        verdict = _judge(step, steps[i + 1:])
        if verdict:
            first = (i, verdict)
            break

    public = []
    for seq, step in enumerate(steps, start=1):
        public.append({"seq": seq, "kind": step["kind"], "name": step["name"],
                       "status": step["status"], "started_at": _iso(step["_started"]),
                       "duration_ms": step["duration_ms"], "ref": step["ref"],
                       "scores": _step_scores(step)})
    result["steps"] = public
    if first is None:
        result["verdict"] = VERDICT_CLEAN
    else:
        i, verdict = first
        result["first_failure"] = {**public[i], **verdict}
        result["verdict"] = f"failed_at_{public[i]['kind']}"
    return result


def _format(report: Dict[str, Any]) -> str:
    lines = [f"correlation {report['correlation_id']}: {report['verdict']}"]
    failing = (report.get("first_failure") or {}).get("seq")
    for s in report["steps"]:
        mark = ">>" if s["seq"] == failing else "  "
        lines.append(f"{mark} {s['seq']:>3}  {s['kind']:<9} {s['status']:<7} "
                     f"{s['duration_ms'] if s['duration_ms'] is not None else '-':>7}ms  {s['name']}")
    if report.get("first_failure"):
        lines.append(f"first failure: step {failing} — {report['first_failure']['reason']}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Name the first failing step of one agent run.")
    parser.add_argument("--correlation-id", required=True)
    parser.add_argument("--db-path", default=None, help="SQLite file (ignored under PostgreSQL)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = attribute(args.correlation_id, db_path=args.db_path)
    print(json.dumps(report, indent=2, default=str) if args.json else _format(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
