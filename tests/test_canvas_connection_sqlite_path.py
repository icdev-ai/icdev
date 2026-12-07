# CUI // SP-CTI
"""Canvas modules open the database their canvas's own init_db created (SQLite mode).

On a SQLite-pinned deployment, a canvas's init_db builds its tables in its own file
(data/network_canvas.db, data/data_canvas.db, ...), and its blueprint reads and writes
there. Modules that called storage.get_canvas_connection() opened the DEFAULT database
instead: measured, 0 of the network canvas's 146 tables and 0 of the data canvas's 45
were visible through it. The network NQE audit row never landed; the data canvas twin
read data_designs/data_nodes from a database the canvas never writes. PostgreSQL is
unaffected (one shared database). get_canvas_connection(sqlite_path=...) names the
canvas file; the listed call sites pass their canvas's DB_PATH.
"""
from __future__ import annotations

import ast
import sqlite3
from pathlib import Path

import pytest

from tools.db import storage

ROOT = Path(__file__).resolve().parents[1]

#: module -> the canvas init_db whose DB_PATH every get_canvas_connection call must pass.
#: Only modules whose connection touches canvas tables ALONE. Not listed, on purpose:
#: modules on platform tables (freshness_guardian, attack_graph_db, the event emitters,
#: ip_address_space, observability's canvas_kg_*/canvas_ai_decisions/ndc_topologies
#: reads) and MIXED ones -- data_canvas/discovery_bundle reads data_* and writes
#: data_discovery_export_events (a platform migration) on one connection; on SQLite
#: no single file holds both, so that needs a connection per table, not this rewire.
REWIRED = {
    "tools/network/routes/misc.py": "tools.network.db.init_db",
    "tools/data_canvas/anomaly_detector.py": "tools.data_canvas.db.init_db",
    "tools/data_canvas/mcp_scanner.py": "tools.data_canvas.db.init_db",
    "tools/data_canvas/pii_scanner.py": "tools.data_canvas.db.init_db",
    "tools/data_canvas/twin.py": "tools.data_canvas.db.init_db",
}


@pytest.fixture()
def sqlite_pinned(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_CANVAS_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(tmp_path / "icdev.db"))
    return tmp_path


def _tables(path):
    with sqlite3.connect(path) as c:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_sqlite_path_names_the_canvas_file(sqlite_pinned):
    canvas_db = sqlite_pinned / "canvas.db"
    sqlite3.connect(canvas_db).execute("CREATE TABLE marker (x)").connection.close()
    conn = storage.get_canvas_connection(sqlite_path=canvas_db)
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    finally:
        conn.close()
    assert "marker" in names


def test_a_path_in_the_named_variable_still_wins(sqlite_pinned, monkeypatch):
    override = sqlite_pinned / "override.db"
    sqlite3.connect(override).execute("CREATE TABLE from_override (x)").connection.close()
    monkeypatch.setenv("SOME_CANVAS_DB_PATH", str(override))
    conn = storage.get_canvas_connection("SOME_CANVAS_DB_PATH", sqlite_path=sqlite_pinned / "x.db")
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    finally:
        conn.close()
    assert "from_override" in names


def test_the_nqe_audit_row_lands_in_the_network_canvas_database(sqlite_pinned, monkeypatch):
    from flask import Blueprint, Flask, g

    from tools.network.db import init_db as nc_init
    from tools.network.routes import misc

    monkeypatch.setattr(nc_init, "_NC_BACKEND", "sqlite")
    monkeypatch.setattr(nc_init, "DB_PATH", sqlite_pinned / "network_canvas.db")
    nc_init.init_db()
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _user():
        g.current_user = {"id": "u1", "role": "isso"}
    bp = Blueprint("nqe_sqlite_path", __name__)
    misc.register_misc_routes(bp)
    app.register_blueprint(bp)
    client = app.test_client()
    with client.session_transaction() as s:
        s["user_id"] = "u1"
    monkeypatch.setattr("tools.network.nql_translator.nl_to_nql", lambda *a, **k: "foreach d in network.devices select {d.label}")
    resp = client.post("/api/nqe/translate", json={"text": "show devices"})
    assert resp.status_code == 200 and resp.get_json().get("audited") is True, resp.get_json()
    with sqlite3.connect(sqlite_pinned / "network_canvas.db") as c:
        assert c.execute("SELECT COUNT(*) FROM nc_nqe_audit_log WHERE action='translate'").fetchone()[0] == 1


def test_the_data_canvas_twin_reads_what_the_canvas_wrote(sqlite_pinned, monkeypatch):
    from tools.data_canvas import twin
    from tools.data_canvas.db import init_db as dc_init

    monkeypatch.setattr(dc_init, "_DDC_BACKEND", "sqlite")
    monkeypatch.setattr(dc_init, "DB_PATH", sqlite_pinned / "data_canvas.db")
    dc_init.init_db()
    conn = dc_init.get_connection()
    conn.execute("INSERT INTO data_designs (id, name, classification) VALUES ('d1', 'D', 'CUI')")
    conn.execute("INSERT INTO data_nodes (id, design_id, node_type, label) VALUES ('n1', 'd1', 'table', 'T')")
    conn.commit()
    conn.close()
    snap = twin.take_snapshot("d1")
    assert snap["table_count"] == 1, snap  # read from the canvas file, where the canvas wrote it


def test_every_listed_call_site_passes_its_canvas_db_path():
    """Pin: a get_canvas_connection call in a rewired module names its canvas file."""
    bad = []
    for rel, init_mod in REWIRED.items():
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8-sig"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", None)) == "get_canvas_connection":
                if not any(k.arg == "sqlite_path" for k in n.keywords):
                    bad.append(f"{rel}:{n.lineno}")
    assert bad == []
