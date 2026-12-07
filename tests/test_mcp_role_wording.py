# CUI // SP-CTI
"""No MCP tool description tells a caller to supply its role (R14 follow-up).

R14 (#2730) made the MCP RBAC gate take the role from authentication -- ``g.user_role``
over HTTP, ``ICDEV_MCP_ROLE`` for a stdio server -- and dropped ``mcp_role`` from the
two tools' input schemas. Their descriptions still said "supply mcp_role", inviting a
client (or an LLM reading the tool list) to send a role the server now ignores.
"""
from __future__ import annotations

import re

from tools.mcp.tool_registry import TOOL_REGISTRY

INVITES_A_ROLE = re.compile(r"\bsupply\b[^.]*\brole\b|\bmcp_role\b", re.I)


def test_no_tool_description_invites_a_caller_supplied_role():
    bad = sorted(name for name, spec in TOOL_REGISTRY.items()
                 if INVITES_A_ROLE.search(str(spec.get("description", ""))))
    assert bad == []


def test_no_tool_schema_takes_a_role_argument():
    bad = sorted(name for name, spec in TOOL_REGISTRY.items()
                 if "mcp_role" in (spec.get("input_schema") or spec.get("inputSchema") or {}).get("properties", {}))
    assert bad == []
