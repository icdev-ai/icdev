# CUI // SP-CTI
"""PVM triage approve/defer: a decision role, the verified decider, pending only (R21).

``POST /api/nqe/triage-approve`` and ``/triage-defer`` took ``approved_by`` from the
body, with no role check: any caller approved or deferred a vulnerability (deferring
accepts the risk) under any name. ``/api/nqe/patch-plan`` stamped the plan's
``approved_by`` from the body too. Now:
- approve and defer require a role from ``args/security_decision_roles.yaml``;
- the decider is ``authenticated_user_id()``;
- only a ``pending`` entry is decided (404 if missing, 409 if decided);
- a patch plan is approved by the verified user only when they hold a decision
  role; anyone else's plan is unapproved.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from flask import Blueprint, Flask, g

from tools.network import vuln_triage_engine as engine
from tools.network.routes.pvm import register_pvm_routes

FORGED = "mallory@agency.gov"


def _client(user):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    bp = Blueprint("pvm_r21", __name__)
    register_pvm_routes(bp)
    app.register_blueprint(bp)
    return app.test_client()


@pytest.mark.parametrize("action,fn", [("approve", "approve_advisory"), ("defer", "defer_advisory")])
def test_a_non_decision_role_cannot_decide(action, fn):
    with patch.object(engine, fn) as m:
        r = _client({"id": "bob", "role": "developer"}).post(
            f"/api/nqe/triage-{action}", json={"advisory_id": 5, "approved_by": FORGED})
    assert r.status_code == 403
    assert not m.called


@pytest.mark.parametrize("action,fn", [("approve", "approve_advisory"), ("defer", "defer_advisory")])
def test_the_verified_user_decides(action, fn):
    with patch.object(engine, fn, return_value={"advisory_id": 5}) as m:
        r = _client({"id": "carol", "role": "isso"}).post(
            f"/api/nqe/triage-{action}", json={"advisory_id": 5, "approved_by": FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert m.call_args.args == (5, "carol")


@pytest.mark.parametrize("exc,status", [(LookupError("none"), 404), (ValueError("decided"), 409)])
def test_missing_or_decided_entries_are_refused(exc, status):
    with patch.object(engine, "approve_advisory", side_effect=exc):
        r = _client({"id": "carol", "role": "isso"}).post("/api/nqe/triage-approve", json={"advisory_id": 5})
    assert r.status_code == status


@pytest.mark.parametrize("status", ["approved", "deferred"])
@pytest.mark.parametrize("fn", ["approve_advisory", "defer_advisory"])
def test_the_engine_decides_only_a_pending_entry(fn, status):
    with patch.object(engine, "_require_pending", wraps=engine._require_pending), \
            patch.object(engine, "get_connection") as gc:
        gc.return_value.execute.return_value.fetchone.return_value = {"status": status}
        with pytest.raises(ValueError, match="only a pending entry"):
            getattr(engine, fn)(5, "carol")
    assert not [c for c in gc.return_value.execute.call_args_list if "UPDATE" in c.args[0]]


def test_the_engine_refuses_a_missing_entry():
    with patch.object(engine, "get_connection") as gc:
        gc.return_value.execute.return_value.fetchone.return_value = None
        with pytest.raises(LookupError):
            engine.approve_advisory(5, "carol")


@pytest.mark.parametrize("role,expected", [("isso", "carol"), ("developer", None)])
def test_a_patch_plan_is_approved_only_by_a_verified_decision_role(role, expected):
    with patch("tools.network.patch_planner.create_patch_plan", return_value={"ok": True}) as m:
        r = _client({"id": "carol", "role": role}).post("/api/nqe/patch-plan", json={"approved_by": FORGED})
    assert r.status_code == 200
    assert m.call_args.kwargs["approved_by"] == expected


@pytest.mark.parametrize("fn", ["approve_advisory", "defer_advisory"])
def test_a_concurrent_decision_loses_the_race_cleanly(fn):
    """Review round 16: the pending check and the UPDATE were separate statements.
    The UPDATE now carries `AND status='pending'`; a 0-row result (someone else
    decided first) raises before the audit row or the commit."""
    with patch.object(engine, "_require_pending"), patch.object(engine, "get_connection") as gc:
        conn = gc.return_value
        conn.execute.return_value.rowcount = 0
        with pytest.raises(ValueError, match="concurrently"):
            getattr(engine, fn)(5, "carol")
    update = [c for c in conn.execute.call_args_list if "UPDATE" in c.args[0]]
    assert "status='pending'" in update[0].args[0]
    assert not conn.commit.called


# ── R32: re-scoring keeps a human decision; scoring is gated ─────────────────

_TRIAGE_DDL = """CREATE TABLE nc_triage_queue (
    id TEXT PRIMARY KEY, advisory_id TEXT NOT NULL UNIQUE, priority_score REAL NOT NULL,
    kev_exploited INTEGER, asset_criticality_norm REAL, network_exposure_norm REAL,
    temporal_urgency REAL, rank INTEGER, rationale_json TEXT, status TEXT, auto_approved INTEGER,
    approved_by TEXT, approved_at TEXT, created_at TEXT, updated_at TEXT)"""


def _row(status="approved", auto=1, by="auto-triage", score=0.9):
    return {"advisory_id": "5", "priority_score": score, "kev_exploited": 1, "asset_criticality_norm": 0.5,
            "network_exposure_norm": 0.5, "temporal_urgency": 0.5, "rank": 1, "rationale_json": "{}",
            "status": status, "auto_approved": auto, "approved_by": by, "approved_at": "t"}


@pytest.fixture()
def triage_db():
    import sqlite3
    from tools.db.storage import StorageConnection
    raw = sqlite3.connect(":memory:")
    raw.row_factory = sqlite3.Row
    raw.execute(_TRIAGE_DDL)
    yield raw, StorageConnection(raw, "sqlite")
    raw.close()


def _decide_by_hand(raw):
    raw.execute("INSERT INTO nc_triage_queue (advisory_id, priority_score, status, auto_approved, approved_by) "
                "VALUES ('5', 0.2, 'deferred', 0, 'carol') ON CONFLICT(advisory_id) DO UPDATE SET "
                "status='deferred', auto_approved=0, approved_by='carol'")


def _state(raw):
    return dict(raw.execute("SELECT status, auto_approved, approved_by, priority_score FROM nc_triage_queue").fetchone())


def test_rescoring_keeps_a_human_decision(triage_db):
    raw, conn = triage_db
    _decide_by_hand(raw)
    engine._upsert_triage_row(conn, _row())
    st = _state(raw)
    assert (st["status"], st["auto_approved"], st["approved_by"]) == ("deferred", 0, "carol")
    assert st["priority_score"] == 0.9  # the scoring is still refreshed


def test_an_undecided_row_is_still_replaced(triage_db):
    raw, conn = triage_db
    engine._upsert_triage_row(conn, _row(status="pending", auto=0, by=None, score=0.3))
    engine._upsert_triage_row(conn, _row())
    st = _state(raw)
    assert (st["status"], st["auto_approved"], st["approved_by"]) == ("approved", 1, "auto-triage")


def test_a_decision_landing_between_read_and_write_survives(triage_db):
    """Reviewer, round 17 (reproduced): the upsert READ the row, then wrote an
    unconditional INSERT OR REPLACE. A person deferring in between was overwritten by
    an auto-approval. The stickiness now lives in the write itself."""
    raw, conn = triage_db
    engine._upsert_triage_row(conn, _row(status="pending", auto=0, by=None, score=0.3))
    real = conn.execute
    fired = []

    def racing(sql, *a, **k):
        if not fired and not sql.lstrip().upper().startswith("SELECT"):
            fired.append(1)
            _decide_by_hand(raw)  # the human decides just before the re-score writes
        return real(sql, *a, **k)
    conn.execute = racing
    engine._upsert_triage_row(conn, _row())
    st = _state(raw)
    assert (st["status"], st["auto_approved"], st["approved_by"]) == ("deferred", 0, "carol")


def test_scoring_needs_a_decision_role():
    with patch("tools.network.vuln_triage_engine.score_advisories") as m:
        r = _client({"id": "bob", "role": "developer"}).post("/api/nqe/score-triage", json={})
    assert r.status_code == 403 and not m.called
