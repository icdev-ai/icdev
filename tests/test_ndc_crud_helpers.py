# CUI // SP-CTI
"""The NDC generic CRUD routes work, and write only the columns their call site lists.

Commit 40a260846 replaced the blueprint's nested helpers -- _crud_create(table, pid,
data, fields), _crud_list(table, pid, order_by), _crud_delete(table, rid), each
opening its own connection and returning a response -- with generic ones taking a
connection first. The 12 call sites were never updated, so every one raised TypeError:
the alert-rule, peering-session, peering-evaluation, fiber, carrier, facility and rack
creates, four deletes and the peering-session list have answered 500 since April.
And the generic create interpolated data.keys() -- request-body keys -- into the SQL
as column names. The restored helpers take the column ALLOWLIST the call sites
already pass, and refuse any identifier that is not a plain name.
"""
from __future__ import annotations

import sqlite3

import pytest


@pytest.fixture()
def app_client(tmp_path, monkeypatch, _template_db):
    import shutil

    from flask import Blueprint, Flask, g

    from tools.network.db import init_db as nc_init
    from tools.network.routes import import_io, peering_inventory

    shutil.copy(_template_db, tmp_path / "nc.db")
    monkeypatch.setattr(nc_init, "_NC_BACKEND", "sqlite")
    monkeypatch.setattr(nc_init, "DB_PATH", tmp_path / "nc.db")
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _user():
        g.current_user = {"id": "u1", "role": "isso"}
    bp = Blueprint("ndc_crud", __name__)
    import_io.register_import_io_routes(bp)
    peering_inventory.register_peering_inventory_routes(bp)
    app.register_blueprint(bp)
    c = app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = "u1"
    return c, tmp_path / "nc.db"


def _rows(db, sql, params=()):
    with sqlite3.connect(db) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(sql, params)]


def test_create_list_delete_an_alert_rule(app_client):
    c, db = app_client
    r = c.post("/api/alert-rules", json={"name": "cpu", "metric": "cpu", "threshold": "90"})
    assert r.status_code == 201, r.get_data(as_text=True)
    rid = r.get_json()["id"]
    assert _rows(db, "SELECT name, metric FROM nc_alert_rules WHERE id=?", (rid,)) == [{"name": "cpu", "metric": "cpu"}]
    assert c.delete(f"/api/alert-rules/{rid}").status_code == 200
    assert _rows(db, "SELECT id FROM nc_alert_rules WHERE id=?", (rid,)) == []


def test_a_body_key_outside_the_allowlist_never_reaches_the_sql(app_client):
    c, db = app_client
    evil = "name) VALUES ('x'); DROP TABLE nc_facilities; --"
    r = c.post("/api/facilities", json={"name": "DC1", evil: "1", "id": "chosen-by-client"})
    assert r.status_code == 201, r.get_data(as_text=True)
    fid = r.get_json()["id"]
    assert fid != "chosen-by-client"  # the id is the server's, not the body's
    assert _rows(db, "SELECT name FROM nc_facilities WHERE id=?", (fid,)) == [{"name": "DC1"}]


def test_peering_sessions_are_created_and_listed_under_their_agreement(app_client):
    c, db = app_client
    r = c.post("/api/peering-sessions/agr-1", json={"location": "IAD", "peer_asn": "64500"})
    assert r.status_code == 201, r.get_data(as_text=True)
    sid = r.get_json()["id"]
    assert _rows(db, "SELECT agreement_id, location FROM nc_peering_sessions WHERE id=?", (sid,)) == [
        {"agreement_id": "agr-1", "location": "IAD"}]
    listed = c.get("/api/peering-sessions/agr-1")
    assert listed.status_code == 200 and [s["id"] for s in listed.get_json()] == [sid]
    assert c.get("/api/peering-sessions/agr-2").get_json() == []


def test_a_rack_and_a_facility_delete(app_client):
    c, db = app_client
    fid = c.post("/api/facilities", json={"name": "DC2"}).get_json()["id"]
    rid = c.post("/api/racks", json={"rack_name": "R1", "facility_id": fid}).get_json()["id"]
    assert c.delete(f"/api/racks/{rid}").status_code == 200
    assert c.delete(f"/api/facilities/{fid}").status_code == 200
    assert _rows(db, "SELECT id FROM nc_racks") == [] and _rows(db, "SELECT id FROM nc_facilities") == []


def test_the_helpers_refuse_an_identifier_that_is_not_a_plain_name():
    from tools.network import blueprint_helpers as h
    with pytest.raises(ValueError):
        h._safe_ident("nc_x; DROP TABLE y")
    with pytest.raises(ValueError):
        h._safe_ident("name)")
    assert h._safe_ident("nc_racks") == "nc_racks"
