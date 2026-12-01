# CUI // SP-CTI
"""Migration 20261201032850 — the ICDEV[TBM] contract feed lands in CPMP.

1. ``cpmp_tbm_feed_snapshots``: TBM's EVM metrics and appropriation funds for a contract,
   AS GIVEN by ``icdev_tbm.contract_feed/1`` (integer micros, ratio strings). Append-only by
   convention (``APPEND_ONLY_TABLES``); the latest row per (contract_id, period) is current.
   ``classification``/``tenant_id`` are present so the RLS predicate applies. Same DDL as
   ``tools/govcon/init_db.py::_CPMP_TBM_FEED_SNAPSHOTS_DDL``.
2. ``cpmp_evm_periods.source`` accepts ``'icdev_tbm'`` (the importer's actual-cost rows).
   PostgreSQL carries ``CHECK (source IN ('manual','calculated','imported'))`` from
   init_icdev_db.py; it is dropped and re-added with the extra value. SQLite cannot alter a
   CHECK in place, and a rebuild of a table other tables reference is not worth it for the
   init-fallback backend: a SQLite database built from the OLD init_icdev_db DDL keeps the
   narrower CHECK and the importer says so; fresh SQLite databases get the new DDL.

Every statement is IF [NOT] EXISTS, so a re-run converges.
"""
from __future__ import annotations

_TAG = "[20261201032850_cpmp_tbm_feed]"

TABLE = "cpmp_tbm_feed_snapshots"
CHECK_NAME = "cpmp_evm_periods_source_check"
SOURCES_BEFORE = ("manual", "calculated", "imported")
SOURCES_AFTER = SOURCES_BEFORE + ("icdev_tbm",)

DDL = (
    """CREATE TABLE IF NOT EXISTS cpmp_tbm_feed_snapshots (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    contract_number TEXT NOT NULL DEFAULT '',
    period TEXT NOT NULL,
    feed_format TEXT NOT NULL,
    feed_digest TEXT NOT NULL,
    payload_digest TEXT NOT NULL,
    tbm_classification TEXT NOT NULL DEFAULT '',
    allocation_runs TEXT NOT NULL DEFAULT '[]',
    mapping_source TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    imported_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    classification TEXT NOT NULL DEFAULT 'CUI',
    tenant_id TEXT
)""",
    "CREATE INDEX IF NOT EXISTS idx_cpmp_tbm_snap_contract ON cpmp_tbm_feed_snapshots(contract_id, period)",
)


def _is_pg(conn) -> bool:
    from tools.db.storage import is_pg

    return is_pg(conn)


def _pg_has_table(conn, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = %s",
        (name,),
    ).fetchone()
    return row is not None


def _set_source_check(conn, values) -> None:
    allowed = ", ".join(f"'{v}'" for v in values)
    conn.execute(f"ALTER TABLE cpmp_evm_periods DROP CONSTRAINT IF EXISTS {CHECK_NAME}")
    conn.execute(f"ALTER TABLE cpmp_evm_periods ADD CONSTRAINT {CHECK_NAME} CHECK (source IN ({allowed}))")


def up(conn) -> dict:
    for stmt in DDL:
        conn.execute(stmt)
    widened = False
    if _is_pg(conn) and _pg_has_table(conn, "cpmp_evm_periods"):
        _set_source_check(conn, SOURCES_AFTER)
        widened = True
    conn.commit()
    print(f"{_TAG} {TABLE} created; cpmp_evm_periods source CHECK widened={widened}")
    return {"status": "applied", "tables": [TABLE], "source_check_widened": widened}


def down(conn) -> dict:
    if _is_pg(conn) and _pg_has_table(conn, "cpmp_evm_periods"):
        row = conn.execute("SELECT COUNT(*) AS n FROM cpmp_evm_periods WHERE source = 'icdev_tbm'").fetchone()
        if dict(row)["n"]:
            raise RuntimeError(f"{_TAG} cpmp_evm_periods holds icdev_tbm rows; they are append-only "
                               "records and are not deleted, so the CHECK cannot be narrowed")
        _set_source_check(conn, SOURCES_BEFORE)
    conn.execute(f"DROP TABLE IF EXISTS {TABLE}")
    conn.commit()
    return {"status": "rolled_back"}
