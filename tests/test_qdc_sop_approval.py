# CUI // SP-CTI
"""QDC SOP approval needs a decision role and the verified decider (R16).

``PUT /quality/api/sops/<id>`` set ``approval_status`` (including ``approved``) and
``approved_by`` straight from the request body, so any signed-in user could approve a
SOP under any name, and approved content stayed editable.

Now PUT edits content only while the SOP is draft or rejected and refuses the decision
fields; ``/submit`` sends it for review; ``/approve`` and ``/reject`` require a role
from ``args/security_decision_roles.yaml``, act only on ``pending_review``, record
``authenticated_user_id()`` and refuse whoever edited or submitted it.
"""
from __future__ import annotations

import importlib
import uuid
from pathlib import Path

import pytest
from flask import Flask, g

REPO = Path(__file__).resolve().parents[1]
FORGED = "mallory-chose-this"


@pytest.fixture()
def qdc(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.delenv("ICDEV_AUTH_BYPASS", raising=False)
    monkeypatch.delenv("ICDEV_DASHBOARD_API_KEY", raising=False)
    initmod = importlib.import_module("tools.qdc_canvas.db.init_db")
    monkeypatch.setattr(initmod, "DB_PATH", tmp_path / "qdc.db")
    initmod.init_db()
    bpmod = importlib.import_module("tools.qdc_canvas.blueprint")
    app = Flask(__name__)
    app.secret_key = "k"
    current = {}

    @app.before_request
    def _hook():
        if current.get("user"):
            g.current_user = current["user"]

    app.register_blueprint(bpmod.qdc_bp)

    def as_user(uid, role="developer"):
        current["user"] = {"id": uid, "role": role}
        c = app.test_client()
        with c.session_transaction() as s:
            s["user_id"] = uid
        return c

    def new_sop(status="draft"):
        sid = "sop-" + uuid.uuid4().hex[:8]
        conn = initmod.get_connection()
        try:
            conn.execute("INSERT INTO qdc_sops (id, sop_number, title, body_markdown, approval_status) "
                         "VALUES (%s,%s,%s,%s,%s)", (sid, "SOP-T", "t", "body", status))
            conn.commit()
        finally:
            conn.close()
        return sid

    def row(sid):
        conn = initmod.get_connection()
        try:
            r = conn.execute("SELECT approval_status, approved_by, body_markdown FROM qdc_sops WHERE id = %s",
                             (sid,)).fetchone()
        finally:
            conn.close()
        return tuple(r)

    return as_user, new_sop, row


def test_put_cannot_approve(qdc):
    as_user, new_sop, row = qdc
    sid = new_sop("pending_review")
    r = as_user("alice").put(f"/quality/api/sops/{sid}",
                             json={"approval_status": "approved", "approved_by": FORGED})
    assert r.status_code == 400
    assert row(sid)[:2] == ("pending_review", None)


@pytest.mark.parametrize("status", ["pending_review", "approved"])
def test_content_is_locked_in_review_and_once_approved(qdc, status):
    as_user, new_sop, row = qdc
    sid = new_sop(status)
    r = as_user("alice").put(f"/quality/api/sops/{sid}", json={"body_markdown": "changed"})
    assert r.status_code == 409
    assert row(sid)[2] == "body"


@pytest.mark.parametrize("status", ["draft", "rejected"])
def test_content_is_editable_before_review_and_after_rejection(qdc, status):
    as_user, new_sop, row = qdc
    sid = new_sop(status)
    assert as_user("alice").put(f"/quality/api/sops/{sid}", json={"body_markdown": "v2"}).status_code == 200
    assert row(sid)[2] == "v2"


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_deciding_needs_a_decision_role(qdc, action):
    as_user, new_sop, row = qdc
    sid = new_sop("pending_review")
    r = as_user("bob", role="developer").post(f"/quality/api/sops/{sid}/{action}", json={"reason": "r"})
    assert r.status_code == 403
    assert row(sid)[0] == "pending_review"


def test_full_flow_records_the_verified_approver(qdc):
    as_user, new_sop, row = qdc
    sid = new_sop("draft")
    alice = as_user("alice")
    assert alice.put(f"/quality/api/sops/{sid}", json={"body_markdown": "v2"}).status_code == 200
    assert alice.post(f"/quality/api/sops/{sid}/submit").status_code == 200
    r = as_user("bob", role="isso").post(f"/quality/api/sops/{sid}/approve", json={"approved_by": FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert row(sid)[:2] == ("approved", "bob")


def test_the_author_cannot_approve_their_own_sop(qdc):
    as_user, new_sop, row = qdc
    sid = new_sop("draft")
    as_user("alice", role="isso").post(f"/quality/api/sops/{sid}/submit")
    r = as_user("alice", role="isso").post(f"/quality/api/sops/{sid}/approve")
    assert r.status_code == 403
    assert row(sid)[0] == "pending_review"


@pytest.mark.parametrize("status", ["draft", "approved", "rejected"])
def test_only_pending_review_can_be_decided(qdc, status):
    as_user, new_sop, row = qdc
    sid = new_sop(status)
    r = as_user("bob", role="isso").post(f"/quality/api/sops/{sid}/approve")
    assert r.status_code == 409
    assert row(sid)[0] == status


def test_reject_needs_a_reason_and_clears_the_approver(qdc):
    as_user, new_sop, row = qdc
    sid = new_sop("pending_review")
    bob = as_user("bob", role="isso")
    assert bob.post(f"/quality/api/sops/{sid}/reject", json={}).status_code == 400
    assert bob.post(f"/quality/api/sops/{sid}/reject", json={"reason": "gaps"}).status_code == 200
    assert row(sid)[:2] == ("rejected", None)
