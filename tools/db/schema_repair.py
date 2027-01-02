# CUI // SP-CTI
"""Create what a database is missing, from each module's own definition (cnvopt-small-06).

Why a database lacks these:

* SQLite: ``init_icdev_db.py`` ran only its own monolithic script, never the
  migration chain or a canvas ``db/init_db.py`` (``main`` now runs both).
* PostgreSQL: the ledger tables come from migrations newer than the snapshot.
  A database whose ledger marked them without running them
  (``bootstrap_pg``'s already-bootstrapped path), or whose runner stopped at an
  earlier failure, never got them, and nothing reports them as pending.

Nothing is defined here: every step calls the migration or module that owns the
table, or copies a column from ``pg_consolidated.sql``. Every step is idempotent and isolated, so one failure does not stop the rest.
"""
from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import os
from pathlib import Path

from tools.logging.icdev_logger import get_logger

logger = get_logger(__name__)

_TOOLS = Path(__file__).resolve().parent.parent
_MIGRATIONS = Path(__file__).resolve().parent / "migrations"

#: Post-snapshot migrations that create the ledgers (and widen idp_rule_exemptions).
#: The triggers they install make each ledger append-only.
LEDGER_MIGRATIONS = (
    "20261114162849_wf_declared_decisions",
    "20261117231010_coe_standard_events",
    "20261118010237_coe_exemptions_adrs",
    "20261118024513_coe_conformance_events",
    "20261118070149_coe_golden_path_events",
    "20261118104743_cop_academy_events",
    "20261118113000_data_discovery_export_events",
    "20261118140000_aibom_export_events",
    "20261118143737_finops_focus_events",
    "20261118231119_vr_events",
    "20261119040000_ec_events",
    "20261122003636_fb_events",
    "20261122112221_sp_events",
)

#: Migrations whose number another migration also carries. The runner keeps only
#: the first per version, so these never run on any database
#: (``python tools/db/migration_versions.py --shadowed``).
SHADOWED_MIGRATIONS = (
    "085_sg_ccir_trigger_events",
    "086_sg_intsums",
    "223_user_identity.sql",
    "236_personal_rag.sql",
)

#: Applies to an SQLite database after its tables exist: the hash-chain columns.
COLUMN_MIGRATIONS = ("20260815210105_blockchain_audit_hash_chain",)

#: Tables whose SQLite shape (monolith or stub migration) lacks columns that
#: pg_consolidated.sql, the schema of record, declares and the code reads.
SNAPSHOT_COLUMN_TABLES = (
    "child_telemetry", "llm_response_cache", "sg_conflict_events", "sg_cve_feed",
    "sg_ghost_signals", "sg_hitl_items", "sg_iw_effects", "sg_kg_edges", "sg_kg_nodes", "sg_orbat_units",
    "sg_vessel_tracks", "sg_wargames", "translation_jobs", "wg_style_profiles",
)

#: Tables a module creates on first write, so a reader on a new install found none.
#: (module, function); the function takes a connection.
_ENSURE_WITH_CONN = (
    ("tools.knowledge_graph.ingester", "_ensure_tables"),
    ("tools.ontology.federation", "_ensure_tables"),
    ("tools.rag.crag_evaluator", "_ensure_tables"),
    ("tools.workflow_canvas.template_library", "ensure_table"),
)

#: Columns the code writes that migration 058 declares and the PostgreSQL
#: snapshot's older sg_interdiction_results does not have.
_INTERDICTION_COLUMNS = (
    ("criticality_score", "REAL DEFAULT 0.0"),
    ("substitutability_inverse", "REAL DEFAULT 0.0"),
    ("composite_score", "REAL DEFAULT 0.0"),
    ("affected_units_json", "TEXT"),
    ("computed_at", "TEXT"),
)


def _is_pg(conn) -> bool:
    from tools.db.storage import is_pg

    return is_pg(conn)


def _tables(conn) -> set:
    if _is_pg(conn):
        rows = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()").fetchall()
    else:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "AND sql NOT LIKE 'CREATE VIRTUAL%'").fetchall()
    return {r[0] for r in rows}


def _columns(conn, table: str) -> set:
    if _is_pg(conn):
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = %s", (table,)).fetchall()
        return {r[0] for r in rows}
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _step(conn, name: str, fn, failed: dict) -> None:
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fn()
        conn.commit()
    except Exception as exc:  # noqa: BLE001 -- one owner's failure must not hide the others
        with contextlib.suppress(Exception):
            conn.rollback()
        failed[name] = str(exc)[:200]
        logger.warning("schema repair step %s failed: %s", name, exc)


class _Borrowed:
    """The caller's connection, for a migration that opens and closes its own."""

    def __init__(self, conn):
        self._conn = conn

    def close(self) -> None:
        pass

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _run_migration(conn, name: str) -> None:
    path = _MIGRATIONS / name
    if path.suffix == ".sql":
        conn.executescript(path.read_text(encoding="utf-8"))
        return
    spec = importlib.util.spec_from_file_location(f"_repair_{name}", path / "up.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if hasattr(module, "get_connection"):  # 085/086 ignore the connection they are given
        module.get_connection = lambda *a, **k: _Borrowed(conn)
    module.up(conn)


def _snapshot_columns(table: str) -> list:
    """(name, SQLite DDL) for each column the snapshot declares, nullable."""
    import re

    text = (_TOOLS / "db" / "schema" / "pg_consolidated.sql").read_text(encoding="utf-8-sig")
    columns: dict = {}
    pattern = rf"CREATE TABLE (?:IF NOT EXISTS )?(?:public\.)?{table} \(\n(.*?)\n\)"
    for body in re.findall(pattern, text, re.DOTALL):
        for line in body.split("\n"):
            match = re.match(r'\s*"?([a-z_][a-z0-9_]*)"?\s+([a-z]+)', line)
            if not match:  # a CONSTRAINT / PRIMARY KEY line is upper case
                continue
            name, kind = match.groups()
            ddl = {"integer": "INTEGER", "bigint": "INTEGER", "boolean": "INTEGER",
                   "real": "REAL", "double": "REAL", "numeric": "REAL"}.get(kind, "TEXT")
            default = re.search(r"DEFAULT ('[^']*'|-?[0-9.]+)", line)
            if default:
                ddl += f" DEFAULT {default.group(1)}"
            columns.setdefault(name, ddl)
    return list(columns.items())


def _snapshot_column_repair(conn) -> None:
    present = _tables(conn)
    for table in SNAPSHOT_COLUMN_TABLES:
        if table not in present:
            continue
        have = _columns(conn, table)
        for column, ddl in _snapshot_columns(table):
            if column not in have and column != "classification":
                conn.execute(f'ALTER TABLE {table} ADD COLUMN "{column}" {ddl}')


def _interdiction_columns(conn) -> None:
    if "sg_interdiction_results" not in _tables(conn):
        return
    have = _columns(conn, "sg_interdiction_results")
    for column, ddl in _INTERDICTION_COLUMNS:
        if column not in have:
            conn.execute(f"ALTER TABLE sg_interdiction_results ADD COLUMN {column} {ddl}")


def _monolith_tables() -> set:
    """Tables init_icdev_db's own script creates; their columns are not ours to change."""
    import re

    from tools.db.init_icdev_db import SCHEMA_SQL

    return set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", SCHEMA_SQL))


def _declared_without_label(table: str) -> bool:
    import re

    text = (_TOOLS / "db" / "schema" / "pg_consolidated.sql").read_text(encoding="utf-8-sig")
    pattern = rf"CREATE TABLE (?:IF NOT EXISTS )?(?:public\.)?{table} \(\n(.*?)\n\)"
    bodies = re.findall(pattern, text, re.DOTALL)
    return bool(bodies) and not any(re.search(r"^\s*classification\b", b, re.MULTILINE) for b in bodies)


def _citation_types_check(conn) -> None:
    """SQLite: widen a citation registry an older migration created first.

    SQLite cannot alter a CHECK, so the table is copied into a widened one.
    """
    import re

    from tools.provenance.citation_types import CITATION_TYPES, sqlite_check_clause

    name = "source_citation_registry"
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
    if not row or all(f"'{t}'" in row[0] for t in CITATION_TYPES):
        return
    widened, count = re.subn(r"CHECK\s*\(\s*citation_type\s+IN\s*\([^)]*\)\s*\)",
                             lambda _m: sqlite_check_clause(), row[0])
    if count != 1:
        raise RuntimeError(f"cannot find the citation_type constraint on {name}")
    extras = [r[0] for r in conn.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name=? AND type IN ('index','trigger') "
        "AND sql IS NOT NULL", (name,)).fetchall()]
    conn.execute(re.sub(rf"\b{name}\b", f"{name}_widened", widened, count=1))
    conn.execute(f"INSERT INTO {name}_widened SELECT * FROM {name}")  # nosec B608 -- constant name
    conn.execute(f"DROP TABLE {name}")
    conn.execute(f"ALTER TABLE {name}_widened RENAME TO {name}")
    for sql in extras:
        conn.execute(sql)
    conn.commit()


def label_tables(conn, tables) -> int:
    """Give each table the ``classification`` column the row-level predicate reads."""
    added = 0
    for table in sorted(tables):
        if table == "schema_migrations" or "classification" in _columns(conn, table):
            continue
        # The schema of record decides: a table it declares without the label
        # keeps that shape on SQLite too.
        if _declared_without_label(table):
            continue
        try:
            conn.execute(f'ALTER TABLE "{table}" ADD COLUMN classification TEXT DEFAULT \'CUI\'')
            conn.commit()
            added += 1
        except Exception as exc:  # noqa: BLE001 -- e.g. a search index's shadow table
            conn.rollback()
            logger.warning("could not label %s: %s", table, exc)
    return added


def repair_platform(conn) -> dict:
    """Bring the platform database on *conn* up to what the code reads."""
    failed: dict = {}
    before = _tables(conn)
    sqlite_only = () if _is_pg(conn) else SHADOWED_MIGRATIONS + COLUMN_MIGRATIONS
    for name in LEDGER_MIGRATIONS + sqlite_only:
        _step(conn, name, lambda n=name: _run_migration(conn, n), failed)
    for module, func in _ENSURE_WITH_CONN:
        _step(conn, module, lambda m=module, f=func: getattr(importlib.import_module(m), f)(conn), failed)
    _step(conn, "sg_interdiction_results", lambda: _interdiction_columns(conn), failed)
    if _is_pg(conn):
        # Neither the snapshot nor any migration declares these two.
        _step(conn, "ndc_stig_findings", _network_stig_schema, failed)
        _step(conn, "federal_ip_space", _ip_space_schema, failed)
    else:
        _step(conn, "snapshot_columns", lambda: _snapshot_column_repair(conn), failed)
        _step(conn, "citation_types", lambda: _citation_types_check(conn), failed)

    # On PostgreSQL only what this run created; on SQLite also everything the
    # migration chain made beyond the monolith, which no migration labelled.
    new = _tables(conn) - before
    if not _is_pg(conn):
        new = _tables(conn) - _monolith_tables()
    _step(conn, "classification", lambda: label_tables(conn, new), failed)
    return {"created": sorted(_tables(conn) - before), "failed": failed}


def init_canvas_databases() -> dict:
    """Run every canvas ``db/init_db.py`` so no canvas reads a file with no tables.

    Also creates the network tables only a first write or the demo generator made.
    SQLite only: on PostgreSQL these come from the snapshot and the migrations.
    """
    failed: dict = {}
    saved = os.environ.get("ICDEV_CANVAS_STORAGE_BACKEND")
    os.environ["ICDEV_CANVAS_STORAGE_BACKEND"] = "sqlite"
    try:
        for path in sorted(_TOOLS.glob("**/db/init_db.py")):
            name = "tools." + ".".join(path.relative_to(_TOOLS).with_suffix("").parts)
            try:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    module = importlib.import_module(name)
                    init = getattr(module, "init_db", None)
                    # Some take the platform connection (a migration calls those).
                    if init and not _needs_argument(init):
                        init()
            except Exception as exc:  # noqa: BLE001
                failed[name] = str(exc)[:200]
        for name, fn in (("pulse", _pulse_schema),
                         ("security_canvas_core", _security_canvas_core),
                         ("ndc_stig_findings", _network_stig_schema),
                         ("federal_ip_space", _ip_space_schema)):
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    fn()
            except Exception as exc:  # noqa: BLE001
                failed[name] = str(exc)[:200]
    finally:
        if saved is None:
            os.environ.pop("ICDEV_CANVAS_STORAGE_BACKEND", None)
        else:
            os.environ["ICDEV_CANVAS_STORAGE_BACKEND"] = saved
    for name, error in failed.items():
        logger.warning("canvas schema init %s failed: %s", name, error)
    return {"failed": failed}


def _needs_argument(fn) -> bool:
    import inspect

    return any(p.default is p.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
               for p in inspect.signature(fn).parameters.values())


def _pulse_schema() -> None:
    from tools.pulse.db import init_db

    init_db()


def _security_canvas_core() -> None:
    """The ZIG tables are declared in the canvas's migration, not its init_db."""
    from tools.security_canvas.db.init_db import get_connection

    conn = get_connection()
    try:
        path = _TOOLS / "security_canvas" / "db" / "migrations" / "001_security_canvas_core.sql"
        conn.executescript(path.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


def _network_stig_schema() -> None:
    """``ndc_stig_findings`` from its only definition, without the demo rows."""
    from tools.ndc import dod_lab_synthetic_data as lab

    conn = lab._get_conn()
    try:
        for ddl in lab._DDL:
            if "ndc_stig_findings" in ddl:
                conn.execute(ddl)
        conn.commit()
    finally:
        conn.close()


def _ip_space_schema() -> None:
    from tools.network import ip_address_space as space
    from tools.network.db.init_db import get_connection

    conn = get_connection()
    try:
        space._init_schema(conn)
        conn.commit()
    finally:
        conn.close()
