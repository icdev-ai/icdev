# CUI // SP-CTI
"""FORGE Academy Workflow Builder: submit persists, edges order the goal, labels are inert.

Before cnvopt-small-02 the route imported two functions that do not exist, so every
submit failed; the insert behind it also omitted the NOT NULL ``title`` column, and
the page posted ``edges: []`` and wrote labels through innerHTML.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from flask import Flask

from _academy_conn import academy_conn

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = REPO_ROOT / "tools" / "dashboard" / "templates" / "forge_academy" / "workflow_builder.html"


def _canvas(edges=(), labels=("Alpha", "Bravo", "Charlie")):
    return {
        "nodes": [{"id": f"node-{i}", "type": "llm_call", "label": label}
                  for i, label in enumerate(labels, 1)],
        "edges": [{"source": a, "target": b} for a, b in edges],
    }


def _steps(goal_md: str) -> list[str]:
    body = goal_md.split("## Steps", 1)[1]
    return [line.split(". ", 1)[1].split(" (")[0]
            for line in body.splitlines() if line[:1].isdigit()]


@pytest.fixture()
def store(monkeypatch, tmp_path):
    """The real fa_workflow_submissions DDL in a throwaway file."""
    from apps.forge_academy import db as fadb

    path = str(tmp_path / "academy.db")
    ddl = next(s for s in fadb._DDL.split(";\n\n") if "fa_workflow_submissions" in s)
    conn = academy_conn(path)
    conn.execute(ddl)
    conn.commit()
    monkeypatch.setattr(fadb, "get_connection", lambda: academy_conn(path))
    return path


def _rows(path):
    return academy_conn(path).execute("SELECT * FROM fa_workflow_submissions").fetchall()


@pytest.fixture()
def client(monkeypatch):
    from apps.forge_academy import blueprint

    awards: list = []
    monkeypatch.setattr(blueprint, "_ensure_init", lambda: None)
    monkeypatch.setattr(blueprint, "_fa_user", lambda: {"id": 7})
    earned: set = set()

    def grant(user_id, slug):
        if (user_id, slug) in earned:
            return None
        earned.add((user_id, slug))
        return {"slug": slug}

    monkeypatch.setattr(blueprint, "grant_achievement", grant)
    monkeypatch.setattr(blueprint, "award_step_xp", lambda *a, **k: awards.append(a))
    app = Flask(__name__)
    app.register_blueprint(blueprint.bp)
    test_client = app.test_client()
    test_client.awards = awards
    return test_client


def _submit(client, **payload):
    return client.post("/api/academy/workflow/submit", json=payload)


def test_submit_persists_goal_and_canvas(client, store):
    canvas = _canvas(edges=[("node-1", "node-2")])
    resp = _submit(client, name="Triage", canvas=canvas)
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["status"] == "ok" and body["design_id"]

    (row,) = _rows(store)
    assert row["user_id"] == 7
    assert row["title"] == "Triage"
    assert row["design_id"] == body["design_id"]
    assert row["ai_feedback"] == body["goal_md"]
    assert json.loads(row["canvas_json"])["edges"] == canvas["edges"]


def test_xp_is_awarded_once_not_per_submit(client, store):
    _submit(client, name="A", canvas=_canvas())
    _submit(client, name="B", canvas=_canvas())
    assert len(_rows(store)) == 2
    assert len(client.awards) == 1


def test_failed_insert_is_not_reported_as_success(client, monkeypatch, tmp_path):
    from apps.forge_academy import db as fadb

    empty = str(tmp_path / "empty.db")
    monkeypatch.setattr(fadb, "get_connection", lambda: academy_conn(empty))
    resp = _submit(client, name="A", canvas=_canvas())
    assert resp.status_code == 500
    assert resp.get_json()["status"] == "error"
    assert client.awards == []


def test_preview_renders_without_saving(client, store):
    resp = _submit(client, name="A", canvas=_canvas(), preview=True)
    assert resp.get_json()["goal_md"]
    assert _rows(store) == []
    assert client.awards == []


@pytest.mark.parametrize("canvas", [{}, {"nodes": []}, {"nodes": "x"}, {"nodes": [{"label": "no id"}]}, None])
def test_invalid_canvas_is_rejected(client, store, canvas):
    resp = _submit(client, name="A", canvas=canvas)
    assert resp.status_code == 400
    assert resp.get_json()["status"] == "error"
    assert _rows(store) == []


def test_steps_follow_the_connectors_not_the_drop_order():
    from apps.forge_academy.workflow_builder import generate_goal_md

    md = generate_goal_md(_canvas(edges=[("node-3", "node-1"), ("node-1", "node-2")]), "W")
    assert _steps(md) == ["Charlie", "Alpha", "Bravo"]
    assert "Next: step 2" in md


def test_unconnected_nodes_keep_drop_order_and_cycles_lose_nothing():
    from apps.forge_academy.workflow_builder import generate_goal_md

    assert _steps(generate_goal_md(_canvas(), "W")) == ["Alpha", "Bravo", "Charlie"]
    looped = generate_goal_md(_canvas(edges=[("node-1", "node-2"), ("node-2", "node-1")]), "W")
    assert sorted(_steps(looped)) == ["Alpha", "Bravo", "Charlie"]
    assert "loop" in looped


def test_labels_cannot_add_markdown_lines():
    from apps.forge_academy.workflow_builder import generate_goal_md

    md = generate_goal_md(_canvas(labels=("a\n## Injected",)), "n\n## Also")
    assert not any(line.startswith(("## Injected", "## Also")) for line in md.splitlines())


def test_page_sends_real_edges_through_the_shared_editor():
    src = TEMPLATE.read_text(encoding="utf-8")
    assert "diagram-ux-dom.js" in src and "DiagramUxDom.attach" in src
    assert "edges: []})" not in src


def test_page_never_builds_markup_from_labels():
    src = TEMPLATE.read_text(encoding="utf-8")
    assert "innerHTML" not in src
    assert "onclick=\"addPatternNode(" not in src
    assert "document.addEventListener" not in src
