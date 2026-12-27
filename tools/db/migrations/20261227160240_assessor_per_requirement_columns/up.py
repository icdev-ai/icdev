# CUI // SP-CTI
"""Let BaseAssessor.assess() persist into every *_assessments table (svc-fu-22).

``tools/compliance/base_assessor.py`` upserts ONE ROW PER REQUIREMENT, keyed on
``(project_id, requirement_id)``. Measured read-only on the live PostgreSQL board on
2026-12-27, all 20 existing assessor tables held 0 rows, because no table could take
that write:

  * five tables (xai, atlas, iso42001, nist_ai_rmf, owasp_llm) were declared one row
    per assessment RUN and had none of the per-requirement columns;
  * six (cjis, hipaa, hitrust, iso27001, pci_dss, soc2) lacked ``assessment_date`` and
    ``nist_800_53_crosswalk`` (they carry ``assessed_at`` / ``nist_crosswalk``);
  * nine (the five run-level tables plus gao_ai, nist_ai_600_1, omb_m25_21,
    omb_m26_04) had no unique key on ``(project_id, requirement_id)`` to upsert on.

The consumers read per-requirement rows (``compliance_exporter`` reads
``requirement_id``/``requirement_title``/``status``; ``atlas_report_generator`` looks
for BaseAssessor-format rows first) or only count rows per project, so the table is
widened to the writer's shape rather than the writer narrowed to a run row. Existing
columns are kept; every added column is nullable, so a run-level row still fits.

ALTER TABLE ADD COLUMN is done in Python behind ``column_exists`` because
``ADD COLUMN IF NOT EXISTS`` is PostgreSQL-only. A table that is absent here (created
at runtime by ``BaseAssessor._ensure_table`` with the full shape) is skipped.
"""
from __future__ import annotations

from tools.db.storage import column_exists, get_connection, table_exists

_TAG = "[20261227160240_assessor_per_requirement_columns]"

#: Every column BaseAssessor.assess() names in its INSERT, besides project_id.
_COLUMNS = (
    ("assessment_date", "TEXT"),
    ("requirement_id", "TEXT"),
    ("requirement_title", "TEXT"),
    ("family", "TEXT"),
    ("status", "TEXT"),
    ("evidence_description", "TEXT"),
    ("automation_result", "TEXT"),
    ("nist_800_53_crosswalk", "TEXT"),
    ("updated_at", "TEXT"),
)

#: Every TABLE_NAME a BaseAssessor subclass declares.
_TABLES = (
    "atlas_assessments", "cjis_assessments", "cmmi_level3_assessments",
    "eu_ai_act_assessments", "gao_ai_assessments", "hipaa_assessments",
    "hitrust_assessments", "iso27001_assessments", "iso42001_assessments",
    "mosa_assessments", "nist_800_207_assessments", "nist_ai_600_1_assessments",
    "nist_ai_rmf_assessments", "omb_m25_21_assessments", "omb_m26_04_assessments",
    "owasp_agentic_assessments", "owasp_asi_assessments", "owasp_llm_assessments",
    "pci_dss_assessments", "soc2_assessments", "xai_assessments",
)

#: Tables declared WITHOUT a unique key on (project_id, requirement_id). The others
#: already carry UNIQUE(project_id, requirement_id) in their CREATE TABLE.
_NEEDS_KEY = (
    "atlas_assessments", "gao_ai_assessments", "iso42001_assessments",
    "nist_ai_600_1_assessments", "nist_ai_rmf_assessments", "omb_m25_21_assessments",
    "omb_m26_04_assessments", "owasp_llm_assessments", "xai_assessments",
)


def up(conn=None) -> dict:
    own = conn is None
    conn = conn or get_connection()
    added: list[str] = []
    keyed: list[str] = []
    try:
        for table in _TABLES:
            if not table_exists(conn, table):
                print(f"{_TAG} {table} absent -- nothing to alter")
                continue
            for column, ddl_type in _COLUMNS:
                if column_exists(conn, table, column):
                    continue
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}")  # nosec B608 -- identifiers are module constants
                added.append(f"{table}.{column}")
            if table in _NEEDS_KEY:
                conn.execute(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS ux_{table}_project_requirement "  # nosec B608 -- identifiers are module constants
                    f"ON {table} (project_id, requirement_id)"
                )
                keyed.append(table)
        conn.commit()
        print(f"{_TAG} added {len(added)} column(s): {', '.join(added) or 'none (present)'}")
        print(f"{_TAG} (project_id, requirement_id) key ensured on {len(keyed)} table(s)")
        return {"status": "applied", "columns_added": added, "keyed": keyed}
    finally:
        if own:
            conn.close()
