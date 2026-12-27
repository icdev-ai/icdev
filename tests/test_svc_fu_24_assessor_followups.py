"""BaseAssessor.assess() leaves a framework status row and an audit row (svc-fu-24).

Follow-ups from svc-fu-22 (PR #2961), each measured before it was fixed:

1. ``project_framework_status``: assess() sent gate_status values
   (compliant / in_progress / non_compliant / not_started) that the CHECK
   (pass / fail / incomplete / waived) never admitted, and wrote it with
   ``INSERT OR REPLACE``, which translate_sql turns into ``ON CONFLICT
   (project_id)`` -- refused on PostgreSQL, whose only unique key is
   (project_id, framework_id). On SQLite the framework_id FK to an unseeded
   framework_profiles refused it too. No row was ever written.
2. ``audit_trail``: no ``<FRAMEWORK_ID>_assessed`` event type was admitted, so every
   assessment's audit row was refused and swallowed.
3. ATLAS loaded 0 requirements: its catalog roots entries at ``mitigations``.
4. The assessor tables' status CHECKs were hand-typed; five had none and ten refused
   ``risk_accepted``. They now derive from ``BaseAssessor.STATUS_VALUES``.
5. ``xai_assessments`` was listed append-only while assess() upserts it in place.

The database is built the way an install builds one: ``init_icdev_db.py`` then
``migrate.py --up --converge`` on an empty file.
"""
from __future__ import annotations

import ast
import importlib
import inspect
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ID = "proj-svc-fu-24"

ASSESSOR_MODULES = (
    "atlas_assessor", "cjis_assessor", "cmmi_level3_assessor", "eu_ai_act_classifier",
    "gao_ai_assessor", "hipaa_assessor", "hitrust_assessor", "iso27001_assessor",
    "iso42001_assessor", "mosa_assessor", "nist_800_207_assessor",
    "nist_ai_600_1_assessor", "nist_ai_rmf_assessor", "omb_m25_21_assessor",
    "omb_m26_04_assessor", "owasp_agentic_assessor", "owasp_asi_assessor",
    "owasp_llm_assessor", "pci_dss_assessor", "soc2_assessor", "xai_assessor",
)


def _assessor_class(module_name: str):
    module = importlib.import_module(f"tools.compliance.{module_name}")
    found = [
        obj for obj in vars(module).values()
        if inspect.isclass(obj)
        and any(base.__name__ == "BaseAssessor" for base in obj.__mro__[1:])
        and getattr(obj, "TABLE_NAME", "")
        and not inspect.isabstract(obj)
    ]
    assert len(found) == 1, f"{module_name}: expected one assessor class, got {found}"
    return found[0]


@pytest.fixture(scope="module")
def shipped_template(tmp_path_factory) -> Path:
    db = tmp_path_factory.mktemp("svc_fu_24") / "icdev.db"
    env = {k: v for k, v in os.environ.items() if k != "ICDEV_DATABASE_URL"}
    env["ICDEV_STORAGE_BACKEND"] = "sqlite"
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(REPO_ROOT), os.environ.get("PYTHONPATH", "")) if p
    )
    init = subprocess.run([sys.executable, "tools/db/init_icdev_db.py", "--db-path", str(db)],
                          cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=600)
    assert init.returncode == 0, init.stderr[-2000:]
    # The fresh build has known failing migrations (args/sqlite_fresh_build_census.txt),
    # so migrate's exit code is not the signal; the assertions below are.
    subprocess.run([sys.executable, "tools/db/migrate.py", "--db-path", str(db), "--up",
                    "--converge", "--json"],
                   cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=600)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO projects (id, name, type, directory_path) VALUES (?, ?, ?, ?)",
        (PROJECT_ID, "svc-fu-24", "webapp", str(db.parent)),
    )
    conn.commit()
    conn.close()
    return db


@pytest.fixture
def shipped_db(shipped_template, tmp_path) -> Path:
    db = tmp_path / "icdev.db"
    shutil.copyfile(shipped_template, db)
    return db


def _query(db: Path, sql: str, params=()) -> list[sqlite3.Row]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _table_sql(db: Path, table: str) -> str:
    rows = _query(db, "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,))
    assert rows, f"{table} absent"
    return rows[0]["sql"]


# --- 1 + 2: every assess() records project_framework_status and an audit event -------

@pytest.mark.parametrize("module_name", ASSESSOR_MODULES)
def test_assess_records_framework_status_and_audit_event(shipped_db, monkeypatch, module_name):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    from tools.compliance.base_assessor import FRAMEWORK_GATE_STATUSES

    cls = _assessor_class(module_name)
    cls(db_path=shipped_db).assess(PROJECT_ID)
    summary = cls(db_path=shipped_db).assess(PROJECT_ID)

    status = _query(
        shipped_db,
        "SELECT * FROM project_framework_status WHERE project_id = ? AND framework_id = ?",
        (PROJECT_ID, cls.FRAMEWORK_ID),
    )
    assert len(status) == 1, "a re-assessment updates the one (project, framework) row"
    row = status[0]
    assert row["gate_status"] in FRAMEWORK_GATE_STATUSES
    assert row["total_controls"] == summary["total_requirements"]
    assert row["implemented_count"] == summary["status_counts"]["satisfied"]
    assert row["coverage_pct"] == summary["coverage_pct"]

    events = _query(
        shipped_db,
        "SELECT * FROM audit_trail WHERE project_id = ? AND event_type = ?",
        (PROJECT_ID, f"{cls.FRAMEWORK_ID}_assessed"),
    )
    assert len(events) == 2, "one audit row per assess() run"
    details = json.loads(events[-1]["details"])
    assert details["total"] == summary["total_requirements"]
    assert details["gate_status"] == row["gate_status"]


def test_gate_status_mapping_stays_inside_the_check():
    from tools.compliance.base_assessor import FRAMEWORK_GATE_STATUSES, framework_gate_status

    assert framework_gate_status(100.0, 0) == "pass"
    assert framework_gate_status(40.0, 0) == "incomplete"
    assert framework_gate_status(0.0, 0) == "incomplete"
    assert framework_gate_status(100.0, 1) == "fail"
    for cov in (0.0, 50.0, 100.0):
        for bad in (0, 3):
            assert framework_gate_status(cov, bad) in FRAMEWORK_GATE_STATUSES


def test_shipped_gate_status_check_derives_from_the_constant(shipped_db):
    from tools.compliance.base_assessor import FRAMEWORK_GATE_STATUSES, sql_in_list

    assert f"CHECK(gate_status IN ({sql_in_list(FRAMEWORK_GATE_STATUSES)}))" in _table_sql(
        shipped_db, "project_framework_status"
    )


@pytest.mark.parametrize("path", ("tools/compliance/base_assessor.py",
                                  "tools/compliance/crosswalk_engine.py"))
def test_framework_status_writers_upsert_on_the_unique_key(path):
    """On PostgreSQL, OR REPLACE becomes ON CONFLICT (project_id): no such key exists."""
    from tools.db.storage import translate_sql

    source = (REPO_ROOT / path).read_text(encoding="utf-8")
    assert "INSERT OR REPLACE INTO project_framework_status" not in source
    start = source.index("INSERT INTO project_framework_status")
    stmt = source[start:source.index('"""', start)]
    assert "ON CONFLICT (project_id, framework_id) DO UPDATE" in stmt
    pg = translate_sql(stmt, "postgresql")
    assert "ON CONFLICT (project_id, framework_id)" in pg
    assert "ON CONFLICT (project_id) " not in pg


def test_every_assessor_event_type_is_admitted():
    from tools.audit.audit_logger import VALID_EVENT_TYPES, event_type_check_sql

    for module_name in ASSESSOR_MODULES:
        event = f"{_assessor_class(module_name).FRAMEWORK_ID}_assessed"
        assert event in VALID_EVENT_TYPES, event
        assert f"'{event}'" in event_type_check_sql()


def test_audit_migration_rebuilds_the_constraint_on_postgres():
    module = importlib.import_module(
        "tools.db.migrations.20261227210846_audit_event_type_assessor_assessed.up"
    )
    conn = _FakePG()
    module.up(conn)
    added = [sql for sql in conn.statements if "ADD CONSTRAINT audit_trail_event_type_check" in sql]
    assert len(added) == 1 and "'xai_assessed'" in added[0] and "'atlas_assessed'" in added[0]


# --- 3: ATLAS loads its catalog ------------------------------------------------------

def test_atlas_loads_every_mitigation_in_assessable_shape():
    from tools.compliance.atlas_assessor import ATLASAssessor

    raw = json.loads((REPO_ROOT / "context" / "compliance" / "atlas_mitigations.json")
                     .read_text(encoding="utf-8"))["mitigations"]
    catalog = ATLASAssessor().load_catalog()
    assert len(catalog) == len(raw) > 0
    for entry, source in zip(catalog, raw):
        assert entry["id"] == source["id"] and entry["id"].startswith("AML.M")
        assert entry["title"] == source["name"]
        assert entry["family"] == source["category"]
        assert entry["nist_800_53_crosswalk"] == source["nist_controls"]


def test_atlas_automated_checks_use_catalog_ids(tmp_path):
    from tools.compliance.atlas_assessor import ATLASAssessor

    assessor = ATLASAssessor(db_path=tmp_path / "missing.db")
    ids = {entry["id"] for entry in assessor.load_catalog()}
    checks = assessor.get_automated_checks({"id": PROJECT_ID}, str(tmp_path))
    assert checks, "the checks report on every run"
    assert set(checks) <= ids, sorted(set(checks) - ids)


def test_atlas_assess_persists_its_requirements(shipped_db, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    from tools.compliance.atlas_assessor import ATLASAssessor

    summary = ATLASAssessor(db_path=shipped_db).assess(PROJECT_ID)
    rows = _query(shipped_db, "SELECT * FROM atlas_assessments WHERE project_id = ?", (PROJECT_ID,))
    assert summary["total_requirements"] == len(rows) == 35
    assert all(r["requirement_id"].startswith("AML.M") and r["requirement_title"] for r in rows)


# --- 4: status CHECKs derive from BaseAssessor.STATUS_VALUES --------------------------

@pytest.mark.parametrize("module_name", ASSESSOR_MODULES)
def test_assessor_status_check_derives_from_status_values(shipped_db, monkeypatch, module_name):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    from tools.compliance.base_assessor import BaseAssessor, sql_in_list

    cls = _assessor_class(module_name)
    assert tuple(cls.STATUS_VALUES) == tuple(BaseAssessor.STATUS_VALUES)
    cls(db_path=shipped_db).assess(PROJECT_ID)  # creates the two tables init does not
    ddl = re.sub(r"\s+", " ", _table_sql(shipped_db, cls.TABLE_NAME))
    assert f"CHECK(status IN ({sql_in_list(BaseAssessor.STATUS_VALUES)}))" in ddl or \
        f"CHECK (status IN ({sql_in_list(BaseAssessor.STATUS_VALUES)}))" in ddl


def test_status_migration_rebuilds_every_assessor_table_on_postgres(monkeypatch):
    from tools.compliance.base_assessor import BaseAssessor, sql_in_list

    module = importlib.import_module(
        "tools.db.migrations.20261227210847_assessor_status_check_from_constant.up"
    )
    monkeypatch.setattr(module, "table_exists", lambda conn, table: True)
    monkeypatch.setattr(module, "column_exists", lambda conn, table, column: True)
    conn = _FakePG()
    result = module.up(conn)
    tables = {_assessor_class(m).TABLE_NAME for m in ASSESSOR_MODULES}
    assert set(result["rebuilt"]) == tables
    expected = f"CHECK (status IN ({sql_in_list(BaseAssessor.STATUS_VALUES)}))"
    for table in tables:
        assert f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {table}_status_check" in conn.statements
        assert f"ALTER TABLE {table} ADD CONSTRAINT {table}_status_check {expected}" in conn.statements


def test_status_migration_is_a_no_op_on_sqlite(shipped_db):
    module = importlib.import_module(
        "tools.db.migrations.20261227210847_assessor_status_check_from_constant.up"
    )
    conn = sqlite3.connect(shipped_db)
    try:
        assert module.up(conn)["status"] == "skipped"
    finally:
        conn.close()


# --- 5: xai_assessments is current state, not an append-only log ----------------------

def _append_only_tables(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "APPEND_ONLY_TABLES" for t in node.targets
        ):
            return {elt.value for elt in node.value.elts if isinstance(elt, ast.Constant)}
    raise AssertionError(f"APPEND_ONLY_TABLES not found in {path}")


@pytest.mark.parametrize("hook", (".claude/hooks/pre_tool_use.py",
                                  "icdev/data/claude_bootstrap/claude/hooks/pre_tool_use.py"))
def test_xai_assessments_is_not_append_only(hook):
    tables = _append_only_tables(REPO_ROOT / hook)
    assert "xai_assessments" not in tables
    # Its Phase-46 neighbours are genuinely append-only and stay protected.
    assert {"shap_attributions", "otel_spans", "prov_entities", "audit_trail"} <= tables


def test_xai_reassess_updates_rows_in_place(shipped_db, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    from tools.compliance.xai_assessor import XAIAssessor

    first = XAIAssessor(db_path=shipped_db).assess(PROJECT_ID)
    XAIAssessor(db_path=shipped_db).assess(PROJECT_ID)
    rows = _query(shipped_db, "SELECT * FROM xai_assessments WHERE project_id = ?", (PROJECT_ID,))
    assert len(rows) == first["total_requirements"]
    assert len(_query(shipped_db, "SELECT * FROM audit_trail WHERE event_type = 'xai_assessed'")) == 2


class _FakePG:
    """Records statements; reports the postgresql backend the migrations branch on."""

    _backend = "postgresql"

    def __init__(self):
        self.statements: list[str] = []

    def execute(self, sql, params=None):
        self.statements.append(sql)
        return self

    def commit(self):
        pass

    def close(self):
        pass
