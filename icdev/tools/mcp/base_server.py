#!/usr/bin/env python3

from tools.logging.icdev_logger import get_logger
# CUI // SP-CTI
"""Base MCP (Model Context Protocol) server implementing JSON-RPC 2.0 over stdio.

Uses Content-Length framing (LSP-style):
    Content-Length: N\r\n\r\n{json_payload}

Reads requests from stdin, dispatches to registered handlers, writes responses to stdout.
Notifications (methods starting with "notifications/") receive no response.

No per-tool RBAC here, on purpose (exa-policy-05):
    A stdio transport has no principal.  Nothing in this class -- and nothing
    in the framing above it -- carries caller identity, so a role would have
    to come from the caller's own request, which makes it an assertion rather
    than an authentication.  Per-tool authorization is therefore enforced only
    on tools/saas/mcp_http.py, the MCP surface whose gateway middleware has
    already authenticated the principal.  The controls that do bound stdio are
    listed in tools/mcp/unified_server.py's docstring.
"""

import json
import logging
import sys
import traceback
from typing import Any, Callable, Dict, List, Optional

from tools.mcp import dispatch_audit

# Configure logging to stderr so it does not interfere with the JSON-RPC stdio transport.
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = get_logger("mcp.base")

PROTOCOL_VERSION = "2025-11-25"


def _current_run_id() -> str:
    """The ambient ``agent_trace`` run id, or "" (aia-trc-03). Never raises."""
    try:
        from tools.observability.agent_trace import current_correlation_id

        return current_correlation_id() or ""
    except Exception:  # noqa: BLE001
        return ""


class MCPServer:
    """Base MCP server with JSON-RPC 2.0 dispatch over stdio with Content-Length framing."""

    def __init__(self, name: str = "icdev-mcp", version: str = "1.0.0"):
        self.name = name
        self.version = version

        # Registered tools: name -> {description, input_schema, handler}
        self._tools: Dict[str, dict] = {}

        # Registered resources: uri -> {name, description, mime_type, handler}
        self._resources: Dict[str, dict] = {}

        # Registered prompts: name -> {description, arguments, handler}
        self._prompts: Dict[str, dict] = {}

        # Whether the client has completed initialization handshake
        self._initialized = False

        # Distributed tracing activation (obx-trc-01, D290) so MCP tool-call
        # spans (see _handle_tools_call) actually record. Gated by
        # ICDEV_TRACING_ENABLED (default on) inside the helper; wrapped so
        # tracing never blocks server init. Span store routes to the primary
        # backend via tools.db.storage.
        try:
            from tools.observability import enable_tracing_if_enabled

            enable_tracing_if_enabled()
        except Exception as _exc:  # pragma: no cover - defensive
            logger.warning("Tracing activation skipped: %s", _exc)

    # ------------------------------------------------------------------
    # Registration helpers
    # ------------------------------------------------------------------

    def register_tool(
        self,
        name: str,
        description: str,
        input_schema: dict,
        handler: Callable[[dict], Any],
    ) -> None:
        """Register a tool that clients can invoke via tools/call.

        Args:
            name: Unique tool name (e.g. "project_create").
            description: Human-readable description of the tool.
            input_schema: JSON Schema object describing the tool's input parameters.
            handler: Callable that receives the arguments dict and returns a result.
        """
        self._tools[name] = {
            "description": description,
            "input_schema": input_schema,
            "handler": handler,
        }
        logger.info("Registered tool: %s", name)

    def register_resource(
        self,
        uri: str,
        name: str,
        description: str,
        handler: Callable[[str], Any],
        mime_type: str = "application/json",
    ) -> None:
        """Register a resource that clients can read via resources/read.

        Args:
            uri: Resource URI (e.g. "projects://list"). May contain {placeholders}.
            name: Human-readable resource name.
            description: Human-readable description.
            handler: Callable that receives the URI string and returns content.
            mime_type: MIME type of the resource content.
        """
        self._resources[uri] = {
            "name": name,
            "description": description,
            "mime_type": mime_type,
            "handler": handler,
        }
        logger.info("Registered resource: %s", uri)

    def register_prompt(
        self,
        name: str,
        description: str,
        arguments: List[dict],
        handler: Callable[[dict], Any],
    ) -> None:
        """Register a prompt template that clients can retrieve via prompts/get.

        Args:
            name: Unique prompt name.
            description: Human-readable description.
            arguments: List of argument descriptors, each with 'name', 'description', 'required'.
            handler: Callable that receives the arguments dict and returns prompt messages.
        """
        self._prompts[name] = {
            "description": description,
            "arguments": arguments,
            "handler": handler,
        }
        logger.info("Registered prompt: %s", name)

    # ------------------------------------------------------------------
    # JSON-RPC 2.0 transport (Content-Length framing)
    # ------------------------------------------------------------------

    def _read_message(self) -> Optional[dict]:
        """Read a single Content-Length-framed JSON-RPC message from stdin.

        Returns None on EOF.
        """
        # Read headers until we find Content-Length
        content_length = None
        while True:
            line = sys.stdin.buffer.readline()
            if not line:
                return None  # EOF
            line_str = line.decode("utf-8", errors="replace").strip()
            if line_str == "":
                # End of headers
                if content_length is not None:
                    break
                # Empty line without headers: try reading next line as raw JSON
                # (some clients send bare JSON lines without Content-Length)
                continue
            if line_str.lower().startswith("content-length:"):
                try:
                    content_length = int(line_str.split(":", 1)[1].strip())
                except ValueError:
                    logger.warning("Invalid Content-Length header: %s", line_str)
                    return None
            elif line_str.startswith("{"):
                # Bare JSON line (no Content-Length framing) - parse directly
                try:
                    return json.loads(line_str)
                except json.JSONDecodeError:
                    logger.warning("Malformed JSON line: %s", line_str[:200])
                    return None

        # Read exactly content_length bytes
        body = sys.stdin.buffer.read(content_length)
        if not body:
            return None
        try:
            return json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as exc:
            logger.error("JSON decode error: %s", exc)
            return None

    def _write_message(self, obj: dict) -> None:
        """Write a newline-delimited JSON message to stdout (MCP 2025 NDJSON transport)."""
        body = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
        sys.stdout.buffer.write((body + "\n").encode("utf-8"))
        sys.stdout.buffer.flush()

    # ------------------------------------------------------------------
    # JSON-RPC helpers
    # ------------------------------------------------------------------

    def _make_response(self, request_id: Any, result: Any) -> dict:
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _make_error(self, request_id: Any, code: int, message: str, data: Any = None) -> dict:
        err: Dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": err}

    # Standard JSON-RPC error codes
    PARSE_ERROR = -32700
    INVALID_REQUEST = -32600
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602
    INTERNAL_ERROR = -32603

    # ------------------------------------------------------------------
    # Method dispatch
    # ------------------------------------------------------------------

    def _dispatch(self, msg: dict) -> Optional[dict]:
        """Dispatch a JSON-RPC request/notification and return the response dict.

        Returns None for notifications (no id field).
        """
        method = msg.get("method", "")
        params = msg.get("params", {})
        request_id = msg.get("id")
        is_notification = "id" not in msg

        logger.debug("Dispatch: method=%s, id=%s", method, request_id)

        try:
            result = self._handle_method(method, params)
        except Exception as exc:
            logger.error("Error handling %s: %s\n%s", method, exc, traceback.format_exc())
            if is_notification:
                return None
            return self._make_error(request_id, self.INTERNAL_ERROR, str(exc), traceback.format_exc())

        if is_notification:
            return None

        return self._make_response(request_id, result)

    def _handle_method(self, method: str, params: dict) -> Any:
        """Route a method to its handler. Returns the result value."""

        # ----- MCP lifecycle -----
        if method == "initialize":
            return self._handle_initialize(params)

        if method == "notifications/initialized":
            self._initialized = True
            return None  # notification, no response needed

        # ----- Tools -----
        if method == "tools/list":
            return self._handle_tools_list(params)

        if method == "tools/call":
            return self._handle_tools_call(params)

        # ----- Resources -----
        if method == "resources/list":
            return self._handle_resources_list(params)

        if method == "resources/read":
            return self._handle_resources_read(params)

        # ----- Prompts -----
        if method == "prompts/list":
            return self._handle_prompts_list(params)

        if method == "prompts/get":
            return self._handle_prompts_get(params)

        # ----- Ping (keepalive) -----
        if method == "ping":
            return {}

        # ----- Unknown method -----
        raise _MethodNotFound(f"Unknown method: {method}")

    # ------------------------------------------------------------------
    # MCP handlers
    # ------------------------------------------------------------------

    def _handle_initialize(self, params: dict) -> dict:
        """Handle the initialize handshake. Return server info and capabilities."""
        capabilities: Dict[str, Any] = {}
        if self._tools:
            capabilities["tools"] = {"listChanged": False}
        if self._resources:
            capabilities["resources"] = {"subscribe": False, "listChanged": False}
        if self._prompts:
            capabilities["prompts"] = {"listChanged": False}

        # xrv-cost-05: say whether this server's dispatch audit is recording.
        # A client that cannot tell "switched off" from "on and recording
        # nothing" reads an empty audit table as a quiet fleet, which is the
        # exact misreading this writer exists to end.
        try:
            audit = dispatch_audit.audit_status()
        except Exception as exc:  # noqa: BLE001 - never break the handshake
            logger.warning("Dispatch audit status unavailable: %s", exc)
            audit = {"enabled": None, "reason": f"status unavailable: {exc}"}

        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": capabilities,
            "serverInfo": {
                "name": self.name,
                "version": self.version,
            },
            "icdev": {"dispatchAudit": audit},
        }

    def _handle_tools_list(self, params: dict) -> dict:
        """Return all registered tools with their input schemas."""
        tools_list = []
        for name, info in self._tools.items():
            tools_list.append(
                {
                    "name": name,
                    "description": info["description"],
                    "inputSchema": info["input_schema"],
                }
            )
        return {"tools": tools_list}

    def _audit_dispatch(
        self, tool_name: str, arguments: Any, decision: str, reason: str,
        detail: str = "",
    ) -> None:
        """The ONE server-side dispatch-audit call site (xrv-cost-05).

        Here and nowhere else: every MCP server in this tree subclasses this
        class and every ``tools/call`` funnels through
        :meth:`_handle_tools_call`, so one site covers all of them, while a
        per-server hook would be fifteen chances to forget one. Best-effort by
        construction -- ``record_tool_call`` never raises and never touches the
        result -- and the import is lazy so a server that never dispatches a
        tool never pays it. See ``tools/mcp/dispatch_audit.py``.
        """
        try:
            dispatch_audit.record_tool_call(
                self.name, tool_name, arguments,
                decision=decision, reason=reason, detail=detail,
            )
        except Exception as exc:  # noqa: BLE001 - an audit must never break a call
            logger.warning("Dispatch audit unavailable for %s: %s", tool_name, exc)

    def _handle_tools_call(self, params: dict) -> dict:
        """Dispatch a tool call inside ONE run id (aia-trc-03).

        A tool call made inside an agent run keeps that run's id; one made
        outside any run (a Claude Code / IDE client calling the gateway) gets a
        fresh id of its own. Either way the ``mcp.tool_call`` span, the
        ``runtime_invocations`` row ``unified_server`` records, and any LLM call
        the tool makes (span + ``ai_telemetry`` row) carry the same value, so
        ``attribution.attribute(id)`` reads the call as one timeline.
        """
        try:
            from tools.observability.agent_trace import (
                correlation_scope,
                current_correlation_id,
                new_correlation_id,
            )
        except Exception:  # noqa: BLE001 -- observability absent: dispatch unchanged
            return self._dispatch_tool_call(params)
        with correlation_scope(current_correlation_id() or new_correlation_id()):
            return self._dispatch_tool_call(params)

    def _dispatch_tool_call(self, params: dict) -> dict:
        """Dispatch a tool call to the registered handler.

        D284: Auto-instruments all 15 MCP servers via trace span.
        xrv-cost-05: Leaves exactly one ``studio_mcp_dispatch_audit`` row on
        every path out of here -- unknown tool, raising handler, or dispatched.
        """
        tool_name = params.get("name", "")
        arguments = params.get("arguments", {})

        if tool_name not in self._tools:
            # An unknown tool IS a tools/call, and a client asking for one is
            # exactly the thing an audit should be able to answer afterwards.
            self._audit_dispatch(
                tool_name, arguments, dispatch_audit.DECISION_REFUSED,
                dispatch_audit.REASON_UNKNOWN_TOOL,
                detail=f"Unknown tool: {tool_name}",
            )
            raise _MethodNotFound(f"Unknown tool: {tool_name}")

        handler = self._tools[tool_name]["handler"]

        # D284: Create trace span wrapping tool execution
        try:
            from icdev.tools.observability import get_tracer
            import hashlib as _hl

            tracer = get_tracer()
        except ImportError:
            tracer = None

        span = None
        if tracer:
            _args_hash = _hl.sha256(json.dumps(arguments, default=str, sort_keys=True).encode()).hexdigest()[:16]
            span = tracer.start_span(
                "mcp.tool_call",
                kind="SERVER",
                attributes={
                    "gen_ai.operation.name": "execute_tool",
                    "mcp.tool.name": tool_name,
                    "mcp.server.name": getattr(self, "server_name", self.__class__.__name__),
                    "mcp.tool.args_hash": _args_hash,
                    # aia-trc-03: the run id opened by _handle_tools_call.
                    "icdev.correlation_id": _current_run_id(),
                },
            )

        try:
            result = handler(arguments)
        except Exception as exc:
            logger.error("Tool %s raised: %s", tool_name, exc)
            self._audit_dispatch(
                tool_name, arguments, dispatch_audit.DECISION_REFUSED,
                type(exc).__name__,
                detail=str(exc),
            )
            if span:
                span.set_status("ERROR", str(exc))
                span.add_event(
                    "exception",
                    {
                        "exception.type": type(exc).__name__,
                        "exception.message": str(exc),
                    },
                )
                span.end()
            return {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps({"error": str(exc), "tool": tool_name}, indent=2),
                    }
                ],
                "isError": True,
            }

        # Normalize result to MCP content format
        if isinstance(result, dict):
            text = json.dumps(result, indent=2, default=str)
        elif isinstance(result, str):
            text = result
        else:
            text = json.dumps(result, indent=2, default=str)

        self._audit_dispatch(
            tool_name, arguments, dispatch_audit.DECISION_ALLOWED,
            dispatch_audit.REASON_DISPATCHED,
        )

        if span:
            _result_hash = _hl.sha256(text.encode()).hexdigest()[:16]
            span.set_attribute("mcp.tool.result_hash", _result_hash)
            span.set_status("OK")
            span.end()

        return {
            "content": [{"type": "text", "text": text}],
            "isError": False,
        }

    def _handle_resources_list(self, params: dict) -> dict:
        """Return all registered resources."""
        resources_list = []
        for uri, info in self._resources.items():
            resources_list.append(
                {
                    "uri": uri,
                    "name": info["name"],
                    "description": info["description"],
                    "mimeType": info["mime_type"],
                }
            )
        return {"resources": resources_list}

    def _handle_resources_read(self, params: dict) -> dict:
        """Read a resource by URI."""
        uri = params.get("uri", "")

        # Try exact match first
        if uri in self._resources:
            handler = self._resources[uri]["handler"]
            mime_type = self._resources[uri]["mime_type"]
            content = handler(uri)
            if isinstance(content, dict) or isinstance(content, list):
                content = json.dumps(content, indent=2, default=str)
            return {"contents": [{"uri": uri, "mimeType": mime_type, "text": str(content)}]}

        # Try pattern match (simple {id} template matching)
        for registered_uri, info in self._resources.items():
            if "{" in registered_uri:
                # Build a simple regex from the template
                import re

                pattern = re.escape(registered_uri).replace(r"\{", "(?P<").replace(r"\}", ">[^/]+)")
                # Replace the named group markers properly
                pattern = registered_uri
                parts = pattern.split("{")
                regex_parts = [re.escape(parts[0])]
                for part in parts[1:]:
                    param_name, rest = part.split("}", 1)
                    regex_parts.append(f"(?P<{param_name}>[^/]+)")
                    regex_parts.append(re.escape(rest))
                full_regex = "^" + "".join(regex_parts) + "$"
                match = re.match(full_regex, uri)
                if match:
                    handler = info["handler"]
                    mime_type = info["mime_type"]
                    content = handler(uri)
                    if isinstance(content, dict) or isinstance(content, list):
                        content = json.dumps(content, indent=2, default=str)
                    return {"contents": [{"uri": uri, "mimeType": mime_type, "text": str(content)}]}

        raise _MethodNotFound(f"Unknown resource URI: {uri}")

    def _handle_prompts_list(self, params: dict) -> dict:
        """Return all registered prompts."""
        prompts_list = []
        for name, info in self._prompts.items():
            prompts_list.append(
                {
                    "name": name,
                    "description": info["description"],
                    "arguments": info["arguments"],
                }
            )
        return {"prompts": prompts_list}

    def _handle_prompts_get(self, params: dict) -> dict:
        """Get a prompt by name with provided arguments."""
        prompt_name = params.get("name", "")
        arguments = params.get("arguments", {})

        if prompt_name not in self._prompts:
            raise _MethodNotFound(f"Unknown prompt: {prompt_name}")

        handler = self._prompts[prompt_name]["handler"]
        result = handler(arguments)

        # Result should be a dict with 'description' and 'messages'
        if isinstance(result, dict) and "messages" in result:
            return result

        # Wrap bare string or dict into messages format
        if isinstance(result, str):
            return {
                "description": self._prompts[prompt_name]["description"],
                "messages": [{"role": "user", "content": {"type": "text", "text": result}}],
            }

        return {
            "description": self._prompts[prompt_name]["description"],
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": json.dumps(result, indent=2, default=str),
                    },
                }
            ],
        }

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def run(self) -> None:
        """Main event loop. Reads JSON-RPC messages from stdin and dispatches them.

        Blocks until stdin is closed (EOF) or a keyboard interrupt is received.
        """
        logger.info("MCP server '%s' v%s starting (protocol %s)", self.name, self.version, PROTOCOL_VERSION)

        try:
            while True:
                msg = self._read_message()
                if msg is None:
                    logger.info("EOF on stdin, shutting down.")
                    break

                # Validate basic JSON-RPC shape
                if not isinstance(msg, dict) or "method" not in msg:
                    # If it has an 'id', send an error response
                    request_id = msg.get("id") if isinstance(msg, dict) else None
                    if request_id is not None:
                        response = self._make_error(request_id, self.INVALID_REQUEST, "Missing 'method' field")
                        self._write_message(response)
                    continue

                response = self._dispatch(msg)
                if response is not None:
                    self._write_message(response)

        except KeyboardInterrupt:
            logger.info("Interrupted, shutting down.")
        except Exception as exc:
            logger.critical("Fatal error in main loop: %s\n%s", exc, traceback.format_exc())
            sys.exit(1)


class _MethodNotFound(Exception):
    """Raised when a JSON-RPC method is not found."""

    pass
