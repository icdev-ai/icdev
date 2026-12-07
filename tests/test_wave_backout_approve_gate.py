# CUI // SP-CTI
"""A wave's backout plan is HITL-approved by a decision role, as the verified user, once (R27).

``POST /migration-canvas/api/server-migration/<sid>/waves/<wid>/backout/approve`` took the
approver from the body's ``user`` key (a key the request-identity census does not know)
with no role check. It also re-approved an already-approved plan. Now:
- it needs a role from ``args/security_decision_roles.yaml``;
- the approver is ``authenticated_user_id()``;
- ``approve_backout_section`` refuses a missing approver;
- an already-approved section returns 409. Editing it reopens it, as before.
"""
from __future__ import annotations

import sqlite3
import uuid
from unittest.mock import patch

import pytest
from flask import Flask, g

FORGED = "mallory"


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("MC_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_CANVAS_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("MC_DB_PATH", str(tmp_path / "mc.db"))
    from tools.migration_canvas import wave_planner as wp
    sid = "sess-" + uuid.uuid4().hex[:8]
    wp.upsert_backout_section(sid, "w1")
    return wp, sid


def test_the_store_approves_once_and_an_edit_reopens(store):
    wp, sid = store
    assert wp.approve_backout_section(sid, "w1", user="carol")["approved_by"] == "carol"
    with pytest.raises(wp.BackoutAlreadyApproved):
        wp.approve_backout_section(sid, "w1", user="dave")
    assert wp.get_backout_section(sid, "w1")["approved_by"] == "carol"
    wp.upsert_backout_section(sid, "w1", {"snapshot_prerequisites": ["x"], "decision_points": [],
                                          "go_no_go_criteria": [], "recovery_steps": []})
    assert wp.approve_backout_section(sid, "w1", user="dave")["approved_by"] == "dave"


def test_the_store_needs_an_approver(store):
    wp, sid = store
    with pytest.raises(ValueError, match="approver is required"):
        wp.approve_backout_section(sid, "w1", user="")
    assert wp.get_backout_section(sid, "w1")["approved"] is False


def test_no_section_is_none(store):
    wp, sid = store
    assert wp.approve_backout_section(sid, "missing", user="carol") is None


# ── the route ───────────────────────────────────────────────────────────────

URL = "/migration-canvas/api/server-migration/s1/waves/w1/backout/approve"


def _client(user, monkeypatch, tmp_path):
    from tools.db.storage import StorageConnection
    from tools.migration_canvas import blueprint as bpmod
    from tools.migration_canvas.db import init_db as init_mod

    db = tmp_path / "audit.db"
    c = sqlite3.connect(db)
    # The schema of record's shape (schema drift census).
    c.execute('CREATE TABLE IF NOT EXISTS mc_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, design_id TEXT, '
              '"user" TEXT DEFAULT \'\', action TEXT NOT NULL, detail TEXT, '
              "classification TEXT DEFAULT 'CUI // SP-CTI', created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    c.commit()
    c.close()
    monkeypatch.setattr(init_mod, "get_connection", lambda: StorageConnection(sqlite3.connect(db), "sqlite"))
    monkeypatch.setattr(init_mod, "init_db", lambda: None)
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        g.current_user = user

    app.register_blueprint(bpmod.create_migration_blueprint(), url_prefix="/migration-canvas", name="r27_mc")
    cl = app.test_client()
    with cl.session_transaction() as s:
        s["user_id"] = user["id"]
    return cl


def test_a_non_decision_role_cannot_approve(monkeypatch, tmp_path):
    from tools.migration_canvas import wave_planner as wp
    with patch.object(wp, "approve_backout_section") as m:
        r = _client({"id": "bob", "role": "developer"}, monkeypatch, tmp_path).post(URL, json={"user": FORGED})
    assert r.status_code == 403 and not m.called


def test_the_verified_user_approves(monkeypatch, tmp_path):
    from tools.migration_canvas import wave_planner as wp
    with patch.object(wp, "approve_backout_section", return_value={"approved": True}) as m:
        r = _client({"id": "carol", "role": "isso"}, monkeypatch, tmp_path).post(URL, json={"user": FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert m.call_args.args == ("s1", "w1", "carol")


def test_an_approved_plan_is_a_409(monkeypatch, tmp_path):
    from tools.migration_canvas import wave_planner as wp
    with patch.object(wp, "approve_backout_section", side_effect=wp.BackoutAlreadyApproved("already")):
        r = _client({"id": "carol", "role": "isso"}, monkeypatch, tmp_path).post(URL, json={})
    assert r.status_code == 409


def test_a_concurrent_approval_loses_the_race_cleanly(store, monkeypatch):
    """Review round 16: the read-then-write raced. The UPDATE now carries
    `approved = 0`; if another request approved in between, this one is refused
    and the first approver stays on record."""
    wp, sid = store
    real_get = wp.get_backout_section
    calls = {"n": 0}

    def stale_read(session_id, wave_id):
        calls["n"] += 1
        if calls["n"] == 1:  # what this request read: not yet approved...
            row = real_get(session_id, wave_id)
            # ...then a rival request approves before this one writes
            conn = wp._conn()
            conn.execute("UPDATE mc_wave_backout SET approved=1, approved_by='dave' WHERE session_id=%s", (sid,))
            conn.commit()
            conn.close()
            return row
        return real_get(session_id, wave_id)

    monkeypatch.setattr(wp, "get_backout_section", stale_read)
    with pytest.raises(wp.BackoutAlreadyApproved, match="concurrently"):
        wp.approve_backout_section(sid, "w1", user="carol")
    assert real_get(sid, "w1")["approved_by"] == "dave"
