# CUI // SP-CTI
"""A server-migration ERB is decided by a verified decision role, not saved "approved" (R23).

``POST /migration-canvas/api/server-migration/<sid>/erb`` replaced the ERB with
``approval_status`` and ``approver`` taken from the body. The wizard offered
"Approved" in a dropdown, so anyone could save an ERB approved under any name. Now:
- a save is always a ``pending`` (re)submission with no approver;
- ``POST …/erb/decision`` (``approved|rejected``) requires a role from
  ``args/security_decision_roles.yaml``;
- it decides only a ``pending`` ERB, records the verified approver, and needs a
  reason to reject.
"""
from __future__ import annotations

import sqlite3

import pytest
from flask import Flask, g

FORGED = "mallory"


@pytest.fixture()
def mc(tmp_path, monkeypatch):
    from tools.db.storage import StorageConnection
    from tools.migration_canvas import blueprint as bpmod
    from tools.migration_canvas.db import init_db as init_mod

    db = tmp_path / "mc.db"
    c = sqlite3.connect(db)
    c.executescript("""
        CREATE TABLE mc_srv_sessions (id TEXT PRIMARY KEY, updated_at TEXT);
        CREATE TABLE mc_srv_erb_metadata (
            id TEXT PRIMARY KEY, session_id TEXT, change_type TEXT, risk_tier TEXT,
            business_justification TEXT, technical_summary TEXT, impact_summary TEXT,
            rollback_plan TEXT, mw_start TEXT, mw_end TEXT, go_nogo_criteria TEXT,
            requestor TEXT, approver TEXT, approval_status TEXT, created_at TEXT, updated_at TEXT);
        CREATE TABLE mc_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, design_id TEXT, "user" TEXT DEFAULT '', action TEXT NOT NULL, detail TEXT, classification TEXT DEFAULT 'CUI // SP-CTI', created_at TEXT DEFAULT CURRENT_TIMESTAMP);  -- the schema of record's shape (drift census)
        INSERT INTO mc_srv_sessions (id) VALUES ('s1');
    """)
    c.commit()
    c.close()
    def _conn():
        raw = sqlite3.connect(db)
        raw.row_factory = sqlite3.Row
        return StorageConnection(raw, "sqlite")

    monkeypatch.setattr(init_mod, "get_connection", _conn)
    monkeypatch.setattr(init_mod, "init_db", lambda: None)

    def client(user):
        app = Flask(__name__)
        app.config.update(TESTING=True, SECRET_KEY="k")

        @app.before_request
        def _hook():
            g.current_user = user

        app.register_blueprint(bpmod.create_migration_blueprint(), url_prefix="/migration-canvas",
                               name="r23_mc")
        cl = app.test_client()
        with cl.session_transaction() as s:
            s["user_id"] = user["id"]
        return cl

    def erb():
        c = sqlite3.connect(db)
        try:
            return c.execute("SELECT approval_status, approver FROM mc_srv_erb_metadata").fetchone()
        finally:
            c.close()

    return client, erb


URL = "/migration-canvas/api/server-migration/s1/erb"


def test_a_save_is_always_pending_with_no_approver(mc):
    client, erb = mc
    r = client({"id": "alice", "role": "developer"}).post(
        URL, json={"change_type": "x", "approval_status": "approved", "approver": FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert erb() == ("pending", "")


def test_deciding_needs_a_decision_role(mc):
    client, erb = mc
    client({"id": "alice", "role": "developer"}).post(URL, json={})
    r = client({"id": "bob", "role": "developer"}).post(URL + "/decision", json={"decision": "approved"})
    assert r.status_code == 403
    assert erb() == ("pending", "")


def test_the_verified_user_approves(mc):
    client, erb = mc
    client({"id": "alice", "role": "developer"}).post(URL, json={})
    r = client({"id": "carol", "role": "isso"}).post(URL + "/decision",
                                                     json={"decision": "approved", "approver": FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert erb() == ("approved", "carol")


def test_only_a_pending_erb_is_decided_and_a_resave_reopens_it(mc):
    client, erb = mc
    isso = client({"id": "carol", "role": "isso"})
    assert isso.post(URL + "/decision", json={"decision": "approved"}).status_code == 404
    client({"id": "alice", "role": "developer"}).post(URL, json={})
    assert isso.post(URL + "/decision", json={"decision": "approved"}).status_code == 200
    assert isso.post(URL + "/decision", json={"decision": "rejected", "reason": "r"}).status_code == 409
    client({"id": "alice", "role": "developer"}).post(URL, json={"change_type": "edited"})
    assert erb() == ("pending", "")


def test_reject_needs_a_reason(mc):
    client, erb = mc
    client({"id": "alice", "role": "developer"}).post(URL, json={})
    isso = client({"id": "carol", "role": "isso"})
    assert isso.post(URL + "/decision", json={"decision": "rejected"}).status_code == 400
    assert isso.post(URL + "/decision", json={"decision": "rejected", "reason": "no rollback"}).status_code == 200
    assert erb() == ("rejected", "carol")


def test_the_pending_condition_is_in_the_update(mc, monkeypatch):
    """Review round 16: the check and the UPDATE were separate, so two concurrent
    decisions could both write. Simulate the loser: the row is pending when read,
    already decided when written -- the UPDATE matches nothing and the route says 409."""
    client, erb = mc
    client({"id": "alice", "role": "developer"}).post(URL, json={})
    from tools.migration_canvas.db import init_db as init_mod
    real = init_mod.get_connection

    class Racing:
        def __init__(self):
            self._c = real()

        def execute(self, sql, params=()):
            if sql.lstrip().startswith("UPDATE mc_srv_erb_metadata SET approval_status"):
                rival = real()  # another request, on its own connection, decides first
                rival.execute("UPDATE mc_srv_erb_metadata SET approval_status='approved', approver='dave'")
                rival.commit()
                rival.close()
            return self._c.execute(sql, params)

        def __getattr__(self, name):
            return getattr(self._c, name)

    monkeypatch.setattr(init_mod, "get_connection", Racing)
    r = client({"id": "carol", "role": "isso"}).post(URL + "/decision", json={"decision": "approved"})
    assert r.status_code == 409
    assert erb() == ("approved", "dave")
