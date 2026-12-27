#!/usr/bin/env python3

from tools.logging.icdev_logger import get_logger
# CUI // SP-CTI
"""ICDEV™ Resilience — Correlation ID Middleware.

D149: Request-scoped correlation IDs propagated through Flask middleware,
A2A JSON-RPC metadata, and audit trail session_id.

Usage:
    from tools.resilience.correlation import register_correlation_middleware
    register_correlation_middleware(app)

    # Get current correlation ID anywhere in request context:
    from tools.resilience.correlation import get_correlation_id
    cid = get_correlation_id()

aia-trc-03 — ONE run id. This module and
``tools.observability.agent_trace.correlation_scope`` used to hold two
unrelated ids: the agent loop stamped spans, ``runtime_invocations`` and
``ai_telemetry`` with the scope's id while the A2A client propagated this
module's thread-local. ``agent_trace``'s contextvar is now the single source:
``get_correlation_id`` reads it FIRST, and ``set_correlation_id`` /
``clear_correlation_id`` / the Flask middleware write through to it. So an id
that arrives on an ``X-Correlation-ID`` header or in A2A metadata is the id the
spans and telemetry written while serving that request carry, and an id opened
by an agent run is the id the A2A client sends onward.
"""

import logging
import threading
import uuid
from typing import Optional

logger = get_logger("icdev.resilience.correlation")

# Header name for propagation
CORRELATION_HEADER = "X-Correlation-ID"

# Thread-local storage for non-Flask contexts (background threads, CLI tools)
_thread_local = threading.local()


def generate_correlation_id() -> str:
    """Generate a 12-character correlation ID (UUID prefix)."""
    return uuid.uuid4().hex[:12]


def _scope_id() -> str:
    """The ambient ``agent_trace`` run id, or "" (aia-trc-03). Never raises."""
    try:
        from tools.observability.agent_trace import current_correlation_id

        return current_correlation_id() or ""
    except Exception:  # noqa: BLE001 — observability is optional here
        return ""


def _bind_scope(correlation_id: str) -> None:
    """Write *correlation_id* through to ``agent_trace`` ("" clears). Never raises."""
    try:
        from tools.observability.agent_trace import bind_correlation_id

        bind_correlation_id(correlation_id or "")
    except Exception:  # noqa: BLE001
        pass


def get_correlation_id() -> Optional[str]:
    """Get the current correlation ID.

    Checks (in order):
    1. The ambient ``agent_trace.correlation_scope`` id (aia-trc-03: the source)
    2. Flask request context (g.correlation_id)
    3. Thread-local storage
    4. Returns None if no correlation context exists
    """
    cid = _scope_id()
    if cid:
        return cid
    # Try Flask g context first
    try:
        from flask import g

        cid = getattr(g, "correlation_id", None)
        if cid:
            return cid
    except (ImportError, RuntimeError):
        pass  # Not in Flask context

    # Fall back to thread-local
    return getattr(_thread_local, "correlation_id", None)


def set_correlation_id(correlation_id: str):
    """Set the correlation ID in thread-local storage.

    Use this for non-Flask contexts (background threads, CLI tools).
    """
    _thread_local.correlation_id = correlation_id
    _bind_scope(correlation_id)


def clear_correlation_id():
    """Clear the thread-local correlation ID."""
    _thread_local.correlation_id = None
    _bind_scope("")


def register_correlation_middleware(app):
    """Register correlation ID middleware on a Flask app.

    Generates or extracts a correlation ID for each request and adds it
    to the response headers. Must be registered BEFORE auth middleware
    so that all downstream middleware and route handlers have access.
    """
    from flask import g, request

    @app.before_request
    def _inject_correlation_id():
        # Check for incoming correlation ID (from A2A agent calls)
        cid = request.headers.get(CORRELATION_HEADER)
        if not cid:
            cid = generate_correlation_id()
        g.correlation_id = cid
        # Also set thread-local for libraries that don't have Flask context
        _thread_local.correlation_id = cid
        # aia-trc-03: and the run id spans / telemetry / invocations read.
        _bind_scope(cid)

        # D281: Extract or generate W3C traceparent alongside correlation ID
        try:
            from tools.observability.trace_context import (
                parse_traceparent,
                set_current_context,
                context_from_correlation_id,
            )

            tp_header = request.headers.get("traceparent")
            if tp_header:
                ctx = parse_traceparent(tp_header)
                if ctx:
                    set_current_context(ctx)
                    g.traceparent = tp_header
                else:
                    # Invalid traceparent — generate from correlation ID
                    ctx = context_from_correlation_id(cid)
                    set_current_context(ctx)
                    g.traceparent = ctx.to_traceparent()
            else:
                # No traceparent — generate from correlation ID
                ctx = context_from_correlation_id(cid)
                set_current_context(ctx)
                g.traceparent = ctx.to_traceparent()
        except ImportError:
            pass

    @app.after_request
    def _add_correlation_header(response):
        cid = getattr(g, "correlation_id", None)
        if cid:
            response.headers[CORRELATION_HEADER] = cid
        # D281: Add traceparent to response
        tp = getattr(g, "traceparent", None)
        if tp:
            response.headers["traceparent"] = tp
        return response

    @app.teardown_request
    def _clear_correlation(exc=None):
        _thread_local.correlation_id = None
        _bind_scope("")
        # D281: Clear trace context
        try:
            from tools.observability.trace_context import clear_current_context

            clear_current_context()
        except ImportError:
            pass


class CorrelationLogFilter(logging.Filter):
    """Logging filter that injects correlation_id into log records.

    Usage:
        handler = logging.StreamHandler()
        handler.addFilter(CorrelationLogFilter())
        formatter = logging.Formatter(
            "%(asctime)s [%(correlation_id)s] %(name)s: %(message)s"
        )
        handler.setFormatter(formatter)
    """

    def filter(self, record):
        record.correlation_id = get_correlation_id() or "-"
        return True
