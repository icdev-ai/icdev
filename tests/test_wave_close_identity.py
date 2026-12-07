# CUI // SP-CTI
"""Closing a migration wave records the verified closer; forcing it past failing
validations needs a decision role (R29).

``POST /migration-canvas/api/server-migration/<sid>/waves/<wid>/close`` passed the
body's ``user`` to ``close_wave``. That name went into the append-only
``mc_wave_close_overrides`` log when a wave was force-closed past FAILING validations,
so anyone could accept that risk under anyone's name. The identity census found it
once ``user`` joined its keys (R18). Now the closer is ``authenticated_user_id()``,
and ``force`` needs a role from ``args/security_decision_roles.yaml``.
"""
from __future__ import annotations

import sqlite3
from unittest.mock import patch

import pytest
from flask import Flask, g

URL = "/migration-canvas/api/server-migration/s1/waves/w1/close"


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from tools.db.storage import StorageConnection
    from tools.migration_canvas import blueprint as bpmod
    from tools.migration_canvas.db import init_db as init_mod

    db = tmp_path / "a.db"
    monkeypatch.setattr(init_mod, "get_connection", lambda: StorageConnection(sqlite3.connect(db), "sqlite"))
    monkeypatch.setattr(init_mod, "init_db", lambda: None)

    def make(user):
        app = Flask(__name__)
        app.config.update(TESTING=True, SECRET_KEY="k")

        @app.before_request
        def _hook():
            g.current_user = user

        app.register_blueprint(bpmod.create_migration_blueprint(), url_prefix="/migration-canvas", name="r29_mc")
        c = app.test_client()
        with c.session_transaction() as s:
            s["user_id"] = user["id"]
        return c

    return make


def test_the_closer_is_the_verified_user(client):
    from tools.migration_canvas import workload_validator as wv
    with patch.object(wv, "close_wave", return_value={"ok": True}) as m:
        r = client({"id": "eng", "role": "developer"}).post(URL, json={"user": "mallory"})
    assert r.status_code == 200
    assert m.call_args.kwargs["user"] == "eng"


def test_forcing_past_failing_validations_needs_a_decision_role(client):
    from tools.migration_canvas import workload_validator as wv
    with patch.object(wv, "close_wave") as m:
        r = client({"id": "eng", "role": "developer"}).post(
            URL, json={"force": True, "override_reason": "ship it", "user": "isso@agency"})
    assert r.status_code == 403 and not m.called


def test_a_decision_role_may_force_as_itself(client):
    from tools.migration_canvas import workload_validator as wv
    with patch.object(wv, "close_wave", return_value={"ok": True}) as m:
        r = client({"id": "carol", "role": "isso"}).post(
            URL, json={"force": True, "override_reason": "accepted: rollback tested", "user": "mallory"})
    assert r.status_code == 200
    assert m.call_args.kwargs["user"] == "carol" and m.call_args.kwargs["force"] is True
