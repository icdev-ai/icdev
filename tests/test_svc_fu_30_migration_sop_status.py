# CUI // SP-CTI
"""Migration canvas SOP approve/reject act only from ``pending_review`` (svc-fu-30).

R15-2 (PR #2812) put the two-person rule on the migration canvas's SOP decisions, and
named the gap this closes: ``mc_sops`` approve and reject had no status check, so an
already-rejected SOP could be approved, an approved one rejected, and a draft decided
without ever being submitted. The boundary, observability and security stores already
refuse anything but ``pending_review`` with ``Cannot <verb> from status '<s>'`` (400);
the migration store now does the same, AFTER the two-person refusal, as they order it.
"""
from __future__ import annotations

import importlib
import sqlite3

import pytest
from flask import Flask, g

PREFIX = "/migration-canvas"


@pytest.fixture()
def cv(tmp_path, monkeypatch):
    db = tmp_path / "mc.db"
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_CANVAS_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(db))
    init = importlib.import_module("tools.migration_canvas.db.init_db")
    if hasattr(init, "DB_PATH"):
        monkeypatch.setattr(init, "DB_PATH", db)
    for env_attr in [a for a in dir(init) if a.endswith("_DB_PATH_ENV")]:
        monkeypatch.setenv(getattr(init, env_attr), str(db))
    for attr in [a for a in dir(init) if a.endswith("_BACKEND") and isinstance(getattr(init, a), str)]:
        monkeypatch.setattr(init, attr, "sqlite")
    init.init_db()
    mod = importlib.import_module("tools.migration_canvas.blueprint")
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    who = {}

    @app.before_request
    def _user():
        g.current_user = who["now"]
    app.register_blueprint(mod.create_migration_blueprint(), url_prefix=PREFIX, name="svcfu30_mc")

    def as_user(uid, role="developer"):
        who["now"] = {"id": uid, "role": role}
        c = app.test_client()
        with c.session_transaction() as s:
            s["user_id"] = uid
        return c
    return {"as": as_user, "db": db}


def _sop(cv, submit=True):
    r = cv["as"]("alice").post(f"{PREFIX}/api/sops", json={"title": "Cut over", "sop_type": "custom"})
    assert r.status_code == 201, r.get_data(as_text=True)
    sid = r.get_json()["id"]
    if submit:
        assert cv["as"]("alice").post(f"{PREFIX}/api/sops/{sid}/submit").status_code == 200
    return sid


def _status(cv, sid):
    with sqlite3.connect(cv["db"]) as c:
        return c.execute("SELECT approval_status FROM mc_sops WHERE id=?", (sid,)).fetchone()[0]


def _force(cv, sid, status):
    with sqlite3.connect(cv["db"]) as c:
        c.execute("UPDATE mc_sops SET approval_status=? WHERE id=?", (status, sid))


def _decide(cv, sid, action, who="bob"):
    return cv["as"](who, "isso").post(f"{PREFIX}/api/sops/{sid}/{action}", json={"reason": "no"})


@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize("status", ["draft", "approved", "rejected", "retired"])
def test_a_decision_from_a_disallowed_status_is_refused(cv, action, status):
    sid = _sop(cv)
    _force(cv, sid, status)
    r = _decide(cv, sid, action)
    assert r.status_code == 400, r.get_data(as_text=True)
    assert r.get_json()["error"] == f"Cannot {action} from status '{status}'"
    assert _status(cv, sid) == status


def test_a_draft_never_submitted_cannot_be_approved(cv):
    sid = _sop(cv, submit=False)
    assert _decide(cv, sid, "approve").status_code == 400
    assert _status(cv, sid) == "draft"


def test_a_rejected_sop_cannot_then_be_approved_and_vice_versa(cv):
    sid = _sop(cv)
    assert _decide(cv, sid, "reject").status_code == 200
    assert _decide(cv, sid, "approve").status_code == 400
    assert _status(cv, sid) == "rejected"
    sid2 = _sop(cv)
    assert _decide(cv, sid2, "approve").status_code == 200
    assert _decide(cv, sid2, "reject").status_code == 400
    assert _status(cv, sid2) == "approved"


@pytest.mark.parametrize("action,result", [("approve", "approved"), ("reject", "rejected")])
def test_pending_review_may_be_decided(cv, action, result):
    sid = _sop(cv)
    r = _decide(cv, sid, action)
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["approval_status"] == result
    assert _status(cv, sid) == result


@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize("status", ["pending_review", "approved"])
def test_the_two_person_refusal_still_applies_first(cv, action, status):
    sid = _sop(cv)
    _force(cv, sid, status)
    r = _decide(cv, sid, action, who="alice")
    assert r.status_code == 403, r.get_data(as_text=True)
    assert _status(cv, sid) == status


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_an_unknown_sop_is_refused(cv, action):
    r = _decide(cv, "no-such-sop", action)
    assert r.status_code == 400
    assert r.get_json()["error"] == "SOP not found"
