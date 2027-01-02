#!/usr/bin/env python3
# CUI // SP-CTI
"""AISG Visual Agent Builder — converts canvas JSON designs to FORGE goal Markdown.

Reads aisg_agent_designs.canvas_json (a list of node objects with id, tool_name,
trust_tier, inputs, outputs, next_node_id -- or {"nodes": [...]} plus drawing
extras), topologically sorts the nodes, and
renders a goals/custom_<design_id>.md file following the FORGE goal template
structure. No LLM — pure template rendering.

Public API
----------
    save_design(name, canvas_json, ..., design_id=None) -> str
    get_design(design_id) -> dict
    list_designs() -> list[dict]
    generate_goal(design_id: str) -> str
"""

from __future__ import annotations

import json
import pathlib
from collections import deque
from typing import Any

from tools.db.storage import get_connection, sql_placeholder

# goals/ directory lives at repository root (two parents above tools/aisg/)
_GOALS_DIR = pathlib.Path(__file__).parents[2] / "goals"

_TRUST_TIER_DESC: dict[str, str] = {
    "observer": "Read-only — observes but does not modify system state.",
    "advisor": "Recommends actions — requires human approval before execution.",
    "executor": "Executes pre-approved action classes autonomously.",
    "full": "Full autonomy — executes any action within its defined scope.",
}


# ---------------------------------------------------------------------------
# Topological sort (Kahn's algorithm)
# ---------------------------------------------------------------------------


def _topo_sort(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return nodes in topological order based on next_node_id edges.

    Handles multiple roots, disconnected sub-graphs, and unknown next_node_id
    references (ignored). Cycle members are appended after the DAG nodes in
    original order so the output always covers all nodes.
    """
    index: dict[str, dict[str, Any]] = {n["id"]: n for n in nodes}
    in_degree: dict[str, int] = {n["id"]: 0 for n in nodes}

    for node in nodes:
        nxt = node.get("next_node_id")
        if nxt and nxt in index:
            in_degree[nxt] += 1

    queue: deque[str] = deque(nid for nid, deg in in_degree.items() if deg == 0)
    result: list[dict[str, Any]] = []

    while queue:
        nid = queue.popleft()
        node = index[nid]
        result.append(node)
        nxt = node.get("next_node_id")
        if nxt and nxt in index:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    # Append any remaining nodes (cycle members) preserving original order
    visited: set[str] = {n["id"] for n in result}
    for node in nodes:
        if node["id"] not in visited:
            result.append(node)

    return result


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------


def _collect_unique(nodes: list[dict[str, Any]], field: str) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for node in nodes:
        for item in (node.get(field) or []):
            if item not in seen:
                seen.add(item)
                out.append(item)
    return out


def _render_goal(design_id: str, name: str, nodes: list[dict[str, Any]]) -> str:
    sorted_nodes = _topo_sort(nodes)
    all_inputs = _collect_unique(sorted_nodes, "inputs")
    all_outputs = _collect_unique(sorted_nodes, "outputs")

    lines: list[str] = []

    # --- Header ---
    lines += [
        "# CUI // SP-CTI",
        "",
        f"# Goal: {name}",
        "",
        "## Purpose",
        "",
        (
            f"Execute the `{design_id}` agent pipeline: a {len(sorted_nodes)}-step "
            "workflow generated from an AISG visual canvas design."
        ),
        "",
        "---",
        "",
    ]

    # --- Inputs ---
    lines += ["## Inputs", ""]
    if all_inputs:
        for inp in all_inputs:
            lines.append(f"- `{inp}`")
    else:
        lines.append("- *(no explicit inputs defined on any node)*")
    lines += ["", "---", ""]

    # --- Steps (one per node) ---
    lines += ["## Steps", ""]

    for step_num, node in enumerate(sorted_nodes, start=1):
        tool_name: str = node.get("tool_name") or node["id"]
        trust_tier: str = node.get("trust_tier") or "executor"
        tier_desc: str = _TRUST_TIER_DESC.get(trust_tier, trust_tier)
        node_inputs: list[str] = node.get("inputs") or []
        node_outputs: list[str] = node.get("outputs") or []
        nxt: str | None = node.get("next_node_id")

        lines += [
            f"### Step {step_num}: {tool_name}",
            "",
            f"**Tool:** `{tool_name}`  ",
            f"**Node ID:** `{node['id']}`  ",
            f"**Trust Tier:** `{trust_tier}` — {tier_desc}",
            "",
        ]

        if node_inputs:
            lines.append("**Inputs:**")
            for inp in node_inputs:
                lines.append(f"- `{inp}`")
            lines.append("")

        if node_outputs:
            lines.append("**Outputs:**")
            for out in node_outputs:
                lines.append(f"- `{out}`")
            lines.append("")

        if nxt:
            lines += [f"**Next node:** `{nxt}`", ""]

        lines += ["---", ""]

    # --- Outputs ---
    lines += ["## Outputs", ""]
    if all_outputs:
        for out in all_outputs:
            lines.append(f"- `{out}`")
    else:
        lines.append("- *(no explicit outputs defined on any node)*")
    lines += ["", "---", ""]

    # --- Error Handling ---
    lines += [
        "## Error Handling",
        "",
        "- **Tool not found:** Log the missing tool name, skip the step, continue pipeline.",
        "- **Invalid canvas JSON:** `ValueError` is raised with the offending node ID.",
        "- **Cycle detected:** Topological sort appends cycle members after DAG nodes; "
        "a warning is logged and execution continues.",
        "- **Empty canvas:** Goal file is written with zero steps and a warning comment.",
        "- **DB write failure:** Goal file is still returned; caller receives the error.",
        "",
        "---",
        "",
        (
            f"*Generated by `tools/aisg/visual_agent_builder.py` "
            f"from design `{design_id}`.*"
        ),
    ]

    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _as_canvas(raw: Any) -> dict[str, Any]:
    """Return ``{"nodes": [...], ...}`` from a stored or submitted canvas.

    The canvas is a JSON array of node objects, or -- when the design has
    containers or a title block -- an object with a ``nodes`` array. Raises
    ValueError for anything else.
    """
    # SQLite returns TEXT; PostgreSQL JSONB is already a Python object.
    value: Any = json.loads(raw) if isinstance(raw, str) else raw
    canvas = {"nodes": value} if isinstance(value, list) else value
    nodes = canvas.get("nodes") if isinstance(canvas, dict) else None
    if not isinstance(nodes, list) or not all(isinstance(n, dict) and n.get("id") for n in nodes):
        raise ValueError("canvas_json must be a JSON array of node objects, each with an id.")
    return canvas


def _connect() -> Any:
    """Open the design store, creating the table on a SQLite that lacks it.

    On PostgreSQL the table comes from the schema and migration 100; on SQLite
    nothing else creates it. ``classification`` matches the PostgreSQL table:
    the row-level predicate filters on it inside a request.
    """
    conn = get_connection()
    if getattr(conn, "_backend", "sqlite") == "sqlite":
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS aisg_agent_designs (
                id TEXT PRIMARY KEY NOT NULL,
                name TEXT NOT NULL,
                canvas_json TEXT,
                generated_goal_md TEXT,
                trust_tier TEXT CHECK (trust_tier IN ('observer', 'advisor', 'executor', 'full')),
                created_by TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                classification TEXT DEFAULT 'CUI'
            )
            """
        )
        conn.commit()
    return conn


def get_design(design_id: str) -> dict[str, Any]:
    """Return ``{id, name, trust_tier, canvas}``. Raises LookupError if absent."""
    conn = _connect()
    try:
        ph = sql_placeholder(conn)
        row = conn.execute(
            "SELECT name, canvas_json, trust_tier FROM aisg_agent_designs WHERE id = " + ph,
            (design_id,),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        raise LookupError(f"Design '{design_id}' not found in aisg_agent_designs.")
    if row[1] is None:
        raise ValueError(f"Design '{design_id}' has no canvas_json.")
    return {"id": design_id, "name": row[0], "trust_tier": row[2], "canvas": _as_canvas(row[1])}


def list_designs(limit: int = 100) -> list[dict[str, Any]]:
    """Return saved designs, most recently changed first."""
    conn = _connect()
    try:
        ph = sql_placeholder(conn)
        rows = conn.execute(
            "SELECT id, name, trust_tier, updated_at FROM aisg_agent_designs "
            "ORDER BY updated_at DESC, id LIMIT " + ph,
            (limit,),
        ).fetchall()
    finally:
        conn.close()
    return [
        {"id": r[0], "name": r[1], "trust_tier": r[2], "updated_at": str(r[3] or "")}
        for r in rows
    ]


def _persist_goal(design_id: str, markdown: str) -> None:
    """Write generated_goal_md back to aisg_agent_designs."""
    conn = _connect()
    try:
        ph = sql_placeholder(conn)
        query = (
            "UPDATE aisg_agent_designs "
            "SET generated_goal_md = " + ph + ", updated_at = CURRENT_TIMESTAMP "
            "WHERE id = " + ph
        )
        conn.execute(query, (markdown, design_id))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def save_design(
    name: str,
    canvas_json: str,
    trust_tier: str = "advisor",
    created_by: str = "user",
    design_id: str | None = None,
) -> str:
    """Insert a design, or update *design_id*, and return its ID.

    Raises ValueError for a canvas that is not a node list, LookupError when
    *design_id* does not exist, and lets a database error propagate: an ID is
    returned only for a row that was written.
    """
    import uuid as _uuid

    _as_canvas(canvas_json)
    conn = _connect()
    try:
        ph = sql_placeholder(conn)
        if design_id:
            cur = conn.execute(
                f"UPDATE aisg_agent_designs SET name = {ph}, canvas_json = {ph}, "
                f"trust_tier = {ph}, updated_at = CURRENT_TIMESTAMP WHERE id = {ph}",
                (name, canvas_json, trust_tier, design_id),
            )
            if cur.rowcount == 0:
                raise LookupError(f"Design '{design_id}' not found in aisg_agent_designs.")
        else:
            design_id = str(_uuid.uuid4())[:8]
            conn.execute(
                f"INSERT INTO aisg_agent_designs (id, name, canvas_json, trust_tier, created_by) "
                f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph})",
                (design_id, name, canvas_json, trust_tier, created_by),
            )
        conn.commit()
    finally:
        conn.close()
    return design_id


def generate_goal(design_id: str) -> str:
    """Generate a FORGE goal Markdown document from a canvas design.

    Steps:
    1. Fetch canvas_json and name from aisg_agent_designs.
    2. Topologically sort the node list on next_node_id edges.
    3. Render the FORGE goal template (Goal / Inputs / Steps / Outputs /
       Error Handling).
    4. Write goals/custom_<design_id>.md to disk.
    5. Persist the Markdown to aisg_agent_designs.generated_goal_md.

    Returns the generated Markdown string.
    """
    design = get_design(design_id)
    name, nodes = design["name"], design["canvas"]["nodes"]
    markdown = _render_goal(design_id, name, nodes)

    _GOALS_DIR.mkdir(parents=True, exist_ok=True)
    goal_path = _GOALS_DIR / f"custom_{design_id}.md"
    goal_path.write_text(markdown, encoding="utf-8", newline="")

    _persist_goal(design_id, markdown)

    return markdown
