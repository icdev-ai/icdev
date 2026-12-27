# CUI // SP-CTI
"""Per-step scores on spans — so a run's breakdown can say WHICH step was weak (aia-trc-02).

Scoring the final answer hides which part broke. ``attribution.attribute`` (aia-trc-01)
already reads two named span attributes, ``icdev.retrieval.result_count`` and
``icdev.grounding_score``, and until now nothing wrote either. This module is the
writer side, kept to the points where each value already exists:

``retrieval_step``
    A context manager around one RAG retrieval (``RAGRetriever.search``). It opens a
    ``rag.retrieve`` span carrying the run's correlation id and, once the pipeline
    returns, the number of results — so an EMPTY retrieval is a recorded zero, not an
    absence. A retrieval that raises is marked ERROR and the exception propagates.

``record_grounding_score``
    Called where a generation step's citation-attribution score has just been
    computed (cortex summarize, docmod redline). The router's ``gen_ai.invoke`` span
    for that generation has already ENDED by then, and an ended span is immutable
    (``otel_spans`` is append-only), so the score lands on:

    * the active span, when it is itself a generation span (a caller that opened a
      ``gen_ai.*`` span around generate-then-ground); otherwise
    * a ``gen_ai.grounding`` child span of whatever is active, opened for the score
      alone. It is named ``gen_ai.*`` so attribution reads it as the LLM step it
      grades, never as a tool.

``STEP_PREFIX``
    Per-turn agent metrics (``tools/ace/evaluator.py::turn_span_attributes``) are set
    on each ``agent.turn`` span under ``icdev.step.*``; attribution lifts every such
    attribute into the step's ``scores``.

Rules, the same as ``agent_trace``: nothing here raises into the caller, and when
tracing is off (the proxy delegates to ``NullTracer``) nothing is written at all —
not even a no-op span is opened.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

from tools.logging.icdev_logger import get_logger

logger = get_logger(__name__)

#: The attributes attribution reads first (see attribution.GROUNDING_ATTRS /
#: RESULT_COUNT_ATTRS). One name each, shared by writer and reader.
GROUNDING_ATTR = "icdev.grounding_score"
RESULT_COUNT_ATTR = "icdev.retrieval.result_count"
#: Prefix for per-turn agent metrics on an ``agent.turn`` span.
STEP_PREFIX = "icdev.step."

RETRIEVAL_SPAN = "rag.retrieve"
GROUNDING_SPAN = "gen_ai.grounding"


def _active_tracer() -> Optional[Any]:
    """The real tracer backend, or None when tracing is off or unavailable."""
    try:
        from tools.observability import get_tracer
        from tools.observability.tracer import NullTracer

        proxy = get_tracer()
        actual = getattr(proxy, "actual", proxy)
        if actual is None or isinstance(actual, NullTracer):
            return None
        return proxy
    except Exception as exc:  # noqa: BLE001
        logger.debug("step_scores: tracer unavailable: %s", exc)
        return None


def _base_attributes(**extra: Any) -> Dict[str, Any]:
    attrs: Dict[str, Any] = {}
    try:
        from tools.observability.agent_trace import CORRELATION_ATTR, current_correlation_id

        cid = current_correlation_id()
        if cid:
            attrs[CORRELATION_ATTR] = cid
    except Exception:  # noqa: BLE001
        pass
    for key, value in extra.items():
        if value is not None and value != "":
            attrs[key] = value
    return attrs


class _Step:
    """The handle ``retrieval_step`` yields. Every method is a safe no-op without a span."""

    __slots__ = ("_span",)

    def __init__(self, span: Any = None) -> None:
        self._span = span

    def set(self, key: str, value: Any) -> None:
        if self._span is None or value is None:
            return
        try:
            self._span.set_attribute(key, value)
        except Exception as exc:  # noqa: BLE001
            logger.debug("step_scores: attribute %s not set: %s", key, exc)

    def result_count(self, count: int) -> None:
        try:
            self.set(RESULT_COUNT_ATTR, int(count))
        except (TypeError, ValueError):
            pass


@contextmanager
def retrieval_step(*, surface: Optional[str] = None, project_id: str = "",
                   top_k: Optional[int] = None) -> Iterator[_Step]:
    """Span one retrieval. Yields a handle; call ``result_count(n)`` before leaving.

    The body's exceptions propagate unchanged (after the span is marked ERROR); the
    tracer's own failures never do.
    """
    span = None
    tracer = _active_tracer()
    if tracer is not None:
        try:
            span = tracer.start_span(RETRIEVAL_SPAN, kind="INTERNAL", attributes=_base_attributes(**{
                "gen_ai.operation.name": "retrieval",
                "icdev.retrieval.surface": surface,
                "icdev.project_id": project_id or None,
                "icdev.retrieval.top_k": top_k,
            }))
        except Exception as exc:  # noqa: BLE001
            logger.debug("step_scores: retrieval span not started: %s", exc)
            span = None
    step = _Step(span)
    try:
        yield step
    except Exception as exc:
        if span is not None:
            try:
                span.set_status("ERROR", f"{type(exc).__name__}: {exc}"[:500])
            except Exception:  # noqa: BLE001
                pass
        raise
    finally:
        if span is not None:
            try:
                if getattr(span, "_raw_status_code", lambda: "OK")() == "UNSET":
                    span.set_status("OK")
                span.end()
            except Exception as exc:  # noqa: BLE001
                logger.debug("step_scores: retrieval span not ended: %s", exc)


def record_grounding_score(score: Any, *, llm_function: str = "", surface: str = "") -> bool:
    """Attach a generation step's grounding score to its span. Never raises.

    Returns True when the score was written to a span, False when tracing is off or
    the score is not a number (a missing score is not a zero score).
    """
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        return False
    tracer = _active_tracer()
    if tracer is None:
        return False
    value = round(float(score), 4)
    try:
        active = tracer.get_active_span()
        name = str(getattr(active, "name", "") or "") if active is not None else ""
        if active is not None and name.startswith("gen_ai.") and name != GROUNDING_SPAN:
            active.set_attribute(GROUNDING_ATTR, value)
            if surface:
                active.set_attribute("icdev.grounding.surface", surface)
            return True
        span = tracer.start_span(GROUNDING_SPAN, kind="INTERNAL", attributes=_base_attributes(**{
            "gen_ai.operation.name": "grounding",
            "icdev.llm_function": llm_function,
            "icdev.grounding.surface": surface,
            GROUNDING_ATTR: value,
        }))
        span.set_status("OK")
        span.end()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.debug("step_scores: grounding score not recorded: %s", exc)
        return False
