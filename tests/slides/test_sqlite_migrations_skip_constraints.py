# CUI // SP-CTI
"""svc-fu-18 — a fresh SQLite slides database must not depend on the SQLite version.

``_SCHEMA_SQLITE`` declares no CHECK on ``slides_decks``/``slides_slides``. The
migrations' ``ALTER TABLE .. ADD/DROP CONSTRAINT`` statements are PostgreSQL DDL
that the runner used to *send* to SQLite and rely on failing. SQLite 3.54 accepts
``ADD CONSTRAINT`` and ``DROP CONSTRAINT`` (but not ``DROP CONSTRAINT IF EXISTS``),
so on a newer SQLite migration 002 installed the eight-type ``chk_deck_type`` and
006 could not replace it: a FRESH database refused ``deck_type='template_fill'``.
``tests/slides/test_blueprint.py::test_fill_end_to_end_creates_deck`` was green in
CI (older SQLite) and red on a workstation.

The first test records what the runner sends rather than what the engine does
with it, so it discriminates on every SQLite version — not only on a new one.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.slides.db import init_db as slides_init  # noqa: E402


class _RecordingSqlite:
    """A SQLite connection that records every statement it is asked to run."""

    _backend = "sqlite"

    def __init__(self, path: str):
        self._conn = sqlite3.connect(path)
        self.sent: list[str] = []

    def execute(self, sql, params=()):
        self.sent.append(sql)
        return self._conn.execute(sql, params)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


def test_the_runner_sends_no_constraint_ddl_to_sqlite(tmp_path):
    conn = _RecordingSqlite(str(tmp_path / "slides.db"))
    for stmt in slides_init._SCHEMA_SQLITE.strip().split(";"):
        if stmt.strip():
            conn.execute(stmt.strip())
    slides_init._apply_migrations(conn)
    offending = [s for s in conn.sent if "CONSTRAINT" in s.upper()]
    assert offending == [], (
        "PG-only constraint DDL reached SQLite; whether it applies depends on the "
        f"SQLite version: {offending}"
    )
    conn.close()


def test_a_fresh_sqlite_database_persists_a_template_fill_deck(tmp_path, monkeypatch):
    """The end state the blueprint route needs, through the real init_db()."""
    db = tmp_path / "slides_fresh.db"

    def _connect():
        c = sqlite3.connect(str(db))
        c.row_factory = sqlite3.Row
        return c

    monkeypatch.setattr(slides_init, "get_connection", _connect)
    monkeypatch.setattr(slides_init, "_INIT_DONE", False)
    slides_init.init_db()

    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO slides_decks (title, deck_type, status) VALUES (?, ?, ?)",
            ("Filled from a customer template", "template_fill", "completed"),
        )
        conn.commit()
        assert conn.execute("SELECT deck_type FROM slides_decks").fetchone()[0] == "template_fill"
        ddl = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'slides_decks'"
        ).fetchone()[0]
        assert "CONSTRAINT" not in ddl.upper()
    finally:
        conn.close()
