# CUI // SP-CTI
"""A trust read closes its connection and runs no DDL on an initialised database.

get_trust_score leaked its connection and re-ran init_nova_tables on every call.
On PostgreSQL the leaked session kept a lock on ace_trust_ledger, and the next
call's DROP/CREATE TRIGGER waited out the whole lock timeout on it: ~10s per read,
so the Auto-dispatch panel missed its own stop-all (qa-fail-3d05b76a7ffb150a).
"""
from __future__ import annotations

import sqlite3

import pytest

from icdev.tools.ace import trust_calibrator as tc
from icdev.tools.ace.db.init_db import SCHEMA as ACE_SCHEMA
from icdev.tools.db.storage import StorageConnection


class _Recorder:
    """Opens connections to one database and remembers each, with its SQL."""

    def __init__(self, path):
        self.path = path
        self.opened: list[StorageConnection] = []
        self.sql: list[str] = []

    def __call__(self):
        raw = sqlite3.connect(self.path)
        raw.row_factory = sqlite3.Row
        raw.set_trace_callback(self.sql.append)
        conn = StorageConnection(raw, "sqlite")
        self.opened.append(conn)
        return conn

    def still_open(self) -> int:
        return sum(not c._closed for c in self.opened)

    def ddl(self) -> list[str]:
        return [s for s in self.sql
                if s.lstrip().upper().startswith(("CREATE", "DROP", "ALTER"))]


@pytest.fixture
def db(tmp_path, monkeypatch):
    rec = _Recorder(str(tmp_path / "trust.db"))
    monkeypatch.setattr(tc, "_conn", rec)
    yield rec
    for conn in rec.opened:
        conn.close()


def test_consecutive_reads_close_and_run_ddl_only_once(db):
    assert tc.get_trust_score("r") == tc.INITIAL_TRUST
    assert any("ace_trust_ledger_no_update" in s for s in db.ddl()), "first call must create the guard"
    db.sql.clear()

    for _ in range(3):
        assert tc.get_trust_score("r") == tc.INITIAL_TRUST

    assert db.ddl() == []
    assert len(db.opened) == 4
    assert db.still_open() == 0


def test_every_entry_point_closes_its_connection(db):
    assert tc.record_trust_event("r", "success")["new_score"] == pytest.approx(0.55)
    assert tc.get_trust_score("r") == pytest.approx(0.55)
    assert [r["role_id"] for r in tc.get_trust_summary()] == ["r"]
    assert "error" in tc.run_weekly_recalibration()  # no kanban_tasks: the failing path
    assert db.still_open() == 0


def test_a_failed_write_closes_its_connection(db, monkeypatch):
    tc.get_trust_score("r")
    monkeypatch.setattr(tc, "uuid", None)  # raises after the connection is open
    assert "error" in tc.record_trust_event("r", "success")
    assert db.still_open() == 0


def test_a_coworkers_table_created_later_still_gets_trust_score(db):
    """ace_coworkers' own DDL has no trust_score, and it may appear after the ledger."""
    tc.get_trust_score("r")
    conn = db()
    conn.executescript(ACE_SCHEMA)
    conn.execute("INSERT INTO ace_instances (id) VALUES ('i')")
    conn.execute("INSERT INTO ace_coworkers (id, instance_id, role_id) VALUES ('c', 'i', 'r')")
    conn.commit()
    conn.close()

    tc.record_trust_event("r", "success")

    assert tc.get_trust_score("r") == pytest.approx(0.55)
    assert db.still_open() == 0
