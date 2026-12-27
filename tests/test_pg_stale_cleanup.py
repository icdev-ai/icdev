# CUI // SP-CTI
"""The PG stale-backend cleanup is a command, not a heredoc in start.md (svc-core-02)."""
from __future__ import annotations

from tools.ops import pg_stale_cleanup as pg


class _Cur:
    def __init__(self, pids):
        self.pids, self.calls = pids, []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))

    def fetchall(self):
        return [(p,) for p in self.pids]


class _Conn:
    def __init__(self, pids):
        self.cur, self.closed, self.autocommit = _Cur(pids), False, False

    def cursor(self):
        return self.cur

    def close(self):
        self.closed = True


def test_only_stale_idle_in_transaction_backends_of_icdevs_database_are_terminated(monkeypatch):
    monkeypatch.delenv("ICDEV_STORAGE_BACKEND", raising=False)
    conn = _Conn([111, 222])
    out = pg.cleanup(min_age=30, connect=lambda: (conn, "icdev"))
    select_sql, params = conn.cur.calls[0]
    assert "idle in transaction" in select_sql and "pg_backend_pid()" in select_sql and "datname" in select_sql
    assert params == (30, "icdev")
    assert out["terminated"] == [111, 222] and conn.closed
    assert [c for c in conn.cur.calls if "pg_terminate_backend" in c[0]] == [
        ("SELECT pg_terminate_backend(%s)", (111,)), ("SELECT pg_terminate_backend(%s)", (222,))]


def test_dry_run_terminates_nothing(monkeypatch):
    monkeypatch.delenv("ICDEV_STORAGE_BACKEND", raising=False)
    conn = _Conn([111])
    out = pg.cleanup(dry_run=True, connect=lambda: (conn, "icdev"))
    assert out["stale"] == [111] and out["terminated"] == []
    assert not any("pg_terminate_backend" in c[0] for c in conn.cur.calls)


def test_sqlite_and_an_unreachable_server_are_skipped_not_failed(monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    assert pg.cleanup()["status"] == "skipped"
    monkeypatch.delenv("ICDEV_STORAGE_BACKEND")

    def down():
        raise OSError("connection refused")

    assert pg.cleanup(connect=down)["status"] == "skipped"
    monkeypatch.setattr(pg, "_connect", down)
    assert pg.main(["--json"]) == 0  # the CLI never fails a start
