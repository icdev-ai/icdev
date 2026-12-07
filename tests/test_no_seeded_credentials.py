# CUI // SP-CTI
"""No init or seed path creates a default credential (R36).

The network canvas init_db created ``nc_users`` and seeded it with ``admin`` /
``admin`` (an unsalted sha256) on every fresh canvas database. No code read the
table: a dead table holding a default credential is a trap the first time someone
wires it up. The table and the seed are gone, and an older database has it dropped.
"""
from __future__ import annotations

import ast
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _init_and_seed_files():
    tools = ROOT / "tools"
    for p in sorted(tools.rglob("*.py")):
        rel = p.relative_to(ROOT).as_posix()
        if "__pycache__" in rel:
            continue
        name = p.name
        if name.startswith("init") or "/seeds/" in rel or "/migrations/" in rel or name.startswith("seed_"):
            yield p


def _hashes_a_literal(tree):
    """hashlib.<x>("literal".encode()) / hashlib.<x>(b"literal") -- a password
    baked into code."""
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "hashlib" and n.args):
            a = n.args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, bytes):
                yield n.lineno
            if (isinstance(a, ast.Call) and isinstance(a.func, ast.Attribute) and a.func.attr == "encode"
                    and isinstance(a.func.value, ast.Constant) and isinstance(a.func.value.value, str)):
                yield n.lineno


def test_no_init_or_seed_path_hashes_a_literal_credential():
    bad = []
    for p in _init_and_seed_files():
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        bad += [f"{p.relative_to(ROOT).as_posix()}:{ln}" for ln in _hashes_a_literal(tree)]
    assert bad == []


@pytest.fixture()
def canvas(tmp_path, monkeypatch):
    from tools.network.db import init_db as nc
    monkeypatch.setattr(nc, "_NC_BACKEND", "sqlite")
    monkeypatch.setattr(nc, "DB_PATH", tmp_path / "nc.db")
    return nc, tmp_path / "nc.db"


def _tables(db):
    c = sqlite3.connect(db)
    try:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        c.close()


def test_a_fresh_canvas_db_has_no_nc_users(canvas):
    nc, db = canvas
    nc.init_db()
    assert "nc_users" not in _tables(db)


def test_an_older_canvas_db_has_it_dropped(canvas):
    nc, db = canvas
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE nc_users (id TEXT PRIMARY KEY, username TEXT, password_hash TEXT)")
    c.execute("INSERT INTO nc_users VALUES ('usr-admin', 'admin', 'x')")
    c.commit()
    c.close()
    nc.init_db()
    assert "nc_users" not in _tables(db)


def test_the_migration_drops_it(tmp_path):
    import importlib.util
    from tools.db.storage import StorageConnection
    spec = importlib.util.spec_from_file_location(
        "r36_up", ROOT / "tools/db/migrations/20261207025944_drop_nc_users/up.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    raw = sqlite3.connect(tmp_path / "icdev.db")
    raw.execute("CREATE TABLE nc_users (id TEXT)")
    mod.up(StorageConnection(raw, "sqlite"))
    assert "nc_users" not in {r[0] for r in raw.execute("SELECT name FROM sqlite_master")}
    raw.close()


def test_no_schema_snapshot_still_declares_nc_users():
    """Reviewer, round 17: the parent PG snapshot dropped nc_users but its packaged
    twin (what the wheel and `icdev init` projects bootstrap from) still had it."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for rel in ("tools/db/schema/pg_consolidated.sql", "icdev/tools/db/schema/pg_consolidated.sql"):
        assert "nc_users" not in (root / rel).read_text(encoding="utf-8"), rel
