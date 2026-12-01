# CUI // SP-CTI
"""tbm-it-tags-01 — give mc_cloud_instances an ON-DEMAND price.

Migration 084 added spot / reserved_1yr / reserved_3yr / savings_plan price
columns and nothing for on-demand, so ``get_cloud_instances_advanced`` answers
``pricing_model='on_demand'`` with ``effective_price = NULL`` and ranks by vCPU.
Measured 2026-11-29 on origin/main: no writer of any price column exists.

The ICDEV[TBM] parent publishes a PUBLIC-LIST price catalogue
(``icdev_tbm.price_catalog/1``); ``server_migration.sync_cloud_catalog`` now
fills these three columns from it when ``ICDEV_TBM_PRICE_CATALOG`` names one.

  on_demand_price   USD per hour, public list (never a negotiated rate)
  price_source      the catalogue's book + source text, so a figure cites itself
  price_as_of       the catalogue's as_of date

All NULLABLE with no default: NULL means NO PRICE IS KNOWN, never $0.

Python, not up.sql, because the populations differ: live PostgreSQL carries the
table (old shape) and is ALTERed here; on SQLite the canvas keeps its OWN
migration_canvas.db built by tools/migration_canvas/db/init_db.py, whose
``_GAP_FILL_ALTER`` list gains the same three columns — this database may not
have the table at all, which is a no-op, not an error.
"""
from __future__ import annotations

TABLE = "mc_cloud_instances"
NEW_COLUMNS = (
    ("on_demand_price", "REAL"),
    ("price_source", "TEXT"),
    ("price_as_of", "TEXT"),
)


def _backend(conn) -> str:
    return getattr(conn, "_backend", "sqlite")


def _table_present(conn, backend: str) -> bool:
    if backend == "postgresql":
        row = conn.execute(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = %s",
            (TABLE,),
        ).fetchone()
        return row is not None
    # pg-portability: sqlite-only path — sqlite_master is the SQLite catalogue;
    # the PostgreSQL branch above reads information_schema instead.
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=%s", (TABLE,)
    ).fetchone()
    return row is not None


def existing_columns(conn, backend: str | None = None) -> set:
    """The column names the LIVE table carries — what an UPDATE may name."""
    backend = backend or _backend(conn)
    if backend == "postgresql":
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s",
            (TABLE,),
        ).fetchall()
        return {dict(r)["column_name"] for r in rows}
    # pg-portability: sqlite-only path — PRAGMA has no information_schema
    # equivalent and vice versa.
    rows = conn.execute(f"PRAGMA table_info({TABLE})").fetchall()
    out = set()
    for r in rows:
        d = dict(r) if hasattr(r, "keys") else None
        out.add(d["name"] if d and "name" in d else r[1])
    return out


def up(conn):
    backend = _backend(conn)
    if not _table_present(conn, backend):
        return            # the canvas creates the table, with these columns, in its own database
    present = existing_columns(conn, backend)
    for name, sql_type in NEW_COLUMNS:
        if name not in present:
            conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {name} {sql_type}")
    conn.commit()


def down(conn):
    """Drop exactly the columns this migration added, if present."""
    backend = _backend(conn)
    if not _table_present(conn, backend):
        return
    present = existing_columns(conn, backend)
    for name, _ in reversed(NEW_COLUMNS):
        if name in present:
            conn.execute(f"ALTER TABLE {TABLE} DROP COLUMN {name}")
    conn.commit()
