"""AI Augmentation send-to-kanban must not seed an epic for an empty phase.

The AI-ify canvas seeded a chore epic for phases with {"opportunity_count": 0};
the runner dispatched aiify-rm-adfa7-p1-epic and aiify-rm-adfa7-p2-epic, each
session had nothing to do, produced no commits, and was parked for a human.
The AI-ify route was fixed in aiify-rm-adfa7-p1-epic; this pins the identical
code path in the AI Augmentation canvas.
"""
from __future__ import annotations

import json

import pytest


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(tmp_path / "icdev.db"))

    from flask import Flask
    import tools.ai_augmentation.blueprint as bp
    import tools.db.storage as storage

    canvas_db = tmp_path / "aac.db"
    board_db = tmp_path / "board.db"
    orig_get = storage.get_connection

    monkeypatch.setattr(bp, "_INIT_DONE", True)
    monkeypatch.setattr(bp, "_conn", lambda: orig_get(db_path=str(canvas_db)))
    # The route imports get_connection from tools.db.storage at call time.
    monkeypatch.setattr(storage, "get_connection",
                        lambda *a, **k: orig_get(db_path=str(board_db)))

    conn = orig_get(db_path=str(canvas_db))
    try:
        conn.execute("CREATE TABLE aac_roadmaps (id INTEGER PRIMARY KEY, scan_id INTEGER NOT NULL, roadmap_id TEXT NOT NULL, title TEXT NOT NULL, phases TEXT)")  # noqa: E501
        conn.execute("CREATE TABLE aac_scores (score_id INTEGER PRIMARY KEY, opportunity_id INTEGER NOT NULL, composite_score REAL, value_score REAL, feasibility_score REAL, risk_score REAL)")  # noqa: E501
        conn.execute("CREATE TABLE aac_audit_log (id INTEGER PRIMARY KEY, event_type TEXT NOT NULL, scan_id INTEGER, actor TEXT NOT NULL DEFAULT 'system', detail TEXT)")  # noqa: E501
        conn.execute(
            "INSERT INTO aac_roadmaps (roadmap_id, scan_id, title, phases) VALUES (%s, %s, %s, %s)",
            ("rm-emptyph01", 1, "Empty-phase roadmap", json.dumps(_PHASES)),
        )
        conn.commit()
    finally:
        conn.close()

    conn = orig_get(db_path=str(board_db))
    try:
        conn.execute("CREATE TABLE kanban_tasks (id TEXT PRIMARY KEY, title TEXT, "
                     "description TEXT, task_type TEXT, priority TEXT, status TEXT, "
                     "executor_type TEXT, depends_on_task_id TEXT)")
        conn.commit()
    finally:
        conn.close()

    app = Flask(__name__)
    app.register_blueprint(bp.aac_bp)

    def board():
        c = orig_get(db_path=str(board_db))
        try:
            return {r["id"]: r["depends_on_task_id"] for r in
                    c.execute("SELECT id, depends_on_task_id FROM kanban_tasks").fetchall()}
        finally:
            c.close()

    return app, board


_PHASES = [
    {"phase_id": "P1", "label": "P1 — Quick Wins", "opportunities": [],
     "total_effort_days": 0},
    {"phase_id": "P2", "label": "P2 — Core Modernization",
     "opportunities": [{"opportunity_id": 7}], "total_effort_days": 3},
    {"phase_id": "P3", "label": "P3 — Long-Horizon", "opportunities": [],
     "total_effort_days": 0},
]


def _post(app, phase_id):
    return app.test_client().post(
        "/ai-augmentation/api/send-to-kanban",
        json={"roadmap_id": "rm-emptyph01", "phase_id": phase_id},
    )


def test_empty_phases_seed_no_epic(env):
    app, board = env
    resp = _post(app, "all")
    assert resp.status_code == 200, resp.get_data(as_text=True)

    tasks = board()
    epics = sorted(t for t in tasks if t.endswith("-epic"))
    assert epics == ["aac-rm-empty-p2-epic"]
    # The only epic heads the chain — it must not depend on a skipped one.
    assert tasks["aac-rm-empty-p2-epic"] is None
    assert resp.get_json()["epics"] == 1


def test_single_empty_phase_creates_nothing(env):
    app, board = env
    resp = _post(app, "P1")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert board() == {}
    assert resp.get_json()["created"] == 0
