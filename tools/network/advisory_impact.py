# CUI // SP-CTI
"""Which drawn devices an advisory touches, and what rebooting one cuts off (ndx-page-02).

The rule for a patch reboot: PASS when no other device is cut off, FAIL when the
device is a single point of failure, WARN when it cannot be checked.
"""
from __future__ import annotations

import json
import re

_CONTAINER_PREFIXES = ("box-", "group-", "zone", "boundary", "text")


def _squash(value: object) -> str:
    """Lower case, letters and digits only: "Palo Alto" and "paloalto" match."""
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _version(text: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", text))


def version_status(version: str, specs: list[str]) -> str:
    """'affected', 'clear' or 'unknown' for ``version`` against ``specs``.

    A spec is an exact version or comma-joined comparisons (">= 10.0, < 10.1.3").
    Anything that cannot be compared is 'unknown', never 'clear'.
    """
    if not specs:
        return "affected"
    if not _version(version or ""):
        return "unknown"
    ops = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
           ">=": lambda a, b: a >= b, "=": lambda a, b: a == b}
    unsure = False
    for spec in specs:
        clauses = [re.fullmatch(r"\s*(<=|>=|<|>|=)?\s*v?(\d[\w.()-]*)\s*", c) for c in spec.split(",")]
        if not all(clauses):
            unsure = True
            continue
        matched = True
        for clause in clauses:
            have, want = _version(version), _version(clause[2])
            width = max(len(have), len(want))
            have += (0,) * (width - len(have))
            want += (0,) * (width - len(want))
            matched = matched and ops[clause[1] or "="](have, want)
        if matched:
            return "affected"
    return "unknown" if unsure else "clear"


def graph_of(graph_json: str) -> tuple[dict, dict]:
    """(devices by id, adjacency by id) from a topology's graph_json."""
    try:
        graph = json.loads(graph_json or "{}")
        if isinstance(graph, str):  # some stored graphs are encoded twice
            graph = json.loads(graph)
    except (TypeError, ValueError):
        return {}, {}
    if not isinstance(graph, dict):
        return {}, {}
    devices = {
        n["id"]: n for n in graph.get("nodes", [])
        if isinstance(n, dict) and n.get("id") and not str(n.get("type", "")).startswith(_CONTAINER_PREFIXES)
    }
    adjacency: dict = {i: set() for i in devices}
    for edge in graph.get("edges", []):
        if not isinstance(edge, dict):
            continue
        a, b = edge.get("source"), edge.get("target")
        if isinstance(a, str) and isinstance(b, str) and a in adjacency and b in adjacency and a != b:
            adjacency[a].add(b)
            adjacency[b].add(a)
    return devices, adjacency


def config_of(node: dict) -> dict:
    config = node.get("config") or node.get("configData")
    return config if isinstance(config, dict) else {}


def name_of(node: dict) -> str:
    return str(config_of(node).get("hostname") or node.get("label") or node["id"])


def find_impacted(topologies: list[dict], vendor: str, models: list[str], versions: list[str]) -> dict:
    """Match every drawn device in ``topologies`` (id, name, graph_json) to the advisory."""
    wanted_vendor = "" if _squash(vendor) == "other" else _squash(vendor)
    wanted_models = [_squash(m) for m in models if _squash(m)]
    impacted, total, unchecked = [], 0, 0
    for topology in topologies:
        devices, _ = graph_of(topology["graph_json"])
        for node_id, node in devices.items():
            total += 1
            config = config_of(node)
            have_vendor, have_model = _squash(config.get("vendor")), _squash(config.get("model"))
            if not (have_vendor or have_model):
                unchecked += 1
                continue
            if wanted_vendor and have_vendor and wanted_vendor != have_vendor:
                continue
            if wanted_models:
                if not have_model:
                    unchecked += 1
                    continue
                if not any(m in have_model or have_model in m for m in wanted_models):
                    continue
            elif not (wanted_vendor and have_vendor == wanted_vendor):
                continue
            version = str(config.get("sw_version") or "")
            status = version_status(version, versions)
            if status == "clear":
                continue
            impacted.append({
                "hostname": name_of(node), "node_id": node_id, "topology_id": topology["id"],
                "location": config.get("site") or config.get("location") or topology["name"],
                "os_version": version, "version_match": status,
            })
    return {"devices": impacted, "total": total, "unchecked": unchecked}


def reboot_impact(graph_json: str | None, node_id: str) -> dict:
    """Verdict for taking one device down while it reboots."""
    devices, adjacency = graph_of(graph_json or "{}")
    if node_id not in devices:
        return {"verdict": "WARN", "cut_off": [], "reason": "This device is no longer in a saved topology."}
    if not adjacency[node_id]:
        return {"verdict": "WARN", "cut_off": [], "reason": "No links are drawn to this device, so it cannot be checked."}
    pieces, seen = [], {node_id}
    for start in sorted(adjacency[node_id]):
        if start in seen:
            continue
        piece, stack = [], [start]
        seen.add(start)
        while stack:
            current = stack.pop()
            piece.append(current)
            for neighbour in adjacency[current] - seen:
                seen.add(neighbour)
                stack.append(neighbour)
        pieces.append(piece)
    if len(pieces) < 2:
        return {"verdict": "PASS", "cut_off": [], "reason": "No other device is cut off while this one reboots."}
    pieces.sort(key=len, reverse=True)
    cut = [i for piece in pieces[1:] for i in piece]
    return {
        "verdict": "FAIL",
        "cut_off": [{"hostname": name_of(devices[i]), "role": devices[i].get("type", "")} for i in sorted(cut)],
        "reason": f"Single point of failure: rebooting it cuts off {len(cut)} device(s).",
    }
