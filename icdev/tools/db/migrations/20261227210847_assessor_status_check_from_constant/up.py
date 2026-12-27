#!/usr/bin/env python3
# CUI // SP-CTI
"""Derive every assessor table's ``status`` CHECK from BaseAssessor.STATUS_VALUES (svc-fu-24).

``tools/compliance/base_assessor.py`` writes one of ``BaseAssessor.STATUS_VALUES`` into
``status``. Measured read-only on the live PostgreSQL board on 2026-12-27, the
constraints disagreed with that constant three ways:

  * the five tables svc-fu-22 widened from one-row-per-run (xai, atlas, iso42001,
    nist_ai_rmf, owasp_llm) got a ``status`` column with NO CHECK at all;
  * ten (cjis, gao_ai, hipaa, hitrust, iso27001, nist_ai_600_1, omb_m25_21,
    omb_m26_04, pci_dss, soc2) refused ``risk_accepted``, which the constant admits;
  * the rest matched, each as its own hand-typed literal.

Every table held 0 rows, so re-adding a validated constraint costs nothing there; on
any other database every older vocabulary is a subset of the constant, and NULL (a
run-level row with no requirement) passes a CHECK.

PostgreSQL only: SQLite cannot ALTER a CHECK, and fresh SQLite databases take the
derived constraint from ``init_icdev_db.py``'s CREATE TABLE (``@@ASSESSOR_STATUS_VALUES@@``)
or from ``BaseAssessor._ensure_table``.
"""
from __future__ import annotations

from tools.compliance.base_assessor import assessor_status_check_sql
from tools.db.storage import column_exists, get_connection, table_exists

NAME = "20261227210847_assessor_status_check_from_constant"

#: Every TABLE_NAME a BaseAssessor subclass declares (same list as svc-fu-22's
#: 20261227160240_assessor_per_requirement_columns).
_TABLES = (
    "atlas_assessments", "cjis_assessments", "cmmi_level3_assessments",
    "eu_ai_act_assessments", "gao_ai_assessments", "hipaa_assessments",
    "hitrust_assessments", "iso27001_assessments", "iso42001_assessments",
    "mosa_assessments", "nist_800_207_assessments", "nist_ai_600_1_assessments",
    "nist_ai_rmf_assessments", "omb_m25_21_assessments", "omb_m26_04_assessments",
    "owasp_agentic_assessments", "owasp_asi_assessments", "owasp_llm_assessments",
    "pci_dss_assessments", "soc2_assessments", "xai_assessments",
)


def up(conn=None) -> dict:
    owned = conn is None
    conn = conn or get_connection()
    rebuilt: list[str] = []
    try:
        if getattr(conn, "_backend", "") != "postgresql":
            print(f"[{NAME}] up: SQLite -- no-op (CHECK is generated at CREATE TABLE time)")
            return {"status": "skipped", "rebuilt": rebuilt}
        check = assessor_status_check_sql()
        for table in _TABLES:
            if not table_exists(conn, table) or not column_exists(conn, table, "status"):
                print(f"[{NAME}] {table}: absent or has no status column -- skipped")
                continue
            constraint = f"{table}_status_check"
            conn.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")  # nosec B608 -- identifiers are module constants
            conn.execute(f"ALTER TABLE {table} ADD CONSTRAINT {constraint} {check}")  # nosec B608 -- identifiers are module constants
            rebuilt.append(table)
        conn.commit()
        print(f"[{NAME}] up: status CHECK re-derived on {len(rebuilt)} table(s)")
        return {"status": "applied", "rebuilt": rebuilt}
    finally:
        if owned:
            conn.close()


if __name__ == "__main__":
    up()
