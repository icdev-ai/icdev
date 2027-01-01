# CUI // SP-CTI
"""Did a canvas save change anything an assessment reads?

Moving a node changes the stored graph but not the design, so post-save analysis
hooks (security agent, KG rebuild, re-index) need not run for it.
"""
import json


def _parse(raw):
    return json.loads(raw) if isinstance(raw, (str, bytes, bytearray)) else raw


def _without_layout(graph):
    return {**graph, "nodes": [{k: v for k, v in n.items() if k not in ("x", "y")}
                               for n in graph["nodes"]]}


def graph_changed(old_raw, new_raw) -> bool:
    """True when the graphs differ at all (positions included)."""
    try:
        return _parse(old_raw) != _parse(new_raw)
    except (ValueError, TypeError):
        return old_raw != new_raw


def design_changed(old: dict, new: dict) -> bool:
    """True when the name, classification, type or non-layout graph differs."""
    if any(old.get(k) != new.get(k) for k in ("name", "classification", "migration_type")):
        return True
    try:
        return _without_layout(_parse(old["graph_json"])) != _without_layout(_parse(new["graph_json"]))
    except (ValueError, TypeError, KeyError, AttributeError):
        return graph_changed(old.get("graph_json"), new.get("graph_json"))
