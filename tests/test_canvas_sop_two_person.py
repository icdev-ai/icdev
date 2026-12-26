# CUI // SP-CTI
"""Canvas SOP two-person rule on boundary, migration, observability and security (R15-2).

R15 gave these four canvases a decision role and the verified decider, but they kept no
authorship, so whoever wrote an SOP could approve it. Each now records the VERIFIED
author and every editor in ``<prefix>_sop_authorship`` (append-only, tools.db.sop_authorship)
and refuses any of them as the approver or rejecter. A missing log fails closed (503)
before anything is written. Migration's store also records who rejected (it had no
``rejected_by``).
"""
from __future__ import annotations

import importlib
import sqlite3

import pytest
from flask import Flask, g

CANVASES = [
    # (id, blueprint module, factory, prefix, init_db module, authorship table, sops table)
    ("boundary", "tools.boundary_canvas.blueprint", "create_boundary_blueprint", "/boundary",
     "tools.boundary_canvas.db.init_db", "bdc_sop_authorship", "bdc_sops"),
    ("migration", "tools.migration_canvas.blueprint", "create_migration_blueprint", "/migration-canvas",
     "tools.migration_canvas.db.init_db", "mc_sop_authorship", "mc_sops"),
    ("observability", "tools.observability_canvas.blueprint", "create_observability_blueprint",
     "/observability", "tools.observability_canvas.db.init_db", "odc_sop_authorship", "odc_sops"),
    ("security", "tools.security_canvas.blueprint", "create_security_blueprint", "/security",
     "tools.security_canvas.db.init_db", "sdc_sop_authorship", "sdc_sops"),
]
IDS = [c[0] for c in CANVASES]


@pytest.fixture()
def canvas(request, tmp_path, monkeypatch):
    cid, bp_mod, factory, prefix, init_mod, log_table, sop_table = request.param
    db = tmp_path / f"{cid}.db"
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_CANVAS_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(db))
    init = importlib.import_module(init_mod)
    if hasattr(init, "DB_PATH"):
        monkeypatch.setattr(init, "DB_PATH", db)
    for env_attr in [a for a in dir(init) if a.endswith("_DB_PATH_ENV")]:
        monkeypatch.setenv(getattr(init, env_attr), str(db))
    for attr in [a for a in dir(init) if a.endswith("_BACKEND") and isinstance(getattr(init, a), str)]:
        monkeypatch.setattr(init, attr, "sqlite")
    init.init_db()
    mod = importlib.import_module(bp_mod)
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    who = {}

    @app.before_request
    def _user():
        g.current_user = who["now"]
    app.register_blueprint(getattr(mod, factory)(), url_prefix=prefix, name=f"r152_{cid}")

    def as_user(uid, role="developer"):
        who["now"] = {"id": uid, "role": role}
        c = app.test_client()
        with c.session_transaction() as s:
            s["user_id"] = uid
        return c
    return {"id": cid, "prefix": prefix, "as": as_user, "db": db, "log": log_table, "sops": sop_table}


def _pending_sop(cv, author="alice", editor="carol"):
    p = cv["prefix"]
    r = cv["as"](author).post(f"{p}/api/sops", json={"title": "Patch the edge", "sop_type": "custom"})
    assert r.status_code == 201, r.get_data(as_text=True)
    sid = r.get_json()["id"]
    r = cv["as"](editor).put(f"{p}/api/sops/{sid}", json={"title": "Patch the edge, carefully"})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert cv["as"](author).post(f"{p}/api/sops/{sid}/submit").status_code == 200
    return sid


def _status(cv, sid):
    with sqlite3.connect(cv["db"]) as c:
        return c.execute(f"SELECT approval_status FROM {cv['sops']} WHERE id=?", (sid,)).fetchone()[0]


@pytest.mark.parametrize("canvas", CANVASES, ids=IDS, indirect=True)
def test_authorship_records_the_verified_author_and_editor(canvas):
    sid = _pending_sop(canvas)
    with sqlite3.connect(canvas["db"]) as c:
        rows = sorted(c.execute(f"SELECT actor, action FROM {canvas['log']} WHERE sop_id=?", (sid,)).fetchall())
    assert rows == [("alice", "created"), ("carol", "updated")]


@pytest.mark.parametrize("canvas", CANVASES, ids=IDS, indirect=True)
@pytest.mark.parametrize("action", ["approve", "reject"])
def test_an_author_or_editor_may_not_decide_but_another_may(canvas, action):
    sid = _pending_sop(canvas)
    p = canvas["prefix"]
    for who in ("alice", "carol"):
        r = canvas["as"](who, "isso").post(f"{p}/api/sops/{sid}/{action}", json={"reason": "no"})
        assert r.status_code == 403, (who, r.get_data(as_text=True))
        assert _status(canvas, sid) == "pending_review"
    r = canvas["as"]("bob", "isso").post(f"{p}/api/sops/{sid}/{action}", json={"reason": "no"})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert _status(canvas, sid) == ("approved" if action == "approve" else "rejected")


@pytest.mark.parametrize("canvas", CANVASES, ids=IDS, indirect=True)
def test_a_missing_log_fails_closed_before_any_write(canvas):
    with sqlite3.connect(canvas["db"]) as c:
        c.execute(f"DROP TABLE {canvas['log']}")
        before = c.execute(f"SELECT COUNT(*) FROM {canvas['sops']}").fetchone()[0]
    r = canvas["as"]("alice").post(f"{canvas['prefix']}/api/sops", json={"title": "x"})
    assert r.status_code == 503, r.get_data(as_text=True)
    with sqlite3.connect(canvas["db"]) as c:
        assert c.execute(f"SELECT COUNT(*) FROM {canvas['sops']}").fetchone()[0] == before


@pytest.mark.parametrize("canvas", CANVASES, ids=IDS, indirect=True)
def test_the_authorship_log_is_append_only(canvas):
    _pending_sop(canvas)
    with sqlite3.connect(canvas["db"]) as c:
        for stmt in (f"UPDATE {canvas['log']} SET actor='x'", f"DELETE FROM {canvas['log']}"):
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                c.execute(stmt)


@pytest.mark.parametrize("canvas", [CANVASES[1]], ids=["migration"], indirect=True)
def test_migration_records_who_rejected(canvas):
    sid = _pending_sop(canvas)
    canvas["as"]("bob", "isso").post(f"{canvas['prefix']}/api/sops/{sid}/reject", json={"reason": "no"})
    with sqlite3.connect(canvas["db"]) as c:
        assert c.execute("SELECT rejected_by FROM mc_sops WHERE id=?", (sid,)).fetchone()[0] == "bob"


def test_the_migration_creates_the_guarded_logs_and_rejected_by():
    import importlib.util
    from pathlib import Path

    d = next(Path(__file__).resolve().parents[1].glob("tools/db/migrations/*_canvas_sop_authorship"))
    spec = importlib.util.spec_from_file_location("r152_mig", d / "up.py")
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    conn = sqlite3.connect(":memory:")
    try:
        # mc_sops as it was before R15-2: the canonical DDL without rejected_by.
        import re

        from tools.migration_canvas.db import init_db as mc_init
        block = re.search(r"CREATE TABLE IF NOT EXISTS mc_sops\b.*?\);", mc_init.SCHEMA, re.S).group(0)
        conn.executescript("\n".join(ln for ln in block.splitlines() if "rejected_by" not in ln))
        assert mig.up(conn)["added"] == ["mc_sops.rejected_by"]
        assert mig.up(conn)["added"] == []  # idempotent
        for t in mig.TABLES:
            conn.execute(f"INSERT INTO {t} (id, sop_id, actor, action) VALUES ('a', 's', 'u', 'created')")
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                conn.execute(f"DELETE FROM {t}")
    finally:
        conn.close()
