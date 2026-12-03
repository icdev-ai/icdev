"""send-to-kanban must not seed an epic for a phase with zero opportunities.

An empty phase's epic is a chore with nothing to do: the runner dispatched
aiify-rm-adfa7-p1-epic and aiify-rm-0646f-p1-epic ({"opportunity_count": 0}),
each session produced no commits, and the task was parked for a human.
"""
from __future__ import annotations

import json

import pytest


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(tmp_path / "icdev.db"))
    monkeypatch.setenv("AIIFY_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("AIIFY_DB_PATH", str(tmp_path / "aiify_canvas.db"))

    from flask import Flask, g, request
    import tools.aiify.blueprint as bp
    import tools.aiify.db.init_db as init_db
    from tools.db.storage import get_canvas_connection

    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "aiify_canvas.db")
    monkeypatch.setattr(bp, "_INIT_DONE", False)
    monkeypatch.setattr(bp, "_conn", lambda: get_canvas_connection("AIIFY_DB_PATH"))

    app = Flask(__name__)
    app.secret_key = "test-secret"

    @app.before_request
    def _fake_auth():
        role = request.headers.get("X-Test-Role")
        if role:
            g.current_user = {"id": "u-test", "role": role, "tenant_id": "t-test"}

    app.register_blueprint(bp.aiify_bp)
    return app


@pytest.fixture
def captured(monkeypatch):
    """Capture the specs handed to the canonical seeder instead of writing them."""
    import tools.kanban.task_factory as tf

    seen: list[dict] = []

    def _fake_create_tasks(specs, *a, **k):
        seen.extend(specs)
        return [s["id"] for s in specs]

    monkeypatch.setattr(tf, "create_tasks", _fake_create_tasks)
    return seen


def _seed(phases):
    import tools.aiify.db.init_db as init_db
    from tools.db.storage import get_canvas_connection

    init_db.init_db()
    conn = get_canvas_connection("AIIFY_DB_PATH")
    try:
        conn.execute(
            "INSERT INTO aiify_scans (scan_id, input_type, input_ref, status) "
            "VALUES (%s, %s, %s, %s)",
            (1, "path", "tools/demo", "completed"),
        )
        conn.execute(
            "INSERT INTO aiify_roadmaps (scan_id, roadmap_id, title, phases) "
            "VALUES (%s, %s, %s, %s)",
            (1, "rm-emptyph01", "Demo roadmap", json.dumps(phases)),
        )
        conn.commit()
    finally:
        conn.close()


def _post(app, phase_id):
    return app.test_client().post(
        "/ai-ify/api/send-to-kanban",
        headers={"X-Test-Role": "admin"},
        json={"roadmap_id": "rm-emptyph01", "phase_id": phase_id},
    )


_PHASES = [
    {"phase_id": "P1", "label": "P1 — Quick Wins", "opportunities": [],
     "total_effort_days": 0},
    {"phase_id": "P2", "label": "P2 — Core Modernization",
     "opportunities": [{"opportunity_id": 7}], "total_effort_days": 3},
    {"phase_id": "P3", "label": "P3 — Long-Horizon", "opportunities": [],
     "total_effort_days": 0},
]


def test_empty_phases_seed_no_epic(app, captured):
    _seed(_PHASES)
    resp = _post(app, "all")
    assert resp.status_code == 200, resp.get_data(as_text=True)

    epics = [s for s in captured if s["id"].endswith("-epic")]
    assert [e["id"] for e in epics] == ["aiify-rm-empty-p2-epic"]
    # The only epic is first in the chain — it must not depend on a skipped one.
    assert epics[0]["depends_on_task_id"] is None
    assert resp.get_json()["epics"] == 1


def test_single_empty_phase_creates_nothing(app, captured):
    _seed(_PHASES)
    resp = _post(app, "P1")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert captured == []
    assert resp.get_json()["created"] == 0


def _dry_run(app, phase_id):
    return app.test_client().post(
        "/ai-ify/api/prd-dry-run",
        headers={"X-Test-Role": "admin"},
        json={"roadmap_id": "rm-emptyph01", "phase_id": phase_id},
    )


def test_dry_run_previews_no_epic_for_empty_phase(app, monkeypatch):
    """The preview must agree with the seeder: no epic for an empty phase.

    aiify-rm-0646f-p2-epic: the dry-run still listed an epic the seeder no
    longer creates, so the preview promised a task that could only fail.
    """
    import tools.aiify.blueprint as bp

    monkeypatch.setattr(bp, "load_engine_enrichment",
                        lambda **k: {"innovation": [], "research": [], "creative": []})
    _seed(_PHASES)
    resp = _dry_run(app, "P3")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["tasks"] == []

    resp = _dry_run(app, "P2")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    ids = [t["id"] for t in resp.get_json()["tasks"]]
    assert ids[0] == "aiify-rm-empty-p2-epic"
