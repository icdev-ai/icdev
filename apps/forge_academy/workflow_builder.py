# CUI // SP-CTI
"""FORGE Academy workflow builder: turn a drawn graph into a FORGE goal document."""

from __future__ import annotations

MAX_NODES = 200


def _line(value) -> str:
    """One line of text: a label must not be able to add markdown structure."""
    return " ".join(str(value or "").split())


def validate_canvas(canvas) -> dict:
    """Return *canvas* with only well-formed nodes and edges; raise ValueError otherwise."""
    if not isinstance(canvas, dict):
        raise ValueError("canvas must be an object")
    nodes = canvas.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("Add at least one node to the canvas.")
    if len(nodes) > MAX_NODES:
        raise ValueError(f"A workflow is limited to {MAX_NODES} nodes.")
    if not all(isinstance(n, dict) and isinstance(n.get("id"), str) for n in nodes):
        raise ValueError("Every node needs an id.")
    ids = {n["id"] for n in nodes}
    if len(ids) != len(nodes):
        raise ValueError("Node ids must be unique.")
    raw = canvas.get("edges")
    edges = [
        e for e in (raw if isinstance(raw, list) else [])
        if isinstance(e, dict)
        and isinstance(e.get("source"), str) and e["source"] in ids
        and isinstance(e.get("target"), str) and e["target"] in ids
    ]
    return {**canvas, "nodes": nodes, "edges": edges}


def _order(nodes: list, edges: list) -> tuple[list, bool]:
    """Topological order, ties broken by the order nodes were placed.

    The flag is True when the connectors form a loop; the loop is then entered at
    its earliest placed node so that no step is dropped.
    """
    waiting = {n["id"]: 0 for n in nodes}
    for edge in edges:
        waiting[edge["target"]] += 1
    remaining = list(nodes)
    ordered: list = []
    looped = False
    while remaining:
        node = next((n for n in remaining if waiting[n["id"]] == 0), None)
        if node is None:
            looped = True
            node = next((n for n in remaining if waiting[n["id"]] > 0), remaining[0])
        remaining.remove(node)
        ordered.append(node)
        waiting[node["id"]] = -1
        for edge in edges:
            if edge["source"] == node["id"]:
                waiting[edge["target"]] -= 1
    return ordered, looped


def generate_goal_md(canvas: dict, name: str) -> str:
    """Render the goal document; steps follow the connectors."""
    canvas = validate_canvas(canvas)
    ordered, looped = _order(canvas["nodes"], canvas["edges"])
    number = {n["id"]: i for i, n in enumerate(ordered, 1)}
    lines = [f"# Goal: {_line(name)}", "", "## Steps"]
    for i, node in enumerate(ordered, 1):
        label = _line(node.get("label")) or _line(node["id"])
        lines.append(f"{i}. {label} ({_line(node.get('type')) or 'step'})")
        for edge in canvas["edges"]:
            if edge["source"] != node["id"]:
                continue
            note = _line(edge.get("label"))
            lines.append(f"   - Next: step {number[edge['target']]}" + (f" ({note})" if note else ""))
    if looped:
        lines += ["", "> The connectors form a loop; a step may repeat."]
    return "\n".join(lines) + "\n"


def get_node_templates() -> list:
    """Return node palette for the workflow canvas UI."""
    return [
        {"type": "trigger", "label": "Trigger", "icon": "⚡", "color": "#FF6B35"},
        {"type": "llm_call", "label": "LLM Call", "icon": "🧠", "color": "#4a90d9"},
        {"type": "rag_retrieve", "label": "RAG", "icon": "🔍", "color": "#00D4FF"},
        {"type": "tool_call", "label": "Tool Call", "icon": "🔧", "color": "#00FF88"},
        {"type": "decision", "label": "Decision", "icon": "◆", "color": "#9b59b6"},
        {"type": "output", "label": "Output", "icon": "📤", "color": "#FFB800"},
        {"type": "memory_read", "label": "Memory Read", "icon": "💾", "color": "#6c6c80"},
        {"type": "memory_write", "label": "Memory Write", "icon": "📝", "color": "#6c6c80"},
        {"type": "api_call", "label": "API Call", "icon": "🌐", "color": "#4a90d9"},
        {"type": "agent", "label": "Sub-Agent", "icon": "🤖", "color": "#FF6B35"},
    ]
