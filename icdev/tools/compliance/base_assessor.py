#!/usr/bin/env python3
# CUI // SP-CTI
# Controlled by: Department of Defense
# CUI Category: CTI
# Distribution: D
# POC: ICDEV™ System Administrator
"""Base Compliance Framework Assessor for ICDEV™.

Provides a reusable base class for all framework-specific assessors.
Each assessor loads its framework catalog, inherits NIST 800-53
implementations via the crosswalk engine, stores results in a
framework-specific DB table, evaluates gates, and logs audit events.

ADR D113: Multi-regime deduplication via crosswalk overlap detection.
Implementing AC-2 once counts toward all frameworks that require it.

Subclasses must implement:
    - FRAMEWORK_ID: str (e.g., "cjis", "hipaa", "pci_dss")
    - FRAMEWORK_NAME: str (e.g., "FBI CJIS Security Policy v5.9.4")
    - TABLE_NAME: str (e.g., "cjis_assessments")
    - CATALOG_FILENAME: str (e.g., "cjis_security_policy.json")
    - STATUS_VALUES: tuple (valid status values for assessments)
    - get_automated_checks(project, project_dir) -> dict
"""

import argparse
import json
import sqlite3
import sys
import uuid
from tools.db.storage import get_connection
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union
from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.compliance.base_assessor")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DB_PATH = BASE_DIR / "data" / "icdev.db"
CATALOG_DIR = BASE_DIR / "context" / "compliance"

#: project_framework_status.gate_status vocabulary. init_icdev_db.py derives the
#: table's CHECK from this tuple (@@FRAMEWORK_GATE_STATUSES@@), and both writers
#: (assess() below, crosswalk_engine.compute_crosswalk_coverage) map onto it. assess()
#: used to send compliant / in_progress / non_compliant / not_started, which no
#: CHECK ever admitted, so the row was refused on every backend (svc-fu-24).
FRAMEWORK_GATE_STATUSES: Tuple[str, ...] = ("pass", "fail", "incomplete", "waived")


def framework_gate_status(coverage_pct: float, not_satisfied: int) -> str:
    """Map an assessment summary onto FRAMEWORK_GATE_STATUSES.

    Any not_satisfied requirement is an assessor finding, so the gate fails; full
    coverage passes; anything else is incomplete. ``waived`` is a human decision and
    is never derived.
    """
    if not_satisfied > 0:
        return "fail"
    if coverage_pct >= 100.0:
        return "pass"
    return "incomplete"


def sql_in_list(values: Tuple[str, ...]) -> str:
    """``'a', 'b'`` for a CHECK's IN list. Values are module constants, never input."""
    return ", ".join(f"'{v}'" for v in values)


def assessor_status_check_sql(values: Optional[Tuple[str, ...]] = None) -> str:
    """The status CHECK every *_assessments table carries, from BaseAssessor.STATUS_VALUES.

    Single source for init_icdev_db.py (@@ASSESSOR_STATUS_VALUES@@),
    ``BaseAssessor._ensure_table`` and migration
    20261227210847_assessor_status_check_from_constant (svc-fu-24).
    """
    return f"CHECK (status IN ({sql_in_list(values or BaseAssessor.STATUS_VALUES)}))"


class BaseAssessor(ABC):
    """Abstract base class for compliance framework assessors."""

    # Subclasses MUST set these
    FRAMEWORK_ID: str = ""
    FRAMEWORK_NAME: str = ""
    TABLE_NAME: str = ""
    CATALOG_FILENAME: str = ""
    STATUS_VALUES: Tuple[str, ...] = (
        "not_assessed",
        "satisfied",
        "partially_satisfied",
        "not_satisfied",
        "not_applicable",
        "risk_accepted",
    )

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or DB_PATH
        self._catalog_cache: Optional[List[Dict]] = None
        self._catalog_meta: Dict = {}

    # -----------------------------------------------------------------
    # Database helpers
    # -----------------------------------------------------------------

    def _get_connection(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError(f"Database not found: {self.db_path}\nRun: python tools/db/init_icdev_db.py")
        conn = get_connection(db_path=str(self.db_path))
        return conn

    def _get_project(self, conn: sqlite3.Connection, project_id: str) -> Dict:
        row = conn.execute("SELECT * FROM projects WHERE id = %s", (project_id,)).fetchone()
        if not row:
            raise ValueError(f"Project '{project_id}' not found.")
        return dict(row)

    def _log_audit_event(
        self,
        conn: sqlite3.Connection,
        project_id: str,
        action: str,
        details: Dict,
        file_path: Optional[str] = None,
    ) -> None:
        # Through log_event, so the row is hash-chained like every other audit row.
        # The <FRAMEWORK_ID>_assessed types were never in VALID_EVENT_TYPES, so the
        # raw INSERT this replaced was refused by the CHECK every time (svc-fu-24).
        from tools.audit.audit_logger import log_event

        try:
            entry_id = log_event(
                event_type=f"{self.FRAMEWORK_ID}_assessed",
                actor="icdev-compliance-engine",
                action=action,
                project_id=project_id,
                details=details,
                affected_files=[file_path] if file_path else None,
                classification="CUI",
                conn=conn,
            )
        except ValueError as e:  # event type not in VALID_EVENT_TYPES
            entry_id = -1
            logger.warning("assess: audit event refused: %s", e)
        if entry_id == -1:
            print("Warning: Could not log audit event", file=sys.stderr)

    def _ensure_table(self, conn: sqlite3.Connection) -> None:
        """Create the framework-specific assessments table if not exists.

        Also reconciles missing columns for tables created by init_icdev_db.py
        with an older schema.
        """
        status_check = assessor_status_check_sql(self.STATUS_VALUES)
        conn.executescript(f"""
            CREATE TABLE IF NOT EXISTS {self.TABLE_NAME} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL,
                assessment_date TEXT DEFAULT (datetime('now')),
                assessor TEXT DEFAULT 'icdev-compliance-engine',
                requirement_id TEXT NOT NULL,
                requirement_title TEXT,
                family TEXT,
                status TEXT DEFAULT 'not_assessed'
                    {status_check},
                evidence_description TEXT,
                evidence_path TEXT,
                automation_result TEXT,
                notes TEXT,
                nist_800_53_crosswalk TEXT,
                created_at TEXT DEFAULT (datetime('now')),
                updated_at TEXT DEFAULT (datetime('now')),
                UNIQUE(project_id, requirement_id)
            );
            CREATE INDEX IF NOT EXISTS idx_{self.TABLE_NAME}_project
                ON {self.TABLE_NAME}(project_id);
        """)
        # Reconcile missing columns for pre-existing tables (D151 pattern)
        expected_cols = [
            ("requirement_title", "TEXT"),
            ("family", "TEXT"),
            ("evidence_description", "TEXT"),
            ("evidence_path", "TEXT"),
            ("automation_result", "TEXT"),
            ("assessor", "TEXT DEFAULT 'icdev-compliance-engine'"),
            ("updated_at", "TEXT"),
        ]
        # Backend-aware column probe (information_schema on PG, PRAGMA table_info
        # on SQLite) instead of a raw PRAGMA that only introspects on SQLite.
        from tools.db.storage import column_exists
        for col_name, col_def in expected_cols:
            if not column_exists(conn, self.TABLE_NAME, col_name):
                try:
                    conn.execute(f"ALTER TABLE {self.TABLE_NAME} ADD COLUMN {col_name} {col_def}")
                except Exception:
                    pass  # Column may have been added concurrently
        conn.commit()

    def _id_needs_value(self, conn: sqlite3.Connection) -> bool:
        """True when TABLE_NAME's ``id`` is a text key with no default.

        The tables declared one row per run (xai, atlas, iso42001, nist_ai_rmf,
        owasp_llm) carry ``id TEXT PRIMARY KEY`` (NOT NULL on PostgreSQL), so the
        writer must mint one; the others generate an integer id themselves.
        ``PRAGMA table_info`` is translated to information_schema on PostgreSQL.
        """
        try:
            rows = conn.execute(f"PRAGMA table_info({self.TABLE_NAME})").fetchall()
        except Exception:  # noqa: BLE001 - no introspection means no explicit id
            return False
        for row in rows:
            if row["name"] == "id":
                col_type = str(row["type"] or "").lower()
                return ("text" in col_type or "char" in col_type) and row["dflt_value"] is None
        return False

    # -----------------------------------------------------------------
    # Catalog loading
    # -----------------------------------------------------------------

    def load_catalog(self) -> List[Dict]:
        """Load and cache the framework catalog from JSON."""
        if self._catalog_cache is not None:
            return self._catalog_cache
        catalog_path = CATALOG_DIR / self.CATALOG_FILENAME
        if not catalog_path.exists():
            raise FileNotFoundError(
                f"Catalog not found: {catalog_path}\nExpected: context/compliance/{self.CATALOG_FILENAME}"
            )
        with open(catalog_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        meta = data.get("metadata") or data.get("_metadata") or {}
        self._catalog_meta = meta if isinstance(meta, dict) else {}
        # Root keys in use: requirements / controls / criteria, and mitigations
        # (atlas_mitigations.json -- without it ATLAS loaded 0 requirements, svc-fu-24).
        self._catalog_cache = (
            data.get("requirements") or data.get("controls") or data.get("criteria")
            or data.get("mitigations") or []
        )
        return self._catalog_cache

    # -----------------------------------------------------------------
    # Crosswalk integration
    # -----------------------------------------------------------------

    def _get_nist_implementations(
        self,
        conn: sqlite3.Connection,
        project_id: str,
    ) -> Dict[str, str]:
        """Return a dict of {control_id: status} from project_controls."""
        try:
            rows = conn.execute(
                """SELECT control_id, implementation_status
                   FROM project_controls WHERE project_id = %s""",
                (project_id,),
            ).fetchall()
            return {row["control_id"].upper(): row["implementation_status"] for row in rows}
        except Exception:
            return {}

    def _crosswalk_status(
        self,
        requirement: Dict,
        nist_impl: Dict[str, str],
    ) -> Optional[str]:
        """Determine status from crosswalked NIST implementations.

        If all crosswalked NIST controls are 'implemented', the
        requirement is 'satisfied'. If some are implemented, it's
        'partially_satisfied'. Otherwise returns None (not determined).
        """
        crosswalk = requirement.get("nist_800_53_crosswalk", [])
        if not crosswalk:
            return None
        if isinstance(crosswalk, str):
            crosswalk = [crosswalk]

        implemented = 0
        total = len(crosswalk)
        for nist_id in crosswalk:
            status = nist_impl.get(nist_id.upper(), "")
            if status == "implemented":
                implemented += 1
            elif status == "partially_implemented":
                implemented += 0.5

        if implemented >= total:
            return "satisfied"
        elif implemented > 0:
            return "partially_satisfied"
        return None

    # -----------------------------------------------------------------
    # Core assessment
    # -----------------------------------------------------------------

    @abstractmethod
    def get_automated_checks(
        self,
        project: Dict,
        project_dir: Optional[str] = None,
    ) -> Dict[str, Union[str, Tuple[str, str]]]:
        """Return automated check results for framework requirements.

        Args:
            project: Project row dict from the DB.
            project_dir: Optional path to project source code.

        Returns:
            Dict mapping requirement_id -> status string, or to a
            ``(status, detail)`` pair when the claim needs qualifying (scope,
            enforcement mode, compensating controls). The detail is persisted
            in ``automation_result``.
            Only include requirements that can be auto-checked.
        """
        return {}

    def assess(
        self,
        project_id: str,
        project_dir: Optional[str] = None,
    ) -> Dict:
        """Run full assessment for a project against this framework.

        1. Loads catalog requirements.
        2. Inherits NIST 800-53 implementations via crosswalk.
        3. Runs automated checks.
        4. Stores results in the framework-specific DB table.
        5. Logs audit event.

        Returns:
            Assessment summary dict.
        """
        conn = self._get_connection()
        try:
            self._ensure_table(conn)
            project = self._get_project(conn, project_id)
            catalog = self.load_catalog()
            nist_impl = self._get_nist_implementations(conn, project_id)

            # Run automated checks
            auto_checks = self.get_automated_checks(project, project_dir)

            now = datetime.now(timezone.utc).isoformat()
            results = []
            status_counts = {s: 0 for s in self.STATUS_VALUES}
            needs_id = self._id_needs_value(conn)

            for req in catalog:
                req_id = req.get("id", "")
                req_title = req.get("title", "")
                family = req.get("family", "")
                crosswalk = req.get("nist_800_53_crosswalk", [])

                # Determine status: auto-check > crosswalk > not_assessed
                status = "not_assessed"
                evidence = ""
                automation_result = ""

                # 1. Auto-check result. A check may return a bare status, or
                #    (status, detail) when the claim needs qualifying — e.g. a
                #    control that only holds on one surface must say so here,
                #    because automation_result is what an assessor reads.
                if req_id in auto_checks:
                    raw = auto_checks[req_id]
                    if isinstance(raw, tuple):
                        status, detail = raw[0], raw[1] if len(raw) > 1 else ""
                    else:
                        status, detail = raw, ""
                    automation_result = f"Automated check: {status}"
                    if detail:
                        automation_result = f"{automation_result} — {detail}"

                # 2. Crosswalk inheritance
                if status == "not_assessed":
                    cw_status = self._crosswalk_status(req, nist_impl)
                    if cw_status:
                        status = cw_status
                        evidence = "Inherited from NIST 800-53 crosswalk"

                status_counts[status] = status_counts.get(status, 0) + 1

                # Upsert to DB, keyed on the (project_id, requirement_id) unique key.
                # Spelled as an explicit ON CONFLICT, not INSERT OR REPLACE: on
                # PostgreSQL translate_sql turns OR REPLACE into ON CONFLICT on the
                # FIRST column (project_id), which no assessor table is unique on,
                # so every assess() raised there (svc-fu-22).
                crosswalk_json = json.dumps(crosswalk) if crosswalk else None
                values = (
                    project_id,
                    now,
                    req_id,
                    req_title,
                    family,
                    status,
                    evidence,
                    automation_result,
                    crosswalk_json,
                    now,
                )
                id_sql, id_ph = ("id, ", "%s, ") if needs_id else ("", "")
                if needs_id:
                    values = (str(uuid.uuid4()),) + values
                conn.execute(
                    f"""INSERT INTO {self.TABLE_NAME}
                       ({id_sql}project_id, assessment_date, requirement_id,
                        requirement_title, family, status,
                        evidence_description, automation_result,
                        nist_800_53_crosswalk, updated_at)
                       VALUES ({id_ph}%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT (project_id, requirement_id) DO UPDATE SET
                        assessment_date = excluded.assessment_date,
                        requirement_title = excluded.requirement_title,
                        family = excluded.family,
                        status = excluded.status,
                        evidence_description = excluded.evidence_description,
                        automation_result = excluded.automation_result,
                        nist_800_53_crosswalk = excluded.nist_800_53_crosswalk,
                        updated_at = excluded.updated_at""",  # nosec B608 -- TABLE_NAME is a class constant
                    values,
                )

                results.append(
                    {
                        "requirement_id": req_id,
                        "title": req_title,
                        "family": family,
                        "status": status,
                    }
                )

            conn.commit()

            # Compute summary
            total = len(results)
            satisfied = status_counts.get("satisfied", 0)
            partial = status_counts.get("partially_satisfied", 0)
            not_satisfied = status_counts.get("not_satisfied", 0)
            not_assessed = status_counts.get("not_assessed", 0)
            coverage_pct = round(((satisfied + partial * 0.5) / total * 100) if total > 0 else 0, 1)

            summary = {
                "framework_id": self.FRAMEWORK_ID,
                "framework_name": self.FRAMEWORK_NAME,
                "project_id": project_id,
                "assessment_date": now,
                "total_requirements": total,
                "status_counts": status_counts,
                "coverage_pct": coverage_pct,
                "results": results,
            }

            # Update project_framework_status, keyed on its UNIQUE(project_id,
            # framework_id). Spelled as an explicit ON CONFLICT: translate_sql turns
            # INSERT OR REPLACE into ON CONFLICT (project_id), which PostgreSQL refuses
            # because no unique key is on project_id alone (svc-fu-24).
            gate = framework_gate_status(coverage_pct, not_satisfied)

            try:
                # project_framework_status.framework_id REFERENCES framework_profiles(id)
                # on SQLite, and nothing seeds framework_profiles, so register the
                # framework on first assessment (an existing profile is kept).
                conn.execute(
                    """INSERT INTO framework_profiles
                       (id, name, version, source, control_count, catalog_path)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (id) DO NOTHING""",
                    (
                        self.FRAMEWORK_ID,
                        self.FRAMEWORK_NAME,
                        str(self._catalog_meta.get("version") or "unversioned"),
                        "base_assessor",
                        total,
                        f"context/compliance/{self.CATALOG_FILENAME}",
                    ),
                )
                conn.execute(
                    # The column is implemented_count (swp-scan-01).
                    """INSERT INTO project_framework_status
                       (project_id, framework_id, total_controls,
                        implemented_count, partially_implemented_count,
                        not_applicable_count, coverage_pct, gate_status,
                        last_assessed, updated_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT (project_id, framework_id) DO UPDATE SET
                        total_controls = excluded.total_controls,
                        implemented_count = excluded.implemented_count,
                        partially_implemented_count = excluded.partially_implemented_count,
                        not_applicable_count = excluded.not_applicable_count,
                        coverage_pct = excluded.coverage_pct,
                        gate_status = excluded.gate_status,
                        last_assessed = excluded.last_assessed,
                        updated_at = excluded.updated_at""",
                    (
                        project_id,
                        self.FRAMEWORK_ID,
                        total,
                        satisfied,
                        partial,
                        status_counts.get("not_applicable", 0),
                        coverage_pct,
                        gate,
                        now,
                        now,
                    ),
                )
                conn.commit()
            except Exception as exc:  # noqa: BLE001 - best-effort persistence; logged, never raised
                # Table may not exist yet. Roll back the failed statement's
                # transaction: on PostgreSQL it is aborted and would refuse the
                # audit INSERT below; on SQLite it holds the write lock (svc-fu-22).
                conn.rollback()
                logger.warning(
                    "assess: best-effort INSERT into project_framework_status failed (non-blocking): %s",
                    exc,
                )

            self._log_audit_event(
                conn,
                project_id,
                f"{self.FRAMEWORK_NAME} assessment",
                {
                    "total": total,
                    "satisfied": satisfied,
                    "partially_satisfied": partial,
                    "not_satisfied": not_satisfied,
                    "not_assessed": not_assessed,
                    "coverage_pct": coverage_pct,
                    "gate_status": gate,
                },
            )

            return summary
        finally:
            conn.close()

    # -----------------------------------------------------------------
    # Gate evaluation
    # -----------------------------------------------------------------

    def evaluate_gate(self, project_id: str) -> Dict:
        """Evaluate whether the project passes this framework's gate.

        Returns:
            Dict with pass (bool), gate_status, blocking_issues, and
            requirement-level detail.
        """
        conn = self._get_connection()
        try:
            self._ensure_table(conn)

            rows = conn.execute(
                f"""SELECT requirement_id, requirement_title, family, status
                    FROM {self.TABLE_NAME}
                    WHERE project_id = %s""",  # nosec B608 -- table/column names are internal constants, not user input
                (project_id,),
            ).fetchall()

            if not rows:
                return {
                    "pass": False,
                    "gate_status": "not_assessed",
                    "framework": self.FRAMEWORK_NAME,
                    "blocking_issues": ["No assessment has been run yet."],
                    "total": 0,
                    "satisfied": 0,
                }

            blocking = []
            total = len(rows)
            satisfied = 0
            for row in rows:
                status = row["status"]
                if status == "satisfied":
                    satisfied += 1
                elif status == "not_satisfied":
                    blocking.append(f"{row['requirement_id']}: {row['requirement_title']} ({row['family']})")

            coverage = round((satisfied / total * 100) if total > 0 else 0, 1)
            gate_pass = len(blocking) == 0 and coverage >= 80.0

            return {
                "pass": gate_pass,
                "gate_status": "compliant" if gate_pass else "non_compliant",
                "framework": self.FRAMEWORK_NAME,
                "framework_id": self.FRAMEWORK_ID,
                "project_id": project_id,
                "total": total,
                "satisfied": satisfied,
                "coverage_pct": coverage,
                "blocking_issues": blocking,
            }
        finally:
            conn.close()

    # -----------------------------------------------------------------
    # Export (Enhancement #3 — auditor-friendly compliance exports)
    # -----------------------------------------------------------------

    def export_results(
        self,
        project_id: str,
        output_dir: str = ".",
        formats: str = "all",
    ) -> Dict:
        """Export assessment results to auditor-friendly formats.

        Args:
            project_id: Project to export results for.
            output_dir: Directory to write exported files.
            formats: Comma-separated list or 'all'. Options:
                csv, executive_summary, evidence_package, poam, all.

        Returns:
            Dict with exported file paths.
        """
        # Get assessment data
        assessment_data = self.assess(project_id)

        try:
            from tools.compliance.compliance_exporter import (
                export_control_matrix,
                export_executive_summary,
                export_evidence_package,
                export_poam_csv,
            )
        except ImportError:
            return {
                "error": "compliance_exporter not available",
                "assessment": assessment_data,
            }

        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        prefix = f"{self.FRAMEWORK_ID}_{project_id}"
        exported = {}
        fmt_set = set(f.strip() for f in formats.split(","))
        do_all = "all" in fmt_set

        if do_all or "csv" in fmt_set:
            path = out_dir / f"{prefix}_controls.csv"
            export_control_matrix(assessment_data, str(path))
            exported["csv"] = str(path)

        if do_all or "executive_summary" in fmt_set:
            path = out_dir / f"{prefix}_executive_summary.md"
            export_executive_summary(assessment_data, str(path))
            exported["executive_summary"] = str(path)

        if do_all or "evidence_package" in fmt_set:
            path = out_dir / f"{prefix}_evidence.md"
            export_evidence_package(assessment_data, str(path))
            exported["evidence_package"] = str(path)

        if do_all or "poam" in fmt_set:
            path = out_dir / f"{prefix}_poam.csv"
            export_poam_csv(assessment_data, str(path))
            exported["poam"] = str(path)

        return {"exported_files": exported, "framework": self.FRAMEWORK_ID}

    # -----------------------------------------------------------------
    # CLI interface
    # -----------------------------------------------------------------

    def run_cli(self) -> None:
        """Standard CLI entry point for all framework assessors."""
        parser = argparse.ArgumentParser(description=f"{self.FRAMEWORK_NAME} Assessment Engine")
        parser.add_argument(
            "--project-id",
            required=True,
            help="Project ID to assess",
        )
        parser.add_argument(
            "--project-dir",
            help="Path to project source code for automated checks",
        )
        parser.add_argument(
            "--gate",
            action="store_true",
            help="Evaluate gate pass/fail only",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            help="JSON output",
        )
        parser.add_argument(
            "--human",
            action="store_true",
            help="Human-readable colored output",
        )
        parser.add_argument(
            "--db-path",
            type=Path,
            default=None,
            help="Database path override",
        )
        parser.add_argument(
            "--export",
            help="Export results to files. Formats: csv, executive_summary, evidence_package, poam, all",
        )
        parser.add_argument(
            "--output-dir",
            default=".",
            help="Output directory for exported files (used with --export)",
        )
        args = parser.parse_args()

        if args.db_path:
            self.db_path = args.db_path

        try:
            if args.gate:
                result = self.evaluate_gate(args.project_id)
                if args.json:
                    print(json.dumps(result, indent=2))
                else:
                    status = "PASS" if result["pass"] else "FAIL"
                    print(f"{self.FRAMEWORK_NAME} Gate: {status}")
                    print(f"  Coverage: {result['coverage_pct']}%")
                    print(f"  Satisfied: {result['satisfied']}/{result['total']}")
                    if result["blocking_issues"]:
                        print(f"  Blocking ({len(result['blocking_issues'])}):")
                        for issue in result["blocking_issues"][:10]:
                            print(f"    - {issue}")
            else:
                result = self.assess(
                    args.project_id,
                    project_dir=args.project_dir,
                )
                if args.json:
                    print(json.dumps(result, indent=2))
                else:
                    print(f"{'=' * 65}")
                    print(f"  {self.FRAMEWORK_NAME} Assessment")
                    print(f"  Project: {args.project_id}")
                    print(f"{'=' * 65}")
                    print(f"  Total requirements: {result['total_requirements']}")
                    print(f"  Coverage: {result['coverage_pct']}%")
                    for status, count in result["status_counts"].items():
                        if count > 0:
                            print(f"  {status}: {count}")
                    print(f"{'=' * 65}")

            # Handle --export flag
            if args.export:
                export_result = self.export_results(
                    args.project_id,
                    output_dir=args.output_dir,
                    formats=args.export,
                )
                if args.json:
                    print(json.dumps(export_result, indent=2))
                else:
                    exported = export_result.get("exported_files", {})
                    if exported:
                        print(f"\nExported {len(exported)} file(s):")
                        for fmt, path in exported.items():
                            print(f"  {fmt}: {path}")
                    else:
                        print("\nNo files exported.")
                        if "error" in export_result:
                            print(f"  Error: {export_result['error']}")

        except (FileNotFoundError, ValueError) as e:
            print(f"ERROR: {e}", file=sys.stderr)
            sys.exit(1)
