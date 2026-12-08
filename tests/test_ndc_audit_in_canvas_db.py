# CUI // SP-CTI
"""The NDC audit is written into a table that exists, and is append-only (R35).

``tools/network/blueprint_helpers._audit`` writes ``ndc_audit`` through the network
canvas connection. The table was created only in the MAIN database (migration 017), so
on a SQLite canvas database (``data/network_canvas.db``) every NDC audit write raised
``no such table`` into a "best-effort" warning, and nothing was ever recorded. The
canvas ``init_db`` now creates it, with UPDATE/DELETE refused at the database.
"""
from __future__ import annotations

import sqlite3

import pytest


@pytest.fixture()
def canvas(tmp_path, monkeypatch):
    from tools.network.db import init_db as nc
    monkeypatch.setattr(nc, "_NC_BACKEND", "sqlite")
    monkeypatch.setattr(nc, "DB_PATH", tmp_path / "nc.db")
    nc.init_db()
    return tmp_path / "nc.db"


def test_an_ndc_audit_write_lands_in_the_canvas_db(canvas):
    from tools.network import blueprint_helpers as bh
    bh._audit("CREATE", "topology", "t1", "made")
    c = sqlite3.connect(canvas)
    try:
        rows = c.execute("SELECT design_id, action FROM ndc_audit").fetchall()
    finally:
        c.close()
    assert ("t1", "CREATE") in rows


def test_the_canvas_ndc_audit_is_append_only(canvas):
    from tools.network import blueprint_helpers as bh
    bh._audit("CREATE", "topology", "t1", "made")
    c = sqlite3.connect(canvas)
    try:
        for stmt in ("UPDATE ndc_audit SET action='X'", "DELETE FROM ndc_audit"):
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                c.execute(stmt)
    finally:
        c.rollback()
        c.close()


def test_the_hook_protects_it_too():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for rel in (".claude/hooks/pre_tool_use.py", "icdev/data/claude_bootstrap/claude/hooks/pre_tool_use.py"):
        assert '"ndc_audit"' in (root / rel).read_text(encoding="utf-8"), rel


def test_postgres_also_refuses_truncate(monkeypatch):
    """Reviewer, round 17: the PG branch guarded UPDATE and DELETE but not TRUNCATE,
    which bypasses row triggers and empties the table in one statement."""
    import tools.db.storage as storage
    from tools.network.db import init_db as ndc

    class _Conn:
        def __init__(self):
            self.sql = []

        def execute(self, sql, *a):
            self.sql.append(" ".join(sql.split()))
    c = _Conn()
    monkeypatch.setattr(storage, "is_pg", lambda conn: True)
    ndc._ensure_ndc_audit(c)
    assert any("BEFORE TRUNCATE ON ndc_audit FOR EACH STATEMENT" in s for s in c.sql), c.sql
