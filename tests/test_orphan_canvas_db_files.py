# CUI // SP-CTI
"""Startup warns about canvas databases orphaned by the get_canvas_connection path guard.

Before #2786, a SQLite deployment with e.g. SLIDES_PG_DATABASE=icdev_slides wrote that
canvas's data to <cwd>/icdev_slides. After the upgrade the canvas uses the default
database, so the file is orphaned: its data still exists and nothing reads it.
orphan_canvas_db_files() finds such files (read-only) and create_app warns once per file.
"""
from __future__ import annotations

import logging
import sqlite3

from tools.db.storage import orphan_canvas_db_files


def _sqlite_file(path):
    """A SQLite file shaped like the orphan: the slides canvas's own schema."""
    from tools.slides.db.init_db import _SCHEMA_SQLITE

    c = sqlite3.connect(path)
    c.executescript(_SCHEMA_SQLITE)
    c.commit()
    c.close()


def test_a_sqlite_file_named_after_a_non_path_value_is_found(tmp_path):
    _sqlite_file(tmp_path / "icdev_slides")
    found = orphan_canvas_db_files(tmp_path, {"SLIDES_PG_DATABASE": "icdev_slides"})
    assert found == [{"path": str(tmp_path / "icdev_slides"), "variable": "SLIDES_PG_DATABASE"}]


def test_a_known_name_is_found_even_without_its_variable(tmp_path):
    _sqlite_file(tmp_path / "true")
    assert [f["variable"] for f in orphan_canvas_db_files(tmp_path, {})] == [None]


def test_a_non_sqlite_file_or_a_real_db_path_is_not_an_orphan(tmp_path):
    (tmp_path / "icdev_slides").write_text("not a database", encoding="utf-8")
    _sqlite_file(tmp_path / "canvas.db")
    env = {"SLIDES_PG_DATABASE": "icdev_slides", "SOME_DB_PATH": str(tmp_path / "canvas.db")}
    assert orphan_canvas_db_files(tmp_path, env) == []


def test_the_dashboard_warns_at_startup(tmp_path, monkeypatch, caplog):
    _sqlite_file(tmp_path / "icdev_slides")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SLIDES_PG_DATABASE", "icdev_slides")
    from tools.dashboard import app as dash

    with caplog.at_level(logging.WARNING):
        dash.create_app(testing=False)
    assert any("orphaned canvas database" in r.getMessage() and "icdev_slides" in r.getMessage()
               for r in caplog.records)
