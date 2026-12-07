# CUI // SP-CTI
"""Data canvas SOP decisions need a decision role and the verified decider (R17).

``POST /data/api/sops/<id>/approve`` needed only a login, took ``approver`` from the
request body, and had no role, two-person or status check. ``PUT /data/api/sops/<id>``
had no status lock and wrote the ``approver`` column from the body. ``/retire`` and
``DELETE`` were equally open.

Now:
- content edits, submit and delete apply to ``draft`` only (a rejection returns it there);
- approve/reject and retire require a role from ``args/security_decision_roles.yaml``;
- approve/reject apply to ``pending_review`` only, and retire to ``approved`` only;
- the decider is ``authenticated_user_id()``;
- whoever created, edited or submitted the SOP may not decide it;
- a rejection needs a reason.
"""
from __future__ import annotations

import importlib
import sys

import pytest
from flask import Flask, g

FORGED = "mallory-chose-this"


_BP_MODULES = ("tools.data_canvas.blueprint", "icdev.tools.data_canvas.blueprint")


@pytest.fixture(autouse=True)
def _leave_no_blueprint_import():
    """The blueprint binds ``get_connection`` at import, and other suites
    (test_data_lineage_route) patch it by being the first importer. Leave the
    module unimported if it was, so this file does not reorder them."""
    loaded = {m for m in _BP_MODULES if m in sys.modules}
    yield
    for m in _BP_MODULES:
        if m not in loaded:
            sys.modules.pop(m, None)


@pytest.fixture()
def ddc(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_DATA_CANVAS_ENABLED", "true")
    initmod = importlib.import_module("tools.data_canvas.db.init_db")
    monkeypatch.setattr(initmod, "DB_PATH", tmp_path / "ddc.db")
    monkeypatch.setattr(initmod, "_DDC_BACKEND", "sqlite")
    bpmod = importlib.import_module("tools.data_canvas.blueprint")
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    current = {}

    @app.before_request
    def _hook():
        if current.get("user"):
            g.current_user = current["user"]

    app.register_blueprint(bpmod.create_data_canvas_blueprint(), url_prefix="/data")

    def as_user(uid, role="developer"):
        current["user"] = {"id": uid, "role": role}
        c = app.test_client()
        with c.session_transaction() as s:
            s["user_id"] = uid
        return c

    def row(sid):
        conn = initmod.get_connection()
        try:
            r = conn.execute("SELECT status, approver, title FROM ddc_sops WHERE id=?", (sid,)).fetchone()
        finally:
            conn.close()
        return None if r is None else tuple(r)

    def set_status(sid, status):
        conn = initmod.get_connection()
        try:
            conn.execute("UPDATE ddc_sops SET status=? WHERE id=?", (status, sid))
            conn.commit()
        finally:
            conn.close()

    def new_sop(author="alice", status=None):
        r = as_user(author).post("/data/api/sops", json={"title": "t", "approver": FORGED})
        assert r.status_code == 201, r.get_data(as_text=True)
        sid = r.get_json()["id"]
        if status:
            set_status(sid, status)
        return sid

    return as_user, new_sop, row


def test_create_and_update_never_take_the_approver_from_the_body(ddc):
    as_user, new_sop, row = ddc
    sid = new_sop()
    assert row(sid)[1] == ""
    assert as_user("alice").put(f"/data/api/sops/{sid}",
                                json={"title": "t2", "approver": FORGED}).status_code == 200
    assert row(sid)[1:] == ("", "t2")


@pytest.mark.parametrize("status", ["pending_review", "approved", "retired"])
def test_content_is_locked_once_submitted(ddc, status):
    as_user, new_sop, row = ddc
    sid = new_sop(status=status)
    assert as_user("alice").put(f"/data/api/sops/{sid}", json={"title": "changed"}).status_code == 409
    assert as_user("alice").delete(f"/data/api/sops/{sid}").status_code == 409
    assert row(sid) == (status, "", "t")


def test_approve_needs_a_decision_role(ddc):
    as_user, new_sop, row = ddc
    sid = new_sop(status="pending_review")
    r = as_user("bob", role="developer").post(f"/data/api/sops/{sid}/approve",
                                              json={"action": "approved", "approver": FORGED})
    assert r.status_code == 403
    assert row(sid)[:2] == ("pending_review", "")


def test_full_flow_records_the_verified_approver(ddc):
    as_user, new_sop, row = ddc
    sid = new_sop("alice")
    assert as_user("alice").post(f"/data/api/sops/{sid}/submit", json={"reviewer": FORGED}).status_code == 200
    r = as_user("bob", role="isso").post(f"/data/api/sops/{sid}/approve",
                                         json={"action": "approved", "approver": FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert row(sid)[:2] == ("approved", "bob")


@pytest.mark.parametrize("contributor", ["creator", "submitter"])
def test_a_contributor_cannot_decide(ddc, contributor):
    as_user, new_sop, row = ddc
    sid = new_sop("alice")
    submitter = "alice" if contributor == "creator" else "carol"
    if contributor == "creator":
        as_user("alice").post(f"/data/api/sops/{sid}/submit")
        decider = "alice"
    else:
        as_user(submitter).post(f"/data/api/sops/{sid}/submit")
        decider = "carol"
    r = as_user(decider, role="isso").post(f"/data/api/sops/{sid}/approve", json={"action": "approved"})
    assert r.status_code == 403
    assert row(sid)[0] == "pending_review"


@pytest.mark.parametrize("status", ["draft", "approved", "retired"])
def test_only_pending_review_can_be_decided(ddc, status):
    as_user, new_sop, row = ddc
    sid = new_sop(status=status)
    r = as_user("bob", role="isso").post(f"/data/api/sops/{sid}/approve", json={"action": "approved"})
    assert r.status_code == 409
    assert row(sid)[0] == status


def test_reject_needs_a_reason_and_returns_to_draft(ddc):
    as_user, new_sop, row = ddc
    sid = new_sop(status="pending_review")
    bob = as_user("bob", role="isso")
    assert bob.post(f"/data/api/sops/{sid}/approve", json={"action": "rejected"}).status_code == 400
    assert bob.post(f"/data/api/sops/{sid}/approve",
                    json={"action": "rejected", "comment": "gaps"}).status_code == 200
    assert row(sid)[:2] == ("draft", "")


def test_retire_needs_a_decision_role_and_an_approved_sop(ddc):
    as_user, new_sop, row = ddc
    sid = new_sop(status="approved")
    assert as_user("bob", role="developer").post(f"/data/api/sops/{sid}/retire").status_code == 403
    draft = new_sop()
    assert as_user("bob", role="isso").post(f"/data/api/sops/{draft}/retire").status_code == 409
    assert as_user("bob", role="isso").post(f"/data/api/sops/{sid}/retire").status_code == 200
    assert row(sid)[0] == "retired"
