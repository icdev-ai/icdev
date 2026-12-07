# CUI // SP-CTI
"""A network config-map decision is a migration engineer's or administrator's (R34).

``POST /migration-canvas/api/network-migration/<sid>/config-map/<mid>/decide`` needed
only a login, so any signed-in user approved or rejected which translated
configuration lands on a target device, and nothing recorded who. It now needs
``migration_engineer`` or ``admin``, and the verified decider is audited.
"""
from __future__ import annotations

import sqlite3
from unittest.mock import patch

import pytest
from flask import Flask, g

URL = "/migration-canvas/api/network-migration/s1/config-map/m1/decide"


@pytest.fixture(autouse=True)
def _leave_no_new_migration_canvas_imports():
    """Other suites (test_migration_canvas_config_map) patch module globals that
    depend on being the first importer of tools.migration_canvas.*; leave the
    modules this file loaded unloaded again, so it does not reorder them."""
    import sys
    before = {m for m in sys.modules if ".migration_canvas" in m}
    yield
    for m in [m for m in sys.modules if ".migration_canvas" in m and m not in before]:
        sys.modules.pop(m, None)


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from tools.db.storage import StorageConnection
    from tools.migration_canvas import blueprint as bpmod
    from tools.migration_canvas.db import init_db as init_mod
    db = tmp_path / "a.db"
    c = sqlite3.connect(db)
    # The schema of record's shape (schema drift census).
    c.execute("""CREATE TABLE mc_audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT, design_id TEXT, "user" TEXT DEFAULT '',
        action TEXT NOT NULL, detail TEXT, classification TEXT DEFAULT 'CUI // SP-CTI',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    c.commit()
    c.close()
    monkeypatch.setattr(init_mod, "get_connection", lambda: StorageConnection(sqlite3.connect(db), "sqlite"))
    monkeypatch.setattr(init_mod, "init_db", lambda: None)

    def make(user):
        app = Flask(__name__)
        app.config.update(TESTING=True, SECRET_KEY="k")

        @app.before_request
        def _hook():
            g.current_user = user

        app.register_blueprint(bpmod.create_migration_blueprint(), url_prefix="/migration-canvas", name="r34_mc")
        cl = app.test_client()
        with cl.session_transaction() as s:
            s["user_id"] = user["id"]
        return cl

    def audit():
        c = sqlite3.connect(db)
        try:
            return c.execute("SELECT action, detail FROM mc_audit").fetchall()
        finally:
            c.close()
    return make, audit


def test_a_developer_cannot_decide(client):
    make, _audit = client
    from tools.migration_canvas import network_migration as nm
    with patch.object(nm, "decide_config_map_row") as m:
        r = make({"id": "bob", "role": "developer"}).post(URL, json={"decision": "approved"})
    assert r.status_code == 403 and not m.called


@pytest.mark.parametrize("role", ["migration_engineer", "admin"])
def test_an_engineer_decides_and_is_audited(client, role):
    make, audit = client
    from tools.migration_canvas import network_migration as nm
    with patch.object(nm, "decide_config_map_row", return_value={"ok": True, "updated": 1}):
        r = make({"id": "erin", "role": role}).post(URL, json={"decision": "approved"})
    assert r.status_code == 200
    assert audit() == [("config_map_decided", "row=m1 decision=approved by=erin")]


def test_an_unknown_row_is_not_found_and_not_audited_as_decided(client):
    """Reviewer, round 17: a row id that matched nothing returned 200 with
    updated: 0 -- and wrote a 'config_map_decided' audit row for a decision
    that never happened."""
    make, audit = client
    from tools.migration_canvas import network_migration as nm
    with patch.object(nm, "decide_config_map_row", return_value={"ok": True, "updated": 0}):
        r = make({"id": "erin", "role": "migration_engineer"}).post(URL, json={"decision": "approved"})
    assert r.status_code == 404
    assert audit() == []
