# CUI // SP-CTI
"""Tables bootstrap_pg stamped applied but never created, restored (svc-fu-23).

tools/db/bootstrap_pg.py records every legacy migration <= 341 as applied WITHOUT running it,
trusting tools/db/schema/pg_consolidated.sql to carry its effect. svc-fu-21 surveyed what that
lost on the live PostgreSQL database: tables whose legacy migration was stamped while the
snapshot had no CREATE TABLE for them, tables the snapshot declares but the (older) live
database never received, and migration 228's agent_evals columns. The reachable ones are
restored by migrations 20261227211100..20261227211108 and declared in the snapshot.

These tests hold, for every restored table: (1) it exists on a SQLite database built the way an
install builds one (init_icdev_db.py + migrate.py --up --converge) and its columns are exactly
the columns the PG snapshot declares; (2) the restoring migrations create it on a database that
lacks it -- the PG-bootstrap state -- and a second run is a no-op.
"""
from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from icdev.tools.db.migration_runner import MigrationRunner

REPO_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = REPO_ROOT / "tools" / "db" / "migrations"
SNAPSHOT = REPO_ROOT / "tools" / "db" / "schema" / "pg_consolidated.sql"

RESTORING = (
    "20261227211100_restore_bom_evidence_engine",
    "20261227211101_restore_data_canvas_mapping_tables",
    "20261227211102_restore_rag_query_citation_stores",
    "20261227211103_restore_agent_evals_cost_attribution",
    "20261227211104_restore_agent_runtime_cron_and_profiles",
    "20261227211105_restore_govcon_capture_tables",
    "20261227211106_restore_strategos_grounding_audits",
    "20261227211107_restore_tenant_platform_tables",
    "20261227211108_restore_canvas_quality_tables",
)

#: (a) stamped legacy migration, never in the snapshot -- restored to migrations AND snapshot.
STAMPED_NEVER_SNAPSHOTTED = (
    "agent_cron_jobs", "agent_cron_runs", "sag_profiles",
    "capture_strategy", "govcon_prior_submissions", "rfi_section_history",
    "sg_opord_grounding_audit", "sg_intsum_grounding_audit",
    "notification_preferences", "webhook_endpoints", "cortex_service_keys",
    "data_residency_zones", "tenant_zone_assignments",
    "dic_claims", "aadc_checkpoints", "aadc_parallel_groups",
    "ace_colearning_suggestions", "constitutional_audit_log",
    "conflict_predictions", "pulse_publish_audit",
)

#: (b) declared in the snapshot, absent on the older live database -- restored to migrations.
SNAPSHOT_ONLY = (
    "bom_projects", "bom_sources", "bom_cells", "bom_rollup_edges", "bom_lines",
    "bom_line_blocks", "bom_architecture_components", "bom_scope_items",
    "bom_scope_coverage", "bom_coverage", "bom_option_groups", "bom_option_members",
    "bom_taxonomy_versions", "bom_taxonomy_nodes", "bom_inventory_assets", "bom_clusters",
    "bom_cluster_members", "bom_match_decisions", "bom_findings", "bom_snapshots", "bom_audit",
    "dm_policy_audit_log", "dd_mapping_sessions", "dd_field_mappings",
    "dd_mapping_transforms", "rag_queries", "rag_citations",
)

#: Pre-existing tables the restoring migrations ALTER: (table, restored columns).
ALTERED = (
    ("agent_evals", {"tenant_id", "user_id"}),               # migration 228
    ("sg_opords", {"grounding", "grounding_status"}),         # migration 279
    ("rfi_workbench_sessions", {"opportunity_id"}),           # migration 255
)

_NOT_A_COLUMN = {"CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK", "FOREIGN"}


def _snapshot_columns(table: str) -> set[str]:
    """Columns the PG snapshot declares for ``table`` (dump region and additive sections)."""
    snapshot = SNAPSHOT.read_text(encoding="utf-8-sig", errors="replace")
    cols: set[str] = set()
    for m in re.finditer(r"CREATE TABLE (?:IF NOT EXISTS )?public\.%s \((.*?)\n\);" % re.escape(table),
                         snapshot, re.S):
        for line in m.group(1).splitlines():
            s = line.strip()
            if not s or s.startswith("--"):
                continue
            word = s.split()[0].split("(")[0].strip('"')
            if word.upper() not in _NOT_A_COLUMN:
                cols.add(word)
    for m in re.finditer(r"ALTER TABLE (?:ONLY )?public\.%s\s+ADD COLUMN (?:IF NOT EXISTS )?\"?(\w+)"
                         % re.escape(table), snapshot):
        cols.add(m.group(1))
    return cols


def _columns(db: Path, table: str) -> set[str]:
    raw = sqlite3.connect(str(db))
    try:
        return {r[1] for r in raw.execute(f"PRAGMA table_info('{table}')")}
    finally:
        raw.close()


def _apply(db: Path, migration: str) -> None:
    runner = MigrationRunner(db_path=db, engine="sqlite")
    conn = runner._get_connection()
    try:
        sql = (MIGRATIONS / migration / "up.sql").read_text(encoding="utf-8")
        runner._executescript(conn, runner._filter_sql(sql))
    finally:
        conn.close()


@pytest.fixture(scope="module")
def fresh_db(tmp_path_factory):
    db = tmp_path_factory.mktemp("svc_fu_23") / "icdev.db"
    env = {k: v for k, v in os.environ.items() if k != "ICDEV_DATABASE_URL"}
    env["ICDEV_STORAGE_BACKEND"] = "sqlite"
    for argv in (["tools/db/init_icdev_db.py", "--db-path", str(db)],
                 ["tools/db/migrate.py", "--db-path", str(db), "--up", "--converge", "--json"]):
        subprocess.run([sys.executable, *argv], cwd=REPO_ROOT, env=env, capture_output=True,
                       text=True, timeout=900)
    return db


def test_every_restoring_migration_exists_and_is_not_reversible():
    for name in RESTORING:
        assert (MIGRATIONS / name / "up.sql").is_file(), name
        assert not (MIGRATIONS / name / "down.sql").exists(), name


@pytest.mark.parametrize("table", STAMPED_NEVER_SNAPSHOTTED + SNAPSHOT_ONLY)
def test_restored_table_exists_on_a_fresh_build_with_the_snapshot_columns(fresh_db, table):
    built = _columns(fresh_db, table)
    assert built, f"{table} missing from a fresh init+migrate SQLite build"
    declared = _snapshot_columns(table)
    assert declared, (f"{table} is not declared in pg_consolidated.sql -- bootstrap_pg stamps its "
                      f"legacy migration applied, so the snapshot is the only PG source of it")
    assert built == declared


@pytest.mark.parametrize("table,restored", ALTERED)
def test_restored_columns_exist_on_a_fresh_build_and_in_the_snapshot(fresh_db, table, restored):
    assert restored <= _columns(fresh_db, table)
    assert restored <= _snapshot_columns(table)


def test_agent_evals_matches_the_snapshot_exactly(fresh_db):
    assert _columns(fresh_db, "agent_evals") == _snapshot_columns("agent_evals")


def test_the_restoring_migrations_create_every_table_where_absent_and_are_idempotent(
        fresh_db, tmp_path):
    db = tmp_path / "stamped.db"  # the bootstrap_pg state: legacy versions recorded, tables never made
    src = sqlite3.connect(str(fresh_db))
    dst = sqlite3.connect(str(db))
    try:  # only the pre-existing tables the migrations ALTER, exactly as the build made them
        for table, _ in ALTERED:
            (ddl,) = src.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                                 (table,)).fetchone()
            dst.execute(ddl)
        dst.commit()
    finally:
        src.close()
        dst.close()
    for table in STAMPED_NEVER_SNAPSHOTTED + SNAPSHOT_ONLY:
        assert _columns(db, table) == set(), table

    for _ in range(2):  # the second pass must be a no-op, not an error
        for name in RESTORING:
            _apply(db, name)
        for table in STAMPED_NEVER_SNAPSHOTTED + SNAPSHOT_ONLY:
            assert _columns(db, table) == _columns(fresh_db, table), table
        for table, restored in ALTERED:
            assert restored <= _columns(db, table), table

    raw = sqlite3.connect(str(db))
    try:
        seed = raw.execute("SELECT pg_dsn_env FROM data_residency_zones WHERE id='us-default'").fetchall()
    finally:
        raw.close()
    assert seed == [("ICDEV_DATABASE_URL",)], "migration 212's default zone seed, exactly once"


def test_the_restoring_migrations_are_a_no_op_on_a_fully_migrated_build(fresh_db):
    before = {t: _columns(fresh_db, t) for t in STAMPED_NEVER_SNAPSHOTTED + SNAPSHOT_ONLY}
    for name in RESTORING:
        _apply(fresh_db, name)
    assert {t: _columns(fresh_db, t) for t in before} == before
