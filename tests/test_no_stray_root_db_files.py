# CUI // SP-CTI
"""A canvas connection never creates a database named after a FLAG or BACKEND in the cwd.

get_canvas_connection(canvas_env_var) reads the named env var as a SQLite PATH -- but
most callers pass a variable holding something else: a backend name
(NC_STORAGE_BACKEND=sqlite), a feature flag (ICDEV_WFC_ENABLED=true) or a PostgreSQL
database name (*_PG_DATABASE). With SQLite pinned, sqlite3.connect("true") created
./true -- committed at the repo root on 2026-06-28 (R4) -- and sqlite3.connect("sqlite")
created ./sqlite (review round 20). Only a value that looks like a SQLite path is used;
anything else falls back to the default database, exactly as if the variable were unset.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def sqlite_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_CANVAS_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(tmp_path / "default.db"))
    return tmp_path


@pytest.mark.parametrize("value", ["sqlite", "true", "postgresql", "icdev_aiify", "1"])
def test_a_value_that_is_not_a_path_creates_no_file(sqlite_cwd, monkeypatch, value):
    from tools.db.storage import get_canvas_connection

    monkeypatch.setenv("SOME_CANVAS_VAR", value)
    conn = get_canvas_connection("SOME_CANVAS_VAR")
    try:
        conn.execute("SELECT 1")
    finally:
        conn.close()
    assert not (sqlite_cwd / value).exists(), f"created ./{value}"


@pytest.mark.parametrize("name", ["canvas.db", "canvas.sqlite", "sub/canvas.sqlite3"])
def test_a_real_sqlite_path_is_still_honoured(sqlite_cwd, monkeypatch, name):
    from tools.db.storage import get_canvas_connection

    (sqlite_cwd / "sub").mkdir(exist_ok=True)
    monkeypatch.setenv("SOME_CANVAS_VAR", str(sqlite_cwd / name))
    conn = get_canvas_connection("SOME_CANVAS_VAR")
    try:
        conn.execute("CREATE TABLE t (x INTEGER)")
        conn.commit()
    finally:
        conn.close()
    assert (sqlite_cwd / name).is_file()


def test_no_sqlite_database_is_tracked_at_the_repo_root():
    tracked = subprocess.run(["git", "ls-files", "--", ":(top)*"], cwd=ROOT, capture_output=True,
                             text=True).stdout.split()
    stray = []
    for name in tracked:
        p = ROOT / name
        if "/" in name or not p.is_file():
            continue
        with p.open("rb") as fh:
            if fh.read(16) == b"SQLite format 3\x00":
                stray.append(name)
    assert not stray, f"SQLite database(s) tracked at the repo root: {stray}"
