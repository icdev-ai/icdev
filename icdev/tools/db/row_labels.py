# CUI // SP-CTI
"""Columns that SQLite databases were created without (cnvopt-small-05).

The row label comes first:

``get_connection`` adds a ``classification`` predicate to reads made under a
login. PostgreSQL has the column; many SQLite tables were created without it,
by the base schema, by migrations or by a canvas on first use, and every such
read raised "no such column: classification".

The column is added with default 'CUI'. The predicate itself is unchanged, and
only the tables named by :func:`labelled_tables` are ever altered. PostgreSQL is
never touched.

The other columns, in ``_COLUMNS``, were added to existing tables by migrations
that a base-schema or canvas-created SQLite table never received.
"""
from __future__ import annotations

import re
import sqlite3
from functools import lru_cache
from pathlib import Path

_SCHEMA_OF_RECORD = Path(__file__).resolve().parent / "schema" / "pg_consolidated.sql"

# Read by pages under a login, but with no label column in the PostgreSQL dump.
_SQLITE_ONLY = (
    "anvil_critique_sessions",
    "ato_packages",
    "deploy_history",
    "gitlab_pipeline_runs",
    "rag_evaluations",
    "security_scan_results",
    "sg_dat_backchannel",
    "sg_dat_dti_snapshots",
    "sg_dat_unsc_events",
    "sg_orbat_strengths",
    "ssp_controls",
    "tour_config",
)

def _cols(ddl: str, names: str) -> dict[str, str]:
    return dict.fromkeys(names.split(), ddl)


#: table -> {column: SQLite column definition}
_COLUMNS: dict[str, dict[str, str]] = {
    # Audit hash chain, migration 20260815210105.
    **{
        table: _cols("TEXT", "hash previous_hash signature")
        for table in (
            "agent_mailbox", "audit", "audit_trail", "compliance_evidence_chain",
            "devsecops_pipeline_audit", "egress_policy_audit", "evolution_audit",
            "genesis_audit", "maintenance_audits", "pg_proposal_genesis_audit",
            "production_audits", "redaction_audit", "remediation_audit_log",
            "review_board_audit", "scout_audit",
        )
    },
    # Migration 20260808030213.
    "sbom_records": {
        **_cols(
            "TEXT",
            "sbom_author author_signature signature_algorithm data_format_name "
            "data_format_version generation_context tool_name tool_version sbom_version "
            "serial_number tenant_id content_digest source_revision revision_reason",
        ),
        "supersedes_sbom_id": "INTEGER",
    },
    "idr_uploads": _cols("TEXT", "content_type"),
    "ni_devices": _cols("TEXT", "source"),
    "pulse_posts": {
        **_cols(
            "TEXT",
            "pain_points tldr body_html seo_title seo_description seo_keywords og_image_url "
            "video_embeds source_urls reviewer_id review_notes schema_json frontmatter "
            "published_at archived_at generated_video_path generated_video_method "
            "generated_video_wp_url",
        ),
        **_cols("INTEGER", "word_count writeguard_passed wp_post_id"),
        **_cols("REAL", "plagiarism_score ai_detection_score"),
    },
    "sg_vessel_tracks": {"source": "TEXT DEFAULT 'seeded'"},
    "studio_workflows": _cols("TEXT", "style_fingerprint regen_artifact_path source_doc_text"),
    "wg_style_profiles": {
        **_cols("TEXT", "content_type source_hash confidence"),
        "source_word_count": "INTEGER",
    },
}

_MISSING_COLUMN = re.compile(r"(?:no such column: (?:\w+\.)?|has no column named )(\w+)$")
_NAMED_TABLE = re.compile(r"\b(?:FROM|JOIN|UPDATE|INTO)\s+(\w+)", re.IGNORECASE)


@lru_cache(maxsize=1)
def labelled_tables() -> frozenset[str]:
    """Tables that carry a row label: the PostgreSQL ones plus ``_SQLITE_ONLY``."""
    names = set(_SQLITE_ONLY)
    try:
        dump = _SCHEMA_OF_RECORD.read_text(encoding="utf-8")
    except OSError:
        return frozenset(names)
    for match in re.finditer(r"CREATE TABLE public\.(\w+) \((.*?)\n\)", dump, re.DOTALL):
        if re.search(r"^\s*classification\s", match.group(2), re.MULTILINE):
            names.add(match.group(1))
    return frozenset(names)


def _wanted(table: str) -> dict[str, str]:
    label = {"classification": "TEXT DEFAULT 'CUI'"} if table in labelled_tables() else {}
    return {**label, **_COLUMNS.get(table, {})}


def ensure_columns(conn, tables=None) -> list[str]:
    """Add every declared column a table lacks.

    ``conn`` is a SQLite connection, raw or wrapped. ``tables`` limits the pass;
    by default every table in the database is considered. Returns the
    ``table.column`` names added.
    """
    raw = getattr(conn, "_conn", conn)
    # A view or virtual table cannot take ADD COLUMN.
    existing = {
        row[0]
        for row in raw.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'")
        if not str(row[1]).upper().startswith("CREATE VIRTUAL")
    }
    added = []
    for table in sorted(existing if tables is None else existing & set(tables)):
        wanted = _wanted(table)
        if not wanted:
            continue
        columns = {r[1] for r in raw.execute(f'PRAGMA table_info("{table}")')}
        for column, ddl in wanted.items():
            if column not in columns:
                raw.execute(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {ddl}')
                added.append(f"{table}.{column}")
    return added


def heal_missing_column(raw_conn, sql: str, error: Exception) -> bool:
    """True when ``error`` named a declared column that has now been added.

    For tables created after the migration and init passes, e.g. by a canvas on
    its first request.
    """
    match = _MISSING_COLUMN.search(str(error))
    if not match:
        return False
    column = match.group(1)
    tables = [t for t in _NAMED_TABLE.findall(sql) if column in _wanted(t)]
    try:
        return bool(tables and ensure_columns(raw_conn, tables))
    except sqlite3.Error:
        return False  # locked or read-only: the caller sees the original error
