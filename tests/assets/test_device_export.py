# CUI // SP-CTI
"""Pytest suite — device inventory export for ICDEV[TBM] (icdev_it.devices/1).

WHAT IS PINNED HERE is what fails GREEN if broken: a stored 0 exported as a
price (``REAL DEFAULT 0`` reads 0 for a device nobody priced, and TBM would
book "$0" instead of "unknown"); a column the table does not have exported as a
default instead of null; a synthetic demo row exported as an observed device,
or dropped without being counted; and a CUI file left world-readable.

Both table shapes are exercised, because they have diverged: the network
canvas's own DDL (no source / classification / contract_expiry) and the
migrated live table. Each is a SQLite file under tmp_path behind a
monkeypatched canvas connection -- no network, no live database.
"""
from __future__ import annotations

import importlib
import json
import sqlite3
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.assets import device_export as dx
from tools.db.storage import StorageConnection

# The canvas's CREATE TABLE IF NOT EXISTS shape (tools/network/db/init_db.py), trimmed.
_CANVAS_DDL = """
CREATE TABLE ni_devices (
    id TEXT PRIMARY KEY, topology_id TEXT, node_id TEXT NOT NULL, label TEXT NOT NULL,
    device_type TEXT NOT NULL, vendor TEXT, model TEXT, eol_date TEXT, eos_date TEXT,
    purchase_date TEXT, purchase_cost REAL DEFAULT 0, annual_maintenance_cost REAL DEFAULT 0,
    site TEXT, criticality_score REAL DEFAULT 0, properties_json TEXT DEFAULT '{}');
"""
# The migrated live shape (pg_consolidated.sql), trimmed.
_LIVE_DDL = """
CREATE TABLE ni_devices (
    id TEXT PRIMARY KEY, topology_id TEXT, node_id TEXT NOT NULL, label TEXT,
    device_type TEXT, vendor TEXT, model TEXT, eol_date TEXT, eos_date TEXT,
    purchase_date TEXT, purchase_cost REAL DEFAULT 0, annual_maintenance_cost REAL,
    criticality TEXT DEFAULT 'YELLOW', site TEXT, contract_expiry TEXT,
    classification VARCHAR(50) DEFAULT 'CUI', source TEXT, properties_json TEXT);
"""


def _db(path: Path, ddl: str, rows: list[tuple[str, dict]]) -> Path:
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(ddl)
        for _, row in rows:
            cols = ", ".join(row)
            conn.execute(f"INSERT INTO ni_devices ({cols}) VALUES ({', '.join('?' * len(row))})",
                         tuple(row.values()))
        conn.commit()
    finally:
        conn.close()
    return path


def _translated(path: Path) -> StorageConnection:
    raw = sqlite3.connect(str(path))
    raw.row_factory = sqlite3.Row
    return StorageConnection(raw, "sqlite")


@pytest.fixture()
def canvas(tmp_path: Path) -> Path:
    return _db(tmp_path / "canvas.db", _CANVAS_DDL, [
        ("rtr", {"id": "rtr", "node_id": "n1", "label": "core-router", "device_type": "router",
                 "purchase_cost": 18500.25, "annual_maintenance_cost": 0, "eol_date": "2027-06-30",
                 "properties_json": json.dumps({"consumer": "Mission Operations"})}),
        ("lt", {"id": "lt", "node_id": "n2", "label": "laptop", "device_type": "laptop",
                "properties_json": json.dumps({"currency": "eur"})}),
    ])


@pytest.fixture()
def live(tmp_path: Path) -> Path:
    return _db(tmp_path / "live.db", _LIVE_DDL, [
        ("srv", {"id": "srv", "node_id": "n1", "label": "app-server", "device_type": "server",
                 "purchase_cost": 9200.0, "annual_maintenance_cost": 0.0, "criticality": "RED",
                 "contract_expiry": "2027-02-28", "classification": "CUI", "source": "netbox",
                 "properties_json": "not json"}),
        ("demo", {"id": "demo", "node_id": "n2", "label": "demo-switch", "device_type": "switch",
                  "source": "synthetic", "classification": "CUI"}),
    ])


def _wire(monkeypatch, db: Path) -> None:
    init_db = importlib.import_module("tools.network.db.init_db")
    monkeypatch.setattr(init_db, "get_connection", lambda *a, **k: _translated(db))


def test_a_stored_zero_is_unknown_and_amounts_are_strings(monkeypatch, canvas):
    _wire(monkeypatch, canvas)
    by = {d["id"]: d for d in dx.build(currency="USD")["devices"]}
    assert by["rtr"]["purchase_cost"] == "18500.25"
    assert by["rtr"]["annual_maintenance_cost"] is None           # REAL DEFAULT 0 -> unknown, never "$0"
    assert by["lt"]["purchase_cost"] is None and by["lt"]["annual_maintenance_cost"] is None


def test_a_missing_column_exports_null_not_a_default(monkeypatch, canvas):
    _wire(monkeypatch, canvas)
    rtr = {d["id"]: d for d in dx.build()["devices"]}["rtr"]
    assert rtr["classification"] is None and rtr["contract_expiry"] is None
    assert rtr["criticality"] is None                              # criticality_score is not criticality
    assert rtr["name"] == "core-router" and rtr["eol_date"] == "2027-06-30"
    assert rtr["consumer"] == "Mission Operations"


def test_currency_is_the_devices_own_then_the_operators(monkeypatch, canvas):
    _wire(monkeypatch, canvas)
    by = {d["id"]: d for d in dx.build(currency="USD")["devices"]}
    assert by["lt"]["currency"] == "eur" and by["rtr"]["currency"] == "USD"
    assert {d["id"]: d for d in dx.build()["devices"]}["rtr"]["currency"] is None


def test_synthetic_rows_are_excluded_and_counted(monkeypatch, live):
    _wire(monkeypatch, live)
    doc = dx.build()
    assert [d["id"] for d in doc["devices"]] == ["srv"]
    assert doc["excluded"] == {"synthetic": 1} and doc["source"]["includes_synthetic"] is False
    kept = dx.build(include_synthetic=True)
    assert [d["id"] for d in kept["devices"]] == ["demo", "srv"] and kept["source"]["includes_synthetic"] is True


def test_the_live_shape_carries_its_extra_columns(monkeypatch, live):
    _wire(monkeypatch, live)
    srv = dx.build()["devices"][0]
    assert (srv["classification"], srv["criticality"], srv["contract_expiry"]) == ("CUI", "RED", "2027-02-28")
    assert srv["purchase_cost"] == "9200.0" and srv["annual_maintenance_cost"] is None
    assert srv["consumer"] is None                                 # unparseable properties_json -> nothing claimed


def test_the_document_names_its_contract_and_marking(monkeypatch, live):
    _wire(monkeypatch, live)
    doc = dx.build()
    assert doc["schema"] == "icdev_it.devices/1" and doc["marking"] == "CUI"
    assert doc["source"]["table"] == "ni_devices"


def test_the_cli_writes_an_owner_only_file(monkeypatch, live, tmp_path, capsys):
    _wire(monkeypatch, live)
    out = tmp_path / "devices.json"
    assert dx.main(["--out", str(out), "--currency", "usd", "--json"]) == 0
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["devices"][0]["currency"] == "USD"
    assert json.loads(capsys.readouterr().out)["devices"] == 1


def test_a_bad_currency_is_refused(monkeypatch, live, tmp_path):
    _wire(monkeypatch, live)
    with pytest.raises(SystemExit):
        dx.main(["--out", str(tmp_path / "d.json"), "--currency", "dollars"])
