"""ICDEV™ Studio — Database Initialization.

Creates studio_* tables in icdev.db.  Idempotent — safe to run repeatedly.
Separated from tools/db/init_icdev_db.py to avoid merge conflicts during
parallel development (Phase 72).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

# Allow running standalone or imported
_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.db.storage import get_connection  # noqa: E402

STUDIO_TABLES: dict[str, str] = {
    # ── Workflows ──────────────────────────────────────────
    "studio_workflows": """
        CREATE TABLE IF NOT EXISTS studio_workflows (
            workflow_id   TEXT PRIMARY KEY,
            name          TEXT NOT NULL,
            description   TEXT,
            template_yaml TEXT NOT NULL,
            category      TEXT,
            created_by    TEXT,
            created_at    TEXT DEFAULT (datetime('now')),
            updated_at    TEXT DEFAULT (datetime('now')),
            version       INTEGER DEFAULT 1,
            shared        INTEGER DEFAULT 0,
            -- RLS columns. get_connection() injects an exact-match predicate on
            -- classification, and create_workflow() stamps the caller's own value
            -- so the create->read->delete roundtrip stays visible to that caller.
            -- Without these the INSERT fails outright ("no column named
            -- classification"). Backfilled onto existing DBs by migration 307.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT
        )
    """,
    # ── Forms ──────────────────────────────────────────────
    "studio_forms": """
        CREATE TABLE IF NOT EXISTS studio_forms (
            form_id       TEXT PRIMARY KEY,
            name          TEXT NOT NULL,
            description   TEXT,
            schema_json   TEXT NOT NULL,
            created_by    TEXT,
            created_at    TEXT DEFAULT (datetime('now')),
            updated_at    TEXT DEFAULT (datetime('now')),
            version       INTEGER DEFAULT 1,
            status        TEXT DEFAULT 'draft'
                          CHECK(status IN ('draft','published','archived')),
            -- RLS columns (migration 326). get_connection() attaches the global
            -- tenant/classification predicate inside a request context; without
            -- these every authenticated read of this table raises
            -- "no such column: classification" while the same read from a script
            -- succeeds — the trap migration 309 documented.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT
        )
    """,
    "studio_form_submissions": """
        CREATE TABLE IF NOT EXISTS studio_form_submissions (
            submission_id TEXT PRIMARY KEY,
            form_id       TEXT NOT NULL REFERENCES studio_forms(form_id),
            data_json     TEXT NOT NULL,
            submitted_by  TEXT,
            submitted_at  TEXT DEFAULT (datetime('now')),
            -- RLS columns (migration 326). get_connection() attaches the global
            -- tenant/classification predicate inside a request context; without
            -- these every authenticated read of this table raises
            -- "no such column: classification" while the same read from a script
            -- succeeds — the trap migration 309 documented.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT
        )
    """,
    # ── Cases ──────────────────────────────────────────────
    "studio_case_types": """
        CREATE TABLE IF NOT EXISTS studio_case_types (
            type_id        TEXT PRIMARY KEY,
            name           TEXT NOT NULL,
            lifecycle_json TEXT NOT NULL,
            created_at     TEXT DEFAULT (datetime('now')),
            -- RLS columns (migration 326). get_connection() attaches the global
            -- tenant/classification predicate inside a request context; without
            -- these every authenticated read of this table raises
            -- "no such column: classification" while the same read from a script
            -- succeeds — the trap migration 309 documented.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT
        )
    """,
    "studio_cases": """
        CREATE TABLE IF NOT EXISTS studio_cases (
            case_id            TEXT PRIMARY KEY,
            type_id            TEXT NOT NULL REFERENCES studio_case_types(type_id),
            title              TEXT NOT NULL,
            description        TEXT,
            current_state      TEXT NOT NULL,
            priority           TEXT DEFAULT 'medium'
                               CHECK(priority IN ('critical','high','medium','low')),
            assigned_to        TEXT,
            created_by         TEXT,
            created_at         TEXT DEFAULT (datetime('now')),
            updated_at         TEXT DEFAULT (datetime('now')),
            due_date           TEXT,
            form_submission_id TEXT REFERENCES studio_form_submissions(submission_id),
            -- RLS columns (migration 326). get_connection() attaches the global
            -- tenant/classification predicate inside a request context; without
            -- these every authenticated read of this table raises
            -- "no such column: classification" while the same read from a script
            -- succeeds — the trap migration 309 documented.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT
        )
    """,
    # APPEND-ONLY — audit trail
    "studio_case_history": """
        CREATE TABLE IF NOT EXISTS studio_case_history (
            history_id TEXT PRIMARY KEY,
            case_id    TEXT NOT NULL REFERENCES studio_cases(case_id),
            from_state TEXT,
            to_state   TEXT NOT NULL,
            changed_by TEXT,
            changed_at TEXT DEFAULT (datetime('now')),
            comment    TEXT,
            -- RLS columns (migration 326). get_connection() attaches the global
            -- tenant/classification predicate inside a request context; without
            -- these every authenticated read of this table raises
            -- "no such column: classification" while the same read from a script
            -- succeeds — the trap migration 309 documented.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT
        )
    """,
    # ── Automations ────────────────────────────────────────
    "studio_automations": """
        CREATE TABLE IF NOT EXISTS studio_automations (
            automation_id  TEXT PRIMARY KEY,
            name           TEXT NOT NULL,
            description    TEXT,
            trigger_json   TEXT NOT NULL,
            condition_json TEXT,
            action_json    TEXT NOT NULL,
            enabled        INTEGER DEFAULT 1,
            created_by     TEXT,
            created_at     TEXT DEFAULT (datetime('now')),
            -- RLS columns (migration 326). get_connection() attaches the global
            -- tenant/classification predicate inside a request context; without
            -- these every authenticated read of this table raises
            -- "no such column: classification" while the same read from a script
            -- succeeds — the trap migration 309 documented.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT
        )
    """,
    # APPEND-ONLY — audit trail
    "studio_automation_runs": """
        CREATE TABLE IF NOT EXISTS studio_automation_runs (
            run_id        TEXT PRIMARY KEY,
            automation_id TEXT NOT NULL REFERENCES studio_automations(automation_id),
            trigger_event TEXT,
            status        TEXT CHECK(status IN (
                              'triggered','running','success','failed','skipped')),
            result_json   TEXT,
            started_at    TEXT DEFAULT (datetime('now')),
            completed_at  TEXT,
            -- RLS columns (migration 326). get_connection() attaches the global
            -- tenant/classification predicate inside a request context; without
            -- these every authenticated read of this table raises
            -- "no such column: classification" while the same read from a script
            -- succeeds — the trap migration 309 documented.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT
        )
    """,
    # ── Workflow Runs (APPEND-ONLY — audit trail) ──────────
    "studio_workflow_runs": """
        CREATE TABLE IF NOT EXISTS studio_workflow_runs (
            run_id         TEXT PRIMARY KEY,
            workflow_id    TEXT NOT NULL,
            workflow_name  TEXT,
            status         TEXT DEFAULT 'pending'
                           CHECK(status IN ('pending','running','success','failed','cancelled','awaiting_approval')),
            started_at     TEXT DEFAULT (datetime('now')),
            completed_at   TEXT,
            triggered_by   TEXT,
            project_id     TEXT DEFAULT 'default',
            -- RLS columns (migration 309). get_connection() attaches the global
            -- tenant/classification predicate inside a request context; without
            -- these the run-detail read raises "no such column: classification"
            -- and the API 500s, while the same read outside a request context
            -- succeeds — which is why only the browser and E2E caught it.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT,
            summary_json   TEXT,
            -- dwo-evt-04: inputs the run started with (trigger input_mapping_json
            -- output, or manual inputs).  NULL = none recorded, distinct from
            -- '{}' = started with an empty input set.
            inputs_json    TEXT
        )
    """,
    "studio_workflow_run_steps": """
        CREATE TABLE IF NOT EXISTS studio_workflow_run_steps (
            step_run_id  TEXT PRIMARY KEY,
            run_id       TEXT NOT NULL,
            step_id      TEXT NOT NULL,
            step_name    TEXT,
            tool         TEXT,
            status       TEXT DEFAULT 'pending'
                         CHECK(status IN ('pending','running','success','failed','skipped','timeout','awaiting_approval','approved','rejected')),
            exit_code    INTEGER,
            stdout       TEXT,
            stderr       TEXT,
            duration_ms  INTEGER DEFAULT 0,
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id    TEXT,
            started_at   TEXT DEFAULT (datetime('now')),
            completed_at TEXT
        )
    """,
    # ── Run-scoped memory (dwo-mem-01) — mutable, per-run step state ──
    "studio_run_memory": """
        CREATE TABLE IF NOT EXISTS studio_run_memory (
            run_id     TEXT NOT NULL,
            key        TEXT NOT NULL,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            -- RLS columns (migration 326). Every statement in
            -- tools/studio/run_memory.py goes through get_connection(), which
            -- attaches the global tenant/classification predicate inside a
            -- request context. This table had NEITHER column, so run memory was
            -- unreadable and unwritable from any authenticated request while the
            -- same calls succeeded from a script — which is why the pytest layer
            -- never caught it. Same trap as migration 309.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT,
            PRIMARY KEY (run_id, key)
        )
    """,
    # ── Event sources & workflow triggers (dwo-evt-01) ─────
    "studio_event_sources": """
        CREATE TABLE IF NOT EXISTS studio_event_sources (
            source_id   TEXT PRIMARY KEY,
            name        TEXT NOT NULL,
            kind        TEXT NOT NULL
                        CHECK(kind IN ('gateway_channel','canvas_bus','schedule','manual')),
            config_json TEXT,
            enabled     INTEGER DEFAULT 1,
            max_il      TEXT DEFAULT 'IL2',
            created_by  TEXT,
            created_at  TEXT DEFAULT (datetime('now')),
            -- RLS (migration 311). get_connection() attaches a
            -- tenant/classification predicate inside a request context, so a
            -- table without these columns is not merely unfiltered — every
            -- dashboard read of it raises "no such column: classification".
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT
        )
    """,
    "studio_workflow_triggers": """
        CREATE TABLE IF NOT EXISTS studio_workflow_triggers (
            trigger_id        TEXT PRIMARY KEY,
            source_id         TEXT NOT NULL REFERENCES studio_event_sources(source_id),
            workflow_id       TEXT NOT NULL REFERENCES studio_workflows(workflow_id),
            event_type        TEXT,
            filter_json       TEXT,
            input_mapping_json TEXT,
            enabled           INTEGER DEFAULT 1,
            workflow_il       TEXT DEFAULT 'IL6',
            project_id        TEXT DEFAULT 'default',
            created_at        TEXT DEFAULT (datetime('now')),
            -- RLS (migration 311) — see studio_event_sources above.
            classification    TEXT NOT NULL DEFAULT 'CUI',
            tenant_id         TEXT
        )
    """,
    # APPEND-ONLY — audit trail: why did this run start
    "studio_trigger_events": """
        CREATE TABLE IF NOT EXISTS studio_trigger_events (
            event_id     TEXT PRIMARY KEY,
            source_id    TEXT,
            trigger_id   TEXT,
            event_type   TEXT,
            payload_json TEXT,
            matched      INTEGER DEFAULT 0,
            run_id       TEXT,
            reason       TEXT,
            workflow_id  TEXT,
            outcome      TEXT,
            classification TEXT,
            idempotency_key TEXT UNIQUE,
            envelope_id  TEXT,
            received_at  TEXT DEFAULT (datetime('now')),
            -- RLS (migration 311). `classification` already exists above as the
            -- event's own IL marking and doubles as the RLS predicate column;
            -- only tenant_id was missing.
            tenant_id    TEXT
        )
    """,
    # APPEND-ONLY — audit trail: every MCP dispatch attempt (dwo-mcp-02-d5).
    # decision CHECK mirrors mcp_executor.DECISIONS; params are digested, never
    # stored verbatim. See migration 307 for the full rationale.
    "studio_mcp_dispatch_audit": """
        CREATE TABLE IF NOT EXISTS studio_mcp_dispatch_audit (
            audit_id       TEXT PRIMARY KEY,
            run_id         TEXT,
            step_id        TEXT,
            tool           TEXT NOT NULL,
            params_sha256  TEXT NOT NULL,
            principal_id   TEXT,
            tenant_id      TEXT,
            caller_il      TEXT,
            caller_roles   TEXT,
            caller_source  TEXT,
            decision       TEXT NOT NULL
                           CHECK(decision IN ('allowed','refused','pending_approval')),
            reason         TEXT NOT NULL,
            detail         TEXT,
            classification TEXT NOT NULL,
            recorded_at    TEXT NOT NULL
        )
    """,
    # ── Dashboards ─────────────────────────────────────────
    "studio_dashboards": """
        CREATE TABLE IF NOT EXISTS studio_dashboards (
            dashboard_id TEXT PRIMARY KEY,
            name         TEXT NOT NULL,
            layout_json  TEXT NOT NULL,
            role_default TEXT,
            created_by   TEXT,
            created_at   TEXT DEFAULT (datetime('now')),
            updated_at   TEXT DEFAULT (datetime('now')),
            shared       INTEGER DEFAULT 0,
            -- RLS columns (migration 326). get_connection() attaches the global
            -- tenant/classification predicate inside a request context; without
            -- these every authenticated read of this table raises
            -- "no such column: classification" while the same read from a script
            -- succeeds — the trap migration 309 documented.
            classification TEXT NOT NULL DEFAULT 'CUI',
            tenant_id      TEXT
        )
    """,
}

# Tables that must NEVER have UPDATE or DELETE operations
APPEND_ONLY_TABLES = [
    "studio_case_history",
    "studio_automation_runs",
    "studio_workflow_runs",
    "studio_workflow_run_steps",
    "studio_trigger_events",
]


def _table_exists(conn, name: str) -> bool:
    """Check if a table exists (works on both SQLite and PostgreSQL)."""
    from tools.db.storage import get_backend

    backend = get_backend()
    if backend == "postgresql":
        row = conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = %s",
            (name,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=%s",
            (name,),
        ).fetchone()
    return row is not None


def init_studio_tables(*, verbose: bool = False) -> dict:
    """Create all studio tables.  Returns summary dict."""
    conn = get_connection()
    created: list[str] = []
    skipped: list[str] = []
    try:
        for name, ddl in STUDIO_TABLES.items():
            if _table_exists(conn, name):
                skipped.append(name)
                if verbose:
                    print(f"  exists: {name}", file=sys.stderr)
            else:
                conn.execute(ddl)
                created.append(name)
                if verbose:
                    print(f"  created: {name}", file=sys.stderr)
        for table, column in (("studio_form_submissions", "form_id"), ("studio_workflow_runs", "workflow_id")):
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_{column} ON {table}({column})")
        conn.commit()
    finally:
        conn.close()

    return {
        "status": "ok",
        "tables_created": created,
        "tables_existing": skipped,
        "total": len(STUDIO_TABLES),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize ICDEV™ Studio tables")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args()

    result = init_studio_tables(verbose=args.verbose)

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"Studio DB init: {len(result['tables_created'])} created, {len(result['tables_existing'])} existing")
        if result["tables_created"]:
            for t in result["tables_created"]:
                print(f"  + {t}")


if __name__ == "__main__":
    main()
