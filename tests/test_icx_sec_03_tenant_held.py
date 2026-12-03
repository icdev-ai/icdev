# CUI // SP-CTI
"""Modernisation records, the vulnerability twin and decision steps held to their tenant everywhere (icx-sec-03).

An independent review of icx-sec-02 (#2656) found these still crossing tenants; each clause is a test here, and each
fails on the code before this card:

  1. modernisation records: the Modernisation page's application list, every /migration-canvas/api/modernisation
     route, /api/migration (stats, assessments, plans, a plan, its progress, assess, record strategy), the executive,
     cost and IaC dashboards, the CAM project routes and the MCP modernisation tools hold to the project's tenant and
     the reader's clearance; a hidden item answers byte for byte as an unknown one and writes nothing;
  2. the vulnerability discovery twin (/vulnresearch/api/twin) is judged per reader, the recorded platform
     observation names the synthetic benchmark only, and a recorded envelope served to a reader keeps only the
     findings that reader may follow;
  3. /decisions/api/steps filters before it limits: another tenant's busy ledger never starves the reader's page,
     and a different ``limit`` reveals nothing about hidden steps;
  4. ``declared.spend`` with a reader answers a hidden step exactly as an unknown one;
  5. a CLI project takes the CLI's configured tenant (a shared install refuses none), and an admin assigns an
     existing project's tenant with a recorded, audited tool -- never a guess.

People are labelled test persons (synthetic); orgs are syn-sec02-a / syn-sec02-b (the icx-sec-02 world).
"""
from __future__ import annotations

import sqlite3

import pytest
from flask import Blueprint, Flask, g

from tests._schema_compat import ensure_tables
from tests.test_icx_sec_02_item_rules import (  # noqa: F401 — fixtures, reused
    A,
    A_CO,
    B,
    B_CO,
    LOW,
    ORG_A,
    ORG_B,
    _agent,
    people,
    reader,
    single_tenant,
    vr_world,
    world,
)

# The columns the routes read, beyond the icx-sec-02 world's (ensure_tables adds what is missing).
_DDL = (
    "CREATE TABLE IF NOT EXISTS legacy_components (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL, name TEXT NOT NULL, component_type TEXT NOT NULL, file_path TEXT NOT NULL, qualified_name TEXT)",
    "CREATE TABLE IF NOT EXISTS legacy_dependencies (id INTEGER PRIMARY KEY AUTOINCREMENT, legacy_app_id TEXT NOT NULL, source_component_id TEXT NOT NULL, target_component_id TEXT, dependency_type TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS migration_assessments (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL, component_id TEXT, assessment_scope TEXT DEFAULT 'application', rehost_score REAL DEFAULT 0.0, replatform_score REAL DEFAULT 0.0, refactor_score REAL DEFAULT 0.0, rearchitect_score REAL DEFAULT 0.0, repurchase_score REAL DEFAULT 0.0, retire_score REAL DEFAULT 0.0, retain_score REAL DEFAULT 0.0, recommended_strategy TEXT, cost_estimate_hours REAL, risk_score REAL DEFAULT 0.0, timeline_weeks INTEGER, ato_impact TEXT, tech_debt_reduction REAL DEFAULT 0.0, evidence TEXT, assessed_at TEXT)",
    "CREATE TABLE IF NOT EXISTS migration_plans (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL, plan_name TEXT NOT NULL, strategy TEXT NOT NULL, target_language TEXT, target_framework TEXT, target_database TEXT, target_architecture TEXT, migration_approach TEXT, total_tasks INTEGER DEFAULT 0, completed_tasks INTEGER DEFAULT 0, status TEXT DEFAULT 'draft', estimated_hours REAL, actual_hours REAL, start_date TEXT, target_date TEXT, completion_date TEXT, created_at TEXT, updated_at TEXT)",
    "CREATE TABLE IF NOT EXISTS migration_tasks (id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, task_type TEXT NOT NULL, title TEXT NOT NULL, description TEXT, priority TEXT, status TEXT, pi_number TEXT, assigned_to TEXT, estimated_hours REAL, actual_hours REAL, output_path TEXT, created_at TEXT, completed_at TEXT)",
    "CREATE TABLE IF NOT EXISTS migration_progress (id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, pi_number TEXT, snapshot_type TEXT, tasks_total INTEGER, tasks_completed INTEGER, tasks_in_progress INTEGER, tasks_blocked INTEGER, components_migrated INTEGER, components_remaining INTEGER, apis_migrated INTEGER, tables_migrated INTEGER, test_coverage REAL, compliance_score REAL, hours_spent REAL, notes TEXT, created_at TEXT)",
    "CREATE TABLE IF NOT EXISTS migration_artifacts (id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id TEXT NOT NULL, task_id TEXT, artifact_type TEXT NOT NULL, file_path TEXT, file_hash TEXT, description TEXT, created_at TEXT)",
)
APPS = ("app-a", "app-b", "app-none", "app-secret")


@pytest.fixture()
def mdz(request, monkeypatch):
    """The icx-sec-02 world (app-a org A, app-b org B, app-none no tenant, app-secret org A at SECRET), with the
    columns the dashboards read, one task, progress snapshot and IaC artifact per plan, and every dashboard pointed
    at the test database."""
    import importlib

    db = request.getfixturevalue("world")    # the icx-sec-02 world (imported above), asked for by name
    conn = sqlite3.connect(str(db))
    try:
        ensure_tables(conn, _DDL)
        for i, app in enumerate(APPS):
            conn.execute("UPDATE migration_assessments SET assessment_scope = 'application', cost_estimate_hours = 100, "
                         "risk_score = ?, ato_impact = 'high', timeline_weeks = 4, assessed_at = ? WHERE id = ?",
                         (0.1 * (i + 1), f"2026-12-0{i + 1}T00:00:00", f"as-{app}"))
            conn.execute("UPDATE migration_plans SET status = 'in_progress', estimated_hours = 10, actual_hours = 5, "
                         "created_at = ? WHERE id = ?", (f"2026-12-0{i + 1}T00:00:00", f"pl-{app}"))
            conn.execute("INSERT INTO migration_tasks (id, plan_id, task_type, title, status) "
                         "VALUES (?, ?, 'code', 'task (synthetic)', 'completed')", (f"t-{app}", f"pl-{app}"))
            conn.execute("INSERT INTO migration_progress (id, plan_id, tasks_total, tasks_completed, created_at) "
                         "VALUES (?, ?, 2, 1, ?)", (f"pr-{app}", f"pl-{app}", f"2026-12-0{i + 1}T00:00:00"))
            conn.execute("INSERT INTO migration_artifacts (plan_id, artifact_type, file_path, description) "
                         "VALUES (?, 'schema_ddl', ?, 'aws_govcloud')", (f"pl-{app}", f"{app}-secret-path.sql"))
        conn.commit()
    finally:
        conn.close()
    from pathlib import Path

    for name in ("tools.dashboard.api.migration", "tools.dashboard.api.executive",
                 "tools.dashboard.api.migration_cost", "tools.dashboard.api.iac"):
        monkeypatch.setattr(importlib.import_module(name), "DB_PATH", Path(db))
    return db


def _client(user, *blueprints):
    app = Flask(__name__)
    app.config["TESTING"] = True

    @app.before_request
    def _auth():
        g.current_user = dict(user) if user else None

    for bp, kw in blueprints:
        app.register_blueprint(bp, **kw)
    return app.test_client()


def _modernisation(user):
    from tools.migration_canvas.modernisation import register_modernisation_routes

    bp = Blueprint("migration_canvas", __name__)
    register_modernisation_routes(bp, lambda f: f)
    return _client(user, (bp, {"url_prefix": "/migration-canvas"}))


def _migration(user):
    from tools.dashboard.api.migration import migration_api

    return _client(user, (migration_api, {"name": f"migration_api_{user['id'] if user else 'none'}"}))


def _same(resp_hidden, resp_unknown, hidden_id: str, unknown_id: str) -> None:
    assert resp_hidden.status_code == resp_unknown.status_code, (resp_hidden.get_data(as_text=True),
                                                                 resp_unknown.get_data(as_text=True))
    assert resp_hidden.get_data(as_text=True).replace(hidden_id, "<id>") == \
        resp_unknown.get_data(as_text=True).replace(unknown_id, "<id>")


def _steps(db) -> int:
    return sqlite3.connect(str(db)).execute("SELECT COUNT(*) FROM wf_decision_steps").fetchone()[0]


# ── 1. modernisation records ─────────────────────────────────────────────────


def test_the_modernisation_app_list_is_the_readers_own_within_clearance(mdz):
    def ids(user):
        return [a["id"] for a in _modernisation(user).get("/migration-canvas/api/modernisation/apps").get_json()["apps"]]

    assert ids(A) == ["app-a"], "org A at CUI: not org B's, not the tenant-less one, not its own SECRET project's"
    assert ids(B) == ["app-b"]
    assert ids(LOW) == [], "cleared below the project's marking"
    assert ids(None) == [], "no reader sees nothing"
    body = _modernisation(A).get("/migration-canvas/api/modernisation/apps").get_data(as_text=True)
    assert "app-b" not in body and "app-secret" not in body and "as-app-b" not in body


@pytest.mark.parametrize("method,path,body", [
    ("get", "/migration-canvas/api/modernisation/apps/{}/waves", None),
    ("get", "/migration-canvas/api/modernisation/apps/{}/bundle", None),
    ("get", "/migration-canvas/api/modernisation/apps/{}/features", None),
    ("get", "/migration-canvas/api/modernisation/apps/{}/refactor-jobs", None),
    ("get", "/migration-canvas/api/modernisation/apps/{}/cloud-native", None),
    ("get", "/migration-canvas/api/modernisation/apps/{}/ivv", None),
    ("get", "/migration-canvas/api/modernisation/apps/{}/migration-bom", None),
    ("post", "/migration-canvas/api/modernisation/apps/{}/capacity/review",
     {"decision": "approve", "reason": "r", "digest": "x"}),
    ("post", "/migration-canvas/api/modernisation/apps/{}/processes/p1/review",
     {"decision": "confirm", "reason": "r", "signature_digest": "x"}),
    ("post", "/migration-canvas/api/modernisation/apps/{}/ivv/signoff", {"decision": "sign", "reason": "r",
                                                                         "digest": "x"}),
])
def test_a_route_naming_a_hidden_application_answers_as_an_unknown_one(mdz, method, path, body):
    before = _steps(mdz)
    for user, hidden in ((A, "app-b"), (A, "app-secret"), (B, "app-a"), (LOW, "app-a")):
        c = _modernisation(user)
        _same(getattr(c, method)(path.format(hidden), json=body),
              getattr(c, method)(path.format("app-zz-unknown"), json=body), hidden, "app-zz-unknown")
    assert _steps(mdz) == before, "a hidden application's route took no step"


def test_approving_another_tenants_cam_job_answers_as_an_unknown_job_and_takes_no_step(mdz):
    before = _steps(mdz)
    c = _modernisation(A_CO)
    path = "/migration-canvas/api/modernisation/refactor-jobs/{}/approve"
    _same(c.post(path.format("job-b"), json={"decision": "approve", "reason": "r"}),
          c.post(path.format("job-zz"), json={"decision": "approve", "reason": "r"}), "job-b", "job-zz")
    assert _steps(mdz) == before


def test_the_migration_api_lists_counts_and_pages_only_the_readers_records(mdz):
    a = _migration(A)
    got = a.get("/api/migration/assessments").get_json()
    assert [x["id"] for x in got["assessments"]] == ["as-app-a"] and got["total"] == 1
    plans = a.get("/api/migration/plans").get_json()
    assert [x["id"] for x in plans["plans"]] == ["pl-app-a"] and plans["total"] == 1
    stats = a.get("/api/migration/stats").get_json()
    assert stats["total_assessments"] == 1 and stats["plans_by_status"] == {"in_progress": 1}
    assert stats["tasks_by_status"] == {"completed": 1} and stats["strategy_distribution"] == {"rehost": 1}
    none = _migration(None).get("/api/migration/stats").get_json()
    assert none["total_assessments"] == 0 and none["plans_by_status"] == {}
    b = _migration(B).get("/api/migration/assessments?per_page=1&page=1").get_json()
    assert [x["id"] for x in b["assessments"]] == ["as-app-b"] and b["total"] == 1


@pytest.mark.parametrize("method,path,hidden,unknown,body", [
    ("get", "/api/migration/plans/{}", "pl-app-b", "pl-zz", None),
    ("get", "/api/migration/plans/{}/progress", "pl-app-b", "pl-zz", None),
    ("get", "/api/migration/plans/{}", "pl-app-secret", "pl-zz", None),
    ("post", "/api/migration/assessments/{}/strategy", "as-app-b", "as-zz",
     {"decision": "record", "strategy": "rehost", "reason": "r"}),
])
def test_a_migration_route_naming_a_hidden_item_answers_as_an_unknown_one(mdz, method, path, hidden, unknown, body):
    before = _steps(mdz)
    c = _migration(A)
    _same(getattr(c, method)(path.format(hidden), json=body), getattr(c, method)(path.format(unknown), json=body),
          hidden, unknown)
    assert _steps(mdz) == before
    assert _migration(B).get("/api/migration/plans/pl-app-b").status_code == 200


def test_assessing_another_tenants_application_writes_nothing_and_answers_as_unknown(mdz, monkeypatch):
    import importlib

    calls = []
    sra = importlib.import_module("tools.modernization.seven_r_assessor")
    real = sra.run_seven_r_assessment

    def spy(p, app):
        calls.append(app)
        return real(p, app)

    monkeypatch.setattr(sra, "run_seven_r_assessment", spy)
    c = _migration(A)
    hid = c.post("/api/migration/assess", json={"project_id": "p-a", "app_id": "app-b"})
    unk = c.post("/api/migration/assess", json={"project_id": "p-a", "app_id": "app-zz"})
    _same(hid, unk, "app-b", "app-zz")
    assert "app-b" not in calls, "the assessor never ran on another tenant's application"


def test_the_executive_cost_and_iac_dashboards_hold_to_the_reader(mdz):
    from tools.dashboard.api.executive import executive_api
    from tools.dashboard.api.iac import iac_api
    from tools.dashboard.api.migration_cost import migration_cost_api

    bps = ((executive_api, {}), (migration_cost_api, {}), (iac_api, {}))
    a, none = _client(A, *bps), _client(None, *bps)
    s = a.get("/api/executive/migration-summary").get_json()
    assert (s["total_assessments"], s["total_plans"], s["total_tasks"], s["ato_high_critical"]) == (1, 1, 1, 1)
    assert none.get("/api/executive/migration-summary").get_json()["total_assessments"] == 0
    t = a.get("/api/executive/migration-trend").get_json()
    assert [p["id"] for p in t["plans"]] == ["pl-app-a"] and {x["plan_id"] for x in t["snapshots"]} == {"pl-app-a"}
    assert a.get("/api/executive/strategy-summary").get_json()["total_assessed"] == 1
    assert [x["id"] for x in a.get("/api/migration-cost/estimate").get_json()["apps"]] == ["as-app-a"]
    assert a.get("/api/migration-cost/portfolio").get_json()["total_apps"] == 1
    hid = a.get("/api/migration-cost/comparison?legacy_app_id=app-b").get_data(as_text=True)
    unk = a.get("/api/migration-cost/comparison?legacy_app_id=app-zz").get_data(as_text=True)
    assert hid.replace("app-b", "<id>") == unk.replace("app-zz", "<id>")
    iac = a.get("/api/iac/artifacts").get_json()
    assert [x["plan_id"] for x in iac["artifacts"]] == ["pl-app-a"] and iac["total"] == 1
    assert a.get("/api/iac/stats").get_json()["total_artifacts"] == 1
    other = [x["id"] for x in _client(B, *bps).get("/api/iac/artifacts").get_json()["artifacts"]]
    assert a.get(f"/api/iac/artifacts/{other[0]}").get_data(as_text=True) == \
        a.get("/api/iac/artifacts/999999").get_data(as_text=True)


def test_an_agent_sees_no_tenants_modernisation_records_through_mcp(mdz):
    import json

    from tools.mcp import gap_handlers

    assert gap_handlers.handle_modernisation_seven_r({})["assessments"] == []
    for fn in (gap_handlers.handle_modernisation_waves_jobs, gap_handlers.handle_modernisation_bundle,
               gap_handlers.handle_modernisation_features, gap_handlers.handle_modernisation_wave_schedule,
               gap_handlers.handle_modernisation_survivor_ivv, gap_handlers.handle_modernisation_cloud_native,
               gap_handlers.handle_modernisation_seven_r):
        hid = json.dumps(fn({"app_id": "app-a"}), sort_keys=True, default=str).replace("app-a", "<id>")
        unk = json.dumps(fn({"app_id": "app-zz"}), sort_keys=True, default=str).replace("app-zz", "<id>")
        assert hid == unk, fn.__name__


def test_the_cam_project_routes_hold_to_the_cam_projects_tenant(mdz, monkeypatch, tmp_path):
    monkeypatch.setenv("ICDEV_MIGRATION_CANVAS_ENABLED", "true")
    monkeypatch.setenv("ICDEV_AUTH_BYPASS", "true")
    monkeypatch.setenv("MC_STORAGE_BACKEND", "sqlite")
    import os

    mc = sqlite3.connect(os.environ["MC_DB_PATH"])
    ensure_tables(mc, ("CREATE TABLE IF NOT EXISTS mc_refactor_jobs (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, component_name TEXT NOT NULL, refactor_type TEXT NOT NULL, status TEXT, output_path TEXT, completed_at TEXT, params_json TEXT, artifacts_json TEXT, created_at TEXT)",))
    mc.commit()
    mc.close()
    from tools.migration_canvas.blueprint import create_migration_blueprint

    bp = create_migration_blueprint()
    a = _client(A, (bp, {"url_prefix": "/migration-canvas"}))
    for path in ("/migration-canvas/api/projects/{}/refactor-jobs", "/migration-canvas/api/projects/{}",
                 "/migration-canvas/api/projects/{}/refactor-jobs/job-b"):
        _same(a.get(path.format("mc-b")), a.get(path.format("mc-zz")), "mc-b", "mc-zz")
    jobs = a.get("/migration-canvas/api/projects/mcp-app-a/refactor-jobs").get_json()
    assert [j["id"] for j in jobs["jobs"]] == ["job-a"], "mcp-app-a is app-a's, so org A's"
    run_h = a.post("/migration-canvas/api/projects/mc-b/refactor-jobs/job-b/run")
    run_u = a.post("/migration-canvas/api/projects/mc-zz/refactor-jobs/job-b/run")
    _same(run_h, run_u, "mc-b", "mc-zz")


# ── 2. the vulnerability discovery twin ──────────────────────────────────────


def _vr(user):
    from tools.vulnresearch.blueprint import vr_bp

    return _client(user, (vr_bp, {}))


def test_the_vulnresearch_twin_is_judged_per_reader_and_the_platform_names_only_the_benchmark(request, monkeypatch):
    from tools.vulnresearch import targets
    from tools.vulnresearch.twin import twin_evidence

    tid = request.getfixturevalue("vr_world")["target_id"]
    real = targets.benchmark_pin
    monkeypatch.setattr(targets, "benchmark_pin", lambda cfg=None: (real(cfg)[0], "0" * 64))  # not synthetic now
    a, b = _vr(A).get("/vulnresearch/api/twin"), _vr(B).get("/vulnresearch/api/twin")
    assert a.status_code == b.status_code == 200
    assert a.get_json()["summary"]["targets"] == 1
    # the console renders the canonical envelope: violations, each with its thread (tests/e2e/vuln_discovery.spec.ts)
    assert isinstance(a.get_json()["violations"], list) and all(v["thread_id"] for v in a.get_json()["violations"])
    assert a.get_json()["extra"]["recorded"] is False
    assert b.get_json()["summary"]["targets"] == 0 and b.get_json()["held_back"] == 1
    assert tid not in b.get_data(as_text=True) and "bench (synthetic)" not in b.get_data(as_text=True)
    assert _vr({"id": "svc", "role": "service"}).get("/vulnresearch/api/twin").status_code == 401
    platform = twin_evidence()
    assert platform["targets"] == [] and platform["held_back"] == 1 and platform["scope"] == "platform"
    monkeypatch.setattr(targets, "benchmark_pin", real)
    if real()[1]:
        assert [t["target_id"] for t in twin_evidence()["targets"]] == [tid], "the synthetic benchmark is named"


def test_a_recorded_envelope_served_to_a_reader_keeps_only_findings_they_may_follow(request):
    from tools.twin_core import governance

    thread = f"vulnresearch:{request.getfixturevalue('vr_world')['event_id']}"
    env = {"verdict": "fail", "violations": [{"rule_id": "x", "message": "bench (synthetic): leaked name",
                                              "thread_id": thread},
                                             {"rule_id": "y", "message": "open", "thread_id": "config:args/x@ab"}],
           "extra": {"observation_id": "tgo-1"}}
    assert governance.held_envelope(env, governance.ALL_FINDINGS) is env
    mine = governance.held_envelope(env, reader(A))
    assert [v["rule_id"] for v in mine["violations"]] == ["x", "y"] and mine["extra"]["held_back"] == 0
    theirs = governance.held_envelope(env, reader(B))
    assert [v["rule_id"] for v in theirs["violations"]] == ["y"] and theirs["extra"]["held_back"] == 1
    assert "leaked name" not in str(theirs)
    assert [v["rule_id"] for v in governance.held_envelope(env, None)["violations"]] == ["y"]


# ── 3, 4. decision steps ─────────────────────────────────────────────────────


def _prop(subject, actor, tid="decl-wft-cortex-award"):
    from tools.workflow_hitl import declared

    surface = declared.load_templates()[tid]["decides"][0]
    return declared.propose(tid, surface=surface, subject=subject, payload={"s": subject}, actor=actor)["step_id"]


def test_a_busy_tenant_never_starves_anothers_page_and_limit_reveals_nothing(request):
    from tools.workflow_hitl import declared

    request.getfixturevalue("world")

    mine = [_prop(f"opp-a-{i}", A) for i in range(2)]
    for i in range(30):                                   # org B's later, busier ledger
        _prop(f"opp-b-{i}", B)
    got = [s["step_id"] for s in declared.list_steps(limit=5, reader=reader(A))]
    assert sorted(got) == sorted(mine), "filtered before the limit: org B's 30 newer steps do not push A's off"
    for n in (1, 2, 3, 50, 1000):
        page = [s["step_id"] for s in declared.list_steps(limit=n, reader=reader(A))]
        assert page == got[:n], n
    assert len(declared.list_steps(limit=7, reader=reader(B))) == 7
    assert len(declared.list_steps(limit=2000)) >= 32, "an in-process caller sees every step"
    pend = declared.list_steps(status="pending", limit=1, reader=reader(A))
    assert len(pend) == 1 and pend[0]["step_id"] in mine


def test_spending_a_hidden_step_answers_as_an_unknown_one(request):
    from tools.workflow_hitl import declared

    request.getfixturevalue("world")

    sid = _prop("opp-b-spend", B)
    declared.decide(sid, decision="accept", reason="ok", actor=B_CO, reader=reader(B_CO))
    unknown = "step-" + "0" * 16

    def spend(step, who):
        try:
            declared.spend(step, template_id="decl-wft-cortex-award", surface="x", payload={"s": "opp-b-spend"},
                           actor=who, reader=reader(who))
        except declared.StepRefused as exc:
            return exc.status, exc.code, str(exc).replace(step, "<id>")
        return "spent"

    assert spend(sid, A_CO) == spend(unknown, A_CO)
    assert spend(sid, A_CO)[1] == "not_decided"
    assert spend(sid, B_CO)[1] == "wrong_surface", "the step's own org reads its real state"


# ── 5. a project's tenant ────────────────────────────────────────────────────


def _project_db(db):
    import importlib

    conn = sqlite3.connect(str(db))
    try:
        importlib.import_module("tools.db.migrations.20261203000000_projects_tenant.up").up(conn)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(dashboard_users)")}
        if "tenant_id" not in cols:
            conn.execute("ALTER TABLE dashboard_users ADD COLUMN tenant_id TEXT")
        conn.execute("INSERT OR IGNORE INTO dashboard_users (id, email, display_name, role, status, tenant_id) "
                     "VALUES ('u-sec03-admin', 'admin-sec03@syn.test', 'Admin (synthetic)', 'admin', 'active', NULL)")
        conn.execute("INSERT OR IGNORE INTO dashboard_users (id, email, display_name, role, status, tenant_id) "
                     "VALUES ('u-sec03-dev', 'dev-sec03@syn.test', 'Dev (synthetic)', 'developer', 'active', ?)",
                     (ORG_A,))
        conn.execute("INSERT OR IGNORE INTO dashboard_users (id, email, display_name, role, status, tenant_id) "
                     "VALUES ('u-sec03-dev-b', 'dev-b-sec03@syn.test', 'Dev B (synthetic)', 'developer', 'active', ?)",
                     (ORG_B,))
        conn.execute("INSERT INTO projects (id, name, type, directory_path, created_by) "
                     "VALUES ('p-sec03-cli', 'cli project (synthetic)', 'webapp', '', 'icdev-cli')")
        conn.commit()
    finally:
        conn.close()


def test_a_cli_project_takes_the_clis_tenant_and_a_shared_install_refuses_none(wf_db, monkeypatch, tmp_path):
    from tools.project import project_create

    _project_db(wf_db)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project_create, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.delenv("ICDEV_SAAS_MODE", raising=False)
    monkeypatch.delenv("ICDEV_MULTI_TENANT", raising=False)
    monkeypatch.setenv("ICDEV_CLI_TENANT", ORG_B)
    pid = project_create.create_project("sec03 cli (synthetic)", skip_scaffold=True)["project_id"]
    db = sqlite3.connect(str(wf_db))
    assert db.execute("SELECT tenant_id, created_by FROM projects WHERE id = ?", (pid,)).fetchone() == (ORG_B,
                                                                                                         "icdev-cli")
    monkeypatch.delenv("ICDEV_CLI_TENANT")
    pid = project_create.create_project("sec03 single (synthetic)", skip_scaffold=True)["project_id"]
    assert db.execute("SELECT tenant_id FROM projects WHERE id = ?", (pid,)).fetchone() == (None,)
    monkeypatch.setenv("ICDEV_MULTI_TENANT", "true")
    n = db.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    with pytest.raises(ValueError, match="shared install"):
        project_create.create_project("sec03 shared (synthetic)", skip_scaffold=True)
    assert db.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == n, "nothing written"
    assert not (tmp_path / "projects" / "sec03-shared-synthetic").exists()


def test_an_admin_assigns_a_projects_tenant_and_it_is_audited(wf_db):
    from tools.project import project_tenant

    _project_db(wf_db)
    db = sqlite3.connect(str(wf_db))
    assert "p-sec03-cli" in {p["id"] for p in project_tenant.unassigned()}
    with pytest.raises(project_tenant.Refused, match="not an active admin"):
        project_tenant.assign("p-sec03-cli", ORG_A, by="u-sec03-dev", reason="r")
    with pytest.raises(project_tenant.Refused, match="no person belongs"):
        project_tenant.assign("p-sec03-cli", "syn-nobody", by="u-sec03-admin", reason="r")
    with pytest.raises(project_tenant.Refused, match="reason"):
        project_tenant.assign("p-sec03-cli", ORG_A, by="u-sec03-admin", reason="")
    assert db.execute("SELECT tenant_id FROM projects WHERE id = 'p-sec03-cli'").fetchone() == (None,)
    out = project_tenant.assign("p-sec03-cli", ORG_A, by="admin-sec03@syn.test", reason="org A's app (synthetic)")
    assert out["status"] == "assigned" and out["tenant_before"] is None and out["by"] == "u-sec03-admin"
    assert db.execute("SELECT tenant_id FROM projects WHERE id = 'p-sec03-cli'").fetchone() == (ORG_A,)
    row = db.execute("SELECT event_type, actor, action FROM audit_trail WHERE id = ?", (out["audit_id"],)).fetchone()
    assert row == ("project_updated", "u-sec03-admin", f"project_tenant_assigned: p-sec03-cli -> {ORG_A}")
    with pytest.raises(project_tenant.Refused, match="--reassign"):
        project_tenant.assign("p-sec03-cli", ORG_B, by="u-sec03-admin", reason="r")
    moved = project_tenant.assign("p-sec03-cli", ORG_B, by="u-sec03-admin", reason="moved (synthetic)", reassign=True)
    assert (moved["tenant_before"], moved["tenant_after"]) == (ORG_A, ORG_B)
    assert project_tenant.main(["--assign", "p-none-such", "--tenant", ORG_A, "--by", "u-sec03-admin",
                                "--reason", "r", "--json"]) == 2
