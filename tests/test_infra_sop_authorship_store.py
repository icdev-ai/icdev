# CUI // SP-CTI
"""The infra SOP authorship log exists on every database, is append-only at the
database, and its absence fails clearly (R2f-2, review round 14).

``idc_sop_authorship`` was created only by ``tools/infra_canvas/db/init_db.py``, which
nothing runs at startup, so on an existing database every infra SOP create, update
and decision raised; and only the PreToolUse hook (not the database) refused an
UPDATE or DELETE of it. Now:

* migration ``20261207004309_idc_sop_authorship`` creates it, with UPDATE/DELETE-
  refusing triggers (SQLite RAISE(ABORT), PostgreSQL trigger function), and so does
  ``init_db`` for a SQLite canvas database;
* when the table is missing, create/update refuse BEFORE writing the SOP and a
  decision refuses rather than skipping the two-person check: 503 naming the fix.
"""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest
from flask import Flask, g

ROOT = Path(__file__).resolve().parents[1]
MIG = ROOT / "tools" / "db" / "migrations" / "20261207004309_idc_sop_authorship"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"mig_{name}", MIG / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _row(conn, rid="r1"):
    conn.execute("INSERT INTO idc_sop_authorship (id, sop_id, actor, action) VALUES (?,?,?,?)",
                 (rid, "s1", "bob", "created"))
    conn.commit()


# ── the migration ───────────────────────────────────────────────────────────

def test_the_migration_creates_an_append_only_log(tmp_path):
    conn = sqlite3.connect(tmp_path / "icdev.db")
    up = _load("up")
    assert up.up(conn)["status"] == "applied"
    up.up(conn)  # converges
    _row(conn)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE idc_sop_authorship SET actor='mallory'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM idc_sop_authorship")
    assert conn.execute("SELECT actor FROM idc_sop_authorship").fetchall() == [("bob",)]
    conn.rollback()
    conn.close()


def test_the_rollback_refuses_to_drop_audit_history(tmp_path):
    conn = sqlite3.connect(tmp_path / "icdev.db")
    _load("up").up(conn)
    _row(conn)
    with pytest.raises(RuntimeError, match="refusing"):
        _load("down").down(conn)
    conn.rollback()
    conn.close()


def test_postgres_gets_the_same_triggers_from_the_migration_and_init_db():
    from tools.infra_canvas.db import init_db

    up = _load("up")
    assert up.PG_TRIGGERS == init_db._AUTHORSHIP_PG_TRIGGERS
    assert up.SQLITE_TRIGGERS == init_db._AUTHORSHIP_SQLITE_TRIGGERS
    assert any("BEFORE UPDATE" in s for s in up.PG_TRIGGERS)
    assert any("BEFORE DELETE" in s for s in up.PG_TRIGGERS)


# ── init_db on a SQLite canvas database ─────────────────────────────────────

@pytest.fixture()
def canvas_db(tmp_path, monkeypatch):
    from tools.infra_canvas.db import init_db

    monkeypatch.setenv("IDC_STORAGE_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "_IDC_BACKEND", "sqlite")
    monkeypatch.setattr(init_db, "DB_PATH", tmp_path / "infra_canvas.db")
    init_db.init_db()
    return tmp_path / "infra_canvas.db"


def test_init_db_makes_the_log_append_only_too(canvas_db):
    conn = sqlite3.connect(canvas_db)
    _row(conn)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM idc_sop_authorship")
    conn.rollback()
    conn.close()


# ── a missing table fails clearly, before anything is written ────────────────

@pytest.fixture()
def no_log(canvas_db):
    conn = sqlite3.connect(canvas_db)
    conn.execute("DROP TABLE idc_sop_authorship")
    conn.commit()
    conn.close()
    return canvas_db


def test_create_refuses_before_writing_the_sop(no_log):
    from tools.infra_canvas import sops

    before = sqlite3.connect(no_log).execute("SELECT COUNT(*) FROM idc_sops").fetchone()[0]
    with pytest.raises(sops.AuthorshipLogMissing, match="migrate.py --up"):
        sops.create_sop({"title": "t"}, actor="bob")
    assert sqlite3.connect(no_log).execute("SELECT COUNT(*) FROM idc_sops").fetchone()[0] == before


def _client(user):
    from tools.infra_canvas import blueprint as infra

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        g.current_user = user

    app.register_blueprint(infra.infra_bp)
    return app.test_client()


def test_routes_answer_503_naming_the_fix(no_log):
    c = _client({"id": "bob", "role": "developer"})
    r = c.post("/infra/api/sops", json={"title": "t"})
    assert r.status_code == 503 and "idc_sop_authorship is missing" in r.get_json()["error"]


def test_a_decision_fails_closed_instead_of_skipping_the_two_person_check(no_log):
    conn = sqlite3.connect(no_log)
    conn.execute("INSERT INTO idc_sops (id, title, status) VALUES ('s9', 't', 'pending_review')")
    conn.commit()
    r = _client({"id": "alice", "role": "isso"}).post("/infra/api/sops/s9/transition",
                                                      json={"status": "approved"})
    assert r.status_code == 503
    assert sqlite3.connect(no_log).execute("SELECT status FROM idc_sops WHERE id='s9'").fetchone()[0] \
        == "pending_review"
