# CUI // SP-CTI
"""NDC generic CRUD: a destructive op needs the row's creator or an admin; favorites are per user.

Review round 24, on the routes #2800 restored: any signed-in user could delete any
facility, rack or alert rule by id, and nc_api_add_favorite took user_id from the
REQUEST BODY while the list showed every user's favorites. Now the creator is the
verified user (created_by), a delete is allowed to that creator or an admin (the
network canvas's admin-only routes use the dashboard "admin" role), a row with no
recorded creator (older than this change) is admin-only, and a favorite belongs to the
verified user: added for them, listed for them, deleted only by them.
"""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def app(tmp_path, monkeypatch, _template_db):
    import shutil

    from flask import Blueprint, Flask, g

    from tools.network.db import init_db as nc_init
    from tools.network.routes import import_io, peering_inventory

    shutil.copy(_template_db, tmp_path / "nc.db")
    monkeypatch.setattr(nc_init, "_NC_BACKEND", "sqlite")
    monkeypatch.setattr(nc_init, "DB_PATH", tmp_path / "nc.db")
    flask_app = Flask(__name__)
    flask_app.config.update(TESTING=True, SECRET_KEY="k")
    who = {}

    @flask_app.before_request
    def _user():
        g.current_user = who["now"]
    bp = Blueprint("ndc_own", __name__)
    import_io.register_import_io_routes(bp)
    peering_inventory.register_peering_inventory_routes(bp)
    flask_app.register_blueprint(bp)

    def as_user(uid, role="developer"):
        who["now"] = {"id": uid, "role": role}
        c = flask_app.test_client()
        with c.session_transaction() as s:
            s["user_id"] = uid
        return c
    return as_user, tmp_path / "nc.db"


def _rows(db, sql, params=()):
    with sqlite3.connect(db) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(sql, params)]


@pytest.mark.parametrize("path,body,table", [
    ("/api/facilities", {"name": "DC1"}, "nc_facilities"),
    ("/api/racks", {"rack_name": "R1"}, "nc_racks"),
    ("/api/alert-rules", {"name": "cpu", "metric": "cpu", "threshold": "90"}, "nc_alert_rules"),
])
def test_only_the_creator_or_an_admin_deletes(app, path, body, table):
    as_user, db = app
    rid = as_user("alice").post(path, json=body).get_json()["id"]
    assert _rows(db, f"SELECT created_by FROM {table} WHERE id=?", (rid,)) == [{"created_by": "alice"}]
    assert as_user("mallory").delete(f"{path}/{rid}").status_code == 403
    assert _rows(db, f"SELECT id FROM {table} WHERE id=?", (rid,)) != []
    assert as_user("alice").delete(f"{path}/{rid}").status_code == 200
    other = as_user("bob").post(path, json=body).get_json()["id"]
    assert as_user("root", "admin").delete(f"{path}/{other}").status_code == 200
    assert as_user("mallory").delete(f"{path}/no-such-id").status_code == 404


def test_a_creator_claimed_in_the_body_is_ignored(app):
    as_user, db = app
    rid = as_user("alice").post("/api/facilities", json={"name": "DC", "created_by": "mallory"}).get_json()["id"]
    assert _rows(db, "SELECT created_by FROM nc_facilities WHERE id=?", (rid,)) == [{"created_by": "alice"}]


def test_a_row_with_no_recorded_creator_is_admin_only(app):
    as_user, db = app
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO nc_facilities (id, name) VALUES ('legacy', 'Old DC')")
    assert as_user("alice").delete("/api/facilities/legacy").status_code == 403
    assert as_user("root", "admin").delete("/api/facilities/legacy").status_code == 200


def test_favorites_belong_to_the_verified_user(app):
    as_user, db = app
    r = as_user("alice").post("/api/favorites", json={"entity_type": "device", "entity_id": "d1",
                                                       "label": "core", "user_id": "victim"})
    assert r.status_code == 201
    assert _rows(db, "SELECT user_id FROM nc_favorites") == [{"user_id": "alice"}]
    as_user("bob").post("/api/favorites", json={"entity_type": "device", "entity_id": "d2", "label": "edge"})
    assert [f["entity_id"] for f in as_user("alice").get("/api/favorites").get_json()] == ["d1"]
    fid = _rows(db, "SELECT id FROM nc_favorites WHERE user_id='alice'")[0]["id"]
    assert as_user("bob").delete(f"/api/favorites/{fid}").status_code == 403
    assert as_user("root", "admin").delete(f"/api/favorites/{fid}").status_code == 403  # owner-only
    assert as_user("alice").delete(f"/api/favorites/{fid}").status_code == 200


def test_the_migration_adds_created_by_to_an_existing_table():
    mig_dir = next((ROOT / "tools/db/migrations").glob("*_ndc_crud_created_by"), None)
    assert mig_dir is not None, "the created_by migration is missing"
    spec = importlib.util.spec_from_file_location("ndc_cb", mig_dir / "up.py")
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE nc_facilities (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
        mig.up(conn)
        mig.up(conn)  # idempotent
        cols = {r[1] for r in conn.execute("PRAGMA table_info(nc_facilities)")}
    finally:
        conn.close()
    assert "created_by" in cols
