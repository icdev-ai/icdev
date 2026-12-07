# CUI // SP-CTI
"""No MCP tool description tells a caller to supply its role (R14 follow-up).

R14 (#2730) made the MCP RBAC gate take the role from authentication -- ``g.user_role``
over HTTP, ``ICDEV_MCP_ROLE`` for a stdio server -- and dropped ``mcp_role`` from the
two tools' input schemas. Their descriptions still said "supply mcp_role", inviting a
client (or an LLM reading the tool list) to send a role the server now ignores.
"""
from __future__ import annotations

import re

from tools.mcp import tool_registry

INVITES_A_ROLE = re.compile(r"\bsupply\b[^.]*\brole\b|\bmcp_role\b", re.I)


def _entries():
    """Every {name: spec} entry of every registry dict in the module -- the dsoc
    tools live in RESOURCE_REGISTRY, not TOOL_REGISTRY."""
    for attr, value in vars(tool_registry).items():
        if attr.isupper() and isinstance(value, dict):
            for name, spec in value.items():
                if isinstance(spec, dict) and "description" in spec:
                    yield f"{attr}.{name}", spec


def test_the_dsoc_tools_are_scanned():
    names = {n for n, _ in _entries()}
    assert {"RESOURCE_REGISTRY.dsoc_rtbh_trigger", "RESOURCE_REGISTRY.dsoc_flowspec_activate"} <= names


def test_no_tool_description_invites_a_caller_supplied_role():
    bad = sorted(n for n, spec in _entries() if INVITES_A_ROLE.search(str(spec.get("description", ""))))
    assert bad == []


def test_no_tool_schema_takes_a_role_argument():
    bad = sorted(n for n, spec in _entries()
                 if "mcp_role" in ((spec.get("input_schema") or spec.get("inputSchema") or {}).get("properties") or {}))
    assert bad == []
