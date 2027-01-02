"""KG context sent to a model is scoped, on demand and bounded (tokopt-llm-06)."""

import ast
import importlib
import sqlite3
from pathlib import Path

import pytest

graph_rag = importlib.import_module("tools.knowledge_graph.graph_rag")
chat = importlib.import_module("tools.dashboard.chat_manager")

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def graphs(monkeypatch, tmp_path):
    """Three graphs: project a, project b, and one shared (no project)."""
    path = tmp_path / "kg.db"

    def connect():
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row

        class _Conn:
            def execute(self, sql, params=()):
                return conn.execute(sql.replace("%s", "?"), params)

            def commit(self):
                conn.commit()

            def close(self):
                conn.close()

        return _Conn()

    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE kg_graphs (id TEXT PRIMARY KEY, name TEXT NOT NULL, project_id TEXT);
        CREATE TABLE kg_nodes (id TEXT PRIMARY KEY, graph_id TEXT, label TEXT,
            entity_type TEXT, properties TEXT, centrality REAL, created_at TEXT,
            embedding BLOB);
        CREATE TABLE kg_edges (id TEXT PRIMARY KEY, graph_id TEXT, source_id TEXT,
            target_id TEXT, relationship TEXT, weight REAL, properties TEXT, created_at TEXT);
        """
    )
    for gid, pid in (("ga", "a"), ("gb", "b"), ("gs", None)):
        db.execute("INSERT INTO kg_graphs VALUES (?, ?, ?)", (gid, gid, pid))
        for i in (1, 2):
            db.execute(
                "INSERT INTO kg_nodes VALUES (?,?,?,?,?,?,?,NULL)",
                (f"{gid}{i}", gid, f"gateway-{gid}{i}", "service", "{}", 0.5, "2027-01-01"),
            )
        db.execute(
            "INSERT INTO kg_edges VALUES (?,?,?,?,?,?,?,?)",
            (f"e{gid}", gid, f"{gid}1", f"{gid}2", "depends_on", 1.0, "{}", "2027-01-01"),
        )
    db.commit()
    db.close()
    monkeypatch.setattr(graph_rag, "_get_db", connect)
    monkeypatch.setattr(graph_rag, "_ensure_tables", lambda conn: None)
    monkeypatch.setattr(graph_rag, "_embed_query", lambda q: None)
    monkeypatch.setattr(graph_rag, "_log_retrieval", lambda *a: None)


def test_a_project_sees_its_own_and_shared_graphs_only(graphs):
    block = graph_rag.prompt_context("what depends on gateway", project_id="a")
    assert "gateway-ga1" in block and "gateway-gs1" in block
    assert "gateway-gb" not in block


def test_no_project_sees_shared_graphs_only(graphs):
    block = graph_rag.prompt_context("what depends on gateway")
    assert "gateway-gs1" in block
    assert "gateway-ga" not in block and "gateway-gb" not in block


def test_budget_keeps_relationships_and_whole_lines(graphs):
    block = graph_rag.prompt_context("gateway", project_id="a", max_chars=120)
    assert len(block) <= 120
    assert block.startswith("--- Relationships ---")
    assert all(
        line.startswith("---") or line.endswith(")") or "-->" in line
        for line in block.splitlines()
    )


def test_nothing_matched_injects_nothing(graphs):
    assert graph_rag.prompt_context("zzzz", project_id="a") == ""


def test_chat_retrieves_only_for_relationship_questions(graphs, monkeypatch):
    monkeypatch.delenv("ICDEV_KG_CONTEXT", raising=False)
    assert chat._kg_context_retrieve("write a haiku about the gateway", project_id="a") == ""
    block = chat._kg_context_retrieve("what depends on the gateway", project_id="a")
    assert block.startswith("[KG CONTEXT]") and "gateway-gb" not in block
    monkeypatch.setenv("ICDEV_KG_CONTEXT", "always")
    assert chat._kg_context_retrieve("write about the gateway", project_id="a")


# Prompt-building code that may only read the graph through a scope.
_PROMPT_BUILDERS = ("tools/dashboard/chat_manager.py", "tools/docgen/context_builder.py")


def test_prompt_builders_never_search_every_graph():
    for rel in _PROMPT_BUILDERS:
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        names = {
            alias.asname or alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            and node.module == "tools.knowledge_graph.graph_rag"
            for alias in node.names
            if alias.name == "retrieve"
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) in names:
                assert "own_or_shared" in {k.arg for k in node.keywords}, f"{rel}:{node.lineno}"
