# CUI // SP-CTI
"""Device inventory export for ICDEV[TBM] (contract ``icdev_it.devices/1``).

ICDEV[TBM] keeps its own ledger and never reads this platform's database, so the
device inventory crosses as a FILE. This module writes ``ni_devices`` into the
document TBM's ``tbm devices load`` reads:

    {"schema": "icdev_it.devices/1", "generated_at": ..., "marking": "CUI",
     "source": {...}, "excluded": {"synthetic": n}, "devices": [...]}

    python -m tools.assets.device_export --out devices.json [--currency USD] [--include-synthetic]

THE TWO TABLE SHAPES. The network canvas's ``CREATE TABLE IF NOT EXISTS`` DDL
and the migrated PostgreSQL table have diverged (rmf-disc-01 measured it): only
the live table has ``source``, ``classification``, ``criticality`` and
``contract_expiry``. The row is read with ``SELECT *`` and each field is taken
when its column exists, so neither shape needs a fallback query, and a column
that is absent exports as null -- never as a default.

A STORED 0 IS NOT A PRICE. ``purchase_cost`` and ``annual_maintenance_cost``
are ``REAL DEFAULT 0``: a device nobody priced reads 0, indistinguishable from
a free one. Both export as null when 0, so TBM sees "unknown", never "$0".
Amounts go out as decimal STRINGS (shortest round-trip of the stored REAL), so
the reader never has to parse a JSON float.

A SYNTHETIC ROW IS NOT AN OBSERVATION (rmf-vis-01). Rows whose ``source`` is in
``visibility.NON_OBSERVATION_SOURCES`` are excluded by default and COUNTED under
``excluded``, never silently dropped; ``--include-synthetic`` keeps them and
says so in ``source.includes_synthetic``.

CURRENCY IS DECLARED, NOT GUESSED. ``ni_devices`` carries none. A device's
``properties_json.currency`` wins; otherwise the operator's ``--currency``;
otherwise null.

The document is CUI (``ni_devices.classification`` defaults to CUI) and is
written owner-read/write only.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

SCHEMA = "icdev_it.devices/1"
MARKING = "CUI"
_TEXT = ("device_type", "vendor", "model", "site", "criticality", "purchase_date",
         "contract_expiry", "eol_date", "eos_date", "classification")


def _nc_conn():
    """The NETWORK CANVAS connection: on SQLite the canvas has its own file,
    and the platform connection would read nothing while raising nothing."""
    from tools.network.db.init_db import get_connection as nc_conn

    return nc_conn()


def _props(raw: Any) -> dict:
    """properties_json parsed in PYTHON (never json_extract in SQL)."""
    if isinstance(raw, dict):
        return raw
    try:
        v = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def _amount(v: Any) -> str | None:
    """A stored REAL as a decimal string; 0 or empty (the column default) is unknown."""
    if v is None or v == "":
        return None
    f = float(v)
    if f == 0:
        return None
    return repr(f)


def _text(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _non_observation_sources() -> tuple[str, ...]:
    from tools.assets.visibility import NON_OBSERVATION_SOURCES

    return NON_OBSERVATION_SOURCES


def device_record(row: dict, currency: str | None = None) -> dict:
    props = _props(row.get("properties_json"))
    out: dict[str, Any] = {"id": str(row["id"]), "name": _text(row.get("label"))}
    for k in _TEXT:
        out[k] = _text(row.get(k))
    out["purchase_cost"] = _amount(row.get("purchase_cost"))
    out["annual_maintenance_cost"] = _amount(row.get("annual_maintenance_cost"))
    out["currency"] = _text(props.get("currency")) or currency
    for k in ("consumer", "solution"):
        out[k] = _text(props.get(k))
    return out


def build(conn=None, currency: str | None = None, include_synthetic: bool = False) -> dict:
    own = conn is None
    conn = conn or _nc_conn()
    try:
        # dict(row): sqlite3.Row on SQLite, RealDictRow on PostgreSQL -- both by name.
        rows = [dict(r) for r in conn.execute("SELECT * FROM ni_devices ORDER BY id").fetchall()]
    finally:
        if own:
            with contextlib.suppress(Exception):
                conn.close()
    skip = _non_observation_sources()
    devices, excluded = [], 0
    for r in rows:
        if not include_synthetic and (_text(r.get("source")) or "").lower() in skip:
            excluded += 1
            continue
        devices.append(device_record(r, currency))
    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "marking": MARKING,
        "source": {"system": "ICDEV[IT]", "table": "ni_devices", "includes_synthetic": include_synthetic},
        "excluded": {"synthetic": excluded},
        "devices": devices,
    }


def write(doc: dict, out: Path) -> Path:
    """Write the CUI document owner-read/write only (created 0600, never widened)."""
    out = Path(out)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=f"Export ni_devices as {SCHEMA} for ICDEV[TBM] (CUI).")
    p.add_argument("--out", required=True, help="the JSON file to write (created 0600)")
    p.add_argument("--currency", help="ISO 4217 code for devices whose properties_json names none")
    p.add_argument("--include-synthetic", action="store_true",
                   help="keep source='synthetic' demo rows (excluded and counted by default)")
    p.add_argument("--json", action="store_true", help="print a JSON summary")
    a = p.parse_args(argv)
    cur = (a.currency or "").strip().upper() or None
    if cur and (len(cur) != 3 or not cur.isalpha()):
        p.error(f"--currency {a.currency!r} is not an ISO 4217 code")
    doc = build(currency=cur, include_synthetic=a.include_synthetic)
    path = write(doc, Path(a.out))
    summary = {"out": str(path), "devices": len(doc["devices"]), "excluded": doc["excluded"],
               "marking": MARKING, "schema": SCHEMA}
    print(json.dumps(summary) if a.json else
          f"wrote {summary['devices']} devices to {path} ({MARKING}); excluded {doc['excluded']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
