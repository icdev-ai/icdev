# [CUI // SP-CTI]
"""ndx-ent-04: what changed between two saved versions of a topology.

Position, size and styling are drawing choices, not design changes, so moving or
recolouring a shape does not count.
"""
from __future__ import annotations

_VISUAL = frozenset({"_width", "_height", "_fill", "_stroke", "_textColor", "fill_color",
                     "color", "curved", "dashed", "routing", "srcSide", "tgtSide"})
_NODE_FIELDS = ("label", "type", "parent")
_EDGE_FIELDS = ("source", "target", "label", "protocol", "cableData")


def _design(item: dict, fields: tuple) -> dict:
    values = {name: item.get(name) for name in fields}
    for key, value in (item.get("config") or {}).items():
        if key not in _VISUAL:
            values["config." + key] = value
    # An absent setting and an empty one mean the same thing to a reader.
    return {k: v for k, v in values.items() if v not in (None, "", {}, [])}


def _compare(before: list, after: list, fields: tuple) -> dict:
    old = {i["id"]: i for i in before if "id" in i}
    new = {i["id"]: i for i in after if "id" in i}
    changed = []
    for key in sorted(old.keys() & new.keys()):
        a, b = _design(old[key], fields), _design(new[key], fields)
        differs = sorted(name for name in a.keys() | b.keys() if a.get(name) != b.get(name))
        if differs:
            changed.append({"id": key, "label": new[key].get("label") or key, "fields": differs})
    return {"added": sorted(new.keys() - old.keys()), "removed": sorted(old.keys() - new.keys()),
            "changed": changed, "unchanged": len(old.keys() & new.keys()) - len(changed)}


def diff_graphs(before: dict, after: dict) -> dict:
    """Counts and details of node and link differences from ``before`` to ``after``."""
    nodes = _compare(before.get("nodes", []), after.get("nodes", []), _NODE_FIELDS)
    edges = _compare(before.get("edges", []), after.get("edges", []), _EDGE_FIELDS)
    return {
        "nodes_added": len(nodes["added"]), "nodes_removed": len(nodes["removed"]),
        "nodes_changed": len(nodes["changed"]), "nodes_unchanged": nodes["unchanged"],
        "edges_added": len(edges["added"]), "edges_removed": len(edges["removed"]),
        "edges_changed": len(edges["changed"]), "edges_unchanged": edges["unchanged"],
        "added_node_ids": nodes["added"], "removed_node_ids": nodes["removed"],
        "changed_nodes": nodes["changed"], "changed_edges": edges["changed"],
    }
