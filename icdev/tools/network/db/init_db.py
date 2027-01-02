"""
Network Design Canvas — DB initializer
Creates schema and seeds 12 canonical network templates.

Dual-backend: SQLite (default) or PostgreSQL.
Set NC_STORAGE_BACKEND=postgresql + NC_PG_* env vars to use PostgreSQL.
SQLite is the default for dev, air-gap, and single-user deployments.
PostgreSQL is recommended for production multi-user/global deployments.
"""

import json
import os
import sys
import threading
import uuid  # noqa: F401 -- part of this module's existing surface
import re as _re_cksites
from datetime import datetime, timezone
from pathlib import Path

# kax-conflict-05: run by path, sys.path[0] is this file's own directory — never
# the import root. Bootstrap it before the first first-party import below.
# parents[N] is whatever holds this file's `tools` package: the repo root in
# tools/, and <repo>/icdev in the icdev/ mirror (which is what a wheel ships).
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_ICDEV_ROOT = _REPO_ROOT if (_REPO_ROOT / "icdev").is_dir() else _REPO_ROOT.parent
if str(_ICDEV_ROOT) not in sys.path:
    sys.path.insert(0, str(_ICDEV_ROOT))

from icdev.tools.network.db.constants import (  # noqa: F401
    _check,
    ACTION_TYPES,
    ALERT_ACTIONS,
    APPLICATION_TYPES,
    APPROVAL_STATUS,
    AUDIT_ACTIONS,
    CLASSIFICATIONS,
    CVE_DATA_SOURCES,
    DOC_SOURCES,
    DOC_TYPES,
    DOMAIN_TYPES,
    EXCEPTION_TYPES,
    EXPOSURE_TYPES,
    FINDING_DATA_SOURCES,
    FINDING_STATUS,
    FLOW_CLASSIFICATIONS,
    HITL_STATUS,
    ICON_TYPES,
    IMPACT_LEVELS,
    INGEST_CHANNELS,
    INGEST_RUN_STATUS,
    INGEST_STATUS,
    LINK_EVENT_TYPES,
    NQE_SOURCES,
    NQE_SOURCES_STATIC,
    PARTNER_TYPES,
    PATCH_STATUS,
    PEER_STATUS,
    PERSONA_IDS,
    RECURRENCES,
    REMEDIATION_STATUS,
    RESULT_STATUS,
    RISK_LEVELS,
    SEVERITY_HML,
    SEVERITY_LEVELS,
    SIMULATION_STATUS,
    TRENDS,
)
from icdev.tools.network.db.init_db_schema_1 import SCHEMA_PART_1 as _SCHEMA_PART_1
from icdev.tools.network.db.init_db_schema_2 import SCHEMA_PART_2 as _SCHEMA_PART_2
from icdev.tools.network.db.init_db_seed_helpers import _edge, _node  # noqa: F401 -- used by the seeds below
from icdev.tools.network.db.init_db_templates_1 import TEMPLATES_PART_1 as _TEMPLATES_PART_1
from icdev.tools.network.db.init_db_templates_2 import TEMPLATES_PART_2 as _TEMPLATES_PART_2
from icdev.tools.network.db.init_db_templates_3 import TEMPLATES_PART_3 as _TEMPLATES_PART_3
from icdev.tools.network.db.init_db_templates_4 import TEMPLATES_PART_4 as _TEMPLATES_PART_4
from icdev.tools.network.db.init_db_templates_5 import TEMPLATES_PART_5 as _TEMPLATES_PART_5
from icdev.tools.network.db.init_db_templates_6 import TEMPLATES_PART_6 as _TEMPLATES_PART_6
from icdev.tools.network.db.init_db_enclave_1 import ENCLAVE_SNIPPETS_PART_1 as _ENCLAVE_SNIPPETS_PART_1
from icdev.tools.network.db.init_db_enclave_2 import ENCLAVE_SNIPPETS_PART_2 as _ENCLAVE_SNIPPETS_PART_2

# When integrated into ICDEV, DB lives in data/ directory
_ICDEV_ROOT = Path(__file__).resolve().parents[3]  # tools/network/db -> ICDev root
DB_PATH = _ICDEV_ROOT / "data" / "network_canvas.db"

# Backend detection — PG-primary: inherit the platform backend (no hard sqlite
# default). NC_STORAGE_BACKEND overrides for a dedicated network_canvas backend.
_NC_BACKEND = os.environ.get("NC_STORAGE_BACKEND", os.environ.get("ICDEV_CANVAS_STORAGE_BACKEND", os.environ.get("ICDEV_STORAGE_BACKEND", "postgresql"))).lower()


def get_connection():
    """Get a database connection — SQLite or PostgreSQL.

    Returns a connection that supports:
        conn.execute(sql, params) — with ? placeholders (auto-translated for PG)
        conn.commit()
        conn.close()
        row["column_name"] — dict-like row access

    For PostgreSQL, uses ICDEV's StorageConnection wrapper which
    auto-translates SQLite SQL to PostgreSQL (? → %s, PRAGMA → no-op, etc.)

    cvx-sql-03: this is the canvas-connection pattern — it already disables RLS
    by clearing the security context below (see the annotated call).

    ON POSTGRESQL THIS CANVAS USES THE SHARED icdev DATABASE, and always has.
    The note here used to say it was NOT renamed to get_canvas_connection()
    "because that helper targets the shared icdev DB on PG, which would break
    this canvas's dedicated NC_PG_DATABASE=network_canvas contract". There was no
    such contract: ``get_connection()`` honours db_path as a SQLite file ONLY
    when the backend is sqlite and the name ends in '.db'; on PostgreSQL it
    ignores db_path and connects to the shared database, exactly as its own
    comment says.

    This canvas is the proof, because here the dedicated database was actually
    created. Measured 2026-08-16 on the live box: database ``network_canvas``
    exists and holds ZERO tables, while ``icdev`` holds 139 ``nc_*`` tables.
    Someone followed .env.example, created it, and not one row ever landed in
    it — the canvas has been writing to the shared database the whole time.

    So behaviour is unchanged and only the claim is; table-prefix namespacing IS
    the platform's design for canvas tables on PG. Passing the name was worse
    than useless: on a SQLite backend a bare name does not end in '.db', so it
    created an extension-less database file called ``network_canvas`` in whatever
    directory the process started from, outside the ``data/*.db`` ignore rule.
    """
    if _NC_BACKEND == "postgresql":
        try:
            from tools.db.storage import get_connection as _icdev_conn

            # Use ICDEV's storage layer which handles PG translation. No db_path:
            # the shared icdev database is what this returns anyway.
            conn = _icdev_conn()
            # Canvas tables have no tenant_id/classification columns — disable
            # RLS so the global row-level predicate does not raise UndefinedColumn.
            conn.set_security_context(None)  # rls-bypass: canvas tables lack tenant_id/classification columns; RLS predicate would raise UndefinedColumn (ndc program)
            return conn
        except ImportError:
            pass  # Fall through to SQLite
    # SQLite fallback (backup / air-gap). Wrap in StorageConnection so NC callers'
    # PG-native %s placeholders translate to ? on the SQLite path too.
    import sqlite3 as _sqlite3
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = _sqlite3.connect(str(DB_PATH))
    conn.row_factory = _sqlite3.Row
    try:
        from tools.db.storage import StorageConnection

        return StorageConnection(conn, "sqlite")
    except ImportError:
        return conn



# ---------------------------------------------------------------------------
# CHECK-constraint derivation (cvx-sql-04)
# ---------------------------------------------------------------------------
# Every string-valued CHECK constraint in the schema below is a marker
# (@@CK<n>@@) rendered from a Python constant, so the SQL can never silently
# drift from the enum. _CHECK_SITES is ordered to match the markers in
# _SCHEMA_TEMPLATE; the value-set parity test asserts the rendered SQL matches
# these constants exactly.
_CHECK_SITES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("partner_type", PARTNER_TYPES),
    ("status", PEER_STATUS),
    ("classification", CLASSIFICATIONS),
    ("impact_level", IMPACT_LEVELS),
    ("doc_type", DOC_TYPES),
    ("status", INGEST_STATUS),
    ("channel", INGEST_CHANNELS),
    ("status", INGEST_RUN_STATUS),
    ("app_type", APPLICATION_TYPES),
    ("classification", FLOW_CLASSIFICATIONS),
    ("domain_type", DOMAIN_TYPES),
    ("action_type", ACTION_TYPES),
    ("persona_id", PERSONA_IDS),
    ("icon_type", ICON_TYPES),
    ("doc_source", DOC_SOURCES),
    ("severity", SEVERITY_LEVELS),
    ("data_source", FINDING_DATA_SOURCES),
    ("hitl_status", HITL_STATUS),
    ("status", FINDING_STATUS),
    ("severity", SEVERITY_LEVELS),
    ("status", REMEDIATION_STATUS),
    ("exception_type", EXCEPTION_TYPES),
    ("risk_level", RISK_LEVELS),
    ("status", APPROVAL_STATUS),
    ("result", RESULT_STATUS),
    ("severity", SEVERITY_HML),
    ("action", ALERT_ACTIONS),
    ("data_source", CVE_DATA_SOURCES),
    ("action", AUDIT_ACTIONS),
    ("trend", TRENDS),
    ("exposure_type", EXPOSURE_TYPES),
    ("nqe_source", NQE_SOURCES),
    ("status", PATCH_STATUS),
    ("recurrence", RECURRENCES),
    ("simulation_status", SIMULATION_STATUS),
    ("risk_tier", RISK_LEVELS),
    ("nqe_source", NQE_SOURCES_STATIC),
    ("event_type", LINK_EVENT_TYPES),
    ("flap_risk", RISK_LEVELS),
    ("risk_tier", RISK_LEVELS),
    ("risk_tier", RISK_LEVELS),
    ("risk_tier", RISK_LEVELS),
    ("vendor_risk_rating", RISK_LEVELS),
)


def _render_schema(template: str) -> str:
    """Substitute @@CK<n>@@ markers with CHECK clauses derived from constants."""
    out = template
    for i, (col, values) in enumerate(_CHECK_SITES, start=1):
        out = out.replace(f"@@CK{i}@@", _check(col, values))
    return out


# These tables are enumerated by path in args/schema_drift_census.txt, so their
# definitions stay in this file.
_KEPT_TABLES_1 = (
    """CREATE TABLE IF NOT EXISTS nc_compliance_findings (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    audit_id    TEXT REFERENCES nc_compliance_checks(id),
    rule_id     TEXT NOT NULL,                 -- e.g. NET-ENC-001
    regime      TEXT NOT NULL,                 -- fisma_high, stig, fips, zta, cjis, icd503, cnss1253
    severity    TEXT DEFAULT 'CAT2',           -- CAT1, CAT2, CAT3
    title       TEXT NOT NULL,
    description TEXT,
    affected_entity TEXT,                      -- node/edge ID or label
    affected_type TEXT,                        -- node, edge, topology
    status      TEXT DEFAULT 'open',           -- open, remediated, accepted_risk, false_positive
    fix_action  TEXT,                          -- JSON: {action, params} for one-click fix
    remediated_at TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);""",
    """CREATE TABLE IF NOT EXISTS nc_groups (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    parent_id   TEXT,                   -- NULL = top-level, else nested inside parent group
    csp         TEXT,                   -- aws, azure, gcp, oci, ibm, custom
    group_type  TEXT DEFAULT 'full',    -- full (with components), outline (high-level only)
    label       TEXT NOT NULL,
    description TEXT,
    auto_nodes_json TEXT DEFAULT '[]',  -- auto-populated node IDs when group_type=full
    pos_x       REAL DEFAULT 0,
    pos_y       REAL DEFAULT 0,
    width       REAL DEFAULT 400,
    height      REAL DEFAULT 300,
    color       TEXT,                   -- override color (default from CSP)
    collapsed   INTEGER DEFAULT 0,     -- 1 = collapsed (hide children)
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);""",
    """CREATE TABLE IF NOT EXISTS nc_backups (
    id          TEXT PRIMARY KEY,
    backup_type TEXT DEFAULT 'manual',   -- manual, scheduled
    file_path   TEXT NOT NULL,
    file_size_bytes INTEGER DEFAULT 0,
    includes_json TEXT DEFAULT '[]',      -- ["icdev.db", "network_canvas.db", "args/", ...]
    notes       TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);""",
    """CREATE TABLE IF NOT EXISTS nc_ato_packages (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    region_id   TEXT,                   -- NULL = full topology, else nc_groups.id
    system_name TEXT NOT NULL,
    classification TEXT DEFAULT 'CUI',
    regimes     TEXT DEFAULT '["fisma_high","stig"]',  -- JSON array
    package_json TEXT NOT NULL DEFAULT '{}',            -- full generated package
    summary_json TEXT NOT NULL DEFAULT '{}',            -- readiness summary
    overall_readiness TEXT DEFAULT 'RED',               -- GREEN, YELLOW, RED
    stig_pass_rate REAL DEFAULT 0,
    compliance_score REAL DEFAULT 0,
    created_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);""",
    """CREATE TABLE IF NOT EXISTS nc_tags (
    id          TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,     -- project, topology
    entity_id   TEXT NOT NULL,
    tag         TEXT NOT NULL,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(entity_type, entity_id, tag)
);""",
    """CREATE TABLE IF NOT EXISTS nc_alert_rules (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    metric      TEXT NOT NULL,            -- peering_utilization, compliance_pct, eol_months, port_utilization, power_pct, rack_utilization
    operator    TEXT DEFAULT 'gt',        -- gt, lt, eq, gte, lte
    threshold   REAL NOT NULL,
    severity    TEXT DEFAULT 'warning',   -- info, warning, critical
    enabled     INTEGER DEFAULT 1,
    created_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);""",
    """CREATE TABLE IF NOT EXISTS nc_favorites (
    id          TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,            -- project, topology, peering
    entity_id   TEXT NOT NULL,
    label       TEXT,
    user_id     TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(entity_type, entity_id, user_id)
);""",
)
_KEPT_TABLES_2 = (
    """CREATE TABLE IF NOT EXISTS nc_standards_checks (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    standard    TEXT NOT NULL,            -- e.g., "Enterprise Ref Arch", "Vendor Approved List"
    check_item  TEXT NOT NULL,
    status      TEXT DEFAULT 'pending',   -- pending, compliant, deviation, waiver
    deviation_reason TEXT,
    waiver_ref  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);""",
    """CREATE TABLE IF NOT EXISTS nc_notifications (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    event_type  TEXT NOT NULL,        -- review_submitted, review_decided, gate_blocked, phase_changed
    title       TEXT NOT NULL,
    body        TEXT,
    is_read     INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);""",
    """CREATE TABLE IF NOT EXISTS nc_phase_infoboxes (
    id          TEXT PRIMARY KEY,
    topo_id     TEXT NOT NULL,
    phase_key   TEXT NOT NULL,       -- 'current', 'phase-1', 'phase-2', 'final'
    box_id      TEXT NOT NULL,       -- 'device-inventory', 'link-utilization', etc.
    override_json TEXT DEFAULT '{}', -- JSON: {rows: [{label, value, status}], color, title}
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(topo_id, phase_key, box_id)
);""",
    """CREATE TABLE IF NOT EXISTS nc_poam_items (
    id              TEXT PRIMARY KEY,
    poam_id         TEXT UNIQUE NOT NULL,
    advisory_id     TEXT REFERENCES nc_advisories(id),
    cve_id          TEXT,
    weakness        TEXT,
    control_id      TEXT,
    severity        TEXT DEFAULT 'medium'
                        @@CK20@@,
    affected_assets_json TEXT DEFAULT '[]',
    scheduled_completion TEXT,
    actual_completion    TEXT,
    status          TEXT DEFAULT 'open'
                        @@CK21@@,
    twin_validated  INTEGER DEFAULT 0,
    responsible_party TEXT,
    milestones_json TEXT DEFAULT '[]',
    resources       TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);""",
    """CREATE TABLE IF NOT EXISTS nc_remediation_actions (
    id              TEXT PRIMARY KEY,
    advisory_id     TEXT REFERENCES nc_advisories(id),
    device_id       TEXT,
    action_type     TEXT NOT NULL DEFAULT 'patch',
    performed_by    TEXT,
    notes           TEXT,
    result          TEXT DEFAULT 'pending'
                        @@CK25@@,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);""",
)


def _interleave(segments, tables):
    return "".join(a + b for a, b in zip(segments, (*tables, ""), strict=True))


# The DDL text lives in the init_db_schema_*.py siblings.
_SCHEMA_TEMPLATE = _interleave(_SCHEMA_PART_1, _KEPT_TABLES_1) + _interleave(_SCHEMA_PART_2, _KEPT_TABLES_2)

SCHEMA = _render_schema(_SCHEMA_TEMPLATE)


# ---------------------------------------------------------------------------
# Constraint repair (PostgreSQL only) — generalized pattern-setter
# ---------------------------------------------------------------------------
# CREATE TABLE IF NOT EXISTS never repairs a CHECK on a pre-existing table, so a
# live PostgreSQL database whose <table>_<col>_check drifted from these Python
# constants keeps raising CheckViolation on every write (the drift class that
# broke ACE live). repair_check_constraints() re-derives each string CHECK from
# the rendered SCHEMA and rewrites it in place when it has drifted. Data-driven
# from SCHEMA itself, so it stays in sync automatically as constants change.
_QUOTED_RE = _re_cksites.compile(r"'([^']*)'")


def _iter_string_checks(schema: str):
    """Yield (table, column, frozenset(values)) for each string CHECK(col IN ...)."""
    table = None
    for m in _re_cksites.finditer(
        r"CREATE TABLE IF NOT EXISTS (\w+)|CHECK\((\w+) IN \(([^)]*)\)\)", schema
    ):
        if m.group(1):
            table = m.group(1)
        elif table is not None:
            vals = _QUOTED_RE.findall(m.group(3))
            if vals:  # skip boolean IN (0,1)
                yield table, m.group(2), frozenset(vals)


def repair_check_constraints(conn) -> dict:
    """Rewrite drifted string CHECK constraints from the Python constants.

    PostgreSQL only; a no-op on SQLite (the harness recreates tables from
    SCHEMA, so the constraint is always fresh there). Best-effort and
    idempotent: a second call after a repair reports "ok" for every constraint.
    Returns a ``{constraint_name: action}`` map (ok / repaired / added /
    skipped:<reason>).
    """
    from icdev.tools.db.storage import is_pg

    results: dict = {}
    if not is_pg(conn):
        return {"_backend": "skipped:sqlite"}

    for table, col, expected in _iter_string_checks(SCHEMA):
        cname = f"{table}_{col}_check"
        try:
            row = conn.execute(
                "SELECT pg_get_constraintdef(c.oid) "
                "FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
                "WHERE t.relname = %s AND c.conname = %s",
                (table, cname),
            ).fetchone()
        except Exception as exc:
            results[cname] = f"skipped:{type(exc).__name__}"
            continue

        current = frozenset(_QUOTED_RE.findall(row[0])) if row else None
        if current == expected:
            results[cname] = "ok"
            continue

        joined = ", ".join(f"'{v}'" for v in sorted(expected))
        try:
            if row is not None:
                conn.execute(f"ALTER TABLE {table} DROP CONSTRAINT {cname}")
            conn.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT {cname} "
                f"CHECK ({col} IN ({joined}))"
            )
            conn.commit()
            results[cname] = "repaired" if row is not None else "added"
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            results[cname] = f"skipped:{type(exc).__name__}"

    return results


# ── Template seeds ────────────────────────────────────────────────────────────


# _node/_edge live in init_db_seed_helpers.py; the template dicts in init_db_templates_*.py.


TEMPLATES = [
    *_TEMPLATES_PART_1,
    *_TEMPLATES_PART_2,
    *_TEMPLATES_PART_3,
    *_TEMPLATES_PART_4,
    *_TEMPLATES_PART_5,
    *_TEMPLATES_PART_6,
]


# ── Enclave-in-a-Box snippet seeds ────────────────────────────────────────────

# The snippet dicts live in init_db_enclave_*.py.
ENCLAVE_SNIPPETS = [
    *_ENCLAVE_SNIPPETS_PART_1,
    *_ENCLAVE_SNIPPETS_PART_2,
]


_NDC_AUDIT_DDL = """CREATE TABLE IF NOT EXISTS ndc_audit (
    id TEXT PRIMARY KEY,
    design_id TEXT DEFAULT '',
    "user" TEXT DEFAULT '',
    action TEXT DEFAULT '',
    detail TEXT DEFAULT '',
    classification TEXT DEFAULT 'public',
    created_at TEXT
)"""


def _ensure_ndc_audit(conn) -> None:
    """R35: the NDC audit table in THIS database, refusing UPDATE and DELETE."""
    from tools.db.storage import is_pg

    conn.execute(_NDC_AUDIT_DDL)
    if is_pg(conn):
        conn.execute("""CREATE OR REPLACE FUNCTION ndc_audit_immutable()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = TG_TABLE_NAME || ' is append-only';
END;
$$ LANGUAGE plpgsql""")
        for op in ("update", "delete"):
            conn.execute(f"DROP TRIGGER IF EXISTS ndc_audit_no_{op} ON ndc_audit")
            conn.execute(f"CREATE TRIGGER ndc_audit_no_{op} BEFORE {op.upper()} ON ndc_audit "
                         "FOR EACH ROW EXECUTE FUNCTION ndc_audit_immutable()")
        # TRUNCATE bypasses row triggers and empties the table in one statement.
        conn.execute("DROP TRIGGER IF EXISTS ndc_audit_no_truncate ON ndc_audit")
        conn.execute("CREATE TRIGGER ndc_audit_no_truncate BEFORE TRUNCATE ON ndc_audit "
                     "FOR EACH STATEMENT EXECUTE FUNCTION ndc_audit_immutable()")
    else:
        for op in ("update", "delete"):
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS ndc_audit_no_{op} BEFORE {op.upper()} ON ndc_audit "
                         "BEGIN SELECT RAISE(ABORT, 'ndc_audit is append-only'); END")


#: Per-thread "init_db is already running" flag (R33b). The SOP auto-seed below calls
#: seed_sops.seed(), which begins with init_db(); on a fresh database that inner call
#: saw fewer than 20 approved SOPs again and recursed ~320 levels to RecursionError,
#: which the auto-seed's except reported as "skipped" -- the library was never seeded,
#: and the stack sat at the recursion limit. Per thread, so a concurrent first call
#: on another thread still runs in full.
_INIT_ACTIVE = threading.local()


#: (old, canonical) nc_traffic_flows column names. TrafficFlowEngine and the DDL use
#: the canonical names; tables created by the pre-ndc-fix-04 DDL have the old ones.
_TRAFFIC_FLOW_RENAMES = (("source_zone", "src_zone"), ("destination_zone", "dst_zone"),
                         ("application_type", "app_type"))


def _reconcile_traffic_flow_zones(conn) -> None:
    """Give an old nc_traffic_flows the canonical zone/app column names, keeping rows.

    tools/network/db/migrations/224 was written to rename them on PostgreSQL, but
    nothing applies that directory, so the LIVE table kept source_zone /
    destination_zone / application_type (NOT NULL) -- and the ADD COLUMN loop below
    then gave it empty src_zone / dst_zone / app_type twins. swp-scan-01 bent the
    engine's INSERT to the old names to match, which broke every FRESH database
    ("no such column: source_zone") while reads of the twins returned blanks.

    Per pair: old only -> RENAME COLUMN (NOT NULL and, on SQLite, the CHECK follow
    the column). Both -> the LEGACY value wins: it is copied over the canonical
    column wherever it is not NULL (on such a table rows only ever landed in the old
    column; the canonical twin holds the ADD COLUMN default), then the old column is
    dropped. Each step is its own transaction; a failure (a lock timeout, say) is
    reported, rolled back, retried at the next init, and never escapes init_db.

    A table that is already canonical gets NO DDL at all -- review round 24: an
    unconditional ALTER here took ACCESS EXCLUSIVE on every PostgreSQL startup and
    queued every reader behind it. Only after a change are the canonical columns'
    constraints restored, where the data allows (_restore_traffic_flow_constraints).
    """
    from tools.db.storage import column_exists, is_pg, table_exists

    table = "nc_traffic_flows"
    if not table_exists(conn, table):
        return
    both = False
    changed = False
    for old, new in _TRAFFIC_FLOW_RENAMES:
        if not column_exists(conn, table, old):
            continue
        try:
            if column_exists(conn, table, new):
                both = True
                conn.execute(f"UPDATE {table} SET {new} = {old} WHERE {old} IS NOT NULL")  # nosec B608 -- internal constants
                conn.execute(f"ALTER TABLE {table} DROP COLUMN {old}")
                action = f"copied {old} into {new} (legacy value wins) and dropped {old}"
            else:
                conn.execute(f"ALTER TABLE {table} RENAME COLUMN {old} TO {new}")
                action = f"renamed {old} to {new}"
            conn.commit()
            changed = True
            print(f"[init_db] Migrated: {table} {action}", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001 -- reported; the next init retries
            _report_reconcile_failure(conn, f"{table}.{old} -> {new}", exc)
    if changed:
        _restore_traffic_flow_constraints(conn, is_pg(conn), rebuilt_columns=both)


def _report_reconcile_failure(conn, what: str, exc: Exception) -> None:
    also = ""
    try:
        conn.rollback()
    except Exception as rb_exc:  # noqa: BLE001
        also = f" (rollback also failed: {rb_exc})"
    print(f"[init_db] WARNING: could not reconcile {what}: {exc}{also}", file=sys.stderr)


def _traffic_flow_checks() -> dict:
    """{column: allowed values} for nc_traffic_flows' string CHECKs, from SCHEMA."""
    return {col: vals for tbl, col, vals in _iter_string_checks(SCHEMA) if tbl == "nc_traffic_flows"}


def _restore_traffic_flow_constraints(conn, pg: bool, rebuilt_columns: bool) -> None:
    """After a reconcile, give the canonical columns the DDL's constraints back.

    PostgreSQL: SET NOT NULL on src_zone / dst_zone / app_type when no row is NULL,
    drop the old-named application_type CHECK if pg_constraint has it, and add
    nc_traffic_flows_app_type_check now (not at the next init) when every row's
    app_type is allowed. SQLite cannot add a constraint to a column, so when the
    canonical columns came from ADD COLUMN (the both-sets case) the table is rebuilt
    from the canonical DDL -- foreign keys off, one transaction, every row copied;
    if a row violates NOT NULL or a CHECK the rebuild rolls back and the table is
    left as it was (reported). A rename keeps the constraints on SQLite.
    """
    table = "nc_traffic_flows"
    checks = _traffic_flow_checks()
    if pg:
        for col in ("src_zone", "dst_zone", "app_type"):
            try:
                nulls = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {col} IS NULL").fetchone()[0]  # nosec B608
                if nulls == 0:
                    conn.execute(f"ALTER TABLE {table} ALTER COLUMN {col} SET NOT NULL")
                    conn.commit()
                else:
                    print(f"[init_db] WARNING: {table}.{col} keeps NULLs in {nulls} row(s); NOT NULL not restored",
                          file=sys.stderr)
            except Exception as exc:  # noqa: BLE001
                _report_reconcile_failure(conn, f"{table}.{col} NOT NULL", exc)
        try:
            present = {r[0] for r in conn.execute(
                "SELECT c.conname FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
                "WHERE t.relname = %s", (table,)).fetchall()}
            if f"{table}_application_type_check" in present:
                conn.execute(f"ALTER TABLE {table} DROP CONSTRAINT {table}_application_type_check")
            allowed = checks.get("app_type")
            if allowed and f"{table}_app_type_check" not in present:
                joined = ", ".join(f"'{v}'" for v in sorted(allowed))
                bad = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE app_type NOT IN ({joined})").fetchone()[0]  # nosec B608
                if bad == 0:
                    conn.execute(f"ALTER TABLE {table} ADD CONSTRAINT {table}_app_type_check "
                                 f"CHECK (app_type IN ({joined}))")
                else:
                    print(f"[init_db] WARNING: {bad} {table} row(s) have an app_type outside the allowed set; "
                          "CHECK not added", file=sys.stderr)
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            _report_reconcile_failure(conn, f"{table} app_type CHECK", exc)
        return
    if rebuilt_columns:
        _rebuild_traffic_flows_sqlite(conn)


def _rebuild_traffic_flows_sqlite(conn) -> None:
    """Rebuild nc_traffic_flows from the canonical DDL (SQLite's way to add NOT NULL
    and CHECK to existing columns). Foreign keys are switched off for the swap -- with
    them on, DROP TABLE would cascade-delete nc_flow_walkthrough_steps -- and
    restored after. A row that violates the canonical constraints rolls it back."""
    import re as _re

    table = "nc_traffic_flows"
    m = _re.search(rf"CREATE TABLE IF NOT EXISTS {table}\b.*?\);", SCHEMA, _re.S)
    if not m:
        return
    ddl = m.group(0).replace(f"CREATE TABLE IF NOT EXISTS {table}", f"CREATE TABLE {table}__canon", 1)
    cols_new = _re.findall(r"^\s{4}(\w+)\s", ddl, _re.M)
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}  # pg-portability: sqlite-only path -- SQLite rebuild
    common = [c for c in cols_new if c in have]
    fk_on = conn.execute("PRAGMA foreign_keys").fetchone()[0]  # pg-portability: sqlite-only path -- SQLite rebuild
    try:
        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"DROP TABLE IF EXISTS {table}__canon")
        conn.execute(ddl)
        cols = ", ".join(common)
        conn.execute(f"INSERT INTO {table}__canon ({cols}) SELECT {cols} FROM {table}")  # nosec B608
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {table}__canon RENAME TO {table}")
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_nc_tf_topology ON {table}(topology_id)")
        conn.execute("COMMIT")
        print(f"[init_db] Migrated: {table} rebuilt with NOT NULL and CHECK on the canonical columns",
              file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 -- the table is left as it was
        also = ""
        try:
            conn.execute("ROLLBACK")
        except Exception as rb_exc:  # noqa: BLE001
            also = f" (rollback: {rb_exc})"
        print(f"[init_db] WARNING: {table} kept its reconciled columns without NOT NULL/CHECK: {exc}{also}",
              file=sys.stderr)
    finally:
        conn.execute(f"PRAGMA foreign_keys={'ON' if fk_on else 'OFF'}")


def init_db():
    """Create the NDC schema and seed it. A re-entrant call (from a seeder this
    function runs) returns at once: the outer call has already created the schema."""
    if getattr(_INIT_ACTIVE, "on", False):
        return
    _INIT_ACTIVE.on = True
    try:
        _init_db()
    finally:
        _INIT_ACTIVE.on = False


def _init_db():
    conn = get_connection()
    try:
        if _NC_BACKEND == "postgresql":
            # PostgreSQL: StorageConnection.executescript strips `--` comments
            # BEFORE splitting on ';' and runs each statement in its own
            # SAVEPOINT (and commits). The old hand-rolled loop skipped every
            # chunk that STARTED with a comment -- i.e. the comment and the
            # CREATE TABLE beneath it (100 of 144 tables); a ';' inside a
            # comment turned the next chunk into a syntax error; and with no
            # rollback that first error aborted the rest of the transaction.
            conn.executescript(SCHEMA)
            # PG audit immutability triggers (PL/pgSQL syntax)
            try:
                conn.execute("""
                    CREATE OR REPLACE FUNCTION nc_audit_immutable()
                    RETURNS TRIGGER AS $$
                    BEGIN
                        RAISE EXCEPTION 'Audit records are immutable — NIST AU-6';
                    END;
                    $$ LANGUAGE plpgsql
                """)
                conn.execute("""
                    DROP TRIGGER IF EXISTS nc_audit_no_update ON nc_audit
                """)
                conn.execute("""
                    CREATE TRIGGER nc_audit_no_update
                    BEFORE UPDATE ON nc_audit
                    FOR EACH ROW EXECUTE FUNCTION nc_audit_immutable()
                """)
                conn.execute("""
                    DROP TRIGGER IF EXISTS nc_audit_no_delete ON nc_audit
                """)
                conn.execute("""
                    CREATE TRIGGER nc_audit_no_delete
                    BEFORE DELETE ON nc_audit
                    FOR EACH ROW EXECUTE FUNCTION nc_audit_immutable()
                """)
                conn.commit()
            except Exception:
                pass  # triggers may already exist
            # Repair any string CHECK constraints on pre-existing PG tables that
            # have drifted from the Python constants (CREATE TABLE IF NOT EXISTS
            # can't fix a constraint on a table that already exists). No-op on
            # fresh installs where every constraint was just derived. Best-effort.
            try:
                repair_check_constraints(conn)
            except Exception:
                pass
            print("[init_db] Schema created (PostgreSQL)", file=sys.stderr)
        else:
            # SQLite: executescript for all-at-once
            conn.executescript(SCHEMA)
            # SQLite audit immutability triggers
            try:
                conn.executescript("""
                    CREATE TRIGGER IF NOT EXISTS nc_audit_no_update
                    BEFORE UPDATE ON nc_audit
                    BEGIN
                        SELECT RAISE(ABORT, 'Audit records are immutable');
                    END;
                    CREATE TRIGGER IF NOT EXISTS nc_audit_no_delete
                    BEFORE DELETE ON nc_audit
                    BEGIN
                        SELECT RAISE(ABORT, 'Audit records cannot be deleted');
                    END;
                """)
            except Exception:
                pass
            conn.commit()
            print(f"[init_db] Schema created at {DB_PATH}", file=sys.stderr)

        # Migration: add columns to existing tables if missing
        _migrations = [
            ("nc_audit", "user_id", "TEXT DEFAULT ''"),
            ("nc_audit", "classification", "TEXT DEFAULT 'CUI // SP-CTI'"),
            ("nc_backups", "file_hash", "TEXT"),
            ("ni_devices", "source", "TEXT"),  # migration 20260902210030 cannot reach this file
            # P3: per-topology assignment
            ("nc_project_topologies", "assignee", "TEXT DEFAULT ''"),
            ("nc_review_boards", "is_optional", "INTEGER DEFAULT 0"),
            ("nc_project_milestones", "predecessor_id", "TEXT"),
            ("nc_ipam_blocks", "address_family", "TEXT DEFAULT 'ipv4'"),
            ("nc_ipam_blocks", "gateway_v6", "TEXT"),
            # NetBox integration tables (added via schema above; migrations cover pre-existing DBs)
            # TFW-01: Traffic flow walkthrough tables — new columns on existing tables
            ("nc_traffic_flows", "description", "TEXT DEFAULT ''"),
            ("nc_traffic_flows", "src_zone", "TEXT DEFAULT ''"),
            ("nc_traffic_flows", "dst_zone", "TEXT DEFAULT ''"),
            ("nc_traffic_flows", "app_type", "TEXT DEFAULT 'custom'"),
            ("nc_traffic_flows", "protocols", "TEXT DEFAULT '[]'"),
            ("nc_traffic_flows", "path_nodes", "TEXT DEFAULT '[]'"),
            ("nc_traffic_flows", "updated_at", "TEXT DEFAULT CURRENT_TIMESTAMP"),
            ("nc_security_domain_policies", "domain_label", "TEXT DEFAULT ''"),
            ("nc_security_domain_policies", "security_policy", "TEXT DEFAULT '{}'"),
            ("nc_security_domain_policies", "routing_policy", "TEXT DEFAULT '{}'"),
            ("nc_security_domain_policies", "vpn_policy", "TEXT DEFAULT '{}'"),
            ("nc_security_domain_policies", "updated_at", "TEXT DEFAULT CURRENT_TIMESTAMP"),
            # Connectivity: csp column on ndc_sops for SOP library CSP filter
            ("ndc_sops", "csp", "TEXT DEFAULT 'multi'"),
            # NDC↔Migration integration: phase lifecycle metadata
            ("nc_migration_phases", "classification", "TEXT DEFAULT 'CUI'"),
            ("nc_migration_phases", "impact_level", "TEXT DEFAULT 'IL4'"),
            ("nc_migration_phases", "properties_json", "TEXT DEFAULT '{}'"),
            # NDC↔Migration integration: traffic flow ↔ phase link
            ("nc_traffic_flows", "phase_id", "TEXT"),
            # Partner registry: add partner_id + approval columns to nc_peering_agreements
            ("nc_peering_agreements", "partner_id", "TEXT"),
            ("nc_peering_agreements", "approver_name", "TEXT DEFAULT ''"),
            ("nc_peering_agreements", "approver_role", "TEXT DEFAULT ''"),
            ("nc_peering_agreements", "approved_at", "TEXT DEFAULT ''"),
            # R22b: per-party approval (migration 20261207-r22b on PostgreSQL)
            ("nc_peering_agreements", "our_org", "TEXT DEFAULT ''"),
            ("nc_peering_agreements", "our_approver_id", "TEXT"),
            ("nc_peering_agreements", "peer_approver_id", "TEXT"),
            # NDC AI-assisted migration: COA selection + feedback
            ("nc_projects", "selected_coa", "INTEGER DEFAULT 0"),
            ("nc_projects", "coa_feedback", "TEXT DEFAULT ''"),
            ("nc_projects", "coa_json", "TEXT DEFAULT '{}'"),
            # Round 24: the verified creator, for creator-or-admin deletes
            # (migration 20261207233158 on PostgreSQL).
            ("nc_alert_rules", "created_by", "TEXT"),
            ("nc_facilities", "created_by", "TEXT"),
            ("nc_racks", "created_by", "TEXT"),
        ]
        # R22b (review round 16): the org-membership log is created with the
        # canvas schema, not by DDL on every request.
        from tools.network import org_membership as _om
        _om.ensure_schema(conn)
        # R35: ndc_audit is where blueprint_helpers._audit writes every NDC audit
        # row. It was created only in the MAIN database (migration 017), so on a
        # SQLite canvas database every audit write failed into a warning. It is
        # created here, append-only at the database.
        _ensure_ndc_audit(conn)
        conn.commit()
        from tools.db.append_only import guard as _ao_guard  # append-only (b): refuse UPDATE/DELETE at the DB
        _ao_guard(conn, "nc_nqe_audit_log")
        conn.commit()
        _reconcile_traffic_flow_zones(conn)  # before the loop below adds empty twins
        for table, col, coltype in _migrations:
            try:
                conn.execute(f"SELECT {col} FROM {table} LIMIT 1")  # nosec B608 -- table/column names are internal constants, not user input
            except Exception:
                try:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype}")
                    conn.commit()
                    print(f"[init_db] Migrated: added {col} to {table}", file=sys.stderr)
                except Exception:
                    pass  # Column might already exist with different syntax

        # ndc-fix-03: guarantee the UNIQUE index that backs
        # save_consolidation()'s ON CONFLICT(topo_id) upsert. Fresh installs get
        # it from the column-level UNIQUE in the CREATE TABLE above; this
        # retrofits pre-existing databases created before that constraint
        # shipped, so the upsert can never silently no-op. A UNIQUE index is a
        # valid ON CONFLICT arbiter in both SQLite and PostgreSQL, and
        # CREATE UNIQUE INDEX IF NOT EXISTS is idempotent on both backends.
        try:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_nc_consolidation_topo_id "
                "ON nc_consolidation_analysis(topo_id)"
            )
            conn.commit()
        except Exception:
            # Missing table (not yet created) or duplicate topo_id rows on a
            # legacy DB — best-effort; the column-level UNIQUE still covers
            # fresh installs.
            pass

        # Seed templates (upsert — inserts new templates even if some already exist)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM nc_templates")
        count = cur.fetchone()[0]
        added = 0
        for t in TEMPLATES:
            cur.execute("SELECT 1 FROM nc_templates WHERE id=%s", (t["id"],))
            if not cur.fetchone():
                conn.execute(
                    "INSERT INTO nc_templates (id, name, category, description, graph_json, tags) VALUES (?,?,?,?,?,?)",
                    (t["id"], t["name"], t["category"], t["description"], t["graph_json"], t["tags"]),
                )
                added += 1
        if added:
            conn.commit()
            print(f"[init_db] Seeded {added} new templates (total: {count + added}).", file=sys.stderr)
        else:
            print(f"[init_db] All {count} templates up to date.", file=sys.stderr)

        # Seed enclave snippets (upsert — inserts new snippets even if some already exist)
        snip_count = conn.execute("SELECT COUNT(*) FROM nc_enclave_snippets").fetchone()[0]
        snip_added = 0
        for s in ENCLAVE_SNIPPETS:
            exists = conn.execute("SELECT 1 FROM nc_enclave_snippets WHERE id=?", (s["id"],)).fetchone()
            if not exists:
                conn.execute(
                    "INSERT INTO nc_enclave_snippets "
                    "(id, name, category, description, classification_level, impact_level, "
                    " graph_json, stig_controls, tags) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        s["id"],
                        s["name"],
                        s["category"],
                        s["description"],
                        s["classification_level"],
                        s["impact_level"],
                        s["graph_json"],
                        s["stig_controls"],
                        s["tags"],
                    ),
                )
                snip_added += 1
        if snip_added:
            conn.commit()
            print(f"[init_db] Seeded {snip_added} new enclave snippets (total: {snip_count + snip_added}).", file=sys.stderr)
        else:
            print(f"[init_db] All {snip_count} enclave snippets up to date.", file=sys.stderr)

        # Seed template docs (SOP / Runbook markdown from docs/network/sops/)
        sops_dir = _ICDEV_ROOT / "docs" / "network" / "sops"
        if sops_dir.exists():
            doc_added = 0
            doc_templates = {
                "tpl-aws-directconnect": "AWS Direct Connect — SOP & Runbook",
                "tpl-azure-expressroute": "Azure ExpressRoute — SOP & Runbook",
                "tpl-gcp-interconnect": "GCP Cloud Interconnect — SOP & Runbook",
                "tpl-oci-fastconnect": "OCI FastConnect — SOP & Runbook",
                "tpl-dwdm-metro-ring": "DWDM Metro Ring — Architecture & Expansion Guide",
                "tpl-dwdm-customer-provider-access": "DWDM Customer-Provider Access — SOP & Runbook",
                "tpl-aws-tgw-hub-spoke": "AWS Transit Gateway Hub-and-Spoke — SOP & Runbook",
                "tpl-aws-dxgw-multi-region": "AWS DX Gateway Multi-Region — SOP & Runbook",
                "tpl-aws-vpn-at-scale": "AWS Site-to-Site VPN at Scale — SOP & Runbook",
                "tpl-aws-hybrid-art-of-possible": "AWS Hybrid Connectivity — Art of the Possible — SOP & Runbook",
                "tpl-az-vwan-hub-spoke": "Azure Virtual WAN Hub-and-Spoke — SOP & Runbook",
                "tpl-az-er-multi-region": "Azure ExpressRoute Gateway Multi-Region — SOP & Runbook",
                "tpl-az-vpn-at-scale": "Azure VPN Gateway Multi-Site at Scale — SOP & Runbook",
                "tpl-az-hybrid-art-of-possible": "Azure Hybrid Connectivity — Art of the Possible — SOP & Runbook",
                "tpl-gcp-ncc-hub-spoke": "GCP NCC Hub-and-Spoke — SOP & Runbook",
                "tpl-gcp-hybrid-art-of-possible": "GCP Hybrid Connectivity — Art of the Possible — SOP & Runbook",
                "tpl-oci-drg-hub-spoke": "OCI DRG v2 Hub-and-Spoke — SOP & Runbook",
                "tpl-oci-hybrid-art-of-possible": "OCI Hybrid Connectivity — Art of the Possible — SOP & Runbook",
            }
            for tpl_id, title in doc_templates.items():
                doc_id = f"doc-{tpl_id}"
                md_file = sops_dir / f"{tpl_id}.md"
                if not md_file.exists():
                    continue
                exists = conn.execute("SELECT 1 FROM nc_template_docs WHERE id = ?", (doc_id,)).fetchone()
                if not exists:
                    body = md_file.read_text(encoding="utf-8")
                    conn.execute(
                        "INSERT INTO nc_template_docs "
                        "(id, template_id, doc_type, title, body_markdown) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (doc_id, tpl_id, "sop", title, body),
                    )
                    doc_added += 1
            if doc_added:
                conn.commit()
                print(f"[init_db] Seeded {doc_added} template docs.", file=sys.stderr)
            else:
                existing = conn.execute("SELECT COUNT(*) FROM nc_template_docs").fetchone()[0]
                print(f"[init_db] All {existing} template docs up to date.", file=sys.stderr)

        # R36: no default credential is seeded. nc_users (an unread table seeded
        # with admin/admin, unsalted sha256) is dropped where an older canvas
        # database still has it -- a credential nobody uses is a trap the first
        # time someone wires it up.
        conn.execute("DROP TABLE IF EXISTS nc_users")
        conn.commit()

        # Seed review boards (ARB, ERB, CCB)
        board_count = conn.execute("SELECT COUNT(*) FROM nc_review_boards").fetchone()[0]
        if board_count == 0:
            for b in [
                (
                    "board-arb",
                    "Architecture Review Board",
                    "ARB",
                    "Reviews design decisions, protocol choices, enclave alignment",
                    "in_review",
                    0,
                    1,
                ),
                (
                    "board-erb",
                    "Engineering Review Board",
                    "ERB",
                    "Reviews feasibility, BOM, capacity, timeline",
                    "approved",
                    0,
                    2,
                ),
                (
                    "board-ccb",
                    "Change Control Board",
                    "CCB",
                    "Reviews blast radius, risk to production, rollback plan",
                    "deployed",
                    0,
                    3,
                ),
                (
                    "board-ssp",
                    "System Security Plan Review",
                    "SSP",
                    "Reviews SSP documentation before project can proceed — required by some teams, optional for others",
                    "design",
                    1,
                    4,
                ),
                (
                    "board-secappr",
                    "Security Policy Approval",
                    "SEC",
                    "Security team approves firewall rules, IDS/IPS policies, ACLs — separation of duty for security-impacting changes",
                    "implementation",
                    1,
                    5,
                ),
            ]:
                conn.execute(
                    "INSERT OR IGNORE INTO nc_review_boards "
                    "(id, name, short_name, description, "
                    " required_for_status, is_optional, sort_order) "
                    "VALUES (?,?,?,?,?,?,?)",
                    b,
                )
            conn.commit()
            print("[init_db] Seeded 3 review boards (ARB, ERB, CCB).", file=sys.stderr)

        # Seed design patterns
        pattern_count = conn.execute("SELECT COUNT(*) FROM nc_design_patterns").fetchone()[0]
        if pattern_count == 0:
            _patterns = [
                (
                    "pat-redundant-core",
                    "Redundant Core",
                    "redundancy",
                    "2x core routers with VRRP, LACP uplinks, OSPF area 0",
                    json.dumps(
                        {
                            "nodes": [
                                _node("cr1", "Core-R1", "router", 100, 100),
                                _node("cr2", "Core-R2", "router", 300, 100),
                            ],
                            "edges": [
                                _edge("cr1", "cr2", "VRRP/OSPF", "ospf"),
                            ],
                        }
                    ),
                    1,
                    '["core","vrrp","ospf","lacp"]',
                ),
                (
                    "pat-dist-block",
                    "Distribution Block",
                    "campus",
                    "2x L3 distribution switches with STP root/secondary",
                    json.dumps(
                        {
                            "nodes": [
                                _node("ds1", "Dist-SW1", "switch-l3", 100, 100),
                                _node("ds2", "Dist-SW2", "switch-l3", 300, 100),
                            ],
                            "edges": [
                                _edge("ds1", "ds2", "LACP Trunk", "lacp"),
                            ],
                        }
                    ),
                    1,
                    '["campus","stp","distribution"]',
                ),
                (
                    "pat-dmz-sandwich",
                    "DMZ Sandwich",
                    "security",
                    "2x firewalls + DMZ switch for public-facing services",
                    json.dumps(
                        {
                            "nodes": [
                                _node("fw-ext", "FW-External", "firewall", 200, 50),
                                _node("dmz-sw", "DMZ-Switch", "switch-l2", 200, 200),
                                _node("fw-int", "FW-Internal", "firewall", 200, 350),
                            ],
                            "edges": [
                                _edge("fw-ext", "dmz-sw", "DMZ-Out", ""),
                                _edge("dmz-sw", "fw-int", "DMZ-In", ""),
                            ],
                        }
                    ),
                    1,
                    '["dmz","firewall","security"]',
                ),
                (
                    "pat-wan-edge",
                    "WAN Edge",
                    "wan",
                    "Router + encryptor + carrier handoff for site-to-site WAN",
                    json.dumps(
                        {
                            "nodes": [
                                _node("wan-r", "WAN-Router", "router", 100, 100),
                                _node("wan-enc", "Encryptor", "type1-encryptor", 300, 100),
                                _node("wan-ho", "Carrier Handoff", "cloud", 500, 100),
                            ],
                            "edges": [
                                _edge("wan-r", "wan-enc", "Encrypted", "ipsec"),
                                _edge("wan-enc", "wan-ho", "WAN Circuit", ""),
                            ],
                        }
                    ),
                    1,
                    '["wan","encryption","carrier"]',
                ),
                (
                    "pat-sdwan-overlay",
                    "SD-WAN Overlay",
                    "wan",
                    "SD-WAN edge with dual WAN transports and IPSec overlay",
                    json.dumps(
                        {
                            "nodes": [
                                _node("sdw", "SD-WAN Edge", "sdwan-edge", 200, 100),
                                _node("wan1", "MPLS Transport", "cloud", 100, 250),
                                _node("wan2", "DIA Transport", "cloud", 300, 250),
                            ],
                            "edges": [
                                _edge("sdw", "wan1", "MPLS", "mpls"),
                                _edge("sdw", "wan2", "Internet", "ipsec"),
                            ],
                        }
                    ),
                    1,
                    '["sdwan","overlay","dual-transport"]',
                ),
                (
                    "pat-bgp-peering",
                    "BGP Peering",
                    "routing",
                    "eBGP peering between two ASNs with prefix filtering",
                    json.dumps(
                        {
                            "nodes": [
                                _node("pe1", "My-PE", "router", 100, 100),
                                _node("pe2", "Partner-PE", "router", 400, 100),
                            ],
                            "edges": [
                                _edge("pe1", "pe2", "eBGP", "bgp"),
                            ],
                        }
                    ),
                    1,
                    '["bgp","peering","partner"]',
                ),
                (
                    "pat-cross-connect",
                    "Cross-Connect",
                    "wan",
                    "Colo cross-connect: patch panel + meet-me room + demarc",
                    json.dumps(
                        {
                            "nodes": [
                                _node("pp", "Patch Panel", "patch-panel", 100, 100),
                                _node("mmr", "Meet-Me Room", "meet-me-room", 300, 100),
                                _node("dm", "Demarc", "demarc", 500, 100),
                            ],
                            "edges": [
                                _edge("pp", "mmr", "Fiber", "smf"),
                                _edge("mmr", "dm", "Cross-Connect", ""),
                            ],
                        }
                    ),
                    1,
                    '["colo","cross-connect","facility"]',
                ),
                (
                    "pat-mpls-pe",
                    "MPLS PE Node",
                    "routing",
                    "MPLS PE router with VRF and route reflector connection",
                    json.dumps(
                        {
                            "nodes": [
                                _node("pe", "MPLS-PE", "mpls-pe", 200, 100),
                                _node("rr", "Route Reflector", "route-reflector", 200, 300),
                            ],
                            "edges": [
                                _edge("pe", "rr", "iBGP/RR", "bgp"),
                            ],
                        }
                    ),
                    1,
                    '["mpls","pe","route-reflector"]',
                ),
                (
                    "pat-backup-power",
                    "Backup Power",
                    "reliability",
                    "Dual PDU A/B feeds, UPS, generator for power redundancy",
                    json.dumps(
                        {
                            "nodes": [
                                _node("pdu-a", "PDU-A", "server", 100, 100),
                                _node("pdu-b", "PDU-B", "server", 300, 100),
                                _node("ups", "UPS", "server", 200, 250),
                            ],
                            "edges": [
                                _edge("pdu-a", "ups", "A-Feed", ""),
                                _edge("pdu-b", "ups", "B-Feed", ""),
                            ],
                        }
                    ),
                    1,
                    '["power","ups","redundancy"]',
                ),
            ]
            for p in _patterns:
                conn.execute(
                    "INSERT OR IGNORE INTO nc_design_patterns "
                    "(id, name, category, description, graph_json, "
                    " is_builtin, tags) VALUES (?,?,?,?,?,?,?)",
                    p,
                )
            conn.commit()
            print(f"[init_db] Seeded {len(_patterns)} design patterns.", file=sys.stderr)

        # Seed device profiles
        prof_count = conn.execute("SELECT COUNT(*) FROM nc_device_profiles").fetchone()[0]
        if prof_count == 0:
            _profiles = [
                (
                    "prof-cisco-ios",
                    "Cisco",
                    "IOS / IOS-XE",
                    "Cisco IOS and IOS-XE routers and switches",
                    json.dumps(
                        {
                            "running_config": {
                                "command": "show running-config",
                                "parser": "ios_running_config",
                                "timeout_sec": 30,
                            },
                            "routing_table_v4": {
                                "command": "show ip route",
                                "parser": "ios_ip_route",
                                "timeout_sec": 15,
                            },
                            "routing_table_v6": {
                                "command": "show ipv6 route",
                                "parser": "ios_ipv6_route",
                                "timeout_sec": 15,
                            },
                            "interfaces": {
                                "command": "show ip interface brief",
                                "parser": "ios_interface_brief",
                                "timeout_sec": 10,
                            },
                            "version": {"command": "show version", "parser": "ios_version", "timeout_sec": 10},
                            "bgp_summary": {
                                "command": "show ip bgp summary",
                                "parser": "ios_bgp_summary",
                                "timeout_sec": 10,
                            },
                            "ospf_neighbors": {
                                "command": "show ip ospf neighbor",
                                "parser": "ios_ospf_neighbor",
                                "timeout_sec": 10,
                            },
                            "cdp_neighbors": {
                                "command": "show cdp neighbors detail",
                                "parser": "ios_cdp_detail",
                                "timeout_sec": 10,
                            },
                            "lldp_neighbors": {
                                "command": "show lldp neighbors detail",
                                "parser": "ios_lldp_detail",
                                "timeout_sec": 10,
                            },
                            "arp_table": {"command": "show arp", "parser": "ios_arp", "timeout_sec": 10},
                            "inventory": {"command": "show inventory", "parser": "ios_inventory", "timeout_sec": 10},
                        }
                    ),
                    1,
                ),
                (
                    "prof-cisco-nxos",
                    "Cisco",
                    "NX-OS",
                    "Cisco Nexus switches (NX-OS)",
                    json.dumps(
                        {
                            "running_config": {
                                "command": "show running-config",
                                "parser": "nxos_running_config",
                                "timeout_sec": 30,
                            },
                            "routing_table_v4": {
                                "command": "show ip route",
                                "parser": "nxos_ip_route",
                                "timeout_sec": 15,
                            },
                            "interfaces": {
                                "command": "show ip interface brief",
                                "parser": "nxos_interface_brief",
                                "timeout_sec": 10,
                            },
                            "version": {"command": "show version", "parser": "nxos_version", "timeout_sec": 10},
                            "bgp_summary": {
                                "command": "show ip bgp summary",
                                "parser": "nxos_bgp_summary",
                                "timeout_sec": 10,
                            },
                            "lldp_neighbors": {
                                "command": "show lldp neighbors detail",
                                "parser": "nxos_lldp_detail",
                                "timeout_sec": 10,
                            },
                            "vpc_status": {"command": "show vpc brief", "parser": "nxos_vpc", "timeout_sec": 10},
                        }
                    ),
                    1,
                ),
                (
                    "prof-arista-eos",
                    "Arista",
                    "EOS",
                    "Arista switches (EOS)",
                    json.dumps(
                        {
                            "running_config": {
                                "command": "show running-config",
                                "parser": "eos_running_config",
                                "timeout_sec": 30,
                            },
                            "routing_table_v4": {
                                "command": "show ip route",
                                "parser": "eos_ip_route",
                                "timeout_sec": 15,
                            },
                            "interfaces": {
                                "command": "show ip interface brief",
                                "parser": "eos_interface_brief",
                                "timeout_sec": 10,
                            },
                            "version": {"command": "show version", "parser": "eos_version", "timeout_sec": 10},
                            "bgp_summary": {
                                "command": "show ip bgp summary",
                                "parser": "eos_bgp_summary",
                                "timeout_sec": 10,
                            },
                            "lldp_neighbors": {
                                "command": "show lldp neighbors detail",
                                "parser": "eos_lldp_detail",
                                "timeout_sec": 10,
                            },
                            "mlag_status": {"command": "show mlag detail", "parser": "eos_mlag", "timeout_sec": 10},
                        }
                    ),
                    1,
                ),
                (
                    "prof-juniper-junos",
                    "Juniper",
                    "JunOS",
                    "Juniper routers and switches (JunOS)",
                    json.dumps(
                        {
                            "running_config": {
                                "command": "show configuration | display set",
                                "parser": "junos_config_set",
                                "timeout_sec": 30,
                            },
                            "routing_table_v4": {
                                "command": "show route table inet.0",
                                "parser": "junos_route",
                                "timeout_sec": 15,
                            },
                            "routing_table_v6": {
                                "command": "show route table inet6.0",
                                "parser": "junos_route_v6",
                                "timeout_sec": 15,
                            },
                            "interfaces": {
                                "command": "show interfaces terse",
                                "parser": "junos_interface_terse",
                                "timeout_sec": 10,
                            },
                            "version": {"command": "show version", "parser": "junos_version", "timeout_sec": 10},
                            "bgp_summary": {
                                "command": "show bgp summary",
                                "parser": "junos_bgp_summary",
                                "timeout_sec": 10,
                            },
                            "ospf_neighbors": {
                                "command": "show ospf neighbor",
                                "parser": "junos_ospf_neighbor",
                                "timeout_sec": 10,
                            },
                            "lldp_neighbors": {
                                "command": "show lldp neighbors",
                                "parser": "junos_lldp",
                                "timeout_sec": 10,
                            },
                        }
                    ),
                    1,
                ),
                (
                    "prof-paloalto-panos",
                    "Palo Alto",
                    "PAN-OS",
                    "Palo Alto firewalls (PAN-OS)",
                    json.dumps(
                        {
                            "running_config": {
                                "command": "show config running",
                                "parser": "panos_config",
                                "timeout_sec": 30,
                            },
                            "interfaces": {
                                "command": "show interface all",
                                "parser": "panos_interface",
                                "timeout_sec": 10,
                            },
                            "version": {
                                "command": "show system info",
                                "parser": "panos_system_info",
                                "timeout_sec": 10,
                            },
                            "routing_table_v4": {
                                "command": "show routing route",
                                "parser": "panos_route",
                                "timeout_sec": 15,
                            },
                            "security_rules": {
                                "command": "show running security-policy",
                                "parser": "panos_security_policy",
                                "timeout_sec": 15,
                            },
                            "arp_table": {"command": "show arp all", "parser": "panos_arp", "timeout_sec": 10},
                        }
                    ),
                    1,
                ),
                (
                    "prof-fortinet-fortios",
                    "Fortinet",
                    "FortiOS",
                    "Fortinet FortiGate firewalls (FortiOS)",
                    json.dumps(
                        {
                            "running_config": {
                                "command": "show full-configuration",
                                "parser": "fortios_config",
                                "timeout_sec": 30,
                            },
                            "interfaces": {
                                "command": "get system interface",
                                "parser": "fortios_interface",
                                "timeout_sec": 10,
                            },
                            "version": {"command": "get system status", "parser": "fortios_status", "timeout_sec": 10},
                            "routing_table_v4": {
                                "command": "get router info routing-table all",
                                "parser": "fortios_route",
                                "timeout_sec": 15,
                            },
                            "security_rules": {
                                "command": "show firewall policy",
                                "parser": "fortios_policy",
                                "timeout_sec": 15,
                            },
                            "arp_table": {"command": "get system arp", "parser": "fortios_arp", "timeout_sec": 10},
                        }
                    ),
                    1,
                ),
                (
                    "prof-nokia-sros",
                    "Nokia",
                    "SR-OS",
                    "Nokia service routers (SR-OS / TiMOS)",
                    json.dumps(
                        {
                            "running_config": {
                                "command": "admin display-config",
                                "parser": "sros_config",
                                "timeout_sec": 30,
                            },
                            "routing_table_v4": {
                                "command": "show router route-table",
                                "parser": "sros_route",
                                "timeout_sec": 15,
                            },
                            "interfaces": {"command": "show port", "parser": "sros_port", "timeout_sec": 10},
                            "version": {
                                "command": "show system information",
                                "parser": "sros_system_info",
                                "timeout_sec": 10,
                            },
                            "bgp_summary": {
                                "command": "show router bgp summary",
                                "parser": "sros_bgp_summary",
                                "timeout_sec": 10,
                            },
                            "ospf_neighbors": {
                                "command": "show router ospf neighbor",
                                "parser": "sros_ospf_neighbor",
                                "timeout_sec": 10,
                            },
                        }
                    ),
                    1,
                ),
            ]
            for p in _profiles:
                conn.execute(
                    "INSERT OR IGNORE INTO nc_device_profiles "
                    "(id, vendor, platform, description, commands_json, "
                    " is_builtin) VALUES (?,?,?,?,?,?)",
                    p,
                )
            conn.commit()
            print(f"[init_db] Seeded {len(_profiles)} device profiles.", file=sys.stderr)

        # ── Seed hardware profiles ────────────────────────────────────────
        hw_count = conn.execute("SELECT COUNT(*) FROM nc_hardware_profiles").fetchone()[0]
        if hw_count == 0:
            _hw_profiles = [
                # Juniper MX Series
                ("hw-juniper-mx304", "Juniper", "MX304", "MX Series", "router", "rack", 2, 12.25, 508, 438, 88, 350, 480, 2, "AC/DC", 0, 40, 10, 85, "front-to-back", 3000, 65, 4800, 2000, 4000000, 256000, None, None, None, None,
                 json.dumps([{"count":36,"speed":"100GbE","type":"QSFP28","breakout":"4x25GbE or 2x50GbE","if_prefix":"et-0/0/","if_start":0,"if_end":35},{"count":2,"speed":"400GbE","type":"QSFP-DD","breakout":"4x100GbE","if_prefix":"et-0/0/","if_start":36,"if_end":37}]),
                 json.dumps([{"type":"Chassis","model":"MX304-PREM","qty":1},{"type":"RE","model":"JNP304-RE-S","qty":2},{"type":"Fan","model":"JNP-FAN-2RU","qty":3},{"type":"PSU","model":"JNP-PWR2200-AC","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["JunOS","JunOS Evolved"]), "subscription", "2031-12-31", "2029-12-31", 85000, 0.15,
                 "https://www.juniper.net/documentation/us/en/hardware/mx304/", None, json.dumps(["core","edge","peering"]), 1),
                ("hw-juniper-mx204", "Juniper", "MX204", "MX Series", "router", "rack", 1, 3.4, 298, 438, 44, 200, 275, 2, "AC/DC", 0, 40, 10, 85, "front-to-back", 3000, 55, 400, 200, 2000000, 128000, None, None, None, None,
                 json.dumps([{"count":4,"speed":"100GbE","type":"QSFP28","breakout":"4x25GbE"},{"count":8,"speed":"10GbE","type":"SFP+"}]),
                 json.dumps([{"type":"Chassis","model":"MX204","qty":1},{"type":"PSU","model":"JNP-PWR-350-AC","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["JunOS"]), "subscription", "2030-06-30", "2028-06-30", 35000, 0.15, None, None, json.dumps(["access","cpe","small-core"]), 1),
                ("hw-juniper-mx10003", "Juniper", "MX10003", "MX10000 Series", "router", "chassis", 3, 27.0, 610, 438, 131, 800, 1200, 4, "AC/DC", 0, 40, 10, 85, "front-to-back", 3000, 72, 9600, 4000, 8000000, 512000, None, None, None, None,
                 json.dumps([{"count":3,"speed":"line card slot","type":"MPC","breakout":"varies","note":"Modular — actual ports depend on installed MICs. Common: MPC7E-100G (2x MIC, 12x100GE/slot), MPC7E-MRATE (2x MIC, 24x10GE/slot), MPC10E-15C-MRATE (15x100GE/slot). Parse running-config for as-built interfaces."}]),
                 json.dumps([{"type":"Chassis","model":"MX10003","qty":1},{"type":"RE","model":"RE-MX10003","qty":2},{"type":"Fan","model":"MX10003-FAN","qty":6},{"type":"PSU","model":"PWR-MX10003-AC","qty":4}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["JunOS","JunOS Evolved"]), "subscription", "2033-12-31", "2031-12-31", 180000, 0.12, None, None, json.dumps(["core","backbone","dc-edge"]), 1),
                ("hw-juniper-mx10008", "Juniper", "MX10008", "MX10000 Series", "router", "chassis", 13, 105.0, 610, 438, 572, 3000, 4500, 8, "AC/DC", 0, 40, 10, 85, "front-to-back", 3000, 78, 28800, 12000, 16000000, 1024000, None, None, None, None,
                 json.dumps([{"count":8,"speed":"line card slot","type":"MPC","breakout":"varies"}]),
                 json.dumps([{"type":"Chassis","model":"MX10008","qty":1},{"type":"RE","model":"RE-MX10008","qty":2},{"type":"SCB","model":"SCB-MX10008","qty":3},{"type":"Fan","model":"MX10008-FAN","qty":8},{"type":"PSU","model":"PWR-MX10008-AC","qty":8}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["JunOS","JunOS Evolved"]), "subscription", "2034-12-31", "2032-12-31", 450000, 0.10, None, None, json.dumps(["core","backbone","ix"]), 1),
                ("hw-juniper-mx480", "Juniper", "MX480", "MX Series", "router", "chassis", 8, 41.7, 610, 438, 355, 1200, 1800, 4, "AC/DC", 0, 40, 10, 85, "front-to-back", 3000, 72, 2400, 960, 4000000, 256000, None, None, None, None,
                 json.dumps([{"count":6,"speed":"MPC slot","type":"MPC","breakout":"varies"}]),
                 json.dumps([{"type":"Chassis","model":"MX480","qty":1},{"type":"RE","model":"RE-S-2X00x6","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["JunOS"]), "perpetual", "2029-03-31", "2027-03-31", 120000, 0.15, None, None, json.dumps(["core","aggregation"]), 1),
                ("hw-juniper-mx960", "Juniper", "MX960", "MX Series", "router", "chassis", 16, 85.0, 610, 438, 710, 2500, 3800, 8, "AC/DC", 0, 40, 10, 85, "front-to-back", 3000, 75, 4800, 2000, 8000000, 512000, None, None, None, None,
                 json.dumps([{"count":12,"speed":"MPC slot","type":"MPC","breakout":"varies"}]),
                 json.dumps([{"type":"Chassis","model":"MX960","qty":1},{"type":"RE","model":"RE-S-2X00x6","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["JunOS"]), "perpetual", "2029-03-31", "2027-03-31", 200000, 0.12, None, None, json.dumps(["core","backbone","peering"]), 1),
                ("hw-juniper-mx240", "Juniper", "MX240", "MX Series", "router", "chassis", 5, 24.5, 610, 438, 222, 600, 900, 2, "AC/DC", 0, 40, 10, 85, "front-to-back", 3000, 68, 960, 480, 2000000, 128000, None, None, None, None,
                 json.dumps([{"count":2,"speed":"MPC slot","type":"MPC","breakout":"varies"}]),
                 json.dumps([{"type":"Chassis","model":"MX240","qty":1},{"type":"RE","model":"RE-S-1800x4","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["JunOS"]), "perpetual", "2028-12-31", "2026-12-31", 65000, 0.15, None, None, json.dumps(["edge","aggregation"]), 1),
                ("hw-juniper-mx150", "Juniper", "MX150", "MX Series", "router", "rack", 1, 3.6, 254, 440, 44, 75, 100, 1, "AC", 0, 40, 10, 85, "side-to-side", 3000, 45, 50, 30, 500000, 64000, None, None, None, None,
                 json.dumps([{"count":10,"speed":"1GbE","type":"RJ45"},{"count":2,"speed":"10GbE","type":"SFP+"}]),
                 json.dumps([{"type":"Chassis","model":"MX150","qty":1}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["JunOS"]), "subscription", "2029-06-30", "2027-06-30", 12000, 0.18, None, None, json.dumps(["cpe","branch","sd-wan"]), 1),
                # Cisco 8000 / ASR Series
                ("hw-cisco-8101-32h", "Cisco", "8101-32H", "8000 Series", "router", "rack", 1, 9.5, 600, 438, 44, 400, 550, 2, "AC/DC", 0, 40, 10, 90, "front-to-back", 3000, 73, 12800, 4600, 10000000, 512000, None, None, None, None,
                 json.dumps([{"count":32,"speed":"400GbE","type":"QSFP-DD","breakout":"4x100GbE"}]),
                 json.dumps([{"type":"Chassis","model":"8101-32H","qty":1},{"type":"Fan","model":"8100-FAN","qty":4},{"type":"PSU","model":"PSU2KW-ACDD","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB-C"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["IOS-XR"]), "subscription", "2034-12-31", "2032-12-31", 125000, 0.12, None, None, json.dumps(["core","spine","peering"]), 1),
                ("hw-cisco-8102-64h", "Cisco", "8102-64H", "8000 Series", "router", "rack", 2, 18.0, 600, 438, 88, 800, 1100, 2, "AC/DC", 0, 40, 10, 90, "front-to-back", 3000, 75, 25600, 9200, 16000000, 1024000, None, None, None, None,
                 json.dumps([{"count":64,"speed":"400GbE","type":"QSFP-DD","breakout":"4x100GbE"}]),
                 json.dumps([{"type":"Chassis","model":"8102-64H","qty":1},{"type":"Fan","model":"8100-FAN","qty":6},{"type":"PSU","model":"PSU3KW-ACDD","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB-C"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["IOS-XR"]), "subscription", "2034-12-31", "2032-12-31", 250000, 0.12, None, None, json.dumps(["core","spine","backbone"]), 1),
                ("hw-cisco-8201", "Cisco", "8201", "8000 Series", "router", "rack", 1, 10.0, 600, 438, 44, 450, 600, 2, "AC/DC", 0, 40, 10, 90, "front-to-back", 3000, 72, 10800, 4000, 8000000, 512000, None, None, None, None,
                 json.dumps([{"count":24,"speed":"400GbE","type":"QSFP-DD","breakout":"4x100GbE"},{"count":12,"speed":"100GbE","type":"QSFP28"}]),
                 json.dumps([{"type":"Chassis","model":"8201","qty":1},{"type":"Fan","model":"8200-FAN","qty":4},{"type":"PSU","model":"PSU2KW-ACDD","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB-C"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["IOS-XR"]), "subscription", "2034-12-31", "2032-12-31", 110000, 0.12, None, None, json.dumps(["core","edge","peering"]), 1),
                ("hw-cisco-8202", "Cisco", "8202", "8000 Series", "router", "rack", 2, 17.0, 600, 438, 88, 700, 950, 2, "AC/DC", 0, 40, 10, 90, "front-to-back", 3000, 74, 10800, 4000, 8000000, 512000, None, None, None, None,
                 json.dumps([{"count":12,"speed":"400GbE","type":"QSFP-DD","breakout":"4x100GbE"},{"count":60,"speed":"100GbE","type":"QSFP28"}]),
                 json.dumps([{"type":"Chassis","model":"8202","qty":1},{"type":"Fan","model":"8200-FAN","qty":6},{"type":"PSU","model":"PSU3KW-ACDD","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB-C"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["IOS-XR"]), "subscription", "2034-12-31", "2032-12-31", 135000, 0.12, None, None, json.dumps(["leaf","aggregation","dc-gw"]), 1),
                ("hw-cisco-asr1001x", "Cisco", "ASR-1001-X", "ASR 1000 Series", "router", "rack", 1, 8.6, 445, 438, 44, 200, 275, 2, "AC", 0, 40, 10, 90, "side-to-side", 3000, 55, 20, 10, 1000000, 128000, None, 1000000, 2000, 4094,
                 json.dumps([{"count":6,"speed":"1GbE","type":"RJ45"},{"count":2,"speed":"10GbE","type":"SFP+"}]),
                 json.dumps([{"type":"Chassis","model":"ASR-1001-X","qty":1},{"type":"ESP","model":"ESP-20G","qty":1},{"type":"RP","model":"RP2","qty":1}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["IOS-XE"]), "perpetual", "2028-12-31", "2026-12-31", 45000, 0.15, None, None, json.dumps(["branch","wan-edge","sd-wan"]), 1),
                ("hw-cisco-asr1002hx", "Cisco", "ASR-1002-HX", "ASR 1000 Series", "router", "rack", 2, 14.5, 445, 438, 88, 350, 475, 2, "AC", 0, 40, 10, 90, "side-to-side", 3000, 60, 100, 50, 2000000, 256000, None, 2000000, 5000, 4094,
                 json.dumps([{"count":8,"speed":"10GbE","type":"SFP+"},{"count":4,"speed":"1GbE","type":"RJ45"}]),
                 json.dumps([{"type":"Chassis","model":"ASR-1002-HX","qty":1},{"type":"ESP","model":"ESP-100G","qty":1},{"type":"RP","model":"RP2","qty":1}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["IOS-XE"]), "perpetual", "2029-06-30", "2027-06-30", 75000, 0.15, None, None, json.dumps(["wan-edge","aggregation"]), 1),
                ("hw-cisco-asr9901", "Cisco", "ASR-9901", "ASR 9000 Series", "router", "rack", 2, 17.0, 600, 438, 88, 600, 850, 2, "AC/DC", 0, 40, 10, 90, "front-to-back", 3000, 72, 2400, 1000, 6000000, 256000, None, None, None, None,
                 json.dumps([{"count":20,"speed":"100GbE","type":"QSFP28"},{"count":4,"speed":"10GbE","type":"SFP+"}]),
                 json.dumps([{"type":"Chassis","model":"ASR-9901","qty":1},{"type":"RSP","model":"RSP-880","qty":2},{"type":"Fan","model":"ASR-9901-FAN","qty":4},{"type":"PSU","model":"PSU-2KW-AC","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["IOS-XR"]), "subscription", "2031-12-31", "2029-12-31", 160000, 0.12, None, None, json.dumps(["core","peering","aggregation"]), 1),
                ("hw-cisco-8111-32eh", "Cisco", "8111-32EH", "8000 Series", "router", "rack", 1, 9.5, 600, 438, 44, 380, 520, 2, "AC/DC", 0, 40, 10, 90, "front-to-back", 3000, 72, 12800, 4600, 10000000, 512000, None, None, None, None,
                 json.dumps([{"count":32,"speed":"400GbE","type":"QSFP-DD","breakout":"4x100GbE"}]),
                 json.dumps([{"type":"Chassis","model":"8111-32EH","qty":1},{"type":"Fan","model":"8100-FAN","qty":4},{"type":"PSU","model":"PSU2KW-ACDD","qty":2}]),
                 json.dumps([{"type":"Console RJ45"},{"type":"USB-C"},{"type":"1GbE Mgmt"}]),
                 json.dumps(["IOS-XR"]), "subscription", "2035-12-31", "2033-12-31", 130000, 0.12, None, None, json.dumps(["core","spine","peering"]), 1),
            ]
            for p in _hw_profiles:
                conn.execute(
                    "INSERT OR IGNORE INTO nc_hardware_profiles "
                    "(id, vendor, model, model_family, device_type, form_factor, rack_units, "
                    "weight_kg, depth_mm, width_mm, height_mm, power_typical_w, power_max_w, "
                    "psu_count, psu_type, operating_temp_min_c, operating_temp_max_c, "
                    "humidity_min_pct, humidity_max_pct, airflow_direction, altitude_max_m, "
                    "acoustic_dba, throughput_gbps, pps_mpps, routing_table_size, arp_table_size, "
                    "mac_table_size, nat_sessions, vpn_tunnels, vlan_count, "
                    "ports_json, components_json, mgmt_ports_json, os_options, license_model, "
                    "eol_date, eos_date, replacement_cost, annual_maintenance_pct, "
                    "datasheet_url, image_url, tags, is_builtin) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    p,
                )
            conn.commit()
            print(f"[init_db] Seeded {len(_hw_profiles)} hardware profiles.", file=sys.stderr)

        # ── Seed naming conventions ─────────────────────────────────────
        nc_count = conn.execute("SELECT COUNT(*) FROM nc_naming_conventions").fetchone()[0]
        if nc_count == 0:
            _conventions = [
                ("nc-site-seq", "Site-Sequence", "Simple site code + sequence number",
                 "{SITE}{SEQ}", json.dumps([
                     {"name":"SITE","description":"Site/location code","type":"alpha","width":3,"pad":"none","values":["NYC","LAX","DCA","IAD","ORD","SFO","SEA","ATL","DAL","CHI"],"required":True},
                     {"name":"SEQ","description":"Sequence number","type":"sequence","width":2,"pad":"0","start":1,"required":True}
                 ]), "", 63, "upper", "NYC01", 1),
                ("nc-site-role-seq", "Site-Role-Sequence", "Site code, device role, and sequence with dash separator",
                 "{SITE}{SEP}{ROLE}{SEP}{SEQ}", json.dumps([
                     {"name":"SITE","description":"Site/location code","type":"alpha","width":3,"pad":"none","values":["NYC","LAX","DCA","IAD","ORD"],"required":True},
                     {"name":"ROLE","description":"Device role","type":"enum","width":4,"values":["CORE","DIST","ACCS","FWLL","VPNG","SRVR","WLAN","MGMT"],"required":True},
                     {"name":"SEQ","description":"Sequence number","type":"sequence","width":2,"pad":"0","start":1,"required":True}
                 ]), "-", 63, "upper", "NYC-CORE-01", 1),
                ("nc-citybldg-role", "City-Building-Role", "City code, building ID, floor, role and sequence",
                 "{CITY}{BLDG}{FLOOR}{SEP}{ROLE}{SEQ}", json.dumps([
                     {"name":"CITY","description":"City code","type":"alpha","width":3,"pad":"none","required":True},
                     {"name":"BLDG","description":"Building code","type":"alphanumeric","width":3,"pad":"none","required":True},
                     {"name":"FLOOR","description":"Floor number","type":"numeric","width":1,"pad":"none","required":False},
                     {"name":"ROLE","description":"Device role","type":"alpha","width":4,"pad":"none","required":True},
                     {"name":"SEQ","description":"Sequence","type":"sequence","width":2,"pad":"0","start":1,"required":True}
                 ]), "-", 63, "upper", "NYCWS3-CORE01", 1),
                ("nc-dod-standard", "DoD Standard", "COCOM, base, building, role, and 3-digit sequence",
                 "{COCOM}{SEP}{BASE}{SEP}{BLDG}{SEP}{ROLE}{SEP}{SEQ}", json.dumps([
                     {"name":"COCOM","description":"Combatant command","type":"enum","width":6,"values":["CONUS","EUCOM","PACOM","CENTM","AFRCM","SOUTM"],"required":True},
                     {"name":"BASE","description":"Installation name","type":"alpha","width":6,"pad":"none","required":True},
                     {"name":"BLDG","description":"Building ID","type":"alphanumeric","width":4,"pad":"none","required":True},
                     {"name":"ROLE","description":"Device role","type":"enum","width":3,"values":["RTR","SWI","FWL","SRV","VPN","WAP","LBR"],"required":True},
                     {"name":"SEQ","description":"Sequence number","type":"sequence","width":3,"pad":"0","start":1,"required":True}
                 ]), "-", 63, "upper", "CONUS-BRAGG-B12-RTR-001", 1),
                ("nc-simple", "Simple", "Device type prefix with 3-digit sequence",
                 "{TYPE}{SEP}{SEQ}", json.dumps([
                     {"name":"TYPE","description":"Device type prefix","type":"enum","width":3,"values":["RTR","SW","FW","SRV","VPN","AP","LB","WAN"],"required":True},
                     {"name":"SEQ","description":"Sequence number","type":"sequence","width":3,"pad":"0","start":1,"required":True}
                 ]), "-", 63, "upper", "RTR-001", 1),
            ]
            for c in _conventions:
                conn.execute(
                    "INSERT OR IGNORE INTO nc_naming_conventions "
                    "(id, name, description, pattern, fields_json, separator, max_length, "
                    "case_rule, example, is_builtin) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    c,
                )
            conn.commit()
            print(f"[init_db] Seeded {len(_conventions)} naming conventions.", file=sys.stderr)

        # ── Seed NDC SOPs ──────────────────────────────────────────────
        sop_count = conn.execute("SELECT COUNT(*) FROM ndc_sops").fetchone()[0]
        if sop_count == 0:
            _sops = [
                {
                    "sop_id": "sop-change-window-001",
                    "title": "Network Change Window Execution",
                    "category": "change_window",
                    "description": "Standard procedure for executing approved network changes within a scheduled maintenance window.",
                    "prerequisites": [
                        "Approved CAB change ticket",
                        "Pre-change configuration backup stored",
                        "Stakeholders notified ≥ 24h in advance",
                        "Rollback plan reviewed and signed off",
                    ],
                    "steps": [
                        {"number": 1, "action": "Announce window start in #netops-change channel", "verify": "Post timestamped; acknowledgement from on-call SRE", "rollback": "N/A", "time_est": "5m"},
                        {"number": 2, "action": "Verify pre-change baseline (ping, BGP sessions, SNMP up)", "verify": "All target devices respond; baseline captured to runbook log", "rollback": "Abort if baseline unhealthy", "time_est": "10m"},
                        {"number": 3, "action": "Apply change per approved config diff", "verify": "Commit confirmed on device; syslog shows no errors", "rollback": "`rollback` / `configure replace` to prior config", "time_est": "15m"},
                        {"number": 4, "action": "Post-change validation checks", "verify": "Validation list passes 100%", "rollback": "Rollback if any critical check fails", "time_est": "15m"},
                        {"number": 5, "action": "Close window; update ticket with outcome", "verify": "Ticket status = Implemented; window closed in calendar", "rollback": "N/A", "time_est": "5m"},
                    ],
                    "validation": [
                        "All affected BGP/OSPF neighbors re-established",
                        "End-to-end ping between representative endpoints < 5ms loss",
                        "Monitoring dashboards show no new alarms for 15 minutes",
                        "Traffic volume returned to ±10% of baseline",
                    ],
                    "rollback": {
                        "trigger": "Any critical validation check fails OR unplanned outage > 2 minutes",
                        "procedure": "Execute `configure replace <backup>` on affected devices, verify baseline restored, open P1 incident.",
                        "max_duration": "10m",
                    },
                    "escalation": [
                        {"tier": 1, "role": "On-call Network Engineer", "contact": "netops-oncall@agency.gov"},
                        {"tier": 2, "role": "Network Operations Manager", "contact": "netops-mgr@agency.gov"},
                        {"tier": 3, "role": "CIO / Authorizing Official", "contact": "ao@agency.gov"},
                    ],
                },
                {
                    "sop_id": "sop-circuit-provision-001",
                    "title": "WAN Circuit Provisioning",
                    "category": "provisioning",
                    "description": "End-to-end procedure to provision, test, and accept a new WAN circuit from carrier.",
                    "prerequisites": [
                        "Signed carrier service order with LOA-CFA",
                        "Demarc location and rack space confirmed",
                        "IP addressing assigned in IPAM",
                        "Router port reserved and labeled",
                    ],
                    "steps": [
                        {"number": 1, "action": "Verify physical demarc (fiber/copper tested by carrier)", "verify": "Carrier light levels within spec; LOS alarm clear", "rollback": "Reject turn-up; carrier re-dispatch", "time_est": "30m"},
                        {"number": 2, "action": "Cross-connect from demarc to CE router port", "verify": "Layer-1 link up, correct optics, no CRC errors", "rollback": "Re-seat / replace SFP; open ticket", "time_est": "20m"},
                        {"number": 3, "action": "Apply interface and routing config (BGP peering)", "verify": "BGP session Established; prefixes received == expected", "rollback": "Shut interface; restore prior config", "time_est": "30m"},
                        {"number": 4, "action": "Carrier handoff testing (RFC 2544 or Y.1564)", "verify": "Throughput ≥ CIR, latency/jitter within SLA", "rollback": "Carrier re-turn-up if out of spec", "time_est": "60m"},
                        {"number": 5, "action": "Update CMDB, IPAM, and monitoring", "verify": "Circuit visible in NMS, asset record complete, alerts wired", "rollback": "N/A", "time_est": "20m"},
                    ],
                    "validation": [
                        "BGP session UP and exchanging expected prefix count",
                        "RFC 2544 or Y.1564 test results at or above SLA",
                        "No interface errors for 24h soak period",
                        "Monitoring receives SNMP/flow data",
                    ],
                    "rollback": {
                        "trigger": "Acceptance test fails OR > 0.1% packet loss sustained",
                        "procedure": "Shutdown interface, remove BGP config, notify carrier, document failure mode.",
                        "max_duration": "30m",
                    },
                    "escalation": [
                        {"tier": 1, "role": "Provisioning Engineer", "contact": "provisioning@agency.gov"},
                        {"tier": 2, "role": "Carrier NOC", "contact": "noc@carrier.example"},
                        {"tier": 3, "role": "Network Architect", "contact": "net-arch@agency.gov"},
                    ],
                },
                {
                    "sop_id": "sop-firewall-rule-001",
                    "title": "Firewall Rule Change",
                    "category": "firewall",
                    "description": "Procedure to add, modify, or remove a firewall rule with compliance review and validation.",
                    "prerequisites": [
                        "Approved firewall change request with business justification",
                        "Security review sign-off (least privilege verified)",
                        "Current ruleset backup exported",
                        "Test traffic source/destination identified",
                    ],
                    "steps": [
                        {"number": 1, "action": "Backup current firewall configuration", "verify": "Backup file hash recorded and stored off-device", "rollback": "N/A", "time_est": "5m"},
                        {"number": 2, "action": "Stage rule change in candidate config (do not commit)", "verify": "Syntax check passes; no shadowed/redundant rules flagged", "rollback": "Discard candidate", "time_est": "10m"},
                        {"number": 3, "action": "Peer review of rule (source, dest, port, action, logging)", "verify": "Reviewer signs off in ticket; least privilege confirmed", "rollback": "Return to staging if changes required", "time_est": "15m"},
                        {"number": 4, "action": "Commit change to active policy", "verify": "Commit ID captured; policy version incremented", "rollback": "`rollback` to last-known-good commit", "time_est": "5m"},
                        {"number": 5, "action": "Validate permitted and denied flows", "verify": "Expected traffic flows; denied traffic blocked and logged", "rollback": "Rollback if validation fails", "time_est": "15m"},
                    ],
                    "validation": [
                        "Permit test: packet reaches destination from approved source",
                        "Deny test: unauthorized source is blocked and logged",
                        "Hit counter on new rule > 0 within 1h of production traffic",
                        "No spike in drops on adjacent rules (rule placement correct)",
                    ],
                    "rollback": {
                        "trigger": "Legitimate traffic blocked OR unauthorized traffic permitted",
                        "procedure": "Rollback firewall commit to backup; open incident; re-review rule.",
                        "max_duration": "10m",
                    },
                    "escalation": [
                        {"tier": 1, "role": "Firewall Administrator", "contact": "fw-admin@agency.gov"},
                        {"tier": 2, "role": "Security Operations Center", "contact": "soc@agency.gov"},
                        {"tier": 3, "role": "ISSO", "contact": "isso@agency.gov"},
                    ],
                },
                {
                    "sop_id": "sop-dns-update-001",
                    "title": "DNS Record Update",
                    "category": "dns",
                    "description": "Procedure to add, modify, or remove an authoritative DNS record with TTL management and propagation verification.",
                    "prerequisites": [
                        "Approved DNS change ticket with record details",
                        "Current zone file exported / version tagged",
                        "TTL reduction applied ≥ 2x previous TTL before change (for modifies)",
                        "Downstream systems (certs, SPF, DMARC) reviewed for impact",
                    ],
                    "steps": [
                        {"number": 1, "action": "Export current zone file and commit to version control", "verify": "Zone serial captured; git commit hash recorded", "rollback": "N/A", "time_est": "5m"},
                        {"number": 2, "action": "Edit record (add/modify/delete) and bump SOA serial", "verify": "Zone file validates (`named-checkzone`); serial incremented", "rollback": "Revert file; re-load prior zone", "time_est": "10m"},
                        {"number": 3, "action": "Reload zone on primary authoritative server", "verify": "Reload succeeds; log shows new serial loaded", "rollback": "Reload prior zone; confirm old serial active", "time_est": "5m"},
                        {"number": 4, "action": "Verify NOTIFY/AXFR to secondaries", "verify": "All secondaries show new serial within 60s", "rollback": "Force AXFR if needed; escalate if mismatched", "time_est": "10m"},
                        {"number": 5, "action": "External resolution check from multiple resolvers", "verify": "`dig @8.8.8.8`, `@1.1.1.1`, and internal resolvers all return expected record", "rollback": "Rollback zone if resolution incorrect", "time_est": "15m"},
                    ],
                    "validation": [
                        "Record resolves correctly from ≥ 3 external resolvers",
                        "All authoritative secondaries on matching serial",
                        "Dependent services (HTTPS cert SNI, mail, API) functional",
                        "No increase in NXDOMAIN / SERVFAIL rate in DNS telemetry",
                    ],
                    "rollback": {
                        "trigger": "Dependent service outage OR resolution returns wrong value",
                        "procedure": "Restore prior zone file, bump serial, reload, notify secondaries, verify resolution.",
                        "max_duration": "15m (plus TTL expiry window)",
                    },
                    "escalation": [
                        {"tier": 1, "role": "DNS Administrator", "contact": "dns-admin@agency.gov"},
                        {"tier": 2, "role": "Infrastructure Lead", "contact": "infra-lead@agency.gov"},
                        {"tier": 3, "role": "CISO", "contact": "ciso@agency.gov"},
                    ],
                },
            ]
            _now_iso = datetime.now(timezone.utc).isoformat()
            for s in _sops:
                conn.execute(
                    "INSERT OR IGNORE INTO ndc_sops "
                    "(sop_id, title, category, version, status, description, "
                    " prerequisites, steps, validation, rollback, escalation, "
                    " classification, author, created_at, updated_at) "
                    "VALUES (?, ?, ?, 1, 'draft', ?, ?, ?, ?, ?, ?, 'CUI', 'seed', ?, ?)",
                    (
                        s["sop_id"], s["title"], s["category"], s["description"],
                        json.dumps(s["prerequisites"]),
                        json.dumps(s["steps"]),
                        json.dumps(s["validation"]),
                        json.dumps(s["rollback"]),
                        json.dumps(s["escalation"]),
                        _now_iso, _now_iso,
                    ),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO ndc_sop_approval_log "
                    "(id, sop_id, actor, action, comment, timestamp) "
                    "VALUES (?, ?, 'seed', 'created', 'Seeded example SOP', ?)",
                    (f"log-seed-{s['sop_id']}", s["sop_id"], _now_iso),
                )
            conn.commit()
            print(f"[init_db] Seeded {len(_sops)} NDC SOPs.", file=sys.stderr)

        # ── Auto-seed full SOP library if approved count is low ────────────
        approved_count = conn.execute(
            "SELECT COUNT(*) FROM ndc_sops WHERE status='approved'"
        ).fetchone()[0]
        if approved_count < 20:
            try:
                from tools.network.seed_sops import seed as _seed_sops
                result = _seed_sops(status="approved")
                if result["seeded"] > 0:
                    print(f"[init_db] Auto-seeded {result['seeded']} approved SOPs via seed_sops.", file=sys.stderr)
            except Exception as _e:
                print(f"[init_db] seed_sops auto-seed skipped: {_e}", file=sys.stderr)

        # ── Auto-seed demo migration projects if none exist ────────────────
        migration_count = conn.execute(
            "SELECT COUNT(*) FROM nc_migration_phases"
        ).fetchone()[0]
        if migration_count == 0:
            try:
                from tools.network.seed_migration_demo import seed_demo_migrations
                seed_demo_migrations()
                print("[init_db] Auto-seeded demo migration projects.", file=sys.stderr)
            except Exception as _e:
                print(f"[init_db] demo migration seed skipped: {_e}", file=sys.stderr)

        conn.execute(
            "INSERT INTO nc_audit (action, entity_type, details) VALUES (?,?,?)",
            ("INIT", "database", f"Schema initialized at {datetime.now(timezone.utc).isoformat()}"),
        )
        conn.commit()
        print("[init_db] Done.", file=sys.stderr)
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    if "--json" in sys.argv:
        import json as _json

        print(_json.dumps({"status": "ok", "db": str(DB_PATH), "templates": len(TEMPLATES)}))
