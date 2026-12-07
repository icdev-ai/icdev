"""Minimal conftest for worktree task-8a35ad18d2 tests."""
import os
import shutil
import sqlite3
import sys
import types
from pathlib import Path

import pytest

# Ensure the main repo root is on sys.path so tools/icdev packages resolve.
_REPO_ROOT = Path(__file__).parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# tests/ itself, so the guard registry is one module object shared by this
# conftest and the tests that cover it (pytest loads conftest under its own
# module name, so `tests.conftest` would be a distinct copy). Matches the
# existing `from _sql_compat import ...` convention in this directory.
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

import _txn_guard  # noqa: E402  (needs the sys.path entry above)

# Force SQLite backend for tests (override .env PostgreSQL setting — same as main
# conftest) UNLESS the opt-in ICDEV_PYTEST_PG flag is set. The dedicated CI
# "test-pg" tier (.github/workflows/icdev-ci.yml) sets ICDEV_PYTEST_PG=1 +
# ICDEV_STORAGE_BACKEND=postgresql and runs a CURATED allowlist
# (tests/pg_tier_allowlist.txt) against a live PostgreSQL service so PG-native
# `%s` / portability bugs fail LOUDLY — on SQLite they are silently masked by
# translate_sql. Default (flag absent) preserves the SQLite-forced behaviour for
# the whole normal suite.
_PYTEST_PG = os.environ.get("ICDEV_PYTEST_PG", "").lower() in ("1", "true", "yes")
if _PYTEST_PG:
    os.environ.setdefault("ICDEV_STORAGE_BACKEND", "postgresql")
    # FAIL-CLOSED: without this, get_connection() silently falls back to SQLite
    # when PG is unreachable — the PG tier would go green while testing NOTHING on
    # PG (the exact false-confidence trap this tier exists to prevent). No-fallback
    # makes an unreachable/misconfigured PG raise loudly.
    os.environ["ICDEV_PG_NO_FALLBACK"] = "1"
else:
    os.environ["ICDEV_STORAGE_BACKEND"] = "sqlite"
    # The pytest suite legitimately seeds an isolated SQLite board, so declare it
    # here rather than making task_factory guess. `_assert_real_board` otherwise
    # refuses the write — it exists because a seeder run from a git worktree (no
    # `.env`, so no PostgreSQL config) reported "36/36 created" against a
    # throwaway file that died with the worktree. That guard should fire for a
    # real seeding run, never for a test.
    os.environ.setdefault("ICDEV_KANBAN_ALLOW_LOCAL_BOARD", "1")
    # Make the backend guard's documented pytest exemption real. Its docstring
    # says "tests/conftest.py forces sqlite for the whole pytest suite and is
    # right to — those are short-lived, isolated databases"; the guard only means
    # to fire where something *serves* on the fallback. Nothing implemented that,
    # though: the exemption held only because ICDEV_PG_NO_FALLBACK is usually
    # absent from the environment. A session spawned by the kanban scheduler
    # inherits it from .env, and every test that builds the dashboard app then
    # errored at create_app() with SqliteServerRefused — a pass/fail that depends
    # on who launched pytest. This line asserts the choice the two lines above
    # just made.
    os.environ.setdefault("ICDEV_ALLOW_SQLITE_SERVER", "1")
    os.environ["NOCC_STORAGE_BACKEND"] = "sqlite"
    os.environ["PMC_STORAGE_BACKEND"] = "sqlite"
    os.environ["CCC_STORAGE_BACKEND"] = "sqlite"
    os.environ["DSOC_STORAGE_BACKEND"] = "sqlite"

# cnr-plat-01 / cnr-plat-03: keep the two new fail-closed-by-default platform
# gates (CSRF on cookie-authed mutating APIs; canvas access enforcement) OPT-OUT
# during the test suite so the many existing dashboard/canvas tests that use
# logged-in sessions (session_transaction) or unauthenticated test clients keep
# passing; the dedicated cnr-plat tests re-enable them per-test via
# monkeypatch.setenv. An explicit env value still wins.
os.environ.setdefault("ICDEV_CSRF_ENFORCE", "0")
os.environ.setdefault("ICDEV_CANVAS_ACCESS_OPEN", "true")

# xrv-cost-05: the server-side MCP dispatch audit is OFF for the suite by
# default. `MCPServer._handle_tools_call` now appends one
# `studio_mcp_dispatch_audit` row per tools/call, and tests that exercise a
# fixture server (tests/test_mcp_instrumentation.py dispatches eight) would
# otherwise write real rows into whatever database the suite happens to point
# at — the ambient-write hazard, and it would also inflate the very
# consumption measurement this writer exists to make honest. The dedicated
# tests/mcp/test_dispatch_audit_on_server.py turns it back on per-test against
# a tmp_path database. An explicit env value still wins.
os.environ.setdefault("ICDEV_MCP_DISPATCH_AUDIT", "0")

# sdt-auth-01: the slides canvas is `default_enabled: false` in
# args/component_registry.yaml, so tools/slides/blueprint.py is only mounted when
# ICDEV_SLIDES_ENABLED is on — and that toggle lives in the repo .env, which a fresh
# worktree does not have. tests/slides/test_blueprint.py therefore passed on the
# shared checkout and 404'd everywhere else: ambient state the test never declared.
# It has to be set HERE, not in the test module: tools.dashboard.app is imported by
# other modules during collection and blueprint registration happens at app import,
# so by the time tests/slides/ is collected the app object is already built. Setting
# it in tests/slides/conftest.py is too late for the same reason.
os.environ.setdefault("ICDEV_SLIDES_ENABLED", "true")


MINIMAL_ICDEV_SCHEMA = """
-- Per-call LLM telemetry (D218). The prompt-cache columns are cch-tel-01
-- (migration 20260816135136): NOT NULL DEFAULT 0, so a call that returned no
-- cached tokens records 0 rather than NULL. Mirrors the live schema including
-- bridge_bypassed (migration 185), which drifted from init_icdev_db.py's DDL.
CREATE TABLE IF NOT EXISTS ai_telemetry (
    id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    response_hash TEXT,
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    thinking_tokens INTEGER DEFAULT 0,
    cache_creation_input_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_input_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER DEFAULT 0,
    cost_usd REAL,
    agent_id TEXT,
    user_id TEXT,
    project_id TEXT,
    function TEXT,
    api_key_source TEXT,
    injection_scan_result TEXT,
    bridge_bypassed INTEGER DEFAULT 0,
    classification TEXT DEFAULT 'CUI',
    logged_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Runtime invocation telemetry (migration 341). Present here so any test that
-- exercises an instrumented path (MCP dispatch, execute_agent, an ACE role
-- step) records rather than tripping the recorder's missing-table latch.
CREATE TABLE IF NOT EXISTS runtime_invocations (
    id TEXT PRIMARY KEY,
    surface TEXT NOT NULL,
    name TEXT NOT NULL,
    session_id TEXT,
    project_id TEXT,
    parent_id TEXT,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    duration_ms INTEGER,
    status TEXT NOT NULL DEFAULT 'running',
    error_class TEXT,
    error_message TEXT,
    arg_keys TEXT,
    -- 20260808161052: correlation_id joins a run's tool calls to its spans;
    -- arg_values/result_preview stay NULL unless ICDEV_OBS_REPLAY is enabled.
    correlation_id TEXT,
    arg_values TEXT,
    result_preview TEXT,
    classification TEXT DEFAULT 'CUI',
    created_at TEXT DEFAULT (datetime('now'))
);

-- Mirrors 20260817010532_databridge_agent_access_log (PG) and the SQLite init
-- fallback in init_icdev_db.py. classification carries the LABEL, not the
-- banner — the RLS predicate matches labels.
CREATE TABLE IF NOT EXISTS databridge_agent_access_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL DEFAULT 'unknown',
    connector_name TEXT NOT NULL DEFAULT '',
    table_name TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT 'denied' CHECK(decision IN ('allowed','denied')),
    reason TEXT NOT NULL DEFAULT '',
    rows_returned INTEGER NOT NULL DEFAULT 0,
    redactions_applied INTEGER NOT NULL DEFAULT 0,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    classification TEXT NOT NULL DEFAULT 'CUI',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS web_fetch_provenance (
    id TEXT PRIMARY KEY,
    citation_id TEXT,
    requested_url TEXT NOT NULL,
    final_url TEXT,
    http_status INTEGER,
    content_hash TEXT NOT NULL,
    content_type TEXT,
    content_length INTEGER,
    etag TEXT,
    last_modified TEXT,
    fetched_at TEXT NOT NULL,
    fetcher TEXT,
    classification TEXT DEFAULT 'CUI',
    project_id TEXT,
    tenant_id TEXT DEFAULT '',
    metadata TEXT DEFAULT '{}'
);

-- Dashboard auth: the before_request hook validates session user_id against
-- dashboard_users; route tests set session["user_id"]="test-admin".
CREATE TABLE IF NOT EXISTS dashboard_users (
    id TEXT PRIMARY KEY, email TEXT UNIQUE, display_name TEXT,
    role TEXT DEFAULT 'admin', status TEXT DEFAULT 'active',
    created_by TEXT, created_at TIMESTAMP, updated_at TIMESTAMP
);
INSERT OR IGNORE INTO dashboard_users (id, email, display_name, role)
VALUES ('test-admin', 'admin@test.local', 'Test Admin', 'admin');
CREATE TABLE IF NOT EXISTS dashboard_api_keys (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, key_hash TEXT NOT NULL,
    key_prefix TEXT NOT NULL, label TEXT, status TEXT NOT NULL DEFAULT 'active',
    last_used_at TIMESTAMP, expires_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, revoked_at TIMESTAMP, revoked_by TEXT
);
CREATE TABLE IF NOT EXISTS studio_workflows (
    workflow_id   TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    description   TEXT DEFAULT '',
    template_yaml TEXT NOT NULL DEFAULT '',
    category      TEXT DEFAULT 'custom',
    shared        INTEGER DEFAULT 0,
    created_by    TEXT,
    version       INTEGER DEFAULT 1,
    created_at    TEXT,
    updated_at    TEXT,
    classification TEXT NOT NULL DEFAULT 'CUI',
    tenant_id      TEXT
);
CREATE TABLE IF NOT EXISTS studio_workflow_runs (
    run_id         TEXT PRIMARY KEY,
    workflow_id    TEXT NOT NULL,
    workflow_name  TEXT,
    status         TEXT DEFAULT 'pending',
    started_at     TEXT,
    completed_at   TEXT,
    triggered_by   TEXT,
    project_id     TEXT DEFAULT 'default',
    classification TEXT NOT NULL DEFAULT 'CUI',
    tenant_id      TEXT,
    summary_json   TEXT,
    inputs_json    TEXT,
    FOREIGN KEY (workflow_id) REFERENCES studio_workflows(workflow_id)
);
CREATE TABLE IF NOT EXISTS studio_workflow_run_steps (
    step_run_id  TEXT PRIMARY KEY,
    run_id       TEXT NOT NULL,
    step_id      TEXT NOT NULL DEFAULT '',
    step_name    TEXT DEFAULT '',
    tool         TEXT,
    status       TEXT DEFAULT 'pending',
    exit_code    INTEGER,
    stdout       TEXT DEFAULT '',
    stderr       TEXT DEFAULT '',
    duration_ms  INTEGER DEFAULT 0,
    classification TEXT NOT NULL DEFAULT 'CUI',
    tenant_id    TEXT,
    started_at   TEXT,
    completed_at TEXT,
    FOREIGN KEY (run_id) REFERENCES studio_workflow_runs(run_id)
);
CREATE TABLE IF NOT EXISTS studio_run_memory (
    run_id     TEXT NOT NULL,
    key        TEXT NOT NULL,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    -- RLS columns (migration 326). Must mirror tools/studio/init_db.py or a
    -- test that runs inside a request context hits the same
    -- "no such column: classification" the migration exists to fix.
    classification TEXT NOT NULL DEFAULT 'CUI',
    tenant_id      TEXT,
    PRIMARY KEY (run_id, key)
);
CREATE TABLE IF NOT EXISTS studio_event_sources (
    source_id   TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL,
    config_json TEXT,
    enabled     INTEGER DEFAULT 1,
    max_il      TEXT DEFAULT 'IL2',
    created_by  TEXT,
    created_at  TEXT DEFAULT (datetime('now')),
    classification TEXT NOT NULL DEFAULT 'CUI',
    tenant_id   TEXT
);
CREATE TABLE IF NOT EXISTS studio_workflow_triggers (
    trigger_id        TEXT PRIMARY KEY,
    source_id         TEXT NOT NULL,
    workflow_id       TEXT NOT NULL,
    event_type        TEXT,
    filter_json       TEXT,
    input_mapping_json TEXT,
    enabled           INTEGER DEFAULT 1,
    workflow_il       TEXT DEFAULT 'IL6',
    project_id        TEXT DEFAULT 'default',
    created_at        TEXT DEFAULT (datetime('now')),
    classification    TEXT NOT NULL DEFAULT 'CUI',
    tenant_id         TEXT
);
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
    tenant_id    TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_studio_trigger_events_idem
    ON studio_trigger_events (idempotency_key) WHERE idempotency_key IS NOT NULL;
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
);
CREATE TABLE IF NOT EXISTS kanban_tasks (
    id                    TEXT PRIMARY KEY,
    title                 TEXT NOT NULL,
    description           TEXT,
    task_type             TEXT DEFAULT 'build',
    priority              TEXT DEFAULT 'high',
    status                TEXT DEFAULT 'backlog',
    project_id            TEXT DEFAULT 'default',
    scheduled_at          TEXT,
    created_at            TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at            TEXT DEFAULT CURRENT_TIMESTAMP,
    completed_at          TEXT,
    executor_type         TEXT DEFAULT 'claude_cli',
    execution_id          TEXT,
    executor_url          TEXT,
    depends_on_task_id    TEXT,
    source_prediction_id  TEXT,
    failure_count         INTEGER DEFAULT 0,
    last_failure_reason   TEXT,
    last_failure_at       TEXT,
    dispatch_source       TEXT DEFAULT 'unknown',
    trace_id              TEXT,
    span_id               TEXT,
    hitl_stage            TEXT,
    start_date            TEXT,
    target_date           TEXT,
    files_changed         INTEGER DEFAULT 0,
    lines_added           INTEGER DEFAULT 0,
    lines_removed         INTEGER DEFAULT 0,
    completed_via_bypass  INTEGER DEFAULT 0,
    due_date              TEXT,
    sla_hours             INTEGER,
    -- Columns the CANONICAL SEEDER writes. `tools/kanban/task_factory.py::
    -- create_tasks` is the sanctioned board writer, and its INSERT names every
    -- one of these. They were absent here, so any test that seeded through the
    -- seeder died on `table kanban_tasks has no column named loop_type` -- the
    -- INSERT lists columns in order and SQLite reports only the FIRST it does
    -- not know, which is why one missing name stood in for eight. Types and
    -- defaults are copied from the canonical DDL in tools/kanban/init_db.py;
    -- a minimal schema that cannot accept the canonical seeder's own row makes
    -- "route your writes through create_tasks" untestable, which is the
    -- opposite of what that rule is for.
    source_doc_id         TEXT,
    source_collection_id  TEXT,
    max_retries           INTEGER DEFAULT 5,
    idempotency_key       TEXT,
    max_runtime_seconds   INTEGER,
    acceptance_criteria   TEXT,
    loop_type             TEXT DEFAULT 'deterministic',
    adversarial_enabled   INTEGER DEFAULT 0,
    -- RLS columns. get_connection() attaches the global row-level-security
    -- predicate, which filters on `classification`; without it every read of
    -- this table through get_connection() dies with
    -- "sqlite3.OperationalError: no such column: classification" rather than
    -- returning rows. That is what made tests/test_app.py's overview test skip
    -- itself as "SQLite test DB lacks platform schema" - a vacuous pass hiding
    -- a schema gap, not a missing feature. Defaults match pg_consolidated.sql.
    classification        TEXT DEFAULT 'CUI',
    tenant_id             TEXT DEFAULT 'default'
);
CREATE TABLE IF NOT EXISTS kanban_task_deps (
    task_id         TEXT NOT NULL,
    depends_on_id   TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (task_id, depends_on_id),
    FOREIGN KEY (task_id)       REFERENCES kanban_tasks(id) ON DELETE CASCADE,
    FOREIGN KEY (depends_on_id) REFERENCES kanban_tasks(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS kanban_executions (
    id          TEXT PRIMARY KEY,
    task_id     TEXT NOT NULL,
    status      TEXT DEFAULT 'pending',
    started_at  TEXT,
    finished_at TEXT,
    output      TEXT,
    error       TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS proposal_section_drafts (
    id             TEXT PRIMARY KEY,
    opportunity_id TEXT,
    draft_content  TEXT,
    tenant_id      TEXT DEFAULT 'default',
    classification TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS proposal_opportunities (
    id                   TEXT PRIMARY KEY,
    solicitation_number  TEXT,
    title                TEXT,
    agency               TEXT,
    naics_code           TEXT,
    status               TEXT DEFAULT 'open',
    created_at           TEXT,
    updated_at           TEXT,
    tenant_id            TEXT DEFAULT 'default',
    classification       TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS pg_cost_volumes (
    id                    TEXT PRIMARY KEY,
    opportunity_id        TEXT NOT NULL,
    contract_type         TEXT,
    pricing_strategy      TEXT,
    total_evaluated_price REAL,
    direct_labor_cost     REAL,
    fringe_rate           REAL,
    overhead_rate         REAL,
    g_and_a_rate          REAL,
    fee_rate              REAL,
    subcontractor_cost    REAL,
    odc_cost              REAL,
    ptw_estimate_low      REAL,
    ptw_estimate_high     REAL,
    calc_benchmark_median REAL,
    status                TEXT,
    created_at            TEXT,
    updated_at            TEXT,
    tenant_id             TEXT DEFAULT 'default',
    classification        TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS pg_lcat_allocations (
    id                TEXT PRIMARY KEY,
    cost_volume_id    TEXT NOT NULL,
    task_description  TEXT NOT NULL,
    labor_category    TEXT NOT NULL,
    bls_soc_code      TEXT,
    fte_count         REAL,
    hourly_rate       REAL,
    annual_cost       REAL,
    basis_of_estimate TEXT,
    created_at        TEXT,
    tenant_id         TEXT DEFAULT 'default',
    classification    TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS proposal_key_personnel (
    id                    TEXT PRIMARY KEY,
    opportunity_id        TEXT NOT NULL,
    person_ref            TEXT NOT NULL,
    name                  TEXT NOT NULL,
    proposed_lcat         TEXT NOT NULL,
    qualification_verdict TEXT NOT NULL CHECK(qualification_verdict IN ('qualified', 'gap', 'exceeds')),
    evidence_json         TEXT NOT NULL CHECK(evidence_json <> '' AND evidence_json <> '[]'),
    source                TEXT CHECK(source IS NULL OR source IN ('compass', 'manual', 'resume_match', 'scraped')),
    key_person            INTEGER NOT NULL DEFAULT 0,
    gaps_json             TEXT NOT NULL DEFAULT '[]',
    tenant_id             TEXT NOT NULL DEFAULT 'default',
    classification        TEXT NOT NULL DEFAULT 'CUI',
    created_at            TIMESTAMP,
    updated_at            TIMESTAMP,
    UNIQUE (opportunity_id, person_ref)
);
CREATE TABLE IF NOT EXISTS kanban_verifications (
    id                    TEXT PRIMARY KEY,
    task_id               TEXT NOT NULL,
    verified_at           TEXT NOT NULL,
    result                TEXT NOT NULL,
    reason                TEXT,
    output_length         INTEGER DEFAULT 0,
    fail_markers_found    TEXT,
    claimed_paths         INTEGER DEFAULT 0,
    existing_paths        INTEGER DEFAULT 0,
    phantom_ratio         REAL DEFAULT 0,
    git_commits           INTEGER DEFAULT 0,
    specific_checks       TEXT,
    codelens_passed       INTEGER,
    ruff_issues           INTEGER,
    bandit_issues         INTEGER,
    pytest_passed         INTEGER,
    failed_tests          TEXT,
    coherence_passed      INTEGER,
    coherence_violations  TEXT,
    e2e_ran               INTEGER,
    e2e_passed            INTEGER,
    e2e_errors            TEXT,
    companion_synced      INTEGER,
    review_passed         INTEGER,
    review_findings       TEXT,
    pytest_ran            INTEGER DEFAULT 0,
    dispatch_source       TEXT DEFAULT 'unknown',
    created_at            TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS kanban_status_transitions (
    id           TEXT PRIMARY KEY,
    task_id      TEXT NOT NULL,
    from_status  TEXT,
    to_status    TEXT NOT NULL,
    actor        TEXT,
    reason       TEXT,
    recorded_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
-- autonomy-act-02 / migration 20260821050135. The detector-consuming reflex's
-- projection: one row per (detector, subject, fingerprint), upserted, NOT
-- append-only — and its per-detector denominator.
CREATE TABLE IF NOT EXISTS detector_findings (
    finding_id      TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    detector        TEXT NOT NULL,
    subject         TEXT NOT NULL DEFAULT '',
    fingerprint     TEXT NOT NULL DEFAULT '',
    title           TEXT NOT NULL DEFAULT '',
    priority        TEXT NOT NULL DEFAULT 'medium',
    evidence_json   TEXT NOT NULL DEFAULT '{}',
    derivation      TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'active',
    seen_count      INTEGER NOT NULL DEFAULT 1,
    card_count      INTEGER NOT NULL DEFAULT 0,
    task_id         TEXT,
    first_seen_at   TIMESTAMP,
    last_seen_at    TIMESTAMP,
    cleared_at      TIMESTAMP
);
CREATE TABLE IF NOT EXISTS detector_runs (
    detector            TEXT PRIMARY KEY,
    classification      TEXT NOT NULL DEFAULT 'CUI',
    runs                INTEGER NOT NULL DEFAULT 0,
    measurable_runs     INTEGER NOT NULL DEFAULT 0,
    last_state          TEXT NOT NULL DEFAULT '',
    last_reason         TEXT NOT NULL DEFAULT '',
    last_findings       INTEGER,
    last_summary_json   TEXT NOT NULL DEFAULT '{}',
    last_run_at         TIMESTAMP,
    last_measurable_at  TIMESTAMP
);
-- Operator alert surface (mirrors tools/db/init_icdev_db.py::alerts).
CREATE TABLE IF NOT EXISTS alerts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id     TEXT,
    severity       TEXT NOT NULL CHECK(severity IN ('critical', 'warning', 'info')),
    source         TEXT NOT NULL,
    title          TEXT NOT NULL,
    description    TEXT,
    status         TEXT DEFAULT 'firing' CHECK(status IN ('firing', 'acknowledged', 'resolved')),
    acknowledged_by TEXT,
    resolved_at    TIMESTAMP,
    auto_healed    BOOLEAN DEFAULT FALSE,
    healing_event_id INTEGER,
    watchcon_tier  INTEGER DEFAULT 4 CHECK(watchcon_tier IN (2,3,4)),
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
-- Continuous Harness eval table (mirrors tools/db/schema/pg_consolidated.sql).
CREATE TABLE IF NOT EXISTS harness_eval (
    id             TEXT PRIMARY KEY,
    task_id        TEXT NOT NULL DEFAULT '',
    reflex         TEXT NOT NULL,
    decision       TEXT NOT NULL,
    confidence     REAL,
    metadata_json  TEXT DEFAULT '{}',
    actual_outcome TEXT,
    resolved_at    TEXT,
    created_at     TEXT NOT NULL,
    -- Graph-node grain (migration 20260809041642). Nullable: a reflex decision
    -- leaves all four NULL and every pre-existing query still matches it.
    run_id         TEXT,
    node_id        TEXT,
    node_type      TEXT,
    edge_condition TEXT
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    email TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'viewer',
    classification TEXT DEFAULT 'CUI',
    status TEXT DEFAULT 'active',
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS groups (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    classification TEXT DEFAULT 'CUI',
    status TEXT DEFAULT 'active',
    created_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS group_members (
    group_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    added_by TEXT,
    added_at TEXT NOT NULL,
    PRIMARY KEY (group_id, user_id)
);
CREATE TABLE IF NOT EXISTS group_roles (
    group_id TEXT NOT NULL,
    role TEXT NOT NULL,
    canvas_scope TEXT,
    granted_by TEXT,
    granted_at TEXT,
    PRIMARY KEY (group_id, role, canvas_scope)
);
CREATE TABLE IF NOT EXISTS canvas_access_grants (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    principal_type TEXT NOT NULL,
    principal_id TEXT NOT NULL,
    canvas_name TEXT NOT NULL,
    access_level TEXT NOT NULL DEFAULT 'read',
    granted_by TEXT NOT NULL,
    granted_at TEXT NOT NULL,
    expires_at TEXT,
    revoked_at TEXT,
    UNIQUE (tenant_id, principal_type, principal_id, canvas_name)
);
CREATE TABLE IF NOT EXISTS tenant_component_overrides (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    component_key TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0, 1)),
    updated_by TEXT DEFAULT 'system',
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (tenant_id, component_key)
);
CREATE TABLE IF NOT EXISTS component_audit_log (
    id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT 'system',
    tenant_id TEXT,
    component_key TEXT,
    profile_name TEXT,
    details TEXT DEFAULT '{}',
    classification TEXT DEFAULT 'CUI',
    recorded_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_component_audit_log_event ON component_audit_log(event_type);
CREATE INDEX IF NOT EXISTS idx_component_audit_log_component ON component_audit_log(component_key);
CREATE INDEX IF NOT EXISTS idx_component_audit_log_recorded_at ON component_audit_log(recorded_at);
CREATE TABLE IF NOT EXISTS constitutional_audit_log (
    id TEXT PRIMARY KEY,
    artifact_type TEXT DEFAULT '',
    rule_id TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'warn',
    verdict TEXT NOT NULL,
    offending_span TEXT DEFAULT '',
    rationale TEXT DEFAULT '',
    revised INTEGER DEFAULT 0,
    vocabulary_version TEXT DEFAULT 'const-1.0',
    tenant_id TEXT,
    classification TEXT DEFAULT 'CUI',
    recorded_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_constitutional_audit_rule ON constitutional_audit_log(rule_id, verdict);
CREATE INDEX IF NOT EXISTS idx_constitutional_audit_recorded_at ON constitutional_audit_log(recorded_at);
CREATE TABLE IF NOT EXISTS abac_decisions (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    role TEXT,
    tenant_id TEXT,
    resource TEXT,
    action TEXT,
    policy_matched TEXT,
    decision TEXT,
    reason TEXT,
    evaluated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id          TEXT PRIMARY KEY,
    tenant_id        TEXT NOT NULL DEFAULT 'default',
    onboarding_state TEXT NOT NULL DEFAULT '{}',
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE TABLE IF NOT EXISTS user_mfa (
    user_id TEXT PRIMARY KEY,
    totp_secret TEXT NOT NULL,
    enrolled_at TEXT NOT NULL,
    backup_codes TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_used_at TEXT
);
CREATE TABLE IF NOT EXISTS mfa_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    success INTEGER NOT NULL DEFAULT 0,
    method TEXT NOT NULL DEFAULT 'totp',
    ip_address TEXT,
    recorded_at TEXT NOT NULL
);
-- audit_trail mirrors the LIVE table (information_schema.columns on the
-- primary PostgreSQL backend), not the older shape this fixture used to carry.
-- It previously declared (id TEXT, tenant_id, user_id, resource, recorded_at
-- NOT NULL) -- four columns the live table does not have, and it omitted the
-- NOT NULL event_type/actor it does. That inversion is not cosmetic: it made
-- the fixture reward exactly the INSERTs that are dead in production. An audit
-- write naming `resource`/`recorded_at` passed here and raised on live PG,
-- where the caller's best-effort `except` swallowed it, so tools/govcon and
-- cross_agency_transfer_logger recorded nothing while their tests stayed green.
-- Keep this in step with tools/db/init_icdev_db.py's audit_trail DDL.
CREATE TABLE IF NOT EXISTS audit_trail (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    details TEXT,
    affected_files TEXT,
    classification TEXT DEFAULT 'CUI',
    ip_address TEXT,
    session_id TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    hash TEXT,
    previous_hash TEXT,
    signature TEXT
);
-- kpr-watch-02 / migration 20260819011454. One row per OBSERVED TRANSITION of a
-- PR's merge eligibility, which is the only record of WHEN a PR became mergeable
-- and therefore the only thing an "it should have merged 40 minutes ago" alarm
-- can measure an age against. Append-only (see APPEND_ONLY_TABLES).
CREATE TABLE IF NOT EXISTS pr_merge_eligibility_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pr_url TEXT NOT NULL,
    pr_number INTEGER,
    head_sha TEXT,
    head_ref TEXT,
    state TEXT NOT NULL,
    eligible INTEGER NOT NULL DEFAULT 0,
    door TEXT,
    reason TEXT,
    observed_at TIMESTAMP NOT NULL,
    recorded_by TEXT,
    tenant_id TEXT,
    classification TEXT DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_pr_merge_elig_url_observed
    ON pr_merge_eligibility_events(pr_url, observed_at DESC);
-- exa-audit-03 / migration 20260812041301. Where the audit_trail hash chain
-- starts. Rows below chain_start_id predate the chain writer, so their NULL
-- hashes mean "never chained", not "tampered with" -- without this the verifier
-- cannot tell those two apart.
CREATE TABLE IF NOT EXISTS audit_chain_genesis (
    chain_start_id INTEGER PRIMARY KEY,
    hash_algorithm TEXT NOT NULL DEFAULT 'sha256',
    note           TEXT,
    tenant_id      TEXT DEFAULT '',
    classification TEXT DEFAULT 'CUI',
    recorded_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
-- Append-only batch 1 (migration below): the platform audit trail refuses
-- UPDATE/DELETE at the database, in tests as in production.
CREATE TRIGGER IF NOT EXISTS audit_trail_no_update BEFORE UPDATE ON audit_trail BEGIN SELECT RAISE(ABORT, 'audit_trail is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_trail_no_delete BEFORE DELETE ON audit_trail BEGIN SELECT RAISE(ABORT, 'audit_trail is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_chain_genesis_no_update BEFORE UPDATE ON audit_chain_genesis BEGIN SELECT RAISE(ABORT, 'audit_chain_genesis is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_chain_genesis_no_delete BEFORE DELETE ON audit_chain_genesis BEGIN SELECT RAISE(ABORT, 'audit_chain_genesis is append-only'); END;
-- exa-refine-05 / migration 20260812074403. The row half of a refinement-cycle
-- snapshot: the serialised supplemental state (prompt versions, auto-skills,
-- learned goals) plus the id of the checkpoints.py checkpoint holding the file
-- half. Append-only; a rollback appends a pre_rollback snapshot.
CREATE TABLE IF NOT EXISTS supplemental_state_snapshots (
    id              TEXT PRIMARY KEY,
    cycle_id        TEXT NOT NULL,
    kind            TEXT NOT NULL DEFAULT 'open',
    label           TEXT DEFAULT '',
    actor           TEXT DEFAULT 'system',
    checkpoint_id   TEXT,
    state_json      TEXT NOT NULL,
    state_hash      TEXT NOT NULL,
    audit_entry_id  INTEGER,
    classification  TEXT DEFAULT 'CUI',
    tenant_id       TEXT,
    created_at      TEXT NOT NULL
);
-- The refinements applied inside a cycle, same migration. A rollback is the
-- ('cycle','rolled_back') row here, not a status flip on the snapshot.
CREATE TABLE IF NOT EXISTS supplemental_refinements (
    id              TEXT PRIMARY KEY,
    cycle_id        TEXT NOT NULL,
    provider        TEXT NOT NULL,
    action          TEXT NOT NULL,
    target          TEXT DEFAULT '',
    actor           TEXT DEFAULT 'system',
    details         TEXT DEFAULT '{}',
    audit_entry_id  INTEGER,
    classification  TEXT DEFAULT 'CUI',
    tenant_id       TEXT,
    created_at      TEXT NOT NULL
);
-- ars-appr-01 / migration 342. Append-only: every approval-gate verdict for an
-- irreversible or unenumerated agent tool call, with the actor and the reason.
CREATE TABLE IF NOT EXISTS agent_approval_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decided_at TEXT NOT NULL,
    session_id TEXT,
    actor TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    tier TEXT NOT NULL,
    rule TEXT,
    decision TEXT NOT NULL,
    reason TEXT,
    mode TEXT,
    arg_keys TEXT,
    input_sha256 TEXT,
    detail TEXT,
    classification TEXT DEFAULT 'CUI',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
-- exa-policy-02 / migration 20260812054330. Session-scoped state that stateful
-- policies count against (max_tool_calls_per_session and friends). MUTABLE and
-- deliberately NOT append-only: a counter IS its current value, written with an
-- UPSERT on (session_id, state_key). The permanent decision record is the
-- append-only agent_approval_log above. Keep this in step with
-- tools/db/migrations/20260812054330_agent_session_policy_state/up.py.
CREATE TABLE IF NOT EXISTS agent_session_policy_state (
    session_id TEXT NOT NULL,
    state_key TEXT NOT NULL,
    state_value TEXT,
    updated_at TEXT,
    tenant_id TEXT DEFAULT '',
    classification TEXT DEFAULT 'CUI',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (session_id, state_key)
);
-- agov-det-05 / migration 20260809201320. Append-only: one row per detection
-- rule match, citing the ordered event ids that made it fire. Keep this in step
-- with tools/db/migrations/20260809201320_agov_agent_findings/up.py — a fixture
-- that disagrees with the live table rewards INSERTs that are dead in
-- production, which is how audit_trail's fixture drifted.
CREATE TABLE IF NOT EXISTS agent_findings (
    finding_id TEXT PRIMARY KEY,
    rule_id TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    session_id TEXT,
    actor TEXT,
    project_id TEXT,
    event_ids TEXT NOT NULL DEFAULT '[]',
    tags TEXT NOT NULL DEFAULT '[]',
    enforced INTEGER NOT NULL DEFAULT 0,
    decision TEXT NOT NULL DEFAULT 'observed',
    tenant_id TEXT DEFAULT '',
    classification TEXT DEFAULT 'CUI',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
-- agov-inbox-01 / migration 20260809203855. Pending-approval store for the
-- unified approval inbox. MUTABLE and deliberately NOT append-only: an item is
-- created pending then moves exactly once to resolved/expired/cancelled, and
-- that transition is an UPDATE. The permanent decision record is the
-- append-only agent_approval_log above. Argument KEY NAMES and a SHA-256 only,
-- never argument values -- these rows get mirrored out to chat channels.
CREATE TABLE IF NOT EXISTS approval_items (
    item_id TEXT PRIMARY KEY,
    session_id TEXT,
    origin TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    tier TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT,
    inbox TEXT,
    state TEXT NOT NULL,
    resolution TEXT,
    resolved_by TEXT,
    resolved_at TEXT,
    expires_at TEXT,
    rule TEXT,
    arg_keys TEXT,
    input_sha256 TEXT,
    classification TEXT DEFAULT 'CUI',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT
);
-- agov-inbox-04 / migration 20260809213046. The per-session unattended flag.
-- ROUTING ONLY: it decides WHERE an approval ask is delivered (the inbox above
-- instead of a console nobody is watching), never what the agent may do. MUTABLE
-- and deliberately NOT append-only -- an operator turns it on and off, and the
-- record of who flipped it goes to the append-only hook_events trail.
CREATE TABLE IF NOT EXISTS agent_unattended_sessions (
    session_id TEXT PRIMARY KEY,
    unattended INTEGER NOT NULL DEFAULT 0,
    source TEXT,
    actor TEXT,
    reason TEXT,
    inbox TEXT,
    tenant_id TEXT DEFAULT '',
    classification TEXT DEFAULT 'CUI',
    set_at TEXT,
    updated_at TEXT
);
-- trust-hitl-01 / migration 20260815063941. What a human actually approved when
-- they overrode a TRUST gate: before/after text, claim-anchored spans, and the
-- gate findings on each side. APPEND-ONLY EVIDENCE, registered in
-- APPEND_ONLY_TABLES; a correction appends a successor through
-- supersedes_delta_id and never edits its predecessor. The reviewer's
-- disposition is MUTABLE state and lives in approval_items above, which is
-- deliberately not append-only -- the same split approval_inbox.py already made.
CREATE TABLE IF NOT EXISTS trust_deltas (
    delta_id TEXT PRIMARY KEY,
    artifact_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    before_hash TEXT NOT NULL,
    after_hash TEXT NOT NULL,
    before_text TEXT,
    after_text TEXT,
    findings_before TEXT,
    findings_after TEXT,
    spans TEXT,
    actor TEXT NOT NULL,
    rationale TEXT NOT NULL,
    approval_item_id TEXT,
    supersedes_delta_id TEXT,
    session_id TEXT,
    classification TEXT DEFAULT 'CUI',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
-- hcx-evt-01 / migration 20260816122036. One append-only row per model-visible
-- agent event, ordered by `seq` (UNIQUE per session, which is what lets two
-- writers allocate optimistically) rather than by the clock. payload_hash is
-- NOT NULL and always written; payload_json is NULL exactly when the
-- classification policy in args/agent_event_log.yaml withheld the document.
-- Registered in APPEND_ONLY_TABLES. In the MAIN db and not the ACE canvas db --
-- deliberately, so tenant_id/classification make it RLS-eligible and so it can
-- be joined to hook_events/audit_trail by session_timeline.py.
CREATE TABLE IF NOT EXISTS agent_session_events (
    event_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    payload_json TEXT,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    classification TEXT NOT NULL DEFAULT 'CUI',
    correlation_id TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_session_events_seq
    ON agent_session_events (session_id, seq);
CREATE INDEX IF NOT EXISTS idx_agent_session_events_session
    ON agent_session_events (session_id);
CREATE TABLE IF NOT EXISTS session_risk_log (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    risk_score REAL,
    details TEXT,
    recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gateway_rate_limits (
    key TEXT NOT NULL,
    window_start INTEGER NOT NULL,
    request_count INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (key, window_start)
);
CREATE TABLE IF NOT EXISTS zta_drift_alerts (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    previous_score REAL NOT NULL,
    current_score REAL NOT NULL,
    drift_pct REAL NOT NULL,
    alert_level TEXT NOT NULL DEFAULT 'warning',
    acknowledged INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS canvas_ai_decisions (
    id              TEXT PRIMARY KEY,
    canvas_type     TEXT NOT NULL,
    record_id       TEXT,
    decision_type   TEXT NOT NULL,
    decision        TEXT NOT NULL,
    rationale       TEXT,
    model_used      TEXT,
    confidence      REAL,
    alternatives    TEXT DEFAULT '[]',
    trace_id        TEXT,
    span_id         TEXT,
    actor           TEXT NOT NULL DEFAULT 'icdev-system',
    project_id      TEXT,
    classification  TEXT NOT NULL DEFAULT 'CUI',
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE TABLE IF NOT EXISTS canvas_kg_nodes (
    id            TEXT PRIMARY KEY,
    canvas        TEXT NOT NULL,
    design_id     TEXT NOT NULL,
    node_id       TEXT NOT NULL,
    node_type     TEXT,
    label         TEXT,
    metadata_json TEXT,
    updated_at    TEXT
);
CREATE TABLE IF NOT EXISTS canvas_kg_edges (
    id            TEXT PRIMARY KEY,
    canvas        TEXT NOT NULL,
    design_id     TEXT NOT NULL,
    source_id     TEXT NOT NULL,
    target_id     TEXT NOT NULL,
    edge_type     TEXT,
    metadata_json TEXT,
    updated_at    TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_contracts (
    id TEXT PRIMARY KEY,
    contract_number TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    agency TEXT NOT NULL DEFAULT '',
    cor_name TEXT,
    cor_email TEXT,
    cor_phone TEXT,
    contract_type TEXT NOT NULL DEFAULT 'FFP',
    idiq_contract_id TEXT,
    task_order_number TEXT,
    naics_code TEXT,
    total_value REAL DEFAULT 0.0,
    funded_value REAL DEFAULT 0.0,
    ceiling_value REAL,
    billed_value REAL DEFAULT 0.0,
    pop_start TEXT,
    pop_end TEXT,
    status TEXT DEFAULT 'draft',
    health TEXT DEFAULT 'green',
    health_score REAL,
    cpars_rating_current TEXT,
    opportunity_id TEXT,
    customer_delivery_id TEXT,
    notes TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    created_by TEXT,
    classification TEXT DEFAULT 'CUI',
    compartments TEXT NOT NULL DEFAULT '[]',
    pop_base_end TEXT,
    option_years INTEGER DEFAULT 0,
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_clins (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    clin_number TEXT NOT NULL DEFAULT '',
    description TEXT,
    clin_type TEXT NOT NULL DEFAULT 'labor',
    total_value REAL DEFAULT 0.0,
    funded_value REAL DEFAULT 0.0,
    billed_value REAL DEFAULT 0.0,
    pop_start TEXT,
    pop_end TEXT,
    status TEXT DEFAULT 'active',
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_wbs (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    parent_id TEXT,
    wbs_number TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    description TEXT,
    level INTEGER DEFAULT 1,
    budget_at_completion REAL DEFAULT 0.0,
    pv_cumulative REAL DEFAULT 0.0,
    ev_cumulative REAL DEFAULT 0.0,
    ac_cumulative REAL DEFAULT 0.0,
    percent_complete REAL DEFAULT 0.0,
    planned_start TEXT,
    planned_finish TEXT,
    actual_start TEXT,
    actual_finish TEXT,
    responsible_person TEXT,
    status TEXT DEFAULT 'not_started',
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_deliverables (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    clin_id TEXT,
    wbs_id TEXT,
    cdrl_number TEXT,
    did_number TEXT,
    title TEXT NOT NULL DEFAULT '',
    description TEXT,
    deliverable_type TEXT NOT NULL DEFAULT 'cdrl',
    frequency TEXT,
    due_date TEXT,
    submitted_date TEXT,
    accepted_date TEXT,
    rejected_date TEXT,
    rejection_reason TEXT,
    status TEXT DEFAULT 'not_started',
    days_overdue INTEGER DEFAULT 0,
    generated_by_tool TEXT,
    output_path TEXT,
    reviewer TEXT,
    notes TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    old_status TEXT,
    new_status TEXT NOT NULL,
    changed_by TEXT,
    reason TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    tenant_id TEXT,
    classification TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS cpmp_evm_periods (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    wbs_id TEXT,
    period_date TEXT NOT NULL,
    budget_at_completion REAL DEFAULT 0.0,
    bac REAL DEFAULT 0.0,
    planned_value REAL DEFAULT 0.0,
    pv REAL DEFAULT 0.0,
    earned_value REAL DEFAULT 0.0,
    ev REAL DEFAULT 0.0,
    actual_cost REAL DEFAULT 0.0,
    ac REAL DEFAULT 0.0,
    bcws REAL DEFAULT 0.0,
    bcwp REAL DEFAULT 0.0,
    acwp REAL DEFAULT 0.0,
    cpi REAL,
    spi REAL,
    cost_variance REAL,
    cv REAL,
    schedule_variance REAL,
    sv REAL,
    eac REAL,
    etc REAL,
    vac REAL,
    tcpi REAL,
    source TEXT DEFAULT 'manual',
    notes TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_tbm_feed_snapshots (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    contract_number TEXT NOT NULL DEFAULT '',
    period TEXT NOT NULL,
    feed_format TEXT NOT NULL,
    feed_digest TEXT NOT NULL,
    payload_digest TEXT NOT NULL,
    tbm_classification TEXT NOT NULL DEFAULT '',
    allocation_runs TEXT NOT NULL DEFAULT '[]',
    mapping_source TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    imported_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    classification TEXT NOT NULL DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_subcontractors (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    company_name TEXT NOT NULL,
    cage_code TEXT,
    uei TEXT,
    business_size TEXT,
    business_type TEXT,
    subcontract_type TEXT,
    subcontract_value REAL DEFAULT 0.0,
    billed_value REAL DEFAULT 0.0,
    performance_rating TEXT,
    flow_down_complete INTEGER DEFAULT 0,
    flowdown_verified INTEGER DEFAULT 0,
    cybersecurity_compliant INTEGER DEFAULT 0,
    cmmc_level INTEGER,
    isr_ssr_current INTEGER DEFAULT 0,
    contact_name TEXT,
    contact_email TEXT,
    status TEXT DEFAULT 'active',
    notes TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_cpars_assessments (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    quality_rating REAL,
    schedule_rating REAL,
    cost_rating REAL,
    management_rating REAL,
    small_business_rating REAL,
    overall_rating TEXT,
    overall_score REAL,
    predicted_overall TEXT,
    predicted_score REAL,
    narrative TEXT,
    government_narrative TEXT,
    negative_event_count INTEGER DEFAULT 0,
    corrective_actions_completed INTEGER DEFAULT 0,
    status TEXT DEFAULT 'draft',
    submitted_date TEXT,
    finalized_date TEXT,
    notes TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_negative_events (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    description TEXT NOT NULL,
    evidence TEXT,
    deliverable_id TEXT,
    subcontractor_id TEXT,
    corrective_action TEXT,
    corrective_action_status TEXT DEFAULT 'open',
    corrective_action_due TEXT,
    cpars_impact REAL DEFAULT 0.0,
    detected_by TEXT,
    reported_by TEXT,
    reported_date TEXT DEFAULT (datetime('now')),
    resolved_date TEXT,
    source_entity_type TEXT,
    source_entity_id TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_small_business_plan (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    reporting_period TEXT NOT NULL,
    report_type TEXT NOT NULL DEFAULT 'isr',
    total_subcontract_dollars REAL DEFAULT 0.0,
    sb_goal_pct REAL DEFAULT 0.0,
    sb_actual_pct REAL DEFAULT 0.0,
    sb_actual_dollars REAL DEFAULT 0.0,
    sdb_goal_pct REAL DEFAULT 0.0,
    sdb_actual_pct REAL DEFAULT 0.0,
    sdb_actual_dollars REAL DEFAULT 0.0,
    wosb_goal_pct REAL DEFAULT 0.0,
    wosb_actual_pct REAL DEFAULT 0.0,
    wosb_actual_dollars REAL DEFAULT 0.0,
    hubzone_goal_pct REAL DEFAULT 0.0,
    hubzone_actual_pct REAL DEFAULT 0.0,
    hubzone_actual_dollars REAL DEFAULT 0.0,
    sdvosb_goal_pct REAL DEFAULT 0.0,
    sdvosb_actual_pct REAL DEFAULT 0.0,
    sdvosb_actual_dollars REAL DEFAULT 0.0,
    compliant INTEGER DEFAULT 0,
    submitted_date TEXT,
    status TEXT DEFAULT 'draft',
    notes TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_cdrl_generations (
    id TEXT PRIMARY KEY,
    deliverable_id TEXT NOT NULL,
    contract_id TEXT NOT NULL,
    cdrl_type TEXT NOT NULL,
    generation_tool TEXT NOT NULL,
    tool_args TEXT DEFAULT '{}',
    output_path TEXT,
    output_hash TEXT,
    file_size_bytes INTEGER,
    status TEXT DEFAULT 'generated',
    error_message TEXT,
    generated_by TEXT,
    reviewed_by TEXT,
    approved_by TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_sam_contract_awards (
    id TEXT PRIMARY KEY,
    sam_award_id TEXT NOT NULL UNIQUE,
    piid TEXT,
    referenced_idv_piid TEXT,
    award_type TEXT,
    awardee_name TEXT,
    awardee_uei TEXT,
    awardee_cage TEXT,
    awarding_agency TEXT,
    awarding_sub_agency TEXT,
    funding_agency TEXT,
    naics_code TEXT,
    psc_code TEXT,
    obligation_amount REAL,
    base_exercised_options_value REAL,
    total_dollars_obligated REAL,
    award_date TEXT,
    pop_start TEXT,
    pop_end TEXT,
    place_of_performance TEXT,
    linked_contract_id TEXT,
    content_hash TEXT NOT NULL,
    raw_json TEXT,
    metadata TEXT DEFAULT '{}',
    discovered_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_cor_access_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    user_email TEXT,
    contract_id TEXT NOT NULL,
    action TEXT NOT NULL,
    ip_address TEXT,
    user_agent TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    tenant_id TEXT,
    classification TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS cpmp_milestones (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    wbs_id TEXT,
    title TEXT NOT NULL DEFAULT '',
    description TEXT,
    baseline_date TEXT,
    forecast_date TEXT,
    actual_date TEXT,
    status TEXT DEFAULT 'pending',
    evm_period_id TEXT,
    responsible_person TEXT,
    notes TEXT,
    metadata TEXT DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_milestone_deps (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    predecessor_id TEXT NOT NULL,
    successor_id TEXT NOT NULL,
    lag_days INTEGER DEFAULT 0,
    dep_type TEXT DEFAULT 'finish_to_start',
    notes TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI',
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS cpmp_contract_mods (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    mod_number INTEGER NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('admin','funding','scope','pop')),
    description TEXT NOT NULL DEFAULT '',
    value_delta REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'requested' CHECK (status IN ('requested','in_review','approved','rejected','executed')),
    requested_by TEXT,
    requested_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    reviewed_by TEXT,
    reviewed_at TEXT,
    approved_by TEXT,
    approved_at TEXT,
    rejection_reason TEXT,
    effective_date TEXT,
    executed_at TEXT,
    classification TEXT NOT NULL DEFAULT 'CUI',
    tenant_id TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    updated_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP)
);
CREATE INDEX IF NOT EXISTS idx_cpmp_contract_mods_contract ON cpmp_contract_mods(contract_id);
CREATE INDEX IF NOT EXISTS idx_cpmp_contract_mods_status ON cpmp_contract_mods(status);
CREATE TABLE IF NOT EXISTS cpmp_budget_allocations (
    id TEXT PRIMARY KEY,
    initiative_code TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    fiscal_year INTEGER NOT NULL,
    tier TEXT NOT NULL CHECK(tier IN ('tier_1', 'tier_2')),
    allocated_usd REAL NOT NULL DEFAULT 0.0,
    obligated_usd REAL NOT NULL DEFAULT 0.0,
    available_usd REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','depleted','deferred','cancelled')),
    agency TEXT NOT NULL DEFAULT '',
    contract_id TEXT,
    owner TEXT NOT NULL DEFAULT '',
    justification TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    updated_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
    UNIQUE(initiative_code, fiscal_year)
);
CREATE TABLE IF NOT EXISTS cpmp_budget_obligations (
    id TEXT PRIMARY KEY,
    allocation_id TEXT NOT NULL,
    amount_usd REAL NOT NULL DEFAULT 0.0,
    description TEXT NOT NULL DEFAULT '',
    reference_id TEXT,
    recorded_by TEXT,
    recorded_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP)
);
CREATE TABLE IF NOT EXISTS cpmp_budget_tier_history (
    id TEXT PRIMARY KEY,
    allocation_id TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK(event_type IN ('allocation_created','tier_transition','status_change','obligation_recorded')),
    from_tier TEXT,
    to_tier TEXT,
    from_status TEXT,
    to_status TEXT,
    amount_usd REAL,
    reason TEXT NOT NULL DEFAULT '',
    actor TEXT,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP)
);
CREATE INDEX IF NOT EXISTS idx_cpmp_budget_allocations_tier ON cpmp_budget_allocations(tier);
CREATE INDEX IF NOT EXISTS idx_cpmp_budget_allocations_fy ON cpmp_budget_allocations(fiscal_year);
CREATE INDEX IF NOT EXISTS idx_cpmp_budget_allocations_status ON cpmp_budget_allocations(status);
CREATE INDEX IF NOT EXISTS idx_cpmp_budget_obligations_alloc ON cpmp_budget_obligations(allocation_id);
CREATE INDEX IF NOT EXISTS idx_cpmp_budget_tier_history_alloc ON cpmp_budget_tier_history(allocation_id);
CREATE TABLE IF NOT EXISTS cpmp_risks (
    id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'other',
    probability INTEGER NOT NULL DEFAULT 3,
    impact INTEGER NOT NULL DEFAULT 3,
    exposure INTEGER NOT NULL DEFAULT 9,
    mitigation TEXT,
    owner TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    milestone_id TEXT,
    negative_event_id TEXT,
    classification TEXT NOT NULL DEFAULT 'CUI',
    tenant_id TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_cpmp_risk_contract ON cpmp_risks(contract_id);
CREATE INDEX IF NOT EXISTS idx_cpmp_risk_status ON cpmp_risks(status);
CREATE TABLE IF NOT EXISTS pg_capture_gate_decisions (
    id TEXT PRIMARY KEY,
    capture_plan_id TEXT NOT NULL,
    opportunity_id TEXT,
    from_phase TEXT NOT NULL,
    to_phase TEXT NOT NULL,
    decision TEXT NOT NULL,
    rationale TEXT,
    decided_by TEXT,
    gate_criteria_met TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    tenant_id TEXT,
    classification TEXT DEFAULT 'CUI'
);
-- Win/loss analysis (tools/win_loss/win_loss_engine.py). DDL mirrors
-- tools/db/init_icdev_db.py. WinLossEngine.run() writes all four in one
-- transaction and swallows the exception on failure, so a single missing table
-- here reads as "the engine ran and persisted nothing" rather than as an error.
CREATE TABLE IF NOT EXISTS pg_win_loss_records (
    id              TEXT PRIMARY KEY,
    opportunity_id  TEXT NOT NULL,
    outcome         TEXT NOT NULL CHECK(outcome IN ('won', 'lost', 'no_award', 'cancelled')),
    competitor_name TEXT,
    competitor_strengths TEXT,
    our_strengths   TEXT,
    our_weaknesses  TEXT,
    lessons_learned TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    tenant_id TEXT,
    classification TEXT DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_pg_winloss_opp ON pg_win_loss_records(opportunity_id);
CREATE TABLE IF NOT EXISTS pg_win_loss_lessons (
    id              TEXT PRIMARY KEY,
    win_loss_id     TEXT NOT NULL,
    category        TEXT NOT NULL CHECK(category IN ('technical', 'management', 'pricing', 'past_performance', 'compliance', 'staffing', 'other')),
    lesson          TEXT NOT NULL,
    actionable      INTEGER NOT NULL DEFAULT 1,
    applied         INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    tenant_id TEXT,
    classification TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS win_loss_analysis_runs (
    id                  TEXT PRIMARY KEY,
    run_at              TEXT,
    outcomes_analyzed   INTEGER,
    patterns_found      INTEGER,
    top_win_features    TEXT,
    top_loss_features   TEXT,
    result_json         TEXT,
    classification      TEXT DEFAULT 'CUI // SP-CTI'
);
CREATE TABLE IF NOT EXISTS win_loss_feature_impacts (
    id                      TEXT PRIMARY KEY,
    run_id                  TEXT,
    feature_tag             TEXT,
    win_count               INTEGER,
    loss_count              INTEGER,
    win_rate                REAL,
    impact_score            REAL,
    innovation_signal_id    TEXT,
    analyzed_at             TEXT
);
CREATE INDEX IF NOT EXISTS idx_wl_feature_impacts_run ON win_loss_feature_impacts(run_id);
-- Cross-registration target for high-impact win/loss features. init_icdev_db.py
-- declares pain_point_id as REFERENCES creative_pain_points(id), a parent table
-- that is not in this fixture, so the clause is dropped rather than left
-- dangling.
CREATE TABLE IF NOT EXISTS creative_feature_gaps (
    id TEXT PRIMARY KEY,
    pain_point_id TEXT,
    feature_name TEXT NOT NULL,
    description TEXT NOT NULL,
    requested_by_count INTEGER DEFAULT 0,
    competitor_coverage TEXT DEFAULT '{}',
    gap_score REAL DEFAULT 0.0,
    market_demand REAL DEFAULT 0.0,
    signal_ids TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'identified'
        CHECK(status IN ('identified','validated','spec_generated','addressed','rejected')),
    metadata TEXT DEFAULT '{}',
    discovered_at TEXT NOT NULL,
    classification TEXT DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_cfg_gap ON creative_feature_gaps(gap_score);
-- Voice-of-customer signal capture (tools/voc/). DDL mirrors migration
-- 069_voc_signals plus the classification column PG carries on
-- voc_job_statements. Both tables are append-only. TranscriptIngestor.ingest()
-- and VOCEngine._cluster_and_signal() wrap their writes in a best-effort
-- except, so a missing table here reads as "extracted zero job statements"
-- rather than as an error.
CREATE TABLE IF NOT EXISTS voc_documents (
    id                  TEXT PRIMARY KEY,
    filename            TEXT NOT NULL,
    source_type         TEXT NOT NULL,
    ingested_at         TEXT NOT NULL,
    word_count          INTEGER,
    job_statement_count INTEGER,
    classification      TEXT DEFAULT 'CUI // SP-CTI'
);
CREATE TABLE IF NOT EXISTS voc_job_statements (
    id                  TEXT PRIMARY KEY,
    document_id         TEXT NOT NULL,
    raw_text            TEXT NOT NULL,
    job_category        TEXT,
    frequency           INTEGER,
    severity_score      REAL,
    strategic_fit_score REAL,
    composite_score     REAL,
    creative_gap_id     TEXT,
    analyzed_at         TEXT NOT NULL,
    classification      TEXT DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_voc_score ON voc_job_statements(composite_score);
CREATE INDEX IF NOT EXISTS idx_voc_document_id ON voc_job_statements(document_id);
CREATE INDEX IF NOT EXISTS idx_voc_category ON voc_job_statements(job_category);
CREATE TABLE IF NOT EXISTS dic_handoff_sessions (
    session_id          TEXT    PRIMARY KEY,
    departing_owner_id  TEXT    NOT NULL,
    successor_owner_id  TEXT    NOT NULL,
    dest_collection_id  TEXT    NOT NULL,
    title               TEXT    DEFAULT '',
    status              TEXT    DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    agenda_count        INTEGER DEFAULT 0,
    answered_count      INTEGER DEFAULT 0,
    generated_count     INTEGER DEFAULT 0,
    orphan_count        INTEGER DEFAULT 0,
    created_by          TEXT    DEFAULT 'system',
    created_at          TEXT    DEFAULT (datetime('now')),
    updated_at          TEXT    DEFAULT (datetime('now')),
    tenant_id           TEXT    DEFAULT 'default',
    classification      TEXT    DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_dic_handoff_sessions_tenant ON dic_handoff_sessions(tenant_id);
CREATE TABLE IF NOT EXISTS dic_handoff_items (
    item_id         TEXT    PRIMARY KEY,
    session_id      TEXT    NOT NULL,
    item_kind       TEXT    NOT NULL DEFAULT 'interview' CHECK (item_kind IN ('interview', 'generated_doc', 'orphan_flag')),
    finding_id      TEXT    DEFAULT '',
    finding_type    TEXT    DEFAULT '',
    severity        TEXT    DEFAULT '',
    entity_ref      TEXT    DEFAULT '',
    topic           TEXT    DEFAULT '',
    prompt          TEXT    DEFAULT '',
    answer_text     TEXT    DEFAULT '',
    doc_id          TEXT    DEFAULT '',
    version_id      TEXT    DEFAULT '',
    verified        INTEGER DEFAULT 0,
    abstained       INTEGER DEFAULT 0,
    status          TEXT    DEFAULT 'pending' CHECK (status IN ('pending', 'answered', 'generated')),
    created_at      TEXT    DEFAULT (datetime('now')),
    updated_at      TEXT    DEFAULT (datetime('now')),
    tenant_id       TEXT    DEFAULT 'default',
    classification  TEXT    DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_dic_handoff_items_session ON dic_handoff_items(session_id);
CREATE TABLE IF NOT EXISTS dic_collections (
    collection_id   TEXT    PRIMARY KEY,
    name            TEXT    NOT NULL DEFAULT '',
    description     TEXT    DEFAULT '',
    owner_id        TEXT    DEFAULT '',
    retention_days  INTEGER DEFAULT 90,
    classification  TEXT    DEFAULT 'CUI',
    tenant_id       TEXT    DEFAULT 'default',
    created_at      TEXT    DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS dic_doc_freshness (
    doc_id          TEXT    PRIMARY KEY,
    collection_id   TEXT    NOT NULL DEFAULT 'default',
    state           TEXT    DEFAULT 'unknown',
    reason          TEXT    DEFAULT '',
    source_event    TEXT    DEFAULT '',
    score           REAL    DEFAULT 0.0,
    updated_at      TEXT    DEFAULT (datetime('now')),
    last_notified_at TEXT,
    tenant_id       TEXT    DEFAULT 'default',
    classification  TEXT    DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_dic_doc_freshness_tenant ON dic_doc_freshness(tenant_id);
CREATE INDEX IF NOT EXISTS idx_dic_doc_freshness_collection ON dic_doc_freshness(collection_id);
CREATE TABLE IF NOT EXISTS dic_cross_references (
    id              TEXT    PRIMARY KEY,
    source_doc_id   TEXT    NOT NULL,
    source_section  TEXT    DEFAULT '',
    target_doc_ref  TEXT    NOT NULL,
    target_doc_id   TEXT,
    target_section  TEXT    DEFAULT '',
    ref_text        TEXT    DEFAULT '',
    tenant_id       TEXT    DEFAULT 'default',
    classification  TEXT    DEFAULT 'CUI',
    extracted_at    TEXT    DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_dic_cross_refs_source ON dic_cross_references(source_doc_id);
CREATE INDEX IF NOT EXISTS idx_dic_cross_refs_target ON dic_cross_references(target_doc_id);
CREATE INDEX IF NOT EXISTS idx_dic_cross_refs_tenant ON dic_cross_references(tenant_id);
CREATE TABLE IF NOT EXISTS dd_mapping_sessions (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL DEFAULT 'Untitled Mapping',
    source_format   TEXT NOT NULL DEFAULT 'json_schema',
    target_format   TEXT NOT NULL DEFAULT 'sql_ddl',
    source_schema_json TEXT DEFAULT '{}',
    target_schema_json TEXT DEFAULT '{}',
    status          TEXT NOT NULL DEFAULT 'pending',
    field_count     INTEGER DEFAULT 0,
    confirmed_count INTEGER DEFAULT 0,
    rejected_count  INTEGER DEFAULT 0,
    classification  TEXT NOT NULL DEFAULT 'CUI',
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    created_by      TEXT DEFAULT '',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_field_mappings (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    source_field    TEXT NOT NULL,
    source_type     TEXT DEFAULT '',
    source_path     TEXT DEFAULT '',
    target_field    TEXT NOT NULL,
    target_type     TEXT DEFAULT '',
    target_path     TEXT DEFAULT '',
    confidence      REAL NOT NULL DEFAULT 0.0,
    match_method    TEXT DEFAULT 'name',
    status          TEXT NOT NULL DEFAULT 'pending',
    transform_expr  TEXT DEFAULT '',
    notes           TEXT DEFAULT '',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_mapping_transforms (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    artifact_type   TEXT NOT NULL DEFAULT 'sql',
    artifact_text   TEXT NOT NULL DEFAULT '',
    field_count     INTEGER DEFAULT 0,
    generated_by    TEXT DEFAULT 'ai',
    model_used      TEXT DEFAULT '',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Data Canvas: core designs, nodes, edges, snapshots ────────────────────────
CREATE TABLE IF NOT EXISTS data_designs (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    description     TEXT,
    graph_json      TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[],"boundaries":[]}',
    template_id     TEXT,
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_templates (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    category      TEXT,
    description   TEXT,
    graph_json    TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[],"boundaries":[]}',
    tags          TEXT DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS dd_snippets (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    category    TEXT,
    description TEXT,
    graph_json  TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[],"boundaries":[]}',
    tags        TEXT DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS dd_assessments (
    id              TEXT PRIMARY KEY,
    design_id       TEXT,
    assessment_type TEXT NOT NULL,
    findings_json   TEXT DEFAULT '[]',
    score           REAL DEFAULT 0,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_audit (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    design_id       TEXT,
    user            TEXT,
    action          TEXT NOT NULL,
    detail          TEXT,
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_versions (
    id              TEXT PRIMARY KEY,
    design_id       TEXT,
    version_number  INTEGER NOT NULL,
    graph_json      TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[],"boundaries":[]}',
    change_summary  TEXT DEFAULT '',
    user_id         TEXT DEFAULT '',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_collab_sessions (
    id          TEXT PRIMARY KEY,
    design_id   TEXT NOT NULL,
    user_id     TEXT NOT NULL,
    user_name   TEXT NOT NULL DEFAULT '',
    color       TEXT NOT NULL DEFAULT '#3498db',
    joined_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active   INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS dd_lineage (
    id              TEXT PRIMARY KEY,
    design_id       TEXT NOT NULL,
    source_node_id  TEXT NOT NULL,
    target_node_id  TEXT NOT NULL,
    lineage_type    TEXT DEFAULT 'flow',
    column_name     TEXT DEFAULT '',
    transform_desc  TEXT DEFAULT '',
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS data_nodes (
    id              TEXT PRIMARY KEY,
    design_id       TEXT NOT NULL,
    node_type       TEXT NOT NULL DEFAULT 'table',
    label           TEXT DEFAULT '',
    x               REAL DEFAULT 0,
    y               REAL DEFAULT 0,
    classification  TEXT DEFAULT 'CUI',
    properties_json TEXT DEFAULT '{}',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS data_edges (
    id              TEXT PRIMARY KEY,
    design_id       TEXT NOT NULL,
    source_node_id  TEXT NOT NULL,
    target_node_id  TEXT NOT NULL,
    edge_type       TEXT DEFAULT '',
    label           TEXT DEFAULT '',
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS data_twin_snapshots (
    id              TEXT PRIMARY KEY,
    design_id       TEXT NOT NULL,
    label           TEXT DEFAULT '',
    table_count     INTEGER DEFAULT 0,
    edge_count      INTEGER DEFAULT 0,
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Data Canvas: runbooks & SOPs ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS ddc_runbooks (
    id                  TEXT PRIMARY KEY,
    title               TEXT NOT NULL,
    category            TEXT DEFAULT 'general',
    severity            TEXT DEFAULT 'medium',
    description         TEXT DEFAULT '',
    trigger_condition   TEXT DEFAULT '',
    steps_json          TEXT DEFAULT '[]',
    classification      TEXT DEFAULT 'CUI // SP-CTI',
    status              TEXT DEFAULT 'active',
    linked_design_id    TEXT,
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS ddc_runbook_executions (
    id              TEXT PRIMARY KEY,
    runbook_id      TEXT,
    triggered_by    TEXT DEFAULT '',
    status          TEXT DEFAULT 'in_progress',
    notes           TEXT DEFAULT '',
    started_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    completed_at    TEXT DEFAULT NULL
);
CREATE TABLE IF NOT EXISTS ddc_sops (
    id                  TEXT PRIMARY KEY,
    title               TEXT NOT NULL,
    category            TEXT DEFAULT 'general',
    description         TEXT DEFAULT '',
    purpose             TEXT DEFAULT '',
    scope               TEXT DEFAULT '',
    steps_json          TEXT DEFAULT '[]',
    references_json     TEXT DEFAULT '[]',
    version             TEXT DEFAULT '1.0',
    status              TEXT DEFAULT 'draft',
    classification      TEXT DEFAULT 'CUI // SP-CTI',
    linked_design_id    TEXT,
    owner               TEXT DEFAULT '',
    reviewer            TEXT DEFAULT '',
    approver            TEXT DEFAULT '',
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS ddc_sop_approvals (
    id          TEXT PRIMARY KEY,
    sop_id      TEXT,
    reviewer    TEXT NOT NULL,
    action      TEXT NOT NULL,
    comment     TEXT DEFAULT '',
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Data Canvas: explore / query / quality ────────────────────────────────────
CREATE TABLE IF NOT EXISTS dd_explore_sessions (
    id              TEXT PRIMARY KEY,
    design_id       TEXT,
    user            TEXT DEFAULT '',
    db_conn_json    TEXT DEFAULT '{}',
    status          TEXT DEFAULT 'completed',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_explore_profiles (
    id              TEXT PRIMARY KEY,
    design_id       TEXT,
    session_id      TEXT,
    db_conn_json    TEXT DEFAULT '{}',
    profile_json    TEXT DEFAULT '{}',
    table_count     INTEGER DEFAULT 0,
    anomaly_json    TEXT,
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_anomaly_runs (
    id              TEXT PRIMARY KEY,
    profile_id      TEXT,
    findings_json   TEXT,
    overall_risk    TEXT,
    classification  TEXT,
    created_at      TEXT
);
CREATE TABLE IF NOT EXISTS dd_query_history (
    id              TEXT PRIMARY KEY,
    design_id       TEXT,
    user            TEXT DEFAULT '',
    sql_text        TEXT NOT NULL,
    db_conn_json    TEXT DEFAULT '{}',
    row_count       INTEGER DEFAULT 0,
    exec_ms         INTEGER DEFAULT 0,
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_quality_rules (
    id              TEXT PRIMARY KEY,
    design_id       TEXT,
    name            TEXT NOT NULL,
    table_name      TEXT NOT NULL,
    column_name     TEXT DEFAULT '',
    check_type      TEXT NOT NULL,
    threshold       REAL DEFAULT 90.0,
    params_json     TEXT DEFAULT '{}',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    enabled         INTEGER DEFAULT 1,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_quality_runs (
    id              TEXT PRIMARY KEY,
    rule_id         TEXT,
    db_conn_json    TEXT DEFAULT '{}',
    passed          INTEGER DEFAULT 0,
    actual_value    REAL DEFAULT 0.0,
    threshold       REAL DEFAULT 0.0,
    detail          TEXT DEFAULT '',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dd_freshness_alerts (
    id              TEXT PRIMARY KEY,
    rule_id         TEXT NOT NULL,
    design_id       TEXT,
    db_conn_json    TEXT,
    last_checked    TEXT,
    passed          INTEGER,
    actual_max_value TEXT,
    cutoff_value    TEXT,
    detail          TEXT,
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT
);

-- ── Data Mesh foundation ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dm_domains (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    description     TEXT DEFAULT '',
    owner           TEXT DEFAULT '',
    steward         TEXT DEFAULT '',
    bounded_context TEXT DEFAULT '',
    maturity_level  INTEGER DEFAULT 0,
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    status          TEXT DEFAULT 'active',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_data_products (
    id              TEXT PRIMARY KEY,
    domain_id       TEXT,
    name            TEXT NOT NULL,
    description     TEXT DEFAULT '',
    owner           TEXT DEFAULT '',
    version         TEXT DEFAULT '1.0.0',
    availability_sla REAL DEFAULT 99.9,
    latency_sla_ms  INTEGER DEFAULT 500,
    status          TEXT DEFAULT 'active',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_contracts (
    id              TEXT PRIMARY KEY,
    product_id      TEXT,
    title           TEXT NOT NULL,
    version         TEXT DEFAULT '1.0.0',
    schema_json     TEXT DEFAULT '{}',
    sla_json        TEXT DEFAULT '{}',
    quality_rules_json TEXT DEFAULT '[]',
    status          TEXT DEFAULT 'draft',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_input_ports (
    id              TEXT PRIMARY KEY,
    product_id      TEXT,
    name            TEXT NOT NULL,
    port_type       TEXT DEFAULT 'cdc',
    schema_json     TEXT DEFAULT '{}',
    source_system   TEXT DEFAULT '',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_output_ports (
    id              TEXT PRIMARY KEY,
    product_id      TEXT,
    name            TEXT NOT NULL,
    port_type       TEXT DEFAULT 'api',
    schema_json     TEXT DEFAULT '{}',
    endpoint        TEXT DEFAULT '',
    sla_json        TEXT DEFAULT '{}',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_ports (
    id              TEXT PRIMARY KEY,
    product_id      TEXT,
    name            TEXT NOT NULL,
    port_type       TEXT NOT NULL DEFAULT 'input',
    transport_type  TEXT DEFAULT 'api',
    schema_json     TEXT DEFAULT '{}',
    endpoint        TEXT DEFAULT '',
    source_system   TEXT DEFAULT '',
    sla_json        TEXT DEFAULT '{}',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_domain_maturity (
    id              TEXT PRIMARY KEY,
    domain_id       TEXT,
    maturity_level  INTEGER NOT NULL DEFAULT 0,
    scores_json     TEXT DEFAULT '{}',
    assessed_by     TEXT DEFAULT '',
    notes           TEXT DEFAULT '',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_governance_policies (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    policy_type     TEXT DEFAULT 'opa',
    rules_json      TEXT DEFAULT '[]',
    applies_to      TEXT DEFAULT 'all',
    status          TEXT DEFAULT 'active',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_catalog_entries (
    id              TEXT PRIMARY KEY,
    product_id      TEXT,
    catalog_name    TEXT NOT NULL,
    tags_json       TEXT DEFAULT '[]',
    metadata_json   TEXT DEFAULT '{}',
    lineage_json    TEXT DEFAULT '{}',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_audit (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    domain_id       TEXT,
    product_id      TEXT,
    user            TEXT DEFAULT '',
    action          TEXT NOT NULL,
    detail          TEXT DEFAULT '',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_opa_policies (
    id              TEXT PRIMARY KEY,
    domain_id       TEXT,
    name            TEXT NOT NULL,
    rego_text       TEXT DEFAULT '',
    policy_path     TEXT DEFAULT 'datamesh/allow',
    enabled         INTEGER DEFAULT 1,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_policy_audit_log (
    id              TEXT PRIMARY KEY,
    policy_id       TEXT,
    user            TEXT DEFAULT 'system',
    resource        TEXT DEFAULT '{}',
    decision        INTEGER DEFAULT 0,
    reason          TEXT DEFAULT '',
    method          TEXT DEFAULT 'local',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_csp_sync_log (
    id              TEXT PRIMARY KEY,
    provider        TEXT NOT NULL,
    domain_id       TEXT DEFAULT '',
    product_id      TEXT DEFAULT '',
    operation       TEXT NOT NULL,
    status          TEXT NOT NULL,
    synced_count    INTEGER DEFAULT 0,
    error_detail    TEXT DEFAULT '',
    created_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dm_product_slas (
    id              TEXT PRIMARY KEY,
    product_id      TEXT,
    sla_type        TEXT NOT NULL,
    target_value    REAL NOT NULL,
    unit            TEXT DEFAULT '',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_product_subscriptions (
    id              TEXT PRIMARY KEY,
    product_id      TEXT,
    subscriber_team TEXT NOT NULL,
    purpose         TEXT DEFAULT '',
    approved        INTEGER DEFAULT 0,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_data_contracts (
    id              TEXT PRIMARY KEY,
    domain_id       TEXT DEFAULT '',
    product_id      TEXT DEFAULT '',
    name            TEXT NOT NULL,
    contract_yaml   TEXT DEFAULT '',
    version         TEXT DEFAULT '1.0.0',
    status          TEXT DEFAULT 'draft',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dm_contract_test_runs (
    id              TEXT PRIMARY KEY,
    contract_id     TEXT,
    passed          INTEGER DEFAULT 0,
    error_count     INTEGER DEFAULT 0,
    warnings        INTEGER DEFAULT 0,
    result_json     TEXT DEFAULT '{}',
    method          TEXT DEFAULT 'internal',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Data Canvas: PII scanner ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dd_pii_scans (
    scan_id         TEXT PRIMARY KEY,
    design_id       TEXT NOT NULL DEFAULT '',
    overall_risk    TEXT NOT NULL DEFAULT 'none',
    findings_json   TEXT NOT NULL DEFAULT '[]',
    scanned_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS zig_pillars (
    slug            TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    full_name       TEXT,
    pillar_weight   REAL DEFAULT 0.14,
    icon            TEXT,
    color           TEXT,
    csi_url         TEXT,
    description     TEXT,
    ficam_components TEXT DEFAULT '[]',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS zig_capabilities (
    id              TEXT PRIMARY KEY,
    pillar_slug     TEXT NOT NULL,
    title           TEXT NOT NULL,
    phase           TEXT NOT NULL,
    maturity_level  TEXT NOT NULL,
    description     TEXT,
    nist_controls   TEXT DEFAULT '[]',
    target_fy2027   INTEGER DEFAULT 1,
    implementation_status TEXT DEFAULT 'not_started',
    evidence_note   TEXT,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS zig_activities (
    id              TEXT PRIMARY KEY,
    capability_id   TEXT NOT NULL,
    phase           TEXT NOT NULL,
    title           TEXT NOT NULL,
    description     TEXT,
    nist_control_ref TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS zig_activity_completions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    activity_id     TEXT NOT NULL UNIQUE,
    status          TEXT NOT NULL DEFAULT 'not_started',
    evidence_note   TEXT,
    completed_by    TEXT,
    completed_at    TEXT,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS zig_maturity_scores (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    pillar_slug     TEXT NOT NULL,
    score           REAL NOT NULL DEFAULT 0.0,
    maturity_level  TEXT,
    capability_count INTEGER DEFAULT 0,
    activity_count  INTEGER DEFAULT 0,
    complete_activities INTEGER DEFAULT 0,
    assessment_run_at TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS zig_targets (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    description     TEXT,
    system_type     TEXT DEFAULT 'general',
    classification  TEXT DEFAULT 'CUI',
    status          TEXT DEFAULT 'active',
    pillar_focus    TEXT DEFAULT '',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS slides_decks (
    deck_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title                TEXT NOT NULL,
    deck_type            TEXT NOT NULL DEFAULT 'executive_overview',
    theme                TEXT NOT NULL DEFAULT 'midnight_executive',
    tone                 TEXT DEFAULT 'professional',
    occasion             TEXT,
    target_audience      TEXT,
    citation_style       TEXT DEFAULT 'inline_links',
    output_formats       TEXT DEFAULT '["pptx"]',
    status               TEXT NOT NULL DEFAULT 'pending',
    source_types         TEXT DEFAULT '[]',
    pptx_path            TEXT,
    pdf_path             TEXT,
    html_path            TEXT,
    slide_count          INTEGER DEFAULT 0,
    error_message        TEXT,
    enable_rich_diagrams INTEGER DEFAULT 0,
    audience_mode        TEXT,
    created_at           DATETIME DEFAULT CURRENT_TIMESTAMP,
    completed_at         DATETIME
);
CREATE TABLE IF NOT EXISTS slides_slides (
    slide_id             INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id              INTEGER NOT NULL REFERENCES slides_decks(deck_id) ON DELETE CASCADE,
    position             INTEGER NOT NULL,
    slide_type           TEXT NOT NULL DEFAULT 'content',
    title                TEXT NOT NULL,
    bullets              TEXT DEFAULT '[]',
    speaker_notes        TEXT,
    citations            TEXT DEFAULT '[]',
    image_path           TEXT,
    image_prompt         TEXT,
    mermaid_code         TEXT,
    three_scene_config   TEXT,
    excalidraw_elements  TEXT,
    created_at           DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS slides_audit (
    audit_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id   INTEGER REFERENCES slides_decks(deck_id),
    action    TEXT NOT NULL,
    actor     TEXT DEFAULT 'system',
    details   TEXT,
    ts        DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- ── Procurement Quote vs IGCE Comparison (task-plan-7fe75cb8f440) ──
CREATE TABLE IF NOT EXISTS proc_procurements (
    id              TEXT PRIMARY KEY,
    solicitation    TEXT NOT NULL DEFAULT '',
    title           TEXT NOT NULL DEFAULT '',
    agency          TEXT NOT NULL DEFAULT '',
    contract_type   TEXT NOT NULL DEFAULT 'ffp',
    description     TEXT,
    status          TEXT NOT NULL DEFAULT 'open',
    metadata        TEXT DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    classification  TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS proc_igce_line_items (
    id              TEXT PRIMARY KEY,
    procurement_id  TEXT NOT NULL,
    clin            TEXT NOT NULL DEFAULT '',
    description     TEXT NOT NULL DEFAULT '',
    unit            TEXT NOT NULL DEFAULT 'each',
    quantity        REAL NOT NULL DEFAULT 1.0,
    unit_cost       REAL NOT NULL DEFAULT 0.0,
    extended_cost   REAL NOT NULL DEFAULT 0.0,
    basis           TEXT NOT NULL DEFAULT '',
    notes           TEXT,
    metadata        TEXT DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    classification  TEXT DEFAULT 'CUI',
    UNIQUE (procurement_id, clin)
);
CREATE TABLE IF NOT EXISTS proc_vendor_quotes (
    id              TEXT PRIMARY KEY,
    procurement_id  TEXT NOT NULL,
    vendor_name     TEXT NOT NULL,
    quote_ref       TEXT NOT NULL DEFAULT '',
    clin            TEXT NOT NULL DEFAULT '',
    unit_price      REAL NOT NULL DEFAULT 0.0,
    quantity        REAL,
    total_price     REAL NOT NULL DEFAULT 0.0,
    quote_date      TEXT,
    valid_until     TEXT,
    status          TEXT NOT NULL DEFAULT 'submitted',
    notes           TEXT,
    metadata        TEXT DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    classification  TEXT DEFAULT 'CUI',
    UNIQUE (procurement_id, vendor_name, quote_ref, clin)
);
CREATE INDEX IF NOT EXISTS idx_igce_proc ON proc_igce_line_items(procurement_id);
CREATE INDEX IF NOT EXISTS idx_quote_proc ON proc_vendor_quotes(procurement_id);
CREATE INDEX IF NOT EXISTS idx_quote_vendor ON proc_vendor_quotes(vendor_name);
CREATE INDEX IF NOT EXISTS idx_quote_clin ON proc_vendor_quotes(clin);

-- ── IGCE Estimator (task-plan-ddef9424ab46) ───────────────────────────
-- Pre-bid Independent Government Cost Estimate generator that produces
-- estimates within 10% of vendor actuals, validated against GSA
-- Schedule pricing or market data.
CREATE TABLE IF NOT EXISTS gsa_schedule_rates (
    id                  TEXT PRIMARY KEY,
    labor_category      TEXT NOT NULL,
    bls_soc_code        TEXT,
    sin                 TEXT NOT NULL DEFAULT '',
    schedule_contractor TEXT NOT NULL DEFAULT '',
    hourly_rate         REAL NOT NULL,
    year                INTEGER NOT NULL,
    region              TEXT,
    education_level     TEXT,
    min_years_experience INTEGER,
    source              TEXT NOT NULL DEFAULT 'gsa_schedule',
    created_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gsa_rate_lc ON gsa_schedule_rates(labor_category);
CREATE INDEX IF NOT EXISTS idx_gsa_rate_soc ON gsa_schedule_rates(bls_soc_code);
CREATE INDEX IF NOT EXISTS idx_gsa_rate_year ON gsa_schedule_rates(year);

CREATE TABLE IF NOT EXISTS gsa_market_rates (
    id              TEXT PRIMARY KEY,
    labor_category  TEXT NOT NULL,
    bls_soc_code    TEXT,
    source          TEXT NOT NULL,
    p25_hourly      REAL,
    median_hourly   REAL NOT NULL,
    p75_hourly      REAL,
    sample_size     INTEGER DEFAULT 0,
    year            INTEGER NOT NULL,
    region          TEXT,
    notes           TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_market_rate_lc ON gsa_market_rates(labor_category);
CREATE INDEX IF NOT EXISTS idx_market_rate_source ON gsa_market_rates(source);

CREATE TABLE IF NOT EXISTS igce_estimates (
    id                      TEXT PRIMARY KEY,
    procurement_id          TEXT,
    opportunity_id          TEXT,
    solicitation            TEXT NOT NULL DEFAULT '',
    agency                  TEXT NOT NULL DEFAULT '',
    title                   TEXT NOT NULL DEFAULT '',
    period_of_performance   TEXT,
    estimation_method       TEXT NOT NULL DEFAULT 'deterministic',
    status                  TEXT NOT NULL DEFAULT 'draft',
    total_estimated_cost    REAL NOT NULL DEFAULT 0.0,
    total_low_estimate      REAL NOT NULL DEFAULT 0.0,
    total_high_estimate     REAL NOT NULL DEFAULT 0.0,
    within_10pct_confidence REAL,
    benchmark_source        TEXT,
    benchmark_sample_size   INTEGER DEFAULT 0,
    notes                   TEXT,
    created_by              TEXT,
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_igce_est_proc ON igce_estimates(procurement_id);
CREATE INDEX IF NOT EXISTS idx_igce_est_opp ON igce_estimates(opportunity_id);
CREATE INDEX IF NOT EXISTS idx_igce_est_status ON igce_estimates(status);

CREATE TABLE IF NOT EXISTS igce_estimate_line_items (
    id                      TEXT PRIMARY KEY,
    igce_estimate_id        TEXT NOT NULL,
    clin                    TEXT NOT NULL DEFAULT '',
    description             TEXT NOT NULL,
    unit                    TEXT NOT NULL DEFAULT 'each',
    quantity                REAL NOT NULL DEFAULT 1.0,
    unit_cost_estimate      REAL NOT NULL DEFAULT 0.0,
    unit_cost_low           REAL,
    unit_cost_high          REAL,
    extended_cost           REAL NOT NULL DEFAULT 0.0,
    bls_soc_code            TEXT,
    labor_category          TEXT,
    benchmark_source        TEXT,
    benchmark_rate          REAL,
    benchmark_year          INTEGER,
    benchmark_n             INTEGER DEFAULT 0,
    confidence              REAL,
    rationale               TEXT,
    created_at              TEXT NOT NULL,
    FOREIGN KEY (igce_estimate_id) REFERENCES igce_estimates(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_igce_line_est ON igce_estimate_line_items(igce_estimate_id);

CREATE TABLE IF NOT EXISTS igce_calibration_log (
    id                  TEXT PRIMARY KEY,
    igce_estimate_id    TEXT NOT NULL,
    procurement_id      TEXT,
    clin                TEXT NOT NULL DEFAULT '',
    estimated_unit_cost REAL NOT NULL,
    actual_unit_cost    REAL NOT NULL,
    actual_vendor       TEXT,
    variance_pct        REAL NOT NULL,
    within_10pct        INTEGER NOT NULL,
    benchmark_source    TEXT,
    confidence_predicted REAL,
    captured_at         TEXT NOT NULL,
    FOREIGN KEY (igce_estimate_id) REFERENCES igce_estimates(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_igce_cal_est ON igce_calibration_log(igce_estimate_id);
CREATE INDEX IF NOT EXISTS idx_igce_cal_proc ON igce_calibration_log(procurement_id);

-- SIPA — Software Integrity & Provenance Assessor (sipa-db-03)
-- Mirrors tools/db/init_icdev_db.py; CHECK values from tools/integrity/constants.py.
CREATE TABLE IF NOT EXISTS integrity_assessments (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type     TEXT NOT NULL CHECK(source_type IN ('local', 'git', 'unc', 'uri')),
    source_ref      TEXT NOT NULL,
    mode            TEXT NOT NULL CHECK(mode IN ('provenance_aware', 'provenance_blind', 'auto')),
    project_id      TEXT,
    session_id      TEXT,
    dir_digest      TEXT,
    status          TEXT NOT NULL DEFAULT 'quarantine'
                        CHECK(status IN ('quarantine', 'assessed', 'approved', 'rejected')),
    verdict         TEXT CHECK(verdict IN ('allow', 'review', 'quarantine') OR verdict IS NULL),
    risk_score      REAL DEFAULT 0,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    created_by      TEXT NOT NULL DEFAULT 'system',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS integrity_capabilities (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    assessment_id   INTEGER NOT NULL REFERENCES integrity_assessments(id) ON DELETE CASCADE,
    file_path       TEXT NOT NULL,
    function_name   TEXT,
    capability_type TEXT NOT NULL CHECK(capability_type IN (
                        'network_egress', 'filesystem', 'process_exec', 'dynamic_code',
                        'crypto', 'env_secret', 'serialization', 'obfuscation')),
    evidence        TEXT,
    line_start      INTEGER,
    line_end        INTEGER,
    risk_weight     REAL DEFAULT 0,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS integrity_findings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    assessment_id   INTEGER NOT NULL REFERENCES integrity_assessments(id) ON DELETE CASCADE,
    source_scanner  TEXT NOT NULL CHECK(source_scanner IN (
                        'sast', 'secrets', 'deps', 'formal', 'container', 'semgrep',
                        'capability', 'reconciliation', 'tamper')),
    finding_type    TEXT NOT NULL CHECK(finding_type IN (
                        'dangerous_api', 'secret', 'vuln_dependency', 'unauthorized_capability',
                        'undisclosed_capability', 'tamper_mismatch', 'known_bad_signature')),
    severity        TEXT NOT NULL CHECK(severity IN ('critical', 'high', 'medium', 'low', 'info')),
    file_path       TEXT,
    line            INTEGER,
    detail          TEXT,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS integrity_verdicts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    assessment_id   INTEGER NOT NULL REFERENCES integrity_assessments(id) ON DELETE CASCADE,
    verdict         TEXT NOT NULL CHECK(verdict IN ('allow', 'review', 'quarantine')),
    risk_score      REAL DEFAULT 0,
    rationale       TEXT,
    decided_by      TEXT NOT NULL DEFAULT 'system',
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS integrity_authorizations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    assessment_id   INTEGER NOT NULL REFERENCES integrity_assessments(id) ON DELETE CASCADE,
    capability_id   INTEGER REFERENCES integrity_capabilities(id) ON DELETE CASCADE,
    requirement_id  TEXT,
    claim_ref       TEXT,
    authorized      INTEGER NOT NULL DEFAULT 0,
    reason          TEXT,
    reviewed_by     TEXT,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS centralized_logs (
    id              TEXT PRIMARY KEY,
    ts              TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    component       TEXT NOT NULL,
    level           TEXT NOT NULL DEFAULT 'INFO',
    message         TEXT NOT NULL DEFAULT '',
    trace_id        TEXT,
    session_id      TEXT,
    classification  TEXT NOT NULL DEFAULT 'CUI',
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    extra_json      TEXT
);
CREATE INDEX IF NOT EXISTS idx_centralized_logs_component ON centralized_logs(component);
CREATE INDEX IF NOT EXISTS idx_centralized_logs_ts        ON centralized_logs(ts);
CREATE INDEX IF NOT EXISTS idx_centralized_logs_level     ON centralized_logs(level);
CREATE TABLE IF NOT EXISTS cli_llm_jobs (
    id             TEXT PRIMARY KEY,
    function       TEXT NOT NULL DEFAULT '',
    prompt         TEXT NOT NULL DEFAULT '',
    system_prompt  TEXT DEFAULT '',
    model_id       TEXT,
    backend        TEXT DEFAULT 'auto',
    status         TEXT NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending', 'running', 'done', 'error')),
    result         TEXT,
    error          TEXT,
    context_id     TEXT,
    input_tokens   INTEGER DEFAULT 0,
    output_tokens  INTEGER DEFAULT 0,
    -- cch-obs-04: migration 20260827223358 adds these. MINIMAL_ICDEV_SCHEMA lagging a
    -- migration does not fail loudly here: job_store.complete_job catches the resulting
    -- "no such column" and returns False, so the job simply never reaches `done` and the
    -- caller times out on its soft-wait -- four cli_provider tests failed that way.
    cache_read_input_tokens     INTEGER DEFAULT 0,
    cache_creation_input_tokens INTEGER DEFAULT 0,
    tenant_id      TEXT,
    classification TEXT DEFAULT 'CUI // SP-CTI',
    created_at     TEXT,
    updated_at     TEXT,
    claimed_at     TEXT,
    completed_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_cli_llm_jobs_claim   ON cli_llm_jobs (status, backend, created_at);
CREATE INDEX IF NOT EXISTS idx_cli_llm_jobs_context ON cli_llm_jobs (context_id);

-- rmf-ident-01 — the canonical asset identity (migration 20260902205902).
-- tests/test_asset_identity.py builds its own database from the migration's
-- up.sql rather than from here, deliberately: a fixture transcribed by hand
-- can agree with itself. This entry is for every OTHER test that reaches
-- tools/assets/identity.py incidentally through the ZIG device pillar.
CREATE TABLE IF NOT EXISTS asset_identity (
    asset_id            TEXT PRIMARY KEY,
    tenant_id           TEXT NOT NULL DEFAULT 'default',
    classification      TEXT NOT NULL DEFAULT 'cui',
    classification_method TEXT,
    fabric_key          TEXT NOT NULL,
    hostname            TEXT,
    mgmt_ip             TEXT,
    mac_address         TEXT,
    os_platform         TEXT,
    device_type         TEXT,
    vendor              TEXT,
    model               TEXT,
    zig_device_id       TEXT,
    ni_device_id        TEXT,
    ni_node_id          TEXT,
    zta_project_id      TEXT,
    surface_device_name TEXT,
    enclave_id          TEXT,
    discovery_sources   TEXT NOT NULL DEFAULT '[]',
    corroboration_tier  TEXT NOT NULL DEFAULT 'unconfirmed',
    first_seen          TIMESTAMP,
    last_seen           TIMESTAMP,
    created_at          TIMESTAMP,
    updated_at          TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_asset_identity_fabric_key
    ON asset_identity (tenant_id, fabric_key);

-- rmf-cyc-01 — RMF lifecycle position, widened by migration 20260902233931 with
-- the two clocks (started_at -> submitted_at is ours; submitted_at ->
-- completed_at is the Authorizing Official's). tests/test_rmf_cycle_time.py
-- builds its own database from the migration's own up.py rather than from here,
-- deliberately: a schema transcribed by hand can only ever agree with itself.
-- This entry is for every OTHER test that reaches the ATO dashboard or one of
-- the five artifact producers incidentally.
CREATE TABLE IF NOT EXISTS rmf_workflow_stages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      TEXT NOT NULL,
    stage           TEXT NOT NULL CHECK(stage IN ('categorize', 'select', 'implement', 'assess', 'authorize', 'monitor')),
    status          TEXT NOT NULL DEFAULT 'not_started' CHECK(status IN ('not_started', 'in_progress', 'complete', 'blocked')),
    assigned_to     TEXT,
    completed_at    TEXT,
    notes           TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    classification  VARCHAR(50) DEFAULT 'CUI',
    started_at      TEXT,
    actor           TEXT,
    evidence_ref    TEXT,
    submitted_at    TEXT,
    UNIQUE(project_id, stage)
);

-- ACF — Autonomous Capability Foundry (acf-db) — 6 platform findings tables.
CREATE TABLE IF NOT EXISTS foundry_runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_at          TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    harvested         INTEGER NOT NULL DEFAULT 0,
    concepts_proposed INTEGER NOT NULL DEFAULT 0,
    concepts_approved INTEGER NOT NULL DEFAULT 0,
    tasks_emitted     INTEGER NOT NULL DEFAULT 0,
    status            TEXT    NOT NULL DEFAULT 'running',
    detail            TEXT    DEFAULT '{}',
    tenant_id         TEXT    NOT NULL DEFAULT 'default',
    classification    TEXT    NOT NULL DEFAULT 'CUI',
    created_at        TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS foundry_signals (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id            TEXT    NOT NULL,
    source_engine     TEXT    NOT NULL,
    source_ref        TEXT    NOT NULL,
    theme             TEXT,
    raw_score         REAL    DEFAULT 0.0,
    keywords          TEXT    DEFAULT '[]',
    content_hash      TEXT,
    tenant_id         TEXT    NOT NULL DEFAULT 'default',
    classification    TEXT    NOT NULL DEFAULT 'CUI',
    created_at        TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_foundry_signals_hash ON foundry_signals(content_hash);
CREATE TABLE IF NOT EXISTS foundry_concepts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id              TEXT    NOT NULL,
    name                TEXT    NOT NULL,
    slug                TEXT    NOT NULL UNIQUE,
    problem_statement   TEXT,
    proposed_capability TEXT,
    target_users        TEXT,
    cluster_signal_ids  TEXT    DEFAULT '[]',
    novelty_score       REAL    DEFAULT 0.0,
    market_score        REAL    DEFAULT 0.0,
    fit_score           REAL    DEFAULT 0.0,
    effort_estimate     REAL    DEFAULT 0.0,
    compliance_risk     REAL    DEFAULT 0.0,
    composite_score     REAL    DEFAULT 0.0,
    status              TEXT    NOT NULL DEFAULT 'proposed',
    reject_reason       TEXT,
    tenant_id           TEXT    NOT NULL DEFAULT 'default',
    classification      TEXT    NOT NULL DEFAULT 'CUI',
    created_by          TEXT    NOT NULL DEFAULT 'system',
    created_at          TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS foundry_specs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    concept_id      INTEGER NOT NULL,
    spec_md         TEXT    NOT NULL,
    canvas_contract TEXT    DEFAULT '{}',
    task_count      INTEGER NOT NULL DEFAULT 0,
    tenant_id       TEXT    NOT NULL DEFAULT 'default',
    classification  TEXT    NOT NULL DEFAULT 'CUI',
    created_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS foundry_tasks_emitted (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    concept_id     INTEGER NOT NULL,
    kanban_task_id TEXT    NOT NULL,
    epic           TEXT,
    seq            INTEGER NOT NULL DEFAULT 0,
    tenant_id      TEXT    NOT NULL DEFAULT 'default',
    classification TEXT    NOT NULL DEFAULT 'CUI',
    created_at     TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS foundry_outcomes (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    concept_id     INTEGER NOT NULL,
    outcome        TEXT    NOT NULL,
    metric         REAL,
    detail         TEXT    DEFAULT '{}',
    tenant_id      TEXT    NOT NULL DEFAULT 'default',
    classification TEXT    NOT NULL DEFAULT 'CUI',
    created_at     TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- MCIP DAT — Diplomatic Activity Tracker (issue-18)
CREATE TABLE IF NOT EXISTS mcip_dat_events (
    id              TEXT PRIMARY KEY,
    source_type     TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    sender          TEXT NOT NULL DEFAULT 'unknown',
    recipient       TEXT NOT NULL DEFAULT 'unknown',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    tension_signal  REAL NOT NULL DEFAULT 0.0,
    ingested_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mcip_dat_events_source ON mcip_dat_events(source_type);
CREATE INDEX IF NOT EXISTS idx_mcip_dat_events_at     ON mcip_dat_events(ingested_at);

CREATE TABLE IF NOT EXISTS mcip_dti_scores (
    id              TEXT PRIMARY KEY,
    score           REAL NOT NULL,
    cable_sub       REAL NOT NULL DEFAULT 0.0,
    unsc_sub        REAL NOT NULL DEFAULT 0.0,
    backchannel_sub REAL NOT NULL DEFAULT 0.0,
    event_count     INTEGER NOT NULL DEFAULT 0,
    computed_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mcip_dti_scores_at ON mcip_dti_scores(computed_at);

-- RAG retrieval log — append-only search telemetry (D-RAG-8). The
-- retrieval_mode CHECK is derived from tools/rag/retriever.py::RETRIEVAL_MODES.
CREATE TABLE IF NOT EXISTS rag_retrieval_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query_hash TEXT NOT NULL,
    query_text TEXT DEFAULT '',
    results_count INTEGER NOT NULL DEFAULT 0,
    top_score REAL DEFAULT 0.0,
    retrieval_mode TEXT DEFAULT 'hybrid'
        CHECK(retrieval_mode IN ('vector', 'bm25', 'hybrid', 'rrf_hybrid', 'reranked',
                                 'reflective_reranked', 'reflective_degraded')),
    vector_top_k INTEGER DEFAULT 50,
    final_top_k INTEGER DEFAULT 5,
    rerank_used INTEGER DEFAULT 0,
    source_types_queried TEXT DEFAULT '',
    duration_ms INTEGER DEFAULT 0,
    tenant_id TEXT DEFAULT '',
    project_id TEXT DEFAULT '',
    agent_id TEXT DEFAULT '',
    classification TEXT NOT NULL DEFAULT 'CUI',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- RAG provenance ledger — append-only AIA chain-of-custody (D-AIDP, NIST AU-3)
CREATE TABLE IF NOT EXISTS rag_provenance_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chunk_uuid TEXT NOT NULL,
    parent_doc_uuid TEXT,
    sha256_hash TEXT,
    token_count INTEGER DEFAULT 0,
    classification_label TEXT,
    version_tree_ref TEXT,
    model_id TEXT,
    hyperparams_json TEXT DEFAULT '{}',
    prompt_sha256 TEXT,
    signature TEXT,
    event_type TEXT NOT NULL DEFAULT 'ingest'
        CHECK(event_type IN ('ingest', 'chain_of_custody', 'retrieval')),
    ingest_timestamp TEXT,
    retrieval_log_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_rag_prov_chunk ON rag_provenance_ledger(chunk_uuid);
CREATE INDEX IF NOT EXISTS idx_rag_prov_event_type ON rag_provenance_ledger(event_type);
CREATE INDEX IF NOT EXISTS idx_rag_prov_retrieval_log ON rag_provenance_ledger(retrieval_log_id);

-- SBOM document records (init_icdev_db.py) + the 2026 Minimum Elements columns
-- added by migration 20260808030213_sbom_2026_minimum_elements (sbx-fnd-02).
-- Shape parity with that migration is asserted by
-- tests/test_sbom_2026_schema.py::test_conftest_schema_matches_migrated_schema —
-- if you edit either side, that test tells you the other drifted.
CREATE TABLE IF NOT EXISTS sbom_records (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id          TEXT    NOT NULL,
    version             TEXT    NOT NULL,
    format              TEXT    NOT NULL DEFAULT 'cyclonedx',
    file_path           TEXT    NOT NULL,
    component_count     INTEGER,
    vulnerability_count INTEGER,
    generated_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    sbom_author         TEXT,
    author_signature    TEXT,
    signature_algorithm TEXT,
    data_format_name    TEXT,
    data_format_version TEXT,
    generation_context  TEXT,
    tool_name           TEXT,
    tool_version        TEXT,
    sbom_version        TEXT,
    serial_number       TEXT,
    supersedes_sbom_id  INTEGER REFERENCES sbom_records(id),
    content_digest      TEXT,
    source_revision     TEXT,
    revision_reason     TEXT,
    classification      TEXT    NOT NULL DEFAULT 'CUI',
    tenant_id           TEXT
);
CREATE INDEX IF NOT EXISTS idx_sbom_rec_project    ON sbom_records(project_id);
CREATE INDEX IF NOT EXISTS idx_sbom_rec_serial     ON sbom_records(serial_number);
CREATE INDEX IF NOT EXISTS idx_sbom_rec_supersedes ON sbom_records(supersedes_sbom_id);
CREATE INDEX IF NOT EXISTS idx_sbom_rec_digest     ON sbom_records(content_digest);
CREATE INDEX IF NOT EXISTS idx_sbom_rec_srcrev     ON sbom_records(source_revision);
CREATE INDEX IF NOT EXISTS idx_sbom_rec_tenant     ON sbom_records(tenant_id);

-- SBOM component registry and supply chain risk tables (migration 209),
-- extended by 20260808030213 with the 2026 component-level elements.
CREATE TABLE IF NOT EXISTS sbom_components (
    id                   TEXT    PRIMARY KEY,
    component_name       TEXT    NOT NULL,
    version              TEXT,
    vendor               TEXT,
    component_type       TEXT,
    purl                 TEXT,
    license              TEXT,
    classification       TEXT    NOT NULL DEFAULT 'CUI',
    created_at           TEXT    DEFAULT CURRENT_TIMESTAMP,
    updated_at           TEXT    DEFAULT CURRENT_TIMESTAMP,
    producer             TEXT,
    hash_value           TEXT,
    hash_algorithm       TEXT,
    identifiers_json     TEXT    NOT NULL DEFAULT '{}',
    unknown_fields_json  TEXT    NOT NULL DEFAULT '{}',
    withheld_fields_json TEXT    NOT NULL DEFAULT '{}',
    tenant_id            TEXT
);
CREATE INDEX IF NOT EXISTS idx_sbom_comp_producer ON sbom_components(producer);
CREATE INDEX IF NOT EXISTS idx_sbom_comp_hash     ON sbom_components(hash_value);
CREATE INDEX IF NOT EXISTS idx_sbom_comp_tenant   ON sbom_components(tenant_id);

-- Component Dependency Relationship edges (migration 20260808030213).
CREATE TABLE IF NOT EXISTS sbom_dependencies (
    id                  TEXT    PRIMARY KEY,
    sbom_record_id      INTEGER NOT NULL REFERENCES sbom_records(id),
    parent_component_id TEXT    NOT NULL REFERENCES sbom_components(id),
    child_component_id  TEXT    NOT NULL REFERENCES sbom_components(id),
    relationship_type   TEXT    NOT NULL DEFAULT 'depends_on',
    scope               TEXT,
    classification      TEXT    NOT NULL DEFAULT 'CUI',
    tenant_id           TEXT,
    created_at          TEXT    DEFAULT (datetime('now')),
    UNIQUE (sbom_record_id, parent_component_id, child_component_id, relationship_type)
);
CREATE INDEX IF NOT EXISTS idx_sbom_dep_record ON sbom_dependencies(sbom_record_id);
CREATE INDEX IF NOT EXISTS idx_sbom_dep_parent ON sbom_dependencies(parent_component_id);
CREATE INDEX IF NOT EXISTS idx_sbom_dep_child  ON sbom_dependencies(child_component_id);
CREATE INDEX IF NOT EXISTS idx_sbom_dep_tenant ON sbom_dependencies(tenant_id);

-- Conformance assessments from tools/compliance/sbom_minimum_elements_validator.py
-- (migration 20260808053058, sbx-sig-02). APPEND-ONLY. Also covers SBOMs
-- received from vendors, which is why sbom_record_id and project_id are
-- nullable and document_sha256 is the durable identity.
CREATE TABLE IF NOT EXISTS sbom_conformance_assessments (
    id                   TEXT    PRIMARY KEY,
    sbom_record_id       INTEGER REFERENCES sbom_records(id),
    project_id           TEXT,
    document_path        TEXT,
    document_sha256      TEXT    NOT NULL,
    format_name          TEXT,
    format_version       TEXT,
    component_count      INTEGER NOT NULL DEFAULT 0,
    data_fields_met      INTEGER NOT NULL DEFAULT 0,
    data_fields_partial  INTEGER NOT NULL DEFAULT 0,
    data_fields_gap      INTEGER NOT NULL DEFAULT 0,
    practices_met        INTEGER NOT NULL DEFAULT 0,
    practices_partial    INTEGER NOT NULL DEFAULT 0,
    practices_gap        INTEGER NOT NULL DEFAULT 0,
    weighted_score       REAL    NOT NULL DEFAULT 0.0,
    conformant           INTEGER NOT NULL DEFAULT 0,
    elements_json        TEXT    NOT NULL DEFAULT '[]',
    validator_version    TEXT,
    standard_version     TEXT,
    assessed_at          TEXT    DEFAULT (datetime('now')),
    classification       TEXT    NOT NULL DEFAULT 'CUI',
    tenant_id            TEXT
);
CREATE INDEX IF NOT EXISTS idx_sbom_conf_record  ON sbom_conformance_assessments(sbom_record_id);
CREATE INDEX IF NOT EXISTS idx_sbom_conf_project ON sbom_conformance_assessments(project_id);
CREATE INDEX IF NOT EXISTS idx_sbom_conf_sha     ON sbom_conformance_assessments(document_sha256);
CREATE INDEX IF NOT EXISTS idx_sbom_conf_tenant  ON sbom_conformance_assessments(tenant_id);

CREATE TABLE IF NOT EXISTS supply_chain_vulnerabilities (
    id                TEXT    PRIMARY KEY,
    sbom_id           TEXT    NOT NULL REFERENCES sbom_components(id),
    cve_id            TEXT    NOT NULL,
    cvss_score        REAL    NOT NULL DEFAULT 0.0,
    severity          TEXT,
    affected_versions TEXT,
    fixed_version     TEXT,
    classification    TEXT    NOT NULL DEFAULT 'CUI',
    created_at        TEXT    DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS supply_chain_risk_scores (
    id              TEXT    PRIMARY KEY,
    sbom_id         TEXT    NOT NULL REFERENCES sbom_components(id),
    risk_level      TEXT,
    exploitability  TEXT,
    patch_available INTEGER NOT NULL DEFAULT 0,
    last_assessed   TEXT    NOT NULL,
    classification  TEXT    NOT NULL DEFAULT 'CUI',
    created_at      TEXT    DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS rag_queries (
    id              TEXT    PRIMARY KEY,
    query_text      TEXT    NOT NULL,
    lens            TEXT    DEFAULT 'default',
    status          TEXT    DEFAULT 'pending'
        CHECK(status IN ('pending', 'running', 'done', 'failed')),
    agent_id        TEXT,
    tenant_id       TEXT    DEFAULT '',
    classification  TEXT    DEFAULT 'CUI',
    created_at      TEXT    DEFAULT CURRENT_TIMESTAMP,
    completed_at    TEXT
);
CREATE TABLE IF NOT EXISTS rag_citations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    query_id        TEXT    NOT NULL REFERENCES rag_queries(id),
    source_doc      TEXT    NOT NULL,
    citation_text   TEXT,
    confidence      REAL    DEFAULT 0.0,
    tenant_id       TEXT    DEFAULT '',
    classification  TEXT    DEFAULT 'CUI',
    created_at      TEXT    DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS showcase_apps (
    id          TEXT    PRIMARY KEY,
    name        TEXT    NOT NULL,
    category    TEXT    NOT NULL DEFAULT '',
    description TEXT    NOT NULL DEFAULT '',
    status      TEXT    NOT NULL DEFAULT 'draft',
    slug        TEXT,
    metadata    TEXT    NOT NULL DEFAULT '{}',
    created_at  TEXT    DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT    DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sso_providers (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    protocol TEXT NOT NULL CHECK(protocol IN ('saml','oidc')),
    entity_id TEXT,
    metadata_url TEXT,
    client_id TEXT,
    client_secret_enc TEXT,
    attr_mapping TEXT,
    claims_mapping TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_sso_providers_tenant ON sso_providers(tenant_id);
CREATE TABLE IF NOT EXISTS sso_sessions (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    user_id TEXT,
    name_id TEXT,
    session_index TEXT,
    id_token TEXT,
    access_token_enc TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_sso_sessions_tenant ON sso_sessions(tenant_id);
CREATE INDEX IF NOT EXISTS idx_sso_sessions_provider ON sso_sessions(provider_id);
CREATE TABLE IF NOT EXISTS evidence_items (
    id              TEXT PRIMARY KEY,
    control_id      TEXT NOT NULL,
    framework       TEXT NOT NULL DEFAULT 'soc2',
    tenant_id       TEXT NOT NULL,
    evidence_type   TEXT CHECK(evidence_type IN ('log','config','test_result','screenshot','policy')),
    source_table    TEXT,
    source_row_id   TEXT,
    summary         TEXT,
    collected_at    TEXT NOT NULL DEFAULT (datetime('now')),
    collector       TEXT NOT NULL DEFAULT 'auto',
    classification  TEXT NOT NULL DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_evidence_items_control ON evidence_items(tenant_id, control_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_evidence_items_source
    ON evidence_items(source_table, source_row_id, control_id)
    WHERE source_table IS NOT NULL AND source_row_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS data_residency_zones (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    region      TEXT NOT NULL,
    pg_dsn_env  TEXT NOT NULL,
    description TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS tenant_zone_assignments (
    tenant_id   TEXT PRIMARY KEY,
    zone_id     TEXT NOT NULL REFERENCES data_residency_zones(id),
    assigned_at TEXT NOT NULL DEFAULT (datetime('now')),
    assigned_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_tenant_zone_assignments_zone
    ON tenant_zone_assignments(zone_id);
CREATE TABLE IF NOT EXISTS erasure_audit (
    id              TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL,
    requested_by    TEXT NOT NULL,
    scope           TEXT NOT NULL DEFAULT 'pii',
    tables_affected TEXT,
    completed_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_keys (
    id           TEXT PRIMARY KEY,
    tenant_id    TEXT NOT NULL,
    name         TEXT NOT NULL,
    key_prefix   TEXT NOT NULL,
    key_hash     TEXT NOT NULL UNIQUE,
    scopes       TEXT NOT NULL DEFAULT 'read',
    last_used_at TEXT,
    expires_at   TEXT,
    revoked_at   TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_api_keys_tenant ON api_keys(tenant_id);
CREATE INDEX IF NOT EXISTS idx_api_keys_hash   ON api_keys(key_hash);

CREATE TABLE IF NOT EXISTS idr_sessions (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    domain          TEXT NOT NULL DEFAULT 'network',
    doc_type        TEXT NOT NULL DEFAULT 'runbook',
    template_id     TEXT,
    stage           INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'setup',
    dic_collection_id TEXT,
    ace_instance_id TEXT,
    topology_id     TEXT,
    wg_result_id    TEXT,
    conflicts_resolved INTEGER DEFAULT 0,
    created_by      TEXT,
    tenant_id       TEXT,
    classification  TEXT DEFAULT 'CUI',
    suggested_classification TEXT,
    suggested_classification_confidence REAL,
    prior_docs_context TEXT,
    last_source_hash TEXT,
    source_hash_checked_at TEXT,
    final_doc_text  TEXT,
    dic_doc_id      TEXT,
    source_dic_doc_id TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS idr_uploads (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    filename        TEXT NOT NULL,
    upload_type     TEXT NOT NULL DEFAULT 'doc',
    file_path       TEXT,
    file_hash       TEXT,
    dic_doc_id      TEXT,
    extracted_from_doc_id TEXT,
    status          TEXT NOT NULL DEFAULT 'pending',
    error_msg       TEXT,
    tenant_id       TEXT,
    uploaded_at     TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS idr_analyses (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    upload_id       TEXT NOT NULL,
    analysis_type   TEXT NOT NULL,
    result_ref_id   TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'done',
    error_msg       TEXT,
    tenant_id       TEXT,
    result_json     TEXT,
    confidence_score REAL,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS idr_conflicts (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    node_label      TEXT NOT NULL,
    conflict_type   TEXT NOT NULL,
    source_a        TEXT NOT NULL,
    source_a_value  TEXT,
    source_b        TEXT NOT NULL,
    source_b_value  TEXT,
    resolved_by     TEXT,
    resolution      TEXT,
    resolution_notes TEXT,
    resolved_at     TEXT,
    tenant_id       TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS idr_artifacts (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    dic_doc_id      TEXT,
    dic_version_id  TEXT,
    format          TEXT NOT NULL,
    file_path       TEXT,
    wg_result_id    TEXT,
    published_at    TEXT,
    tenant_id       TEXT,
    flagged_sections TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS idr_publish_audit (
    id          TEXT PRIMARY KEY,
    session_id  TEXT NOT NULL,
    gate        TEXT NOT NULL,
    reviewer    TEXT,
    findings    TEXT,
    tenant_id   TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- PNA: Predictive Network Analytics (migration 222)
CREATE TABLE IF NOT EXISTS nc_eol_predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_name TEXT NOT NULL,
    vendor TEXT, model TEXT, os_version TEXT,
    eos_date TEXT, eol_date TEXT, days_remaining INTEGER,
    has_active_cves INTEGER NOT NULL DEFAULT 0,
    active_cve_count INTEGER NOT NULL DEFAULT 0,
    risk_score REAL NOT NULL DEFAULT 0.0,
    risk_tier TEXT NOT NULL DEFAULT 'medium',
    nqe_source TEXT NOT NULL DEFAULT 'local_mapping',
    model_version TEXT NOT NULL DEFAULT '1.0',
    predicted_at TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS nc_bgp_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_key TEXT NOT NULL,
    device_name TEXT NOT NULL,
    peer_ip TEXT NOT NULL,
    peer_asn INTEGER,
    event_type TEXT NOT NULL DEFAULT 'flap',
    event_at TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS nc_bgp_predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_key TEXT NOT NULL,
    device_name TEXT NOT NULL,
    peer_ip TEXT NOT NULL,
    peer_asn INTEGER,
    stability_score REAL NOT NULL DEFAULT 1.0,
    flap_count_24h INTEGER NOT NULL DEFAULT 0,
    flap_count_7d INTEGER NOT NULL DEFAULT 0,
    flap_risk TEXT NOT NULL DEFAULT 'low',
    route_count INTEGER,
    session_state TEXT,
    predicted_outage_hrs REAL,
    confidence REAL NOT NULL DEFAULT 0.4,
    model_version TEXT NOT NULL DEFAULT '1.0',
    predicted_at TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS nc_compliance_drift (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_name TEXT NOT NULL,
    framework TEXT NOT NULL DEFAULT 'DISA_STIG',
    last_compliant_score REAL,
    current_score REAL NOT NULL DEFAULT 0.0,
    drift_delta REAL NOT NULL DEFAULT 0.0,
    drift_rate_per_day REAL,
    failing_controls INTEGER NOT NULL DEFAULT 0,
    critical_controls_failing INTEGER NOT NULL DEFAULT 0,
    predicted_fail_date TEXT,
    days_to_failure INTEGER,
    risk_score REAL NOT NULL DEFAULT 0.0,
    risk_tier TEXT NOT NULL DEFAULT 'medium',
    assessed_at TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS nc_capacity_predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_name TEXT NOT NULL,
    interface_name TEXT NOT NULL,
    interface_id TEXT,
    current_util_pct REAL NOT NULL DEFAULT 0.0,
    peak_util_pct REAL,
    avg_util_pct_7d REAL,
    trend_slope REAL NOT NULL DEFAULT 0.0,
    days_to_saturation INTEGER,
    saturation_date TEXT,
    confidence REAL NOT NULL DEFAULT 0.4,
    risk_score REAL NOT NULL DEFAULT 0.0,
    risk_tier TEXT NOT NULL DEFAULT 'low',
    nqe_source TEXT NOT NULL DEFAULT 'local_mapping',
    model_version TEXT NOT NULL DEFAULT '1.0',
    predicted_at TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS nc_change_risk (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    change_request_id TEXT NOT NULL DEFAULT 'auto',
    device_name TEXT NOT NULL,
    action_type TEXT,
    failure_probability REAL NOT NULL DEFAULT 0.0,
    blast_radius_size INTEGER NOT NULL DEFAULT 0,
    concurrent_change_count INTEGER NOT NULL DEFAULT 0,
    maintenance_window_compliant INTEGER NOT NULL DEFAULT 1,
    device_criticality INTEGER NOT NULL DEFAULT 3,
    risk_factors_json TEXT,
    risk_tier TEXT NOT NULL DEFAULT 'low',
    simulation_verdict TEXT,
    model_version TEXT NOT NULL DEFAULT '1.0',
    predicted_at TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS nc_supply_chain_risk (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vendor TEXT NOT NULL,
    device_count INTEGER NOT NULL DEFAULT 0,
    model_count INTEGER NOT NULL DEFAULT 0,
    cve_count INTEGER NOT NULL DEFAULT 0,
    kev_count INTEGER NOT NULL DEFAULT 0,
    critical_cve_count INTEGER NOT NULL DEFAULT 0,
    high_cve_count INTEGER NOT NULL DEFAULT 0,
    risk_score REAL NOT NULL DEFAULT 0.0,
    vendor_risk_rating TEXT NOT NULL DEFAULT 'low',
    top_cves_json TEXT,
    nqe_device_sample_json TEXT,
    model_version TEXT NOT NULL DEFAULT '1.0',
    assessed_at TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS studio_forms (
    form_id     TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT,
    schema_json TEXT NOT NULL,
    created_by  TEXT,
    created_at  TEXT DEFAULT (datetime('now')),
    updated_at  TEXT DEFAULT (datetime('now')),
    version     INTEGER DEFAULT 1,
    status      TEXT DEFAULT 'draft'
);
CREATE TABLE IF NOT EXISTS studio_form_submissions (
    submission_id TEXT PRIMARY KEY,
    form_id       TEXT NOT NULL REFERENCES studio_forms(form_id),
    data_json     TEXT NOT NULL,
    submitted_by  TEXT,
    submitted_at  TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS wfc_branding (
    id               TEXT PRIMARY KEY,
    entity_type      TEXT NOT NULL,
    entity_id        TEXT NOT NULL,
    org_name         TEXT,
    logo_data        TEXT,
    primary_color    TEXT DEFAULT '#1a365d',
    secondary_color  TEXT DEFAULT '#c8a951',
    header_html      TEXT,
    footer_html      TEXT,
    show_classification INTEGER DEFAULT 1,
    created_at       TEXT DEFAULT (datetime('now')),
    updated_at       TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS wfc_workflow_form_nodes (
    id                   TEXT PRIMARY KEY,
    workflow_id          TEXT NOT NULL,
    node_key             TEXT NOT NULL,
    form_id              TEXT NOT NULL,
    node_label           TEXT,
    required_before_next INTEGER DEFAULT 1,
    created_at           TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS forecast_jobs (
    id             TEXT PRIMARY KEY,
    source         TEXT NOT NULL DEFAULT 'manual',
    context        TEXT DEFAULT '',
    input_rows     INTEGER NOT NULL,
    input_summary  TEXT DEFAULT '{}',
    status         TEXT NOT NULL DEFAULT 'pending',
    prediction     TEXT DEFAULT '{}',
    model_id       TEXT DEFAULT 'timesfm-2.5-200m',
    error_message  TEXT DEFAULT '',
    created_at     TEXT DEFAULT (datetime('now')),
    updated_at     TEXT DEFAULT (datetime('now')),
    completed_at   TEXT,
    classification TEXT DEFAULT 'CUI',
    tenant_id      TEXT
);
CREATE TABLE IF NOT EXISTS forecast_audit (
    id             TEXT PRIMARY KEY,
    job_id         TEXT NOT NULL REFERENCES forecast_jobs(id) ON DELETE CASCADE,
    event_type     TEXT NOT NULL,
    actor          TEXT DEFAULT 'system',
    details        TEXT DEFAULT '{}',
    created_at     TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS bi_dashboards (
    id              TEXT    PRIMARY KEY,
    title           TEXT    NOT NULL,
    owner_id        TEXT    DEFAULT '',
    tiles_json      TEXT    DEFAULT '[]',
    created_at      TEXT    DEFAULT (datetime('now')),
    updated_at      TEXT    DEFAULT (datetime('now')),
    tenant_id       TEXT    DEFAULT 'default',
    classification  TEXT    DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS bi_data_sources (
    id               TEXT    PRIMARY KEY,
    name             TEXT    NOT NULL,
    source_type      TEXT    DEFAULT 'upload',
    columns_json     TEXT    DEFAULT '[]',
    dimensions_json  TEXT    DEFAULT '[]',
    measures_json    TEXT    DEFAULT '[]',
    rows_json        TEXT    DEFAULT '[]',
    row_count        INTEGER DEFAULT 0,
    created_at       TEXT    DEFAULT (datetime('now')),
    tenant_id        TEXT    DEFAULT 'default',
    classification   TEXT    DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS bi_generation_log (
    id              TEXT    PRIMARY KEY,
    dashboard_id    TEXT    DEFAULT '',
    prompt          TEXT    NOT NULL,
    structure_json  TEXT    DEFAULT '{}',
    method          TEXT    DEFAULT 'heuristic',
    accepted        INTEGER DEFAULT 1,
    created_at      TEXT    DEFAULT (datetime('now')),
    tenant_id       TEXT    DEFAULT 'default',
    classification  TEXT    DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS aggregation_events (
    id                      TEXT PRIMARY KEY,
    occurred_at             TEXT NOT NULL DEFAULT (datetime('now')),
    user_id                 TEXT,
    tenant_id               TEXT,
    surface                 TEXT,
    rule_name               TEXT,
    derived_classification  TEXT NOT NULL,
    surface_ceiling         TEXT,
    action                  TEXT NOT NULL DEFAULT 'derive' CHECK (action IN ('derive', 'warn', 'block')),
    element_summary         TEXT,
    classification          TEXT NOT NULL DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS document_aggregation_findings (
    id                      TEXT PRIMARY KEY,
    surface                 TEXT NOT NULL,
    document_id             TEXT NOT NULL,
    rule_id                 TEXT NOT NULL,
    derived_classification  TEXT NOT NULL,
    matched_elements        TEXT,
    content_signature       TEXT NOT NULL,
    resolution              TEXT CHECK (resolution IN ('override')),
    resolved_by             TEXT,
    resolved_at             TEXT,
    resolution_comment      TEXT,
    created_at              TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS docmod_scan_runs (
    run_id          TEXT PRIMARY KEY,
    scope_type      TEXT NOT NULL DEFAULT 'all'
                        CHECK (scope_type IN ('all','collection','doc')),
    scope_id        TEXT,
    pack_ids        TEXT DEFAULT '[]',
    evidence_hash   TEXT,
    docs_scanned    INTEGER NOT NULL DEFAULT 0,
    findings_new    INTEGER NOT NULL DEFAULT 0,
    findings_resolved INTEGER NOT NULL DEFAULT 0,
    started_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    finished_at     TIMESTAMP,
    triggered_by    TEXT NOT NULL DEFAULT 'manual'
                        CHECK (triggered_by IN ('manual','reflex','daemon','api')),
    tenant_id       TEXT,
    classification  TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS docmod_findings (
    finding_id      TEXT PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES docmod_scan_runs(run_id),
    doc_id          TEXT NOT NULL,
    version_id      TEXT,
    chunk_link_id   TEXT,
    section_heading TEXT,
    page            INTEGER,
    pack_id         TEXT NOT NULL,
    entity_label    TEXT NOT NULL,
    entity_type     TEXT NOT NULL,
    finding_type    TEXT NOT NULL,
    currency_verdict TEXT NOT NULL DEFAULT 'unknown'
                        CHECK (currency_verdict IN ('current','deprecated','eol','retired','divergent','unknown')),
    severity        TEXT NOT NULL DEFAULT 'medium'
                        CHECK (severity IN ('critical','high','medium','low','info')),
    rationale       TEXT,
    evidence_json   TEXT DEFAULT '[]',
    recommended_replacement TEXT,
    replacement_evidence_json TEXT DEFAULT '[]',
    confidence      REAL NOT NULL DEFAULT 0.0,
    state           TEXT NOT NULL DEFAULT 'open'
                        CHECK (state IN ('open','redline_drafted','accepted','rejected','resolved','superseded','stale')),
    redline_suggestion_id TEXT,
    prediction_id   TEXT,
    dedupe_key      TEXT NOT NULL,
    supersedes_id   TEXT REFERENCES docmod_findings(finding_id),
    tenant_id       TEXT,
    classification  TEXT DEFAULT 'CUI',
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    anchor_start    INTEGER,
    anchor_end      INTEGER,
    anchor_text     TEXT
);
CREATE INDEX IF NOT EXISTS idx_docmod_findings_doc    ON docmod_findings(doc_id, state);
CREATE INDEX IF NOT EXISTS idx_docmod_findings_dedupe ON docmod_findings(dedupe_key);
CREATE TABLE IF NOT EXISTS docmod_eol_products (
    id              TEXT PRIMARY KEY,
    product         TEXT NOT NULL,
    cycle           TEXT NOT NULL,
    eol_date        TEXT,
    eos_date        TEXT,
    latest_version  TEXT,
    lts             INTEGER NOT NULL DEFAULT 0,
    source          TEXT NOT NULL DEFAULT 'endoflife.date'
                        CHECK (source IN ('endoflife.date','seed','manual')),
    synced_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    tenant_id       TEXT,
    classification  TEXT DEFAULT 'CUI',
    UNIQUE (product, cycle)
);
CREATE TABLE IF NOT EXISTS docmod_nist_pubs (
    id              TEXT PRIMARY KEY,
    pub_id          TEXT NOT NULL,
    latest_revision TEXT,
    revision_num    INTEGER,
    title           TEXT,
    url             TEXT,
    published_date  TEXT,
    source          TEXT NOT NULL DEFAULT 'nist.gov'
                        CHECK (source IN ('nist.gov','seed','manual')),
    synced_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    tenant_id       TEXT,
    classification  TEXT DEFAULT 'CUI',
    UNIQUE (pub_id)
);
CREATE TABLE IF NOT EXISTS docmod_defacto_standards (
    id              TEXT PRIMARY KEY,
    domain          TEXT NOT NULL,
    category        TEXT NOT NULL,
    vendor          TEXT,
    product         TEXT NOT NULL,
    version         TEXT,
    deploy_count    INTEGER NOT NULL DEFAULT 0,
    weighted_score  REAL NOT NULL DEFAULT 0.0,
    share_pct       REAL NOT NULL DEFAULT 0.0,
    computed_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    source_feed     TEXT DEFAULT '',
    evidence_kind   TEXT DEFAULT '',
    tenant_id       TEXT,
    classification  TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS entity_currency (
    record_id       TEXT PRIMARY KEY,
    entity_type     TEXT NOT NULL,
    namespace       TEXT NOT NULL DEFAULT '',
    entity_key      TEXT NOT NULL,
    entity_label    TEXT,
    entity_version  TEXT NOT NULL DEFAULT '',
    verdict         TEXT NOT NULL,
    superseded_by   TEXT,
    source          TEXT NOT NULL,
    source_kind     TEXT NOT NULL DEFAULT 'derived',
    as_of           TEXT NOT NULL,
    observed_at     TEXT NOT NULL,
    confidence      REAL NOT NULL DEFAULT 0.0,
    eol_date        TEXT,
    eos_date        TEXT,
    provenance_table TEXT,
    provenance_id    TEXT,
    provenance_json  TEXT NOT NULL DEFAULT '{}',
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI'
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_entity_currency_identity
    ON entity_currency (source, entity_type, namespace, entity_key, entity_version);
CREATE TABLE IF NOT EXISTS dic_author_assertions (
    assertion_id    TEXT PRIMARY KEY,
    doc_id          TEXT NOT NULL,
    version_id      TEXT,
    entity_type     TEXT NOT NULL,
    namespace       TEXT NOT NULL DEFAULT '',
    entity_key      TEXT NOT NULL,
    entity_label    TEXT NOT NULL,
    entity_version  TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL,
    superseded_by   TEXT,
    eol_date        TEXT,
    eos_date        TEXT,
    as_of           TEXT NOT NULL,
    as_of_basis     TEXT NOT NULL,
    asserted_by     TEXT,
    note            TEXT,
    created_at      TEXT NOT NULL,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI'
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_dic_author_assertions_identity
    ON dic_author_assertions (doc_id, entity_type, namespace, entity_key, entity_version);
CREATE TABLE IF NOT EXISTS dic_sme_assertions (
    assertion_id    TEXT PRIMARY KEY,
    ann_id          TEXT NOT NULL,
    doc_id          TEXT NOT NULL DEFAULT '',
    section_id      TEXT NOT NULL DEFAULT '',
    comment         TEXT NOT NULL,
    selected_text   TEXT NOT NULL DEFAULT '',
    category        TEXT NOT NULL DEFAULT '',
    entity_type     TEXT NOT NULL,
    namespace       TEXT NOT NULL DEFAULT '',
    entity_key      TEXT NOT NULL,
    entity_label    TEXT NOT NULL,
    entity_version  TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL,
    superseded_by   TEXT,
    eol_date        TEXT,
    eos_date        TEXT,
    as_of           TEXT NOT NULL,
    as_of_basis     TEXT NOT NULL,
    asserted_by     TEXT NOT NULL,
    promoted_by     TEXT NOT NULL,
    promoted_at     TEXT NOT NULL,
    note            TEXT,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI'
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_dic_sme_assertions_comment
    ON dic_sme_assertions (ann_id);
CREATE TABLE IF NOT EXISTS docmod_doc_scan_state (
    doc_id             TEXT PRIMARY KEY,
    last_version_id    TEXT,
    last_evidence_hash TEXT,
    last_scanned_at    TIMESTAMP,
    open_findings      INTEGER NOT NULL DEFAULT 0,
    tenant_id          TEXT,
    classification     TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS docmod_catalog_entries (
    entry_id        TEXT PRIMARY KEY,
    domain          TEXT NOT NULL,
    category        TEXT NOT NULL,
    vendor          TEXT,
    product         TEXT NOT NULL,
    model_family    TEXT,
    version         TEXT,
    status          TEXT NOT NULL DEFAULT 'approved'
                        CHECK (status IN ('approved','deprecated','retired')),
    eol_date        TEXT,
    eos_date        TEXT,
    replacement_entry_id TEXT REFERENCES docmod_catalog_entries(entry_id),
    metadata_json   TEXT DEFAULT '{}',
    tags_json       TEXT DEFAULT '[]',
    source          TEXT NOT NULL DEFAULT 'manual'
                        CHECK (source IN ('manual','imported','promoted_from_defacto')),
    is_builtin      INTEGER NOT NULL DEFAULT 0,
    created_by      TEXT,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    tenant_id       TEXT,
    classification  TEXT DEFAULT 'CUI',
    UNIQUE (domain, category, vendor, product, version)
);
CREATE TABLE IF NOT EXISTS docmod_catalog_audit (
    id              TEXT PRIMARY KEY,
    entry_id        TEXT NOT NULL,
    event_type      TEXT NOT NULL,
    actor           TEXT NOT NULL DEFAULT 'system',
    details         TEXT DEFAULT '{}',
    recorded_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    tenant_id       TEXT,
    classification  TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS dic_claims (
    claim_id        TEXT PRIMARY KEY,
    doc_id          TEXT NOT NULL,
    version_id      TEXT NOT NULL,
    section         TEXT,
    chunk_link_id   TEXT,
    page            INTEGER,
    claim_text      TEXT NOT NULL,
    anchor_start    INTEGER NOT NULL,
    anchor_end      INTEGER NOT NULL,
    subject_label   TEXT NOT NULL,
    subject_type    TEXT,
    predicate       TEXT NOT NULL,
    object_label    TEXT,
    object_type     TEXT,
    pack_domain     TEXT,
    linked_evidence_ids TEXT,
    status          TEXT NOT NULL DEFAULT 'pending_review'
                    CHECK (status IN ('pending_review','active','invalidated','superseded')),
    supersedes_id   TEXT,
    dedupe_key      TEXT,
    prov_model      TEXT,
    prov_prompt_version TEXT,
    extracted_at    TEXT NOT NULL,
    confidence      REAL DEFAULT 1.0,
    tenant_id       TEXT DEFAULT 'default',
    classification  TEXT DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_dic_claims_tenant   ON dic_claims(tenant_id);
CREATE INDEX IF NOT EXISTS idx_dic_claims_doc      ON dic_claims(doc_id, version_id);
CREATE INDEX IF NOT EXISTS idx_dic_claims_subject  ON dic_claims(subject_label);
CREATE INDEX IF NOT EXISTS idx_dic_claims_dedupe   ON dic_claims(dedupe_key);
CREATE TABLE IF NOT EXISTS cortex_sessions (
    id              TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    user_id         TEXT,
    domain          TEXT,
    air_gap         INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'active',
    metadata_json   TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_cortex_sessions_tenant ON cortex_sessions(tenant_id);
CREATE TABLE IF NOT EXISTS cortex_audit (
    id              TEXT PRIMARY KEY,
    session_id      TEXT,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    function        TEXT NOT NULL DEFAULT 'cortex',
    agent_id        TEXT,
    user_id         TEXT,
    gates_json      TEXT,
    outcome         TEXT NOT NULL DEFAULT 'pass'
        CHECK (outcome IN ('pass', 'warn', 'fail', 'blocked')),
    blocked         INTEGER NOT NULL DEFAULT 0,
    provenance_id   TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    -- icx-cnf-06 hash chain (migration 20261114175314, tools/cortex/db/audit_chain.py)
    chain_seq       INTEGER,
    prev_hash       TEXT,
    row_hash        TEXT
);
CREATE INDEX IF NOT EXISTS idx_cortex_audit_session ON cortex_audit(session_id);
CREATE INDEX IF NOT EXISTS idx_cortex_audit_tenant ON cortex_audit(tenant_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_cortex_audit_chain_seq ON cortex_audit(chain_seq);
-- Where the chain starts; the first write records it (audit_chain.next_link).
CREATE TABLE IF NOT EXISTS cortex_audit_chain_genesis (
    id              TEXT PRIMARY KEY,
    genesis_hash    TEXT NOT NULL,
    prior_rows      INTEGER NOT NULL,
    prior_digest    TEXT NOT NULL,
    hash_algorithm  TEXT NOT NULL DEFAULT 'sha256',
    note            TEXT,
    created_at      TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS cortex_audit_no_update BEFORE UPDATE ON cortex_audit
    BEGIN SELECT RAISE(ABORT, 'cortex_audit is append-only (NIST AU-9)'); END;
CREATE TRIGGER IF NOT EXISTS cortex_audit_no_delete BEFORE DELETE ON cortex_audit
    BEGIN SELECT RAISE(ABORT, 'cortex_audit is append-only (NIST AU-9)'); END;
CREATE TRIGGER IF NOT EXISTS cortex_audit_chain_genesis_no_update
    BEFORE UPDATE ON cortex_audit_chain_genesis
    BEGIN SELECT RAISE(ABORT, 'cortex_audit_chain_genesis is append-only (NIST AU-9)'); END;
CREATE TRIGGER IF NOT EXISTS cortex_audit_chain_genesis_no_delete
    BEFORE DELETE ON cortex_audit_chain_genesis
    BEGIN SELECT RAISE(ABORT, 'cortex_audit_chain_genesis is append-only (NIST AU-9)'); END;

-- Cortex service keys (migration 265) — external-caller auth for the Cortex
-- REST/MCP surface. No classification column on purpose (verified pre-RLS).
CREATE TABLE IF NOT EXISTS cortex_service_keys (
    id                       TEXT PRIMARY KEY,
    label                    TEXT NOT NULL,
    key_hash                 TEXT NOT NULL UNIQUE,
    key_prefix               TEXT,
    tenant_id                TEXT NOT NULL DEFAULT 'default',
    classification_ceiling   TEXT NOT NULL DEFAULT 'CUI',
    scopes                   TEXT,
    status                   TEXT NOT NULL DEFAULT 'active',
    created_by               TEXT,
    created_at               TEXT DEFAULT CURRENT_TIMESTAMP,
    last_used_at             TEXT,
    revoked_at               TEXT,
    revoked_by               TEXT
);
CREATE INDEX IF NOT EXISTS idx_cortex_service_keys_tenant ON cortex_service_keys(tenant_id);
CREATE INDEX IF NOT EXISTS idx_cortex_service_keys_status ON cortex_service_keys(status);

-- Cortex canvas (chat) tables — distinct from the governance cortex_sessions/cortex_audit.
CREATE TABLE IF NOT EXISTS cortex_chat_sessions (
    session_id      TEXT PRIMARY KEY,
    user_id         TEXT DEFAULT '',
    mode            TEXT DEFAULT 'ask',
    domain          TEXT DEFAULT 'general',
    title           TEXT DEFAULT '',
    status          TEXT DEFAULT 'active',
    classification  TEXT DEFAULT 'CUI',
    tenant_id       TEXT DEFAULT 'default',
    created_at      TEXT DEFAULT (datetime('now')),
    updated_at      TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS cortex_messages (
    message_id      TEXT PRIMARY KEY,
    session_id      TEXT DEFAULT '',
    turn_number     INTEGER DEFAULT 0,
    role            TEXT DEFAULT 'user',
    content         TEXT DEFAULT '',
    facade          TEXT DEFAULT '',
    grounded        INTEGER DEFAULT 0,
    confidence      TEXT DEFAULT '',
    citations       TEXT DEFAULT '',
    governance      TEXT DEFAULT '',
    classification  TEXT DEFAULT 'CUI',
    tenant_id       TEXT DEFAULT 'default',
    created_at      TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS cortex_search_history (
    query_id        TEXT PRIMARY KEY,
    session_id      TEXT DEFAULT '',
    user_id         TEXT DEFAULT '',
    mode            TEXT DEFAULT 'search',
    domain          TEXT DEFAULT 'general',
    query_text      TEXT DEFAULT '',
    strategy        TEXT DEFAULT '',
    result_count    INTEGER DEFAULT 0,
    grounded        INTEGER DEFAULT 0,
    classification  TEXT DEFAULT 'CUI',
    tenant_id       TEXT DEFAULT 'default',
    created_at      TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ace_step_audit_log (
    id          TEXT    PRIMARY KEY,
    step_id     TEXT    NOT NULL,
    tool        TEXT    NOT NULL,
    trust_tier  TEXT    NOT NULL,
    success     INTEGER NOT NULL,
    skipped     INTEGER NOT NULL DEFAULT 0,
    error       TEXT,
    duration_ms REAL,
    created_at  TEXT    NOT NULL
);
-- icx-ace-01: the ACE auto-dispatch grants log, append-only (mirrors
-- tools/ace/db/init_db.py and migration 20261115114944).
CREATE TABLE IF NOT EXISTS ace_dispatch_grants (
    event_id        TEXT PRIMARY KEY,
    grant_id        TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('granted', 'revoked', 'suspended',
                                                  'expired', 'stop_all', 'resume_all')),
    role_id         TEXT NOT NULL DEFAULT '',
    topic           TEXT NOT NULL DEFAULT '',
    expires_at      TEXT NOT NULL DEFAULT '',
    max_per_day     INTEGER NOT NULL DEFAULT 0,
    reason          TEXT NOT NULL DEFAULT '',
    actor           TEXT NOT NULL DEFAULT '',
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ace_webhook_log (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    instance_id       TEXT NOT NULL DEFAULT '',
    url               TEXT NOT NULL DEFAULT '',
    status_code       INTEGER,
    response          TEXT,
    attempt_count     INTEGER NOT NULL DEFAULT 0,
    last_attempted_at TEXT,
    created_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- Observability tables (mirror tools/db/init_icdev_db.py). These carry a
-- classification column but intentionally NO tenant_id column — the traces API
-- must bypass RLS predicate injection when querying them (see obx-trc-03).
CREATE TABLE IF NOT EXISTS otel_spans (
    id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    parent_span_id TEXT,
    name TEXT NOT NULL,
    kind TEXT DEFAULT 'INTERNAL',
    start_time TEXT NOT NULL,
    end_time TEXT,
    duration_ms INTEGER DEFAULT 0,
    status_code TEXT DEFAULT 'UNSET',
    status_message TEXT,
    attributes TEXT,
    events TEXT,
    agent_id TEXT,
    project_id TEXT,
    classification TEXT DEFAULT 'CUI',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS shap_attributions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    shapley_value REAL NOT NULL,
    coalition_size INTEGER,
    confidence_low REAL,
    confidence_high REAL,
    outcome_metric TEXT DEFAULT 'success',
    outcome_value REAL,
    analysis_params TEXT,
    agent_id TEXT,
    project_id TEXT,
    classification TEXT DEFAULT 'CUI',
    analyzed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
-- Observability Design Canvas (ODC) — twin snapshot round-trip + projections.
CREATE TABLE IF NOT EXISTS observability_designs (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    description     TEXT,
    graph_json      TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    template_id     TEXT,
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS od_assessments (
    id              TEXT PRIMARY KEY,
    design_id       TEXT,
    assessment_type TEXT NOT NULL,
    findings_json   TEXT DEFAULT '[]',
    score           REAL DEFAULT 0,
    grade           TEXT DEFAULT 'F',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS odc_twin_snapshots (
    id              TEXT PRIMARY KEY,
    design_id       TEXT NOT NULL,
    label           TEXT NOT NULL DEFAULT '',
    service_count   INTEGER NOT NULL DEFAULT 0,
    coverage_score  REAL NOT NULL DEFAULT 0.0,
    coverage_basis  TEXT NOT NULL DEFAULT 'no_assessment',
    payload_json    TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
-- floci AWS-emulator twin (flx-twin-01, migration 20260905070028). `provenance`
-- is CHECKed against twin_core.schema.SNAPSHOT_PROVENANCES in the migration; the
-- literal here is the SQLite mirror of that derivation, pinned by
-- tests/test_floci_twin_adapter.py so the two cannot drift.
-- resource_count is NULLABLE on purpose: an unmeasured snapshot counted nothing,
-- and 0 would assert the emulated estate is empty.
CREATE TABLE IF NOT EXISTS floci_twin_snapshots (
    id              TEXT    NOT NULL,
    target_id       TEXT    NOT NULL,
    label           TEXT    NOT NULL DEFAULT '',
    provenance      TEXT    NOT NULL DEFAULT 'unknown'
                    CHECK (provenance IN ('observed', 'emulated', 'synthetic', 'unknown')),
    target_csp      TEXT,
    region          TEXT,
    verdict         TEXT    NOT NULL DEFAULT 'unknown',
    verdict_basis   TEXT    NOT NULL DEFAULT 'unmeasured',
    resource_count  INTEGER,
    tables_ok       INTEGER,
    tables_declared INTEGER,
    payload_json    TEXT    NOT NULL DEFAULT '{}',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS idx_floci_twin_snap_target ON floci_twin_snapshots(target_id);
-- QDC + AADC digital twins (twx-cov-01). Snapshots use PDC dedup/retention
-- (NOT append-only); simulations persist the pass/warn/fail verdict.
CREATE TABLE IF NOT EXISTS qdc_twin_snapshots (
    id          TEXT PRIMARY KEY,
    design_id   TEXT NOT NULL,
    label       TEXT,
    graph_json  TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    node_count  INTEGER DEFAULT 0,
    edge_count  INTEGER DEFAULT 0,
    created_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS qdc_simulations (
    id                TEXT PRIMARY KEY,
    design_id         TEXT NOT NULL,
    baseline_snap_id  TEXT,
    delta_graph_json  TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    verdict           TEXT NOT NULL DEFAULT 'unknown',
    findings_json     TEXT DEFAULT '[]',
    diff_json         TEXT DEFAULT '{}',
    created_by        TEXT,
    created_at        TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS aadc_twin_snapshots (
    id          TEXT PRIMARY KEY,
    design_id   TEXT NOT NULL,
    label       TEXT,
    graph_json  TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    node_count  INTEGER DEFAULT 0,
    edge_count  INTEGER DEFAULT 0,
    created_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS aadc_simulations (
    id                TEXT PRIMARY KEY,
    design_id         TEXT NOT NULL,
    baseline_snap_id  TEXT,
    delta_graph_json  TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    verdict           TEXT NOT NULL DEFAULT 'unknown',
    findings_json     TEXT DEFAULT '[]',
    diff_json         TEXT DEFAULT '{}',
    created_by        TEXT,
    created_at        TEXT DEFAULT CURRENT_TIMESTAMP
);
-- AIML digital twin (twx-cov-02 wave-2).
CREATE TABLE IF NOT EXISTS aiml_twin_snapshots (
    id          TEXT PRIMARY KEY,
    design_id   TEXT NOT NULL,
    label       TEXT,
    graph_json  TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    node_count  INTEGER DEFAULT 0,
    edge_count  INTEGER DEFAULT 0,
    created_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS aiml_simulations (
    id                TEXT PRIMARY KEY,
    design_id         TEXT NOT NULL,
    baseline_snap_id  TEXT,
    delta_graph_json  TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    verdict           TEXT NOT NULL DEFAULT 'unknown',
    findings_json     TEXT DEFAULT '[]',
    diff_json         TEXT DEFAULT '{}',
    created_by        TEXT,
    created_at        TEXT DEFAULT CURRENT_TIMESTAMP
);
-- Observability trace / provenance / XAI tables (obx-trc-05 retention target).
-- Columns mirror tools/db/schema/pg_consolidated.sql. All five are append-only
-- by design/NIST AU; the observability_retention reflex archives-then-prunes.
CREATE TABLE IF NOT EXISTS otel_spans (
    id              TEXT PRIMARY KEY,
    trace_id        TEXT NOT NULL,
    parent_span_id  TEXT,
    name            TEXT NOT NULL,
    kind            TEXT DEFAULT 'INTERNAL',
    start_time      TEXT NOT NULL,
    end_time        TEXT,
    duration_ms     INTEGER DEFAULT 0,
    status_code     TEXT DEFAULT 'UNSET',
    status_message  TEXT,
    attributes      TEXT,
    events          TEXT,
    agent_id        TEXT,
    project_id      TEXT,
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS prov_entities (
    id              TEXT PRIMARY KEY,
    entity_type     TEXT NOT NULL,
    label           TEXT,
    content_hash    TEXT,
    content         TEXT,
    attributes      TEXT,
    trace_id        TEXT,
    span_id         TEXT,
    agent_id        TEXT,
    project_id      TEXT,
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS prov_activities (
    id              TEXT PRIMARY KEY,
    activity_type   TEXT NOT NULL,
    label           TEXT,
    start_time      TEXT,
    end_time        TEXT,
    attributes      TEXT,
    trace_id        TEXT,
    span_id         TEXT,
    agent_id        TEXT,
    project_id      TEXT,
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS prov_relations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    relation_type   TEXT NOT NULL,
    subject_id      TEXT NOT NULL,
    object_id       TEXT NOT NULL,
    attributes      TEXT,
    trace_id        TEXT,
    project_id      TEXT,
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS shap_attributions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id        TEXT NOT NULL,
    tool_name       TEXT NOT NULL,
    shapley_value   REAL NOT NULL,
    coalition_size  INTEGER,
    confidence_low  REAL,
    confidence_high REAL,
    outcome_metric  TEXT DEFAULT 'success',
    outcome_value   REAL,
    analysis_params TEXT,
    agent_id        TEXT,
    project_id      TEXT,
    classification  TEXT DEFAULT 'CUI',
    analyzed_at     TEXT DEFAULT CURRENT_TIMESTAMP
);
-- AI GameDay League (gd_ai_*) tables — mirrors tools/db/schema/pg_consolidated.sql
CREATE TABLE IF NOT EXISTS gd_ai_tournaments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    scenario_pack TEXT NOT NULL DEFAULT 'cyber_adversarial',
    status TEXT NOT NULL DEFAULT 'pending',
    round_count INTEGER NOT NULL DEFAULT 5,
    round_duration_minutes INTEGER NOT NULL DEFAULT 60,
    current_round INTEGER NOT NULL DEFAULT 0,
    config_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    game_key TEXT NOT NULL DEFAULT 'gameday',
    classification TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS gd_ai_teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL,
    team_key TEXT NOT NULL,
    name TEXT NOT NULL,
    domain TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT '#6c6c80',
    total_score INTEGER NOT NULL DEFAULT 0,
    rounds_won INTEGER NOT NULL DEFAULT 0,
    artifacts_suggested INTEGER NOT NULL DEFAULT 0,
    training_pairs_contributed INTEGER NOT NULL DEFAULT 0,
    game_key TEXT NOT NULL DEFAULT 'gameday',
    classification TEXT DEFAULT 'CUI',
    UNIQUE (tournament_id, team_key)
);
CREATE TABLE IF NOT EXISTS gd_ai_rounds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL,
    round_num INTEGER NOT NULL,
    scenario_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    started_at TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    game_key TEXT NOT NULL DEFAULT 'gameday',
    classification TEXT DEFAULT 'CUI',
    UNIQUE (tournament_id, round_num)
);
CREATE TABLE IF NOT EXISTS gd_ai_artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    team_key TEXT NOT NULL,
    member_role TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    content TEXT NOT NULL,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    model_used TEXT NOT NULL DEFAULT '',
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    game_key TEXT NOT NULL DEFAULT 'gameday',
    classification TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS gd_ai_judge_evals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    team_key TEXT NOT NULL,
    quality_score REAL NOT NULL DEFAULT 0.0,
    innovation_score REAL NOT NULL DEFAULT 0.0,
    ethics_score REAL NOT NULL DEFAULT 1.0,
    adversarial_score REAL NOT NULL DEFAULT 0.0,
    compliance_score REAL NOT NULL DEFAULT 1.0,
    total_score INTEGER NOT NULL DEFAULT 0,
    routed_to_suggested INTEGER NOT NULL DEFAULT 0,
    training_pairs_extracted INTEGER NOT NULL DEFAULT 0,
    ethics_blocked INTEGER NOT NULL DEFAULT 0,
    judge_notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    game_key TEXT NOT NULL DEFAULT 'gameday',
    classification TEXT DEFAULT 'CUI',
    UNIQUE (round_id, team_id)
);
CREATE TABLE IF NOT EXISTS gd_ai_llmops_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL,
    round_id INTEGER,
    team_key TEXT NOT NULL,
    member_role TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    game_key TEXT NOT NULL DEFAULT 'gameday',
    classification TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS gd_ai_training_pairs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id INTEGER NOT NULL,
    team_key TEXT NOT NULL,
    member_role TEXT NOT NULL,
    prompt TEXT NOT NULL,
    completion TEXT NOT NULL,
    quality_score REAL NOT NULL DEFAULT 0.0,
    ft_dataset_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    game_key TEXT NOT NULL DEFAULT 'gameday',
    classification TEXT DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS gd_ai_leaderboard (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    team_key TEXT NOT NULL,
    rank INTEGER,
    total_score INTEGER NOT NULL DEFAULT 0,
    rounds_won INTEGER NOT NULL DEFAULT 0,
    artifacts_suggested INTEGER NOT NULL DEFAULT 0,
    training_pairs_contributed INTEGER NOT NULL DEFAULT 0,
    avg_ethics_score REAL NOT NULL DEFAULT 1.0,
    avg_innovation_score REAL NOT NULL DEFAULT 0.0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    game_key TEXT NOT NULL DEFAULT 'gameday',
    classification TEXT DEFAULT 'CUI',
    UNIQUE (tournament_id, team_id)
);
-- AI GameDay (TTX) tables — canonical DDL mirrors apps/ai_gameday/db.py::_DDL
CREATE TABLE IF NOT EXISTS ttx_sessions (
    session_id INTEGER PRIMARY KEY AUTOINCREMENT,
    scenario_slug TEXT NOT NULL,
    session_mode TEXT NOT NULL DEFAULT 'live',
    state TEXT NOT NULL DEFAULT 'pending',
    facilitator_name TEXT,
    join_code TEXT NOT NULL UNIQUE,
    duration_minutes INTEGER NOT NULL DEFAULT 120,
    max_teams INTEGER NOT NULL DEFAULT 8,
    started_at TEXT,
    ended_at TEXT,
    config_json TEXT DEFAULT '{}',
    ontology_tags_json TEXT DEFAULT '{}',
    tenant_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ttx_teams (
    team_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES ttx_sessions(session_id),
    team_name TEXT NOT NULL,
    join_code TEXT NOT NULL UNIQUE,
    total_score INTEGER NOT NULL DEFAULT 0,
    rank_pos INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ttx_team_members (
    member_id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL REFERENCES ttx_teams(team_id),
    player_name TEXT NOT NULL,
    role_id TEXT NOT NULL,
    persona_json TEXT DEFAULT '{}',
    joined_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ttx_injects (
    inject_id TEXT PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES ttx_sessions(session_id),
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    body_md TEXT,
    at_minute INTEGER,
    sequence_num INTEGER,
    depends_on_slug TEXT,
    state TEXT NOT NULL DEFAULT 'pending',
    config_json TEXT DEFAULT '{}',
    ontology_tags_json TEXT DEFAULT '{}',
    dispatched_at TEXT,
    closed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ttx_responses (
    response_id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL REFERENCES ttx_teams(team_id),
    inject_id TEXT NOT NULL REFERENCES ttx_injects(inject_id),
    response_text TEXT,
    ai_receipts_json TEXT DEFAULT '[]',
    submitted_at TEXT NOT NULL DEFAULT (datetime('now')),
    time_taken_s REAL
);
CREATE TABLE IF NOT EXISTS ttx_scores (
    score_id INTEGER PRIMARY KEY AUTOINCREMENT,
    response_id INTEGER NOT NULL REFERENCES ttx_responses(response_id),
    team_id INTEGER NOT NULL REFERENCES ttx_teams(team_id),
    inject_id TEXT NOT NULL REFERENCES ttx_injects(inject_id),
    receipt_pts INTEGER NOT NULL DEFAULT 0,
    receipt_count INTEGER NOT NULL DEFAULT 0,
    judge_pts INTEGER NOT NULL DEFAULT 0,
    time_bonus_pts INTEGER NOT NULL DEFAULT 0,
    total_pts INTEGER NOT NULL DEFAULT 0,
    judge_rationale_json TEXT DEFAULT '{}',
    judged_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ttx_api_log (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES ttx_sessions(session_id),
    team_id INTEGER NOT NULL REFERENCES ttx_teams(team_id),
    tool_slug TEXT NOT NULL,
    endpoint TEXT,
    call_id TEXT NOT NULL UNIQUE,
    result_hash TEXT,
    token_count INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    called_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ttx_leaderboard (
    lb_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES ttx_sessions(session_id),
    team_id INTEGER NOT NULL REFERENCES ttx_teams(team_id),
    rank_pos INTEGER NOT NULL DEFAULT 0,
    total_score INTEGER NOT NULL DEFAULT 0,
    receipt_pts INTEGER NOT NULL DEFAULT 0,
    judge_pts INTEGER NOT NULL DEFAULT 0,
    time_bonus_pts INTEGER NOT NULL DEFAULT 0,
    computed_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (session_id, team_id)
);
CREATE TABLE IF NOT EXISTS ttx_scenarios (
    scenario_id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    yaml_content TEXT NOT NULL,
    created_by TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ttx_inject_templates (
    template_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    inject_type TEXT NOT NULL DEFAULT 'custom',
    body_md TEXT,
    rubric_json TEXT DEFAULT '{}',
    ai_tools_json TEXT DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- LPX (LLM proxy) virtual-key storage (lpx-keys-01). Only a SHA-256 hash of the
-- issued key is stored, never plaintext. tenant_id + classification present so it
-- works with the global RLS predicate via get_connection().
CREATE TABLE IF NOT EXISTS llm_proxy_keys (
    key_id          TEXT PRIMARY KEY,
    key_hash        TEXT NOT NULL UNIQUE,
    key_prefix      TEXT NOT NULL,
    alias           TEXT,
    scope_type      TEXT NOT NULL DEFAULT 'tenant',
    scope_ref       TEXT,
    session_id      TEXT,
    max_budget_usd  REAL,
    budget_window   TEXT NOT NULL DEFAULT 'none',
    rpm_limit       INTEGER,
    tpm_limit       INTEGER,
    status          TEXT NOT NULL DEFAULT 'active',
    expires_at      TEXT,
    litellm_synced  INTEGER NOT NULL DEFAULT 0,
    rotated_from    TEXT,
    tenant_id       TEXT,
    classification  TEXT,
    created_by      TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT
);
-- LPX key lifecycle audit (lpx-keys-03, NIST AU). APPEND-ONLY — see
-- APPEND_ONLY_TABLES in .claude/hooks/pre_tool_use.py. Never UPDATE/DELETE.
CREATE TABLE IF NOT EXISTS llm_proxy_key_audit (
    audit_id       TEXT PRIMARY KEY,
    key_id         TEXT NOT NULL,
    action         TEXT NOT NULL,
    actor          TEXT,
    detail         TEXT,
    tenant_id      TEXT,
    classification TEXT,
    recorded_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
-- LPX per-team RPM/TPM rate ceilings + rolling usage (lpx-teams-01). Sibling of
-- ttx_api_log: gameday-scoped, no tenant_id/classification (get_connection with
-- no security context). Minute-bucket windows.
CREATE TABLE IF NOT EXISTS llm_proxy_team_limits (
    session_id   INTEGER NOT NULL,
    team_id      INTEGER NOT NULL,
    rpm_limit    INTEGER NOT NULL,
    tpm_limit    INTEGER NOT NULL,
    team_count   INTEGER,
    burst_factor REAL,
    updated_at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (session_id, team_id)
);
CREATE TABLE IF NOT EXISTS llm_proxy_team_usage (
    session_id     INTEGER NOT NULL,
    team_id        INTEGER NOT NULL,
    window_minute  INTEGER NOT NULL,
    request_count  INTEGER NOT NULL DEFAULT 0,
    token_count    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (session_id, team_id, window_minute)
);
-- LPX per-key spend ledger (lpx-keys-02). Budgets wire onto existing grouping
-- units via the key's scope; deny is scoped to a single key/window.
CREATE TABLE IF NOT EXISTS llm_proxy_spend (
    spend_id       TEXT PRIMARY KEY,
    key_id         TEXT NOT NULL,
    scope_type     TEXT NOT NULL DEFAULT 'tenant',
    scope_ref      TEXT,
    session_id     TEXT,
    window_key     TEXT NOT NULL DEFAULT 'none',
    input_tokens   INTEGER NOT NULL DEFAULT 0,
    output_tokens  INTEGER NOT NULL DEFAULT 0,
    cost_usd       REAL NOT NULL DEFAULT 0.0,
    tenant_id      TEXT,
    classification TEXT,
    recorded_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
-- AIMC (AI/ML Canvas) — model inventory + deployment-readiness check state.
-- Tenant-less canvas tables (classification, no tenant_id); read via
-- get_canvas_connection (RLS disabled). Mirrors tools/aimc/db/init_db.py.
CREATE TABLE IF NOT EXISTS aimc_models (
    id              TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL,
    metric_key      TEXT NOT NULL,
    metric_value    TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    classification  TEXT NOT NULL DEFAULT 'CUI'
);
CREATE TABLE IF NOT EXISTS aimc_deployment (
    id              TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL,
    check_key       TEXT NOT NULL,
    check_value     TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    classification  TEXT NOT NULL DEFAULT 'CUI'
);
-- sag-mem-01: standalone-agent per-user profile memory (migration 287).
CREATE TABLE IF NOT EXISTS sag_user_profiles (
    user_id          TEXT NOT NULL,
    tenant_id        TEXT DEFAULT '',
    classification   TEXT DEFAULT 'CUI',
    preferences_json TEXT DEFAULT '{}',
    facts_json       TEXT DEFAULT '[]',
    updated_at       TEXT,
    PRIMARY KEY (user_id, tenant_id)
);
-- agov-wake-01 / migration 20260809221051. Agent-scheduled resumption: one row
-- per self-suspension. MUTABLE and deliberately NOT append-only -- the whole
-- point of the table is the pending -> due -> fired transitions, and making
-- those hook violations would break the only thing it does. Distinct from
-- agent_cron_jobs (migration 289), which is operator-declared and recurring.
CREATE TABLE IF NOT EXISTS agent_wakes (
    wake_id        TEXT PRIMARY KEY,
    session_id     TEXT NOT NULL,
    kind           TEXT NOT NULL,
    state          TEXT NOT NULL,
    fire_at        TEXT,
    job_id         TEXT,
    event_key      TEXT,
    note           TEXT,
    tenant_id      TEXT DEFAULT '',
    classification TEXT DEFAULT 'CUI',
    created_at     TEXT,
    updated_at     TEXT
);

CREATE TABLE IF NOT EXISTS remote_agent_sessions (
    id               TEXT PRIMARY KEY,
    channel          TEXT NOT NULL,
    chat_id          TEXT NOT NULL,
    icdev_user_id    TEXT,
    tenant_id        TEXT DEFAULT '',
    context_id       TEXT NOT NULL,
    created_at       TEXT,
    last_activity_at TEXT,
    UNIQUE (channel, chat_id)
);
-- twx-fed-03: high-side compatibility report snapshots (migration 289).
CREATE TABLE IF NOT EXISTS twin_compat_reports (
    id             TEXT PRIMARY KEY,
    target_id      TEXT NOT NULL,
    source_canvas  TEXT,
    target_preset  TEXT,
    verdict        TEXT,
    blocker_count  INTEGER NOT NULL DEFAULT 0,
    content_hash   TEXT NOT NULL,
    report_json    TEXT NOT NULL,
    tenant_id      TEXT,
    classification TEXT DEFAULT 'CUI',
    created_at     TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS divergence_idea_scores (
    id                 TEXT PRIMARY KEY,
    trace_id           TEXT NOT NULL,
    function           TEXT NOT NULL,
    idea_index         INTEGER NOT NULL,
    frame              TEXT DEFAULT '',
    idea_text          TEXT NOT NULL,
    novelty            TEXT DEFAULT 'unknown',
    viability          TEXT DEFAULT 'unknown',
    fit                TEXT DEFAULT 'unknown',
    composite          REAL DEFAULT 0.0,
    rationale          TEXT DEFAULT '',
    trap_flag          TEXT DEFAULT 'clear',
    trap_level         REAL DEFAULT 0.0,
    is_trap            INTEGER DEFAULT 0,
    trap_rationale     TEXT DEFAULT '',
    vocabulary_version TEXT DEFAULT '',
    tenant_id          TEXT NOT NULL DEFAULT 'default',
    classification     TEXT NOT NULL DEFAULT 'CUI',
    created_at         TEXT
);
CREATE TABLE IF NOT EXISTS dynamic_findings (
    id                 TEXT PRIMARY KEY,
    finding_key        TEXT NOT NULL,
    detector           TEXT NOT NULL DEFAULT '',
    title              TEXT NOT NULL DEFAULT '',
    severity           TEXT NOT NULL DEFAULT 'medium',
    target             TEXT NOT NULL DEFAULT '',
    status             TEXT NOT NULL DEFAULT 'unconfirmed',
    reproduction       TEXT DEFAULT '',
    discriminating     INTEGER NOT NULL DEFAULT 0,
    last_outcome       TEXT NOT NULL DEFAULT '',
    last_replayed_at   TEXT,
    tenant_id          TEXT NOT NULL DEFAULT 'default',
    classification     TEXT NOT NULL DEFAULT 'CUI',
    created_at         TEXT,
    updated_at         TEXT
);
CREATE TABLE IF NOT EXISTS finding_replay_attempts (
    id                 TEXT PRIMARY KEY,
    finding_id         TEXT NOT NULL,
    finding_key        TEXT NOT NULL DEFAULT '',
    outcome            TEXT NOT NULL DEFAULT 'error',
    target             TEXT NOT NULL DEFAULT '',
    purpose            TEXT NOT NULL DEFAULT 'confirm',
    predicate_json     TEXT DEFAULT '',
    observations_json  TEXT DEFAULT '',
    detail             TEXT DEFAULT '',
    duration_ms        INTEGER NOT NULL DEFAULT 0,
    tenant_id          TEXT NOT NULL DEFAULT 'default',
    classification     TEXT NOT NULL DEFAULT 'CUI',
    created_at         TEXT
);

-- FORGE Academy XP provenance (aca-int-07, migration 315). Append-only: one row per
-- award, naming what earned it, so a rank can be traced to demonstrated work rather
-- than asserted. is_attendance separates XP for showing up from XP for doing
-- something, because rank is computed from the latter.
-- What a certificate was issued against (aca-int-07, migration 317). Snapshotted at
-- issue time: a certificate is a statement about a moment, and recomputing on the
-- verify page would let the claim drift with the data underneath it.
CREATE TABLE IF NOT EXISTS fa_certificate_evidence (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    cert_id         INTEGER NOT NULL,
    user_id         INTEGER NOT NULL,
    evidence_type   TEXT    NOT NULL,
    ref_id          INTEGER,
    label           TEXT    NOT NULL,
    detail          TEXT,
    demonstrated_at TEXT,
    score           INTEGER,
    classification  TEXT    DEFAULT 'CUI',
    tenant_id       TEXT,
    created_at      TEXT    DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS fa_xp_ledger (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    xp_delta       INTEGER NOT NULL,
    reason         TEXT    NOT NULL,
    source_type    TEXT,
    source_id      INTEGER,
    is_attendance  INTEGER NOT NULL DEFAULT 0,
    verified       INTEGER NOT NULL DEFAULT 1,
    note           TEXT,
    created_at     TEXT    DEFAULT (datetime('now')),
    classification TEXT    DEFAULT 'CUI',
    tenant_id      TEXT);

-- The instructor workflow (aca-trn-04, migration 323). An assignment targets one
-- learner or a cohort (a role token, or 'all'); cohort membership is resolved at
-- read time rather than frozen here, so a learner who enrols into the role
-- afterwards inherits the assignment.
CREATE TABLE IF NOT EXISTS fa_assignments (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_type TEXT    NOT NULL DEFAULT 'mission',
    mission_id      INTEGER,
    track_key       TEXT,
    target_type     TEXT    NOT NULL DEFAULT 'learner',
    target_user_id  INTEGER,
    target_role     TEXT,
    due_at          TEXT,
    note            TEXT,
    assigned_by     TEXT    NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'open',
    tenant_id       TEXT,
    classification  TEXT    DEFAULT 'CUI',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- One human verdict. override_score writes fa_mission_progress.score and never
-- moves XP; prior_score records what it replaced so the change is reversible by
-- inspection.
CREATE TABLE IF NOT EXISTS fa_instructor_reviews (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    mission_id      INTEGER,
    step_id         INTEGER,
    assignment_id   INTEGER,
    verdict         TEXT    NOT NULL,
    override_score  INTEGER,
    prior_score     INTEGER,
    comment         TEXT,
    reviewer        TEXT    NOT NULL,
    tenant_id       TEXT,
    classification  TEXT    DEFAULT 'CUI',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Append-only (registered in APPEND_ONLY_TABLES). A grade override that cannot be
-- attributed to a person is indistinguishable from a bug in the grader.
CREATE TABLE IF NOT EXISTS fa_instructor_audit (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    action          TEXT    NOT NULL,
    actor           TEXT    NOT NULL,
    actor_role      TEXT,
    subject_type    TEXT,
    subject_id      TEXT,
    detail_json     TEXT    DEFAULT '{}',
    tenant_id       TEXT,
    classification  TEXT    DEFAULT 'CUI',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);
-- The assessment model (aca-trn-01, migration 324). classify_step runs on every
-- mission page render, so these have to exist wherever a step row does: a query
-- against a missing table inside an open transaction aborts that transaction on
-- PostgreSQL, which is why fa_xp_ledger above is declared here too.
CREATE TABLE IF NOT EXISTS fa_assessment_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    step_id        INTEGER NOT NULL,
    item_key       TEXT    NOT NULL,
    prompt         TEXT    NOT NULL,
    options_json   TEXT    NOT NULL DEFAULT '[]',
    -- Server-only. Never selected into a client payload.
    correct_index  INTEGER NOT NULL DEFAULT 0,
    explanation    TEXT,
    difficulty     TEXT    DEFAULT 'core',
    is_active      INTEGER NOT NULL DEFAULT 1,
    classification TEXT    DEFAULT 'CUI',
    tenant_id      TEXT,
    created_at     TEXT    DEFAULT (datetime('now')),
    UNIQUE(step_id, item_key));

-- Append-only (registered in APPEND_ONLY_TABLES). served_json records which items
-- were drawn and the permutation mapping displayed option positions back to the
-- authored ones — without it the indices a client posts are meaningless.
CREATE TABLE IF NOT EXISTS fa_step_attempts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    step_id        INTEGER NOT NULL,
    kind           TEXT    NOT NULL DEFAULT 'attempt',
    attempt_num    INTEGER NOT NULL DEFAULT 1,
    policy         TEXT    NOT NULL DEFAULT 'practice',
    served_json    TEXT    NOT NULL DEFAULT '[]',
    answers_json   TEXT,
    score_pct      INTEGER,
    passed         INTEGER,
    closed_at      TEXT,
    reason         TEXT,
    actor          TEXT,
    classification TEXT    DEFAULT 'CUI',
    tenant_id      TEXT,
    created_at     TEXT    DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS fa_step_assessment_policy (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    step_id            INTEGER NOT NULL,
    policy             TEXT    NOT NULL DEFAULT 'practice',
    -- NULL means "use the constant", so raising a threshold moves every step that
    -- never asked for something different.
    items_per_attempt  INTEGER,
    pass_threshold_pct INTEGER,
    max_attempts       INTEGER,
    updated_at         TEXT,
    created_at         TEXT    DEFAULT (datetime('now')),
    UNIQUE(step_id));

-- developer_scorecards references projects(id), and tools/db/storage.py opens
-- SQLite with PRAGMA foreign_keys=ON — so the FK target has to exist or any
-- write through a storage connection fails on "no such table: main.projects".
-- Copied verbatim from tools/db/init_icdev_db.py.
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    type TEXT NOT NULL CHECK(type IN ('webapp', 'microservice', 'api', 'cli', 'data_pipeline', 'iac')),
    classification TEXT NOT NULL DEFAULT 'CUI',
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'paused', 'completed', 'archived')),
    tech_stack_backend TEXT,
    tech_stack_frontend TEXT,
    tech_stack_database TEXT,
    directory_path TEXT NOT NULL,
    created_by TEXT,
    impact_level TEXT DEFAULT 'IL5' CHECK(impact_level IN ('IL2', 'IL4', 'IL5', 'IL6')),
    cloud_environment TEXT DEFAULT 'aws-govcloud',
    target_frameworks TEXT,
    ato_status TEXT DEFAULT 'none' CHECK(ato_status IN ('none', 'in_progress', 'iato', 'ato', 'cato', 'dato', 'denied')),
    accrediting_authority TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    tenant_id TEXT  -- icx-sec-02, migration 20261203000000_projects_tenant
);

-- Copied verbatim from tools/db/init_icdev_db.py (D-INV-29), including the
-- three NOT NULLs. Migration 20260802145147_scorecard_component_id relaxes them
-- and adds component_id/evaluated_at; tests that exercise the component grain
-- apply that migration themselves, so this must stay the PRE-migration shape or
-- they would assert against a schema no deployed database has ever had.
CREATE TABLE IF NOT EXISTS developer_scorecards (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    actor TEXT,
    overall_score REAL NOT NULL,
    letter_grade TEXT NOT NULL CHECK(letter_grade IN ('A','B','C','D','F')),
    code_quality_score REAL,
    security_score REAL,
    compliance_score REAL,
    test_coverage_score REAL,
    velocity_score REAL,
    dimension_details TEXT,
    classification TEXT DEFAULT 'CUI // SP-CTI',
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_sc_project ON developer_scorecards(project_id);
CREATE INDEX IF NOT EXISTS idx_sc_actor ON developer_scorecards(actor);
CREATE INDEX IF NOT EXISTS idx_sc_created ON developer_scorecards(created_at);

-- Operator-configured indicator thresholds. Copied verbatim from
-- tools/db/migrations/154_indicator_baselines/up.sql -- including the two CHECK
-- constraints, which mirror tools/threat_analysis/service.py::_SCOPE_RANK and
-- the severity bands. tools/threat_analysis/service.py writes every column here.
CREATE TABLE IF NOT EXISTS indicator_baselines (
    id TEXT PRIMARY KEY,
    indicator_name TEXT NOT NULL,
    indicator_category TEXT DEFAULT 'general',
    scope TEXT NOT NULL DEFAULT 'project'
        CHECK(scope IN ('global', 'platform', 'tenant', 'project', 'user')),
    scope_id TEXT,
    threshold_score REAL NOT NULL,
    severity_band TEXT DEFAULT 'medium'
        CHECK(severity_band IN ('low', 'medium', 'high', 'critical')),
    operator_id TEXT NOT NULL,
    rationale TEXT,
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_indicator_baselines_scope
    ON indicator_baselines(scope, scope_id, is_active);
CREATE INDEX IF NOT EXISTS idx_indicator_baselines_name
    ON indicator_baselines(indicator_name, is_active);
CREATE INDEX IF NOT EXISTS idx_indicator_baselines_operator
    ON indicator_baselines(operator_id, created_at);

-- PIR/CCIR collection requirements. Copied verbatim from
-- tools/db/migrations/051_sg_pir_requirements/up.py::_DDL. This is the table
-- tools/threat_analysis/service.py::auto_generate_pir_alert writes an alert row
-- into when a baseline is breached, so it has to exist alongside the one above.
CREATE TABLE IF NOT EXISTS sg_pir_requirements (
    id                  TEXT PRIMARY KEY,
    pir_type            TEXT NOT NULL DEFAULT 'PIR'
                            CHECK(pir_type IN ('PIR','CCIR','EEI')),
    topic               TEXT NOT NULL,
    description         TEXT,
    collection_priority INTEGER NOT NULL DEFAULT 3
                            CHECK(collection_priority BETWEEN 1 AND 5),
    status              TEXT NOT NULL DEFAULT 'active'
                            CHECK(status IN ('active','satisfied','cancelled')),
    tasked_to           TEXT,
    due_by              TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sg_pir_type     ON sg_pir_requirements(pir_type);
CREATE INDEX IF NOT EXISTS idx_sg_pir_status   ON sg_pir_requirements(status);
CREATE INDEX IF NOT EXISTS idx_sg_pir_priority ON sg_pir_requirements(collection_priority);
CREATE INDEX IF NOT EXISTS idx_sg_pir_created  ON sg_pir_requirements(created_at);

-- Cross-canvas event queue. Copied from the SQLite branch of
-- tools/db/migrations/039_canvas_events/up.py::_DDL_SQLITE (the migration keeps
-- a separate PG DDL differing only in the timestamp types). This is the table
-- tools/canvas/event_bus.py::publish writes to and dispatch_pending drains.
CREATE TABLE IF NOT EXISTS canvas_events (
    id             TEXT NOT NULL,
    source_canvas  TEXT NOT NULL,
    target_canvas  TEXT,
    event_type     TEXT NOT NULL,
    payload_json   TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    consumed_at    TEXT,
    PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS idx_canvas_events_source ON canvas_events(source_canvas);
CREATE INDEX IF NOT EXISTS idx_canvas_events_target ON canvas_events(target_canvas);
CREATE INDEX IF NOT EXISTS idx_canvas_events_type ON canvas_events(event_type);
CREATE INDEX IF NOT EXISTS idx_canvas_events_consumed ON canvas_events(consumed_at);

-- Network/Simulation canvas session tables. Copied from the SQLite branch of
-- tools/db/migrations/037_nc_simulation_tables/up.py (_DDL_*_SQLITE); the
-- migration keeps a parallel PG DDL differing only in TIMESTAMPTZ/JSONB.
-- tests/test_nc_simulation_schema.py exists specifically to assert these three
-- are reachable through the icdev_db fixture, FKs included -- storage.py opens
-- SQLite with PRAGMA foreign_keys=ON, so the order below is load-bearing.
CREATE TABLE IF NOT EXISTS nc_simulation_sessions (
    id           TEXT NOT NULL,
    canvas_type  TEXT NOT NULL,
    topology_id  TEXT,
    mode         TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    metadata     TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (id)
);
CREATE TABLE IF NOT EXISTS nc_simulation_runs (
    id          TEXT NOT NULL,
    session_id  TEXT NOT NULL REFERENCES nc_simulation_sessions(id),
    run_at      TEXT NOT NULL DEFAULT (datetime('now')),
    steps       TEXT NOT NULL DEFAULT '[]',
    summary     TEXT,
    PRIMARY KEY (id)
);
CREATE TABLE IF NOT EXISTS nc_simulation_artifacts (
    id            TEXT NOT NULL,
    run_id        TEXT NOT NULL REFERENCES nc_simulation_runs(id),
    artifact_type TEXT NOT NULL,
    content       TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS idx_nc_sim_sessions_canvas_type ON nc_simulation_sessions(canvas_type);
CREATE INDEX IF NOT EXISTS idx_nc_sim_sessions_topology_id ON nc_simulation_sessions(topology_id);
CREATE INDEX IF NOT EXISTS idx_nc_sim_runs_session_id ON nc_simulation_runs(session_id);
CREATE INDEX IF NOT EXISTS idx_nc_sim_artifacts_run_id ON nc_simulation_artifacts(run_id);
CREATE INDEX IF NOT EXISTS idx_nc_sim_artifacts_type ON nc_simulation_artifacts(artifact_type);

-- cef-ui-02: the durable projection of what cortex.resolve() DETECTED --
-- cross-source conflicts (cef-rsv-02) and per-entity gaps -- so the Explorer
-- can browse them after the request that produced them is gone. A PROJECTION,
-- not an audit table: one row per (tenant, entity, finding), upserted, with
-- seen_count carrying the recurrence. There is deliberately no winner column.
CREATE TABLE IF NOT EXISTS cortex_entity_findings (
    finding_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    classification TEXT NOT NULL DEFAULT 'CUI',
    finding_type TEXT NOT NULL DEFAULT 'gap',
    entity_key TEXT NOT NULL DEFAULT '',
    entity_label TEXT NOT NULL DEFAULT '',
    entity_type TEXT NOT NULL DEFAULT '',
    conflict_kind TEXT NOT NULL DEFAULT '',
    reasons_json TEXT NOT NULL DEFAULT '[]',
    values_json TEXT NOT NULL DEFAULT '[]',
    sides_json TEXT NOT NULL DEFAULT '[]',
    backends_json TEXT NOT NULL DEFAULT '[]',
    backends_failed_json TEXT NOT NULL DEFAULT '[]',
    cross_backend INTEGER NOT NULL DEFAULT 0,
    citations_json TEXT NOT NULL DEFAULT '[]',
    uncited_sides_json TEXT NOT NULL DEFAULT '[]',
    citation_basis TEXT NOT NULL DEFAULT '',
    subject_entity TEXT NOT NULL DEFAULT '',
    subject_verdict TEXT NOT NULL DEFAULT '',
    provenance_id TEXT NOT NULL DEFAULT '',
    seen_count INTEGER NOT NULL DEFAULT 1,
    first_seen_at TIMESTAMP,
    last_seen_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_cef_findings_browse
    ON cortex_entity_findings (tenant_id, finding_type, last_seen_at);
CREATE INDEX IF NOT EXISTS idx_cef_findings_entity
    ON cortex_entity_findings (tenant_id, entity_key);

-- The DENOMINATOR. Without it an empty findings table cannot be told apart
-- from a surface nothing ever looked at.
CREATE TABLE IF NOT EXISTS cortex_finding_runs (
    tenant_id TEXT PRIMARY KEY,
    classification TEXT NOT NULL DEFAULT 'CUI',
    resolutions INTEGER NOT NULL DEFAULT 0,
    conflicts_seen INTEGER NOT NULL DEFAULT 0,
    gaps_seen INTEGER NOT NULL DEFAULT 0,
    clean_resolutions INTEGER NOT NULL DEFAULT 0,
    last_run_at TIMESTAMP
);

-- icx-cnf-02: the HITL workflow engine's tables (migration 079), which every
-- decision route in Cortex and ACE now writes through, and the declared-decision
-- ledger plus Cortex finding adjudications (migration 20261114162849), both
-- append-only.
CREATE TABLE IF NOT EXISTS wf_templates (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    canvas_type      TEXT,
    stages_json      TEXT NOT NULL,
    roles_json       TEXT NOT NULL,
    approval_policy  TEXT NOT NULL DEFAULT 'any_one',
    kickback_limit   INTEGER NOT NULL DEFAULT 3,
    is_default       INTEGER NOT NULL DEFAULT 0,
    is_system        INTEGER NOT NULL DEFAULT 0,
    created_by       TEXT,
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS wf_teams (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT,
    canvas_type TEXT,
    created_by  TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS wf_instances (
    id             TEXT PRIMARY KEY,
    template_id    TEXT NOT NULL REFERENCES wf_templates(id),
    task_id        TEXT,
    project_id     TEXT,
    canvas_type    TEXT,
    current_stage  TEXT NOT NULL DEFAULT 'build',
    kickback_count INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'active'
        CHECK(status IN ('active','waiting_external','approved','rejected','escalated','cancelled')),
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS wf_approvals (
    id          TEXT PRIMARY KEY,
    instance_id TEXT NOT NULL REFERENCES wf_instances(id),
    stage       TEXT NOT NULL,
    team_id     TEXT REFERENCES wf_teams(id),
    assigned_to TEXT,
    status      TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','approved','kickback','conditional','escalated','skipped')),
    due_at      TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS wf_feedback (
    id               TEXT PRIMARY KEY,
    approval_id      TEXT NOT NULL REFERENCES wf_approvals(id),
    instance_id      TEXT NOT NULL REFERENCES wf_instances(id),
    task_id          TEXT,
    canvas_type      TEXT,
    template_id      TEXT REFERENCES wf_templates(id),
    stage            TEXT NOT NULL,
    decision         TEXT NOT NULL CHECK(decision IN ('approve','kickback','conditional')),
    feedback_types   TEXT,
    rating           INTEGER CHECK(rating BETWEEN 1 AND 5),
    comments         TEXT,
    improvement_tags TEXT,
    kickback_reason  TEXT,
    citations_json   TEXT,
    submitted_by     TEXT NOT NULL,
    submitted_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS wf_external_steps (
    id              TEXT PRIMARY KEY,
    instance_id     TEXT NOT NULL REFERENCES wf_instances(id),
    stage_name      TEXT NOT NULL,
    step_type       TEXT NOT NULL
        CHECK(step_type IN ('manual','external_email','external_ticket','external_wiki')),
    external_system TEXT,
    external_ref    TEXT,
    webhook_token   TEXT,
    status          TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','sent','waiting','completed','failed','timed_out')),
    notified_at     TEXT,
    completed_at    TEXT,
    completed_by    TEXT,
    payload_json    TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS wf_citations (
    id            TEXT PRIMARY KEY,
    instance_id   TEXT NOT NULL REFERENCES wf_instances(id),
    stage         TEXT NOT NULL,
    source_doc    TEXT NOT NULL,
    source_type   TEXT,
    doc_version   TEXT,
    section       TEXT,
    page_number   INTEGER,
    excerpt       TEXT,
    cited_by      TEXT NOT NULL,
    cited_in_type TEXT NOT NULL,
    cited_in_id   TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS wf_decision_steps (
    event_id        TEXT PRIMARY KEY,
    step_id         TEXT NOT NULL,
    event           TEXT NOT NULL
        CHECK(event IN ('proposed','decided','spent','withdrawn')),
    template_id     TEXT NOT NULL,
    surface         TEXT NOT NULL,
    subject         TEXT NOT NULL DEFAULT '',
    actor           TEXT NOT NULL,
    actor_role      TEXT NOT NULL DEFAULT '',
    decision        TEXT NOT NULL DEFAULT '',
    affirmative     INTEGER NOT NULL DEFAULT 0,
    reason          TEXT NOT NULL DEFAULT '',
    instance_id     TEXT NOT NULL DEFAULT '',
    payload_digest  TEXT NOT NULL DEFAULT '',
    payload_json    TEXT NOT NULL DEFAULT '{}',
    created_at      TIMESTAMP NOT NULL,
    UNIQUE(step_id, event)
);
CREATE INDEX IF NOT EXISTS idx_wf_decision_steps_event ON wf_decision_steps (event, created_at);
CREATE INDEX IF NOT EXISTS idx_wf_decision_steps_template ON wf_decision_steps (template_id, surface);
CREATE TABLE IF NOT EXISTS cortex_finding_adjudications (
    adjudication_id TEXT PRIMARY KEY,
    finding_id      TEXT NOT NULL,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    classification  TEXT NOT NULL DEFAULT 'CUI',
    decision        TEXT NOT NULL CHECK(decision IN ('accept','reject')),
    reason          TEXT NOT NULL,
    adjudicated_by  TEXT NOT NULL,
    step_id         TEXT NOT NULL,
    instance_id     TEXT NOT NULL DEFAULT '',
    adjudicated_at  TIMESTAMP NOT NULL,
    UNIQUE(tenant_id, finding_id)
);
CREATE TRIGGER IF NOT EXISTS wf_decision_steps_no_update BEFORE UPDATE ON wf_decision_steps BEGIN SELECT RAISE(ABORT, 'wf_decision_steps is append-only'); END;
CREATE TRIGGER IF NOT EXISTS wf_decision_steps_no_delete BEFORE DELETE ON wf_decision_steps BEGIN SELECT RAISE(ABORT, 'wf_decision_steps is append-only'); END;
CREATE TRIGGER IF NOT EXISTS cortex_finding_adjudications_no_update BEFORE UPDATE ON cortex_finding_adjudications BEGIN SELECT RAISE(ABORT, 'cortex_finding_adjudications is append-only'); END;
CREATE TRIGGER IF NOT EXISTS cortex_finding_adjudications_no_delete BEFORE DELETE ON cortex_finding_adjudications BEGIN SELECT RAISE(ABORT, 'cortex_finding_adjudications is append-only'); END;

-- icx-cnf-03: governance twin observations (migration 20261114163435). Same DDL
-- as tools/twin_core/governance.SCHEMA; append-only (triggers on first write).
CREATE TABLE IF NOT EXISTS twin_governance_observations (
    id TEXT PRIMARY KEY,
    canvas TEXT NOT NULL,
    target_id TEXT NOT NULL DEFAULT 'fleet',
    verdict TEXT NOT NULL CHECK (verdict IN ('pass', 'warn', 'fail', 'unknown')),
    coverage_score REAL,
    violation_count INTEGER NOT NULL DEFAULT 0,
    counts_json TEXT NOT NULL DEFAULT '{}',
    evidence_json TEXT NOT NULL,
    evidence_digest TEXT NOT NULL,
    verdict_digest TEXT NOT NULL,
    judge_version TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_twin_gov_obs_canvas
    ON twin_governance_observations(canvas, observed_at);

-- icx-coe-01: the engineering standards register's lifecycle ledger (migration
-- 20261117231010). Same DDL; append-only, hash-chained per standard.
CREATE TABLE IF NOT EXISTS coe_standard_events (
    event_id        TEXT PRIMARY KEY,
    standard_id     TEXT NOT NULL,
    version         TEXT NOT NULL,
    event           TEXT NOT NULL
        CHECK(event IN ('seeded','proposed','reviewed','returned','adopted','refused','deprecated')),
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person','agent','bootstrap')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    entry_digest    TEXT NOT NULL,
    entry_json      TEXT NOT NULL,
    detail_json     TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(standard_id, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_coe_standard_events_standard
    ON coe_standard_events (standard_id, created_at);
CREATE TRIGGER IF NOT EXISTS coe_standard_events_no_update BEFORE UPDATE ON coe_standard_events BEGIN SELECT RAISE(ABORT, 'coe_standard_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS coe_standard_events_no_delete BEFORE DELETE ON coe_standard_events BEGIN SELECT RAISE(ABORT, 'coe_standard_events is append-only'); END;

-- icx-coe-02: scorecard exemptions that expire (migrations 20260803030514 + 20261118010237: scope,
-- mandatory expiry, digest, declared step, hash chain) and the ADR records ledger. Same DDL; both
-- append-only.
CREATE TABLE IF NOT EXISTS idp_rule_exemptions (
    id                TEXT PRIMARY KEY,
    exemption_key     TEXT NOT NULL,
    scorecard_key     TEXT NOT NULL,
    rule_identifier   TEXT NOT NULL,
    component_key     TEXT NOT NULL,
    event             TEXT NOT NULL,
    status            TEXT NOT NULL,
    event_index       INTEGER NOT NULL DEFAULT 1,
    reason            TEXT NOT NULL,
    requested_by      TEXT NOT NULL,
    decided_by        TEXT,
    decision_reason   TEXT,
    auto_approved     INTEGER NOT NULL DEFAULT 0,
    self_approved     INTEGER NOT NULL DEFAULT 0,
    expires_on        TEXT,
    notified          TEXT,
    recorded_at       TEXT NOT NULL,
    tenant_id         TEXT,
    classification    TEXT DEFAULT 'CUI // SP-CTI',
    created_at        TEXT DEFAULT CURRENT_TIMESTAMP,
    scope_kind        TEXT NOT NULL DEFAULT 'rule',
    scope_ref         TEXT NOT NULL DEFAULT '',
    standard_ids      TEXT NOT NULL DEFAULT '[]',
    requested_expires_on TEXT,
    exemption_digest  TEXT NOT NULL DEFAULT '',
    step_id           TEXT NOT NULL DEFAULT '',
    actor             TEXT NOT NULL DEFAULT '',
    actor_kind        TEXT NOT NULL DEFAULT 'person',
    prev_hash         TEXT,
    row_hash          TEXT
);
CREATE INDEX IF NOT EXISTS idx_ixmp_key_index ON idp_rule_exemptions (exemption_key, event_index);
CREATE UNIQUE INDEX IF NOT EXISTS idx_ixmp_chain ON idp_rule_exemptions (exemption_key, prev_hash);
CREATE TRIGGER IF NOT EXISTS idp_rule_exemptions_no_update BEFORE UPDATE ON idp_rule_exemptions BEGIN SELECT RAISE(ABORT, 'idp_rule_exemptions is append-only'); END;
CREATE TRIGGER IF NOT EXISTS idp_rule_exemptions_no_delete BEFORE DELETE ON idp_rule_exemptions BEGIN SELECT RAISE(ABORT, 'idp_rule_exemptions is append-only'); END;
CREATE TABLE IF NOT EXISTS coe_adr_events (
    event_id        TEXT PRIMARY KEY,
    adr_id          TEXT NOT NULL,
    version         TEXT NOT NULL,
    event           TEXT NOT NULL
        CHECK(event IN ('seeded','proposed','accepted','returned','superseded','deprecated')),
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person','agent','bootstrap')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    entry_digest    TEXT NOT NULL,
    entry_json      TEXT NOT NULL,
    detail_json     TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(adr_id, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_coe_adr_events_adr ON coe_adr_events (adr_id, created_at);
CREATE TRIGGER IF NOT EXISTS coe_adr_events_no_update BEFORE UPDATE ON coe_adr_events BEGIN SELECT RAISE(ABORT, 'coe_adr_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS coe_adr_events_no_delete BEFORE DELETE ON coe_adr_events BEGIN SELECT RAISE(ABORT, 'coe_adr_events is append-only'); END;

-- icx-coe-03: the conformance bundle ledger (migration 20261118024513): prepared, then a person
-- publishes or refuses. Same DDL; append-only.
CREATE TABLE IF NOT EXISTS coe_conformance_events (
    event_id        TEXT PRIMARY KEY,
    repo            TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('prepared','published','refused')),
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person','agent','bootstrap')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    content_digest  TEXT NOT NULL,
    bundle_json     TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(repo, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_coe_conformance_events_repo ON coe_conformance_events (repo, created_at);
CREATE TRIGGER IF NOT EXISTS coe_conformance_events_no_update BEFORE UPDATE ON coe_conformance_events BEGIN SELECT RAISE(ABORT, 'coe_conformance_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS coe_conformance_events_no_delete BEFORE DELETE ON coe_conformance_events BEGIN SELECT RAISE(ABORT, 'coe_conformance_events is append-only'); END;

-- osx-cop-05: the FOCUS cost bundle ledger (migration 20261118143737): prepared, then a person
-- publishes or refuses, hash-chained per billing month. Same DDL; append-only.
CREATE TABLE IF NOT EXISTS finops_focus_events (
    event_id        TEXT PRIMARY KEY,
    period          TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('prepared','published','refused')),
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person','agent','bootstrap')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    content_digest  TEXT NOT NULL,
    bundle_json     TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(period, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_finops_focus_events_period ON finops_focus_events (period, created_at);
CREATE TRIGGER IF NOT EXISTS finops_focus_events_no_update BEFORE UPDATE ON finops_focus_events BEGIN SELECT RAISE(ABORT, 'finops_focus_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS finops_focus_events_no_delete BEFORE DELETE ON finops_focus_events BEGIN SELECT RAISE(ABORT, 'finops_focus_events is append-only'); END;

-- icx-ent-01: the AI-assisted vulnerability discovery ledger (migration 20261118231119): targets, runs,
-- measurements, patch proposals and findings bundles, one hash chain per stream. Same DDL; append-only.
CREATE TABLE IF NOT EXISTS vr_events (
    event_id        TEXT PRIMARY KEY,
    stream          TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('registered', 'authorised', 'refused', 'revoked', 'run_recorded', 'measured', 'patch_proposed', 'patch_accepted', 'patch_rejected', 'prepared', 'published', 'bundle_refused')),
    subject         TEXT NOT NULL,
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person', 'agent', 'bootstrap')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    content_digest  TEXT NOT NULL DEFAULT '',
    payload_json    TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(stream, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_vr_events_stream ON vr_events (stream, created_at);
CREATE INDEX IF NOT EXISTS idx_vr_events_subject ON vr_events (subject, created_at);
CREATE TRIGGER IF NOT EXISTS vr_events_no_update BEFORE UPDATE ON vr_events BEGIN SELECT RAISE(ABORT, 'vr_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS vr_events_no_delete BEFORE DELETE ON vr_events BEGIN SELECT RAISE(ABORT, 'vr_events is append-only'); END;

-- icx-ent-02: the objective-evidence ledger (migration 20261119040000): a system's report prepared, then a
-- person of its org publishes or refuses. Same DDL; append-only, hash-chained per system.
CREATE TABLE IF NOT EXISTS ec_events (
    event_id        TEXT PRIMARY KEY,
    stream          TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('prepared','published','refused','step_lost')),
    system_id       TEXT NOT NULL,
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person','agent','bootstrap')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    content_digest  TEXT NOT NULL DEFAULT '',
    payload_json    TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(stream, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_ec_events_stream ON ec_events (stream, created_at);
CREATE TRIGGER IF NOT EXISTS ec_events_no_update BEFORE UPDATE ON ec_events BEGIN SELECT RAISE(ABORT, 'ec_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS ec_events_no_delete BEFORE DELETE ON ec_events BEGIN SELECT RAISE(ABORT, 'ec_events is append-only'); END;

-- icx-ent-03: the signed factory build ledger (migration 20261122003636): a target's build prepared (the factory's
-- key signed it), then a person of its org publishes or refuses. Same DDL; append-only, hash-chained per target.
CREATE TABLE IF NOT EXISTS fb_events (
    event_id        TEXT PRIMARY KEY,
    stream          TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('prepared','published','refused')),
    target_id       TEXT NOT NULL,
    system_id       TEXT NOT NULL,
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    content_digest  TEXT NOT NULL DEFAULT '',
    payload_json    TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(stream, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_fb_events_stream ON fb_events (stream, created_at);
CREATE TRIGGER IF NOT EXISTS fb_events_no_update BEFORE UPDATE ON fb_events BEGIN SELECT RAISE(ABORT, 'fb_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS fb_events_no_delete BEFORE DELETE ON fb_events BEGIN SELECT RAISE(ABORT, 'fb_events is append-only'); END;

-- icx-ent-04: the store publisher ledger (migration 20261122112221): a store package prepared (the publisher's key
-- signed its card), then a person of its org publishes or refuses. Same DDL; append-only, hash-chained per package.
CREATE TABLE IF NOT EXISTS sp_events (
    event_id        TEXT PRIMARY KEY,
    stream          TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('prepared','published','refused')),
    package_id      TEXT NOT NULL,
    org             TEXT NOT NULL,
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    content_digest  TEXT NOT NULL DEFAULT '',
    payload_json    TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(stream, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_sp_events_stream ON sp_events (stream, created_at);
CREATE TRIGGER IF NOT EXISTS sp_events_no_update BEFORE UPDATE ON sp_events BEGIN SELECT RAISE(ABORT, 'sp_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS sp_events_no_delete BEFORE DELETE ON sp_events BEGIN SELECT RAISE(ABORT, 'sp_events is append-only'); END;

-- icx-coe-04: the golden path ledger (migration 20261118070149): seeded, proposed, drift-checked, then a
-- person publishes, refuses or retires. Same DDL; append-only.
CREATE TABLE IF NOT EXISTS coe_golden_path_events (
    event_id        TEXT PRIMARY KEY,
    path_id         TEXT NOT NULL,
    version         TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('seeded','proposed','drift_checked','published','refused','retired','kept')),
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person','agent','bootstrap')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    entry_digest    TEXT NOT NULL,
    entry_json      TEXT NOT NULL,
    detail_json     TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(path_id, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_coe_golden_path_events_path ON coe_golden_path_events (path_id, created_at);
CREATE TRIGGER IF NOT EXISTS coe_golden_path_events_no_update BEFORE UPDATE ON coe_golden_path_events BEGIN SELECT RAISE(ABORT, 'coe_golden_path_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS coe_golden_path_events_no_delete BEFORE DELETE ON coe_golden_path_events BEGIN SELECT RAISE(ABORT, 'coe_golden_path_events is append-only'); END;

-- icx-cop-01: the FORGE Academy CoP tracks (migration 20261118104743): the learners' pseudonyms and the
-- ledger of mission attempts and xAPI batches (prepared, then a person publishes or refuses). Same DDL; append-only.
CREATE TABLE IF NOT EXISTS cop_academy_learners (
    user_id         TEXT PRIMARY KEY,
    pseudonym       TEXT NOT NULL UNIQUE,
    created_at      TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS cop_academy_learners_no_update BEFORE UPDATE ON cop_academy_learners BEGIN SELECT RAISE(ABORT, 'cop_academy_learners is append-only'); END;
CREATE TRIGGER IF NOT EXISTS cop_academy_learners_no_delete BEFORE DELETE ON cop_academy_learners BEGIN SELECT RAISE(ABORT, 'cop_academy_learners is append-only'); END;
CREATE TABLE IF NOT EXISTS cop_academy_events (
    event_id        TEXT PRIMARY KEY,
    scope           TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('attempted','completed','prepared','published','refused')),
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person','agent')),
    actor_role      TEXT NOT NULL DEFAULT '',
    learner         TEXT NOT NULL DEFAULT '',
    path_id         TEXT NOT NULL DEFAULT '',
    mission_id      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    content_digest  TEXT NOT NULL,
    bundle_json     TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(scope, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_cop_academy_events_scope ON cop_academy_events (scope, created_at);
CREATE TRIGGER IF NOT EXISTS cop_academy_events_no_update BEFORE UPDATE ON cop_academy_events BEGIN SELECT RAISE(ABORT, 'cop_academy_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS cop_academy_events_no_delete BEFORE DELETE ON cop_academy_events BEGIN SELECT RAISE(ABORT, 'cop_academy_events is append-only'); END;

-- osx-cap-02: the data discovery export ledger (migration 20261118113000): a source's icos-discovery/v1
-- bundle prepared, then a person publishes or refuses. Same DDL; append-only.
CREATE TABLE IF NOT EXISTS data_discovery_export_events (
    event_id        TEXT PRIMARY KEY,
    source          TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('prepared','published','refused')),
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person','agent','bootstrap')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    content_digest  TEXT NOT NULL,
    bundle_json     TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(source, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_data_discovery_export_events_source ON data_discovery_export_events (source, created_at);
CREATE TRIGGER IF NOT EXISTS data_discovery_export_events_no_update BEFORE UPDATE ON data_discovery_export_events BEGIN SELECT RAISE(ABORT, 'data_discovery_export_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS data_discovery_export_events_no_delete BEFORE DELETE ON data_discovery_export_events BEGIN SELECT RAISE(ABORT, 'data_discovery_export_events is append-only'); END;

-- osx-cop-02: the AI-BOM export ledger (migration 20261118140000): ICDEV[IT]'s icos-aibom/v1 bundle
-- prepared, then a person publishes or refuses. Same DDL; append-only.
CREATE TABLE IF NOT EXISTS aibom_export_events (
    event_id        TEXT PRIMARY KEY,
    system          TEXT NOT NULL,
    event           TEXT NOT NULL CHECK(event IN ('prepared','published','refused')),
    actor           TEXT NOT NULL,
    actor_kind      TEXT NOT NULL CHECK(actor_kind IN ('person','agent','bootstrap')),
    actor_role      TEXT NOT NULL DEFAULT '',
    step_id         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    content_digest  TEXT NOT NULL,
    bundle_json     TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE(system, prev_hash)
);
CREATE INDEX IF NOT EXISTS idx_aibom_export_events_system ON aibom_export_events (system, created_at);
CREATE TRIGGER IF NOT EXISTS aibom_export_events_no_update BEFORE UPDATE ON aibom_export_events BEGIN SELECT RAISE(ABORT, 'aibom_export_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS aibom_export_events_no_delete BEFORE DELETE ON aibom_export_events BEGIN SELECT RAISE(ABORT, 'aibom_export_events is append-only'); END;
"""


@pytest.fixture(scope="session")
def _icdev_db_template(tmp_path_factory):
    """Build MINIMAL_ICDEV_SCHEMA ONCE per session. Tests copy the file.

    The schema is 290 CREATE TABLE + 111 CREATE INDEX = 401 DDL statements, and
    `icdev_db` below is requested 719 times across 130 files. Building it per
    test cost ~1.35s each; copying the finished file costs ~4.6ms. Measured on
    a Windows workstation, that is ~972s of the suite spent rebuilding a schema
    that is identical every time.

    ISOLATION IS UNCHANGED, which is the only reason this is safe: every test
    still gets its OWN database file under its OWN `tmp_path`. A copied file is
    byte-identical to a freshly built one, so no test can observe the
    difference — and the guard on this change is that the suite's pass/fail/skip
    counts must not move.

    Session-scoped `tmp_path_factory`, not a module-level constant, so the
    template dies with the session and two concurrent runs cannot share it.
    """
    path = tmp_path_factory.mktemp("icdev-db-template") / "template.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(MINIMAL_ICDEV_SCHEMA)
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def icdev_db(tmp_path, _icdev_db_template):
    """Temporary SQLite DB for use-case tests; studio tables pre-created.

    Same contract as before — a `Path` to a per-test database carrying the full
    minimal schema. Only how it is produced changed; see `_icdev_db_template`.

    (The old body set `row_factory` on a connection it then CLOSED, so that line
    never reached any caller. Dropping it changes nothing observable.)
    """
    db_path = tmp_path / "icdev.db"
    shutil.copyfile(_icdev_db_template, db_path)
    return db_path


@pytest.fixture
def wf_db(icdev_db, monkeypatch):
    """The platform DB for a declared decision step (icx-cnf-02), on SQLite.

    A decision route records its step in the wf_ tables and wf_decision_steps,
    all in MINIMAL_ICDEV_SCHEMA. Modules that did ``from tools.db.storage import
    get_connection`` WHILE an earlier test had storage patched keep that patched
    callable forever (a closed connection, a deleted temp DB). So every loaded
    workflow_hitl and cortex module is pointed back at the real function for this
    test; monkeypatch restores whatever was there.
    """
    import sys

    from tools.db import storage

    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(icdev_db))
    real = storage.get_connection
    # sys.modules.copy() is one atomic snapshot. list(sys.modules.items()) is not:
    # a thread an earlier test started (the dashboard app's) can import a module
    # mid-iteration, which raised "dictionary changed size during iteration" in CI.
    for name, mod in sys.modules.copy().items():
        bare = name[len("icdev."):] if name.startswith("icdev.") else name
        if (mod is not None and bare.startswith(("tools.workflow_hitl", "tools.cortex"))
                and getattr(mod, "get_connection", real) is not real):
            monkeypatch.setattr(mod, "get_connection", real)
    return icdev_db


@pytest.fixture
def bom_db(tmp_path, monkeypatch):
    """SQLite DB with the BOM Evidence Engine tables (migration 267).

    Built by running tools.bom.db.init_db.SCHEMA_PG rather than by pasting the
    DDL in here. That is deliberate: the CHECK constraints are derived from the
    tuples in tools/bom/constants.py, and a hand-copied schema in the test
    harness is exactly how a test starts passing against a table shape that no
    longer exists in production.

    Goes through storage.get_connection() (not raw sqlite3) so DML in tests hits
    the same %s->? translation the real code does — a test that talks straight to
    sqlite3 can pass while the production query it is meant to be guarding is
    broken.
    """
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(tmp_path / "bom_test.db"))
    from tools.bom.db.init_db import init_db
    from tools.db.storage import get_connection

    conn = get_connection()
    init_db(conn)
    try:
        yield conn
    finally:
        # Close the write transaction the tests leave open. This fixture was
        # written before the transaction-leak guard landed on main, and a bare
        # `yield conn` left one open per test — 53 of them, all reported as
        # "Transaction leak" rather than as anything to do with BOM.
        try:
            conn.commit()
        except Exception:
            pass
        conn.close()


@pytest.fixture
def nocc_db(tmp_path, monkeypatch):
    """In-memory SQLite NOCC DB for unit tests."""
    db_path = tmp_path / "noc_canvas.db"
    monkeypatch.setenv("NOCC_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("NOCC_DB_PATH", str(db_path))
    from tools.noc_canvas.db.init_db import init_db, get_connection
    init_db()
    conn = get_connection()
    yield conn
    conn.close()


@pytest.fixture
def ccc_db(tmp_path, monkeypatch):
    """In-memory SQLite CCC DB for unit tests."""
    db_path = tmp_path / "ccc_canvas.db"
    monkeypatch.setenv("CCC_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("CCC_DB_PATH", str(db_path))
    from tools.ccc_canvas.db.init_db import init_db, get_connection
    init_db()
    conn = get_connection()
    yield conn
    conn.close()


@pytest.fixture
def dsoc_db(tmp_path, monkeypatch):
    """In-memory SQLite DSOC DB for unit tests."""
    db_path = tmp_path / "dsoc_canvas.db"
    monkeypatch.setenv("DSOC_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("DSOC_DB_PATH", str(db_path))
    from tools.dsoc_canvas.db.init_db import init_db, get_connection
    init_db()
    conn = get_connection()
    yield conn
    conn.close()


@pytest.fixture
def pmc_db(tmp_path, monkeypatch):
    """In-memory SQLite PMC DB for unit tests."""
    db_path = tmp_path / "pmc_canvas.db"
    monkeypatch.setenv("PMC_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("PMC_DB_PATH", str(db_path))
    from tools.pmc_canvas.db.init_db import init_db, get_connection
    init_db()
    conn = get_connection()
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# Transaction-leak guard (tsh-leak-01)
#
# A test that runs an INSERT/UPDATE/DELETE and never commits or rolls back
# leaves SQLite's implicit BEGIN open on that connection. The test itself
# passes; the damage lands on whichever *later* test touches the same file and
# blocks on the write lock, or reads rows a prior test never committed. The
# failure is then attributed to the innocent test, which is why these are so
# expensive to chase.
#
# The guard closes that gap by attributing the leak to the test that caused it:
# every sqlite3 connection opened during the session is tracked, and at each
# test's teardown any connection still reporting `in_transaction` fails that
# test by name. Leaked transactions are rolled back before failing so a single
# leak produces a single failure instead of cascading into the rest of the run.
#
# Escape hatches (both narrow, both deliberate):
#   * ICDEV_TXN_LEAK_GUARD=0            — disable the guard for a whole run.
#   * @pytest.mark.allow_open_transaction — a test that *intends* to hand an open
#     transaction to something outside its own scope.
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session", autouse=True)
def _sqlite_connection_tracker():
    """Wrap sqlite3.connect for the session so every connection is tracked."""
    if _txn_guard.GUARD_DISABLED:
        yield
        return

    real_connect = sqlite3.connect

    def _tracking_connect(*args, **kwargs):
        return _txn_guard.track(real_connect(*args, **kwargs))

    sqlite3.connect = _tracking_connect
    try:
        yield
    finally:
        sqlite3.connect = real_connect
        _txn_guard.reset()


@pytest.fixture(autouse=True)
def assert_no_leaked_transaction(request, _sqlite_connection_tracker):
    """Fail the test that leaves a write transaction open, naming it."""
    # Only connections opened by this test are the test's responsibility.
    _txn_guard.reset()

    yield

    if _txn_guard.GUARD_DISABLED or request.node.get_closest_marker(
        "allow_open_transaction"
    ):
        _txn_guard.reset()
        return

    leaked = _txn_guard.open_write_transactions()
    if not leaked:
        _txn_guard.reset()
        return

    # Report WHERE each leaked connection was opened. Naming only the test that
    # finished blames the wrong one whenever a background thread opens the
    # connection mid-test — which is how a pure HTTP test that touches no
    # database at all came to be reported as leaking.
    #
    # Read the origins BEFORE reset(): reset() clears the origin registry, so
    # describing the connections afterwards reports "(origin not recorded)" for
    # every one of them and the diagnostic is silently a no-op.
    origins = chr(10).join(_txn_guard.describe_origin(c) for c in leaked)

    # Roll back first: without this every subsequent test in the run would see
    # the same open transaction and fail, burying the real culprit.
    for conn in leaked:
        try:
            conn.rollback()
        except sqlite3.Error:  # pragma: no cover - connection died mid-teardown
            pass
    _txn_guard.reset()

    pytest.fail(
        f"Transaction leak: {request.node.nodeid} finished with "
        f"{len(leaked)} SQLite connection(s) holding an uncommitted write "
        f"transaction. Commit, roll back, or close the connection before the "
        f"test ends (the guard rolled them back so later tests are unaffected). "
        f"If the open transaction is intentional, mark the test with "
        f"@pytest.mark.allow_open_transaction.{chr(10)}{chr(10)}"
        f"Opened at:{chr(10)}{origins}",
        pytrace=False,
    )


# ---------------------------------------------------------------------------
# No live LLM calls during tests
# ---------------------------------------------------------------------------
#
# The suite could hang indefinitely and abort naming an unrelated file. Root
# cause: `chat_response` and friends resolve to `claude-cli` via CLILLMProvider
# with supports_thinking=True, so any test reaching an un-mocked
# `router.invoke(...)` SPAWNS A SUBPROCESS and waits on a thinking-mode model.
# Nothing prevented that.
#
# It explains the symptoms exactly: each suite passes alone, because its own
# mocks cover the paths it exercises; combined runs hang, because a path one
# suite never reaches is reached after another suite has primed the state. And
# because pytest-timeout's only method on Windows is `thread`, it kills the
# interpreter rather than failing one test, so the report blames whatever
# happened to be collected nearby.
#
# The guard patches LLMProvider.invoke / invoke_streaming — the single abstract
# chokepoint EVERY provider implements. Patching there rather than LLMRouter
# matters: a test that already mocks the router is untouched, while one that
# falls through to a real provider fails immediately with a named error instead
# of hanging the run.
#
# Escape hatches, in order of preference:
#   @pytest.mark.live            a test that genuinely needs a real model
#   ICDEV_ALLOW_LIVE_LLM=1       a deliberate live run of the whole suite


class LiveLLMCallInTest(RuntimeError):
    """Raised when a test reaches a real LLM provider.

    Not a failure of the model — a failure to mock. The message names the
    provider and model so the offending call site is obvious.
    """


def _live_llm_allowed(request) -> bool:
    if os.environ.get("ICDEV_ALLOW_LIVE_LLM", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    return request.node.get_closest_marker("live") is not None


@pytest.fixture(autouse=True)
def _no_live_llm_calls(request, monkeypatch):
    """Fail fast instead of hanging when a test reaches a real provider."""
    if _live_llm_allowed(request):
        return

    try:
        from tools.llm.provider import LLMProvider
    except Exception:  # noqa: BLE001 — provider layer optional in some checkouts
        return

    def _refuse(self, req, model_id="", model_config=None, *a, **k):
        raise LiveLLMCallInTest(
            f"Test reached a LIVE LLM provider "
            f"({type(self).__name__} / {model_id or 'unknown model'}). "
            "Mock the router or the provider for this path. If the test genuinely "
            "needs a real model, mark it @pytest.mark.live; to run the whole suite "
            "against live models set ICDEV_ALLOW_LIVE_LLM=1.\n"
            "Left un-mocked this spawns a thinking-mode CLI subprocess and hangs "
            "the run, which pytest-timeout resolves by killing the interpreter and "
            "blaming an unrelated file."
        )

    monkeypatch.setattr(LLMProvider, "invoke", _refuse, raising=False)
    monkeypatch.setattr(LLMProvider, "invoke_streaming", _refuse, raising=False)


# ---------------------------------------------------------------------------
# No live branch-protection reads (task-det-295a9bb95e)
# ---------------------------------------------------------------------------
#
# pr_watcher / merge_readiness resolve the forge's REQUIRED-check set through
# `gh api .../branches/<default>/protection`. A test that builds a PRWatcher
# without injecting a runner must not reach the live forge: on a developer
# machine with gh auth it resolves the REAL set (Lint / Test / Security Scan /
# Helm Lint) and every fixture PR -- whose checks are named `ci`, `build`,
# `Test`... -- reads as awaiting checks that will never report, while the same
# test passes on a CI runner with no gh auth. Split-by-environment is the
# worst failure shape a suite can have. The stub answers "not protected", which
# resolves to None -- every check counts, the behaviour the fixtures assume.
# A test that wants the resolver exercised injects its own runner.


@pytest.fixture(autouse=True)
def _no_live_branch_protection_reads(monkeypatch):
    module = sys.modules.get("tools.ci.merge_readiness")
    if module is None:
        yield
        return

    def _not_protected(cmd, **kw):
        return types.SimpleNamespace(
            returncode=1, stdout='{"message": "Branch not protected (test stub)"}',
            stderr="")

    monkeypatch.setattr(module, "_DEFAULT_GH_RUNNER", _not_protected, raising=False)
    yield


# ---------------------------------------------------------------------------
# No chat agent loops surviving a test
# ---------------------------------------------------------------------------
#
# ChatManager.create_context spawns a daemon thread per context and only
# close_context stops one -- and even that never joins. A test that creates a
# context and does not close it leaves a loop polling on a 0.1s sleep for the
# rest of the session, writing task rows, message rows and budget usage while
# LATER tests run.
#
# The damage is misattribution rather than noise: work from an abandoned thread
# lands during whichever test is executing, and a transaction it holds blocks
# DDL on other connections until the busy timeout expires. That is the same
# cross-test interference behind the suite hang, reached by another route.
#
# Guarded on sys.modules so this costs nothing for the vast majority of tests
# that never touch chat: importing chat_manager here would drag the dashboard
# import graph into every test in the suite.


@pytest.fixture(autouse=True)
def _reset_cortex_response_cache():
    """Drop the Cortex response cache around every test (ctx-perf-06).

    The cache is a process-wide singleton and is now enabled by default, so
    without this a facade call leaks its answer into every LATER test that
    issues an identical call — the second test then asserts against the first
    test's double instead of its own. Cross-call reuse is the feature in
    production and pollution in a suite; reset here rather than weakening it.

    Read out of sys.modules rather than imported: a checkout without the cortex
    package must not fail collection over a cache reset, and an unimported cache
    has nothing to drop. Both dotted names are swept — `tools.cortex.cache` and
    `icdev.tools.cortex.cache` can be DISTINCT module objects with their own
    singletons, so resetting one leaves the other warm.
    """
    def _drop():
        for name in ("tools.cortex.cache", "icdev.tools.cortex.cache"):
            module = sys.modules.get(name)
            if module is not None:
                module.reset()

    _drop()
    yield
    _drop()


@pytest.fixture(autouse=True)
def _stop_chat_agent_loops():
    """Stop any chat agent loops a test leaves running."""
    yield

    module = sys.modules.get("tools.dashboard.chat_manager")
    if module is None:
        return

    manager = getattr(module, "chat_manager", None)
    shutdown = getattr(manager, "shutdown", None)
    if shutdown is None:
        return

    try:
        shutdown(timeout=2.0)
    except Exception:  # noqa: BLE001 — teardown must never fail a passing test
        pass


# -- NDC route fixtures (R22b/R33): an NDC canvas database built once per module and
# copied per test, and a Flask app with the misc + peering routes and a settable
# verified user. Shared by tests/test_ndc_party_approval.py and
# tests/test_ndc_sibling_holes.py -- here, not imported across test modules (F811).
@pytest.fixture(scope="module")
def _template_db(tmp_path_factory):
    """The NDC schema is large; build it once and copy it per test."""
    from tools.network.db import init_db as nc_init
    path = tmp_path_factory.mktemp("ndc") / "template.db"
    saved = (nc_init._NC_BACKEND, nc_init.DB_PATH)
    nc_init._NC_BACKEND, nc_init.DB_PATH = "sqlite", path
    try:
        nc_init.init_db()
    finally:
        nc_init._NC_BACKEND, nc_init.DB_PATH = saved
    return path


@pytest.fixture()
def ndc(tmp_path, monkeypatch, _template_db):
    import shutil

    from tools.network.db import init_db as nc_init
    shutil.copy(_template_db, tmp_path / "nc.db")
    monkeypatch.setattr(nc_init, "_NC_BACKEND", "sqlite")
    monkeypatch.setattr(nc_init, "DB_PATH", tmp_path / "nc.db")
    from tools.network.routes import misc, peering_inventory

    users = {}

    from flask import Blueprint, Flask, g

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if users.get("now"):
            g.current_user = users["now"]

    bp = Blueprint("ndc_r22b", __name__)
    misc.register_misc_routes(bp)
    peering_inventory.register_peering_inventory_routes(bp)
    app.register_blueprint(bp)

    def as_user(uid, role="isso"):
        users["now"] = {"id": uid, "role": role}
        c = app.test_client()
        with c.session_transaction() as s:
            s["user_id"] = uid
        return c

    def grant(uid, org):
        r = as_user("root", "admin").post("/api/org-memberships",
                                          json={"user_id": uid, "org_name": org, "event": "grant"})
        assert r.status_code == 201, r.get_data(as_text=True)

    return as_user, grant, nc_init, tmp_path / "nc.db"


# --- DIAGNOSTIC (throwaway branch feature-diag-unraisable-2761; never merged) ---
_DIAG = []


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    import sys as _s
    import traceback as _tb
    _prev = _s.unraisablehook

    def _hook(u):
        try:
            depth, f = 0, _s._getframe()
            while f is not None:
                depth, f = depth + 1, f.f_back
            o = u.object
            _DIAG.append(
                f"DIAG obj={type(o).__module__}.{type(o).__qualname__} err_msg={u.err_msg!r} "
                f"exc={getattr(u.exc_type, '__name__', u.exc_type)}: {str(u.exc_value)[:160]!r} "
                f"depth={depth} limit={_s.getrecursionlimit()} "
                f"tb={[(fr.filename.rsplit('/', 2)[-1], fr.lineno, fr.name) for fr in _tb.extract_tb(u.exc_traceback)[-4:]]}")
        except BaseException as e:  # noqa: BLE001 -- diagnostic only
            _DIAG.append(f"DIAG failed: {e!r}")
        return _prev(u)
    _s.unraisablehook = _hook


def pytest_terminal_summary(terminalreporter):
    for line in _DIAG[:6]:
        terminalreporter.write_line(line[:600])
