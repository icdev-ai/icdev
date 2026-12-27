"""Every BaseAssessor.assess() persists into its *_assessments table (svc-fu-22).

``tools/compliance/base_assessor.py`` upserts one row per requirement keyed on
``(project_id, requirement_id)``. Measured on the live PostgreSQL board on 2026-12-27,
all 20 existing assessor tables held 0 rows: five (xai, atlas, iso42001, nist_ai_rmf,
owasp_llm) were declared one row per RUN with none of the per-requirement columns, six
lacked ``assessment_date``/``nist_800_53_crosswalk``, nine had no unique key to upsert
on, and on PostgreSQL ``INSERT OR REPLACE`` was translated to ``ON CONFLICT
(project_id)`` -- a key no assessor table has -- so even the tables with the right
columns refused the write.

The database here is built the way an install builds one: ``init_icdev_db.py`` then
``migrate.py --up --converge`` on an empty file, so the shipped DDL and migrations
are what is under test, not a hand-copied fixture.
"""
from __future__ import annotations

import importlib
import inspect
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ID = "proj-svc-fu-22"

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
    # The assessor modules import ``base_assessor`` by bare name, so the base class
    # object is not ``tools.compliance.base_assessor.BaseAssessor``; match by name.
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
    db = tmp_path_factory.mktemp("svc_fu_22") / "icdev.db"
    env = {k: v for k, v in os.environ.items() if k != "ICDEV_DATABASE_URL"}
    env["ICDEV_STORAGE_BACKEND"] = "sqlite"
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(REPO_ROOT), os.environ.get("PYTHONPATH", "")) if p
    )
    init = subprocess.run([sys.executable, "tools/db/init_icdev_db.py", "--db-path", str(db)],
                          cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=600)
    assert init.returncode == 0, init.stderr[-2000:]
    # The fresh build has known failing migrations (args/sqlite_fresh_build_census.txt),
    # so migrate's exit code is not the signal; the assessors below are.
    subprocess.run([sys.executable, "tools/db/migrate.py", "--db-path", str(db), "--up",
                    "--converge", "--json"],
                   cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=600)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO projects (id, name, type, directory_path) VALUES (?, ?, ?, ?)",
        (PROJECT_ID, "svc-fu-22", "webapp", str(db.parent)),
    )
    conn.commit()
    conn.close()
    return db


@pytest.fixture
def shipped_db(shipped_template, tmp_path) -> Path:
    """A private copy per test, so no test inherits another's database state."""
    db = tmp_path / "icdev.db"
    shutil.copyfile(shipped_template, db)
    return db


def _rows(db: Path, table: str) -> list[sqlite3.Row]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(
            f"SELECT * FROM {table} WHERE project_id = ?", (PROJECT_ID,)  # nosec B608 -- class constant
        ).fetchall()
    finally:
        conn.close()


def test_xai_assess_persists_one_row_per_requirement(shipped_db, monkeypatch):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    from tools.compliance.xai_assessor import XAIAssessor

    summary = XAIAssessor(db_path=shipped_db).assess(PROJECT_ID)

    rows = _rows(shipped_db, "xai_assessments")
    assert summary["total_requirements"] > 0
    assert len(rows) == summary["total_requirements"]
    by_req = {r["requirement_id"]: r for r in rows}
    for result in summary["results"]:
        row = by_req[result["requirement_id"]]
        assert row["status"] == result["status"]
        assert row["requirement_title"] == result["title"]
        assert row["id"], "xai_assessments.id is a text key the writer must mint"


@pytest.mark.parametrize("module_name", ASSESSOR_MODULES)
def test_every_assessor_persists_and_reassess_upserts(shipped_db, monkeypatch, module_name):
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    cls = _assessor_class(module_name)

    first = cls(db_path=shipped_db).assess(PROJECT_ID)
    second = cls(db_path=shipped_db).assess(PROJECT_ID)

    rows = _rows(shipped_db, cls.TABLE_NAME)
    requirement_rows = [r for r in rows if r["requirement_id"]]
    # One row per requirement, and a second run updates those rows in place.
    assert len(requirement_rows) == first["total_requirements"] == second["total_requirements"]
    assert len({r["requirement_id"] for r in requirement_rows}) == len(requirement_rows)


def test_writer_upserts_on_the_requirement_key_not_on_project_id():
    """On PostgreSQL ``INSERT OR REPLACE`` becomes ``ON CONFLICT (<first column>)``."""
    from tools.db.storage import translate_sql

    source = (REPO_ROOT / "tools" / "compliance" / "base_assessor.py").read_text(encoding="utf-8")
    assert "ON CONFLICT (project_id, requirement_id) DO UPDATE" in source
    assessments_insert = source[source.index("INSERT INTO {self.TABLE_NAME}"):]
    assessments_insert = assessments_insert[:assessments_insert.index('"""')]
    assert "ON CONFLICT (project_id)" not in translate_sql(assessments_insert, "postgresql")
