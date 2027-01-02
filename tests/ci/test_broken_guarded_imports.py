"""A guarded import of a name that does not exist is a feature that is silently off.

``try: from tools.x import gone / except ImportError`` never goes red: the flag
says "not installed" and the lane returns nothing (tokopt-llm-08). The sites that
already did this are listed by name in ``args/broken_import_census.txt``, which
may only lose lines.
"""

import ast
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CENSUS = ROOT / "args" / "broken_import_census.txt"


def _parse(path):
    return ast.parse(path.read_text(encoding="utf-8-sig", errors="ignore"))


@lru_cache(maxsize=None)
def _defined(module):
    """Top-level names of a ``tools.*`` module, or None when unknowable."""
    path = ROOT / (module.replace(".", "/") + ".py")
    if not path.exists():
        return None
    src = path.read_text(encoding="utf-8-sig", errors="ignore")
    if any(s in src for s in ("__getattr__", "import *", "sys.modules[__name__]", "globals()")):
        return None
    names = set()

    def walk(body):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                names.update((a.asname or a.name).split(".")[0] for a in node.names)
            else:
                names.update(
                    t.id for t in ast.walk(node)
                    if isinstance(t, ast.Name) and isinstance(t.ctx, ast.Store)
                )
                for attr in ("body", "orelse", "finalbody"):
                    walk(getattr(node, attr, []))
                for handler in getattr(node, "handlers", []):
                    walk(handler.body)

    walk(ast.parse(src).body)
    return frozenset(names)


def _swallows_import_error(node):
    return any(
        h.type is None
        or any(
            getattr(x, "id", "") in ("ImportError", "ModuleNotFoundError", "Exception")
            for x in ast.walk(h.type)
        )
        for h in node.handlers
    )


def broken_imports():
    found = set()
    for path in sorted((ROOT / "tools").rglob("*.py")):
        try:
            tree = _parse(path)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Try) and _swallows_import_error(node)):
                continue
            for stmt in node.body:
                if not (isinstance(stmt, ast.ImportFrom) and not stmt.level):
                    continue
                module = stmt.module or ""
                if not module.startswith("tools.") or _defined(module) is None:
                    continue
                for alias in stmt.names:
                    submodule = ROOT / module.replace(".", "/") / alias.name
                    if alias.name in _defined(module) or submodule.exists():
                        continue
                    found.add(f"{path.relative_to(ROOT).as_posix()} {module}.{alias.name}")
    return found


def _census():
    lines = CENSUS.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def test_no_new_guarded_import_of_a_missing_name():
    new = broken_imports() - _census()
    assert not new, "these names do not exist, so the guarded feature never runs:\n" + "\n".join(sorted(new))


def test_census_lists_only_sites_that_are_still_broken():
    fixed = _census() - broken_imports()
    assert not fixed, "remove from args/broken_import_census.txt:\n" + "\n".join(sorted(fixed))


def test_enricher_lanes_reach_their_backends_scoped(monkeypatch):
    import importlib

    enricher = importlib.import_module("tools.govcon.capability_enricher")
    seen = {}

    def graph(**kwargs):
        seen["graph"] = kwargs
        return {"nodes": [{"id": "n1", "label": "AC-2", "entity_type": "control", "score": 2.0}]}

    class _Retriever:
        def search(self, query, **kwargs):
            seen["rag"] = kwargs
            return []

    monkeypatch.setattr(enricher, "graph_retrieve", graph, raising=False)
    monkeypatch.setattr(enricher, "RAGRetriever", _Retriever, raising=False)

    assert enricher.HAS_GRAPH_RAG and enricher.HAS_RAG
    hit = enricher._retrieve_graphrag("access control", project_id="p1")[0]
    assert (hit["id"], hit["relevance"]) == ("n1", 1.0) and "AC-2" in hit["content"]
    assert seen["graph"]["project_id"] == "p1" and seen["graph"]["own_or_shared"] is True
    enricher._retrieve_rag("access control", "p1")
    assert seen["rag"]["project_id"] == "p1"
