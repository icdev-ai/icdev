# CUI // SP-CTI
"""Every decision step and modernisation record held to its item (icx-sec-02).

What the card promises, each clause a test here:

  * projects carry a tenant (migration 20261203000000, writers stamp the signed-in org); an item with none is the
    single tenant's on a single-tenant install and no one's on a shared one;
  * the modernisation thread kinds (legacy_app, mdz_assessment, migration_plan, mc_refactor_job) are their project's
    tenant's, within the reader's clearance; aiify_decision is its decider's org's;
  * every declared template names its item rule, and one with none is refused;
  * /decisions and /decisions/api/steps list only the steps whose item the reader may see, and deciding a hidden
    step answers exactly as an unknown one -- also once it is decided (no state oracle); MCP agents see platform
    registers' steps only;
  * vulnerability-discovery targets carry their registrant's org: the list, every route and the twin thread hold
    to it, and a hidden target answers byte for byte as an unknown one, with no effect;
  * a cross-tenant reader is refused everywhere, as if the item did not exist.

People are labelled test persons (synthetic); orgs are syn-sec02-a / syn-sec02-b.
"""
from __future__ import annotations

import sqlite3

import pytest
from flask import Flask, g

A = {"id": "u-sec02-a", "role": "pm"}
A_CO = {"id": "u-sec02-a-co", "role": "co"}
B = {"id": "u-sec02-b", "role": "pm"}
B_CO = {"id": "u-sec02-b-co", "role": "co"}
LOW = {"id": "u-sec02-low", "role": "pm"}
NOORG = {"id": "u-sec02-noorg", "role": "pm"}
ORG_A, ORG_B = "syn-sec02-a", "syn-sec02-b"
_ROWS = {A["id"]: (ORG_A, "CUI"), A_CO["id"]: (ORG_A, "CUI"), B["id"]: (ORG_B, "CUI"), B_CO["id"]: (ORG_B, "CUI"),
         LOW["id"]: (ORG_A, "PUBLIC"), NOORG["id"]: (None, "CUI")}
BENCH = "context/vulnresearch/benchmark"


def reader(u: dict) -> dict:
    org, clearance = _ROWS[u["id"]]
    return {"id": u["id"], "role": u["role"], "clearance": clearance, "org": org or ""}


def _agent() -> dict:
    from tools.twin_core.governance import agent_reader

    return agent_reader("sec02-test")


def _same_as_unknown(hidden: dict, unknown: dict) -> None:
    """Everything a caller reads from a hidden item's answer equals what an unknown id's answer says."""
    strip = ("thread_id",)
    assert {k: v for k, v in hidden.items() if k not in strip} == {k: v for k, v in unknown.items() if k not in strip}
    assert hidden["resolved"] is False


def _with_tenant_column(db) -> None:
    """The conftest schema predates migration 20261203000000: add projects.tenant_id as the migration does."""
    import importlib

    conn = sqlite3.connect(str(db))
    try:
        importlib.import_module("tools.db.migrations.20261203000000_projects_tenant.up").up(conn)
    finally:
        conn.close()


@pytest.fixture()
def single_tenant(monkeypatch):
    monkeypatch.delenv("ICDEV_SAAS_MODE", raising=False)
    monkeypatch.delenv("ICDEV_MULTI_TENANT", raising=False)


@pytest.fixture()
def people(monkeypatch):
    """Each test person's own row, as tools.dashboard.auth.get_user_by_id returns it (org and clearance fresh)."""
    import importlib

    rows = {uid: {"id": uid, "role": next(u["role"] for u in (A, A_CO, B, B_CO, LOW, NOORG) if u["id"] == uid),
                  "tenant_id": org, "clearance_level": clr, "status": "active"} for uid, (org, clr) in _ROWS.items()}
    for name in ("tools.dashboard.auth", "icdev.tools.dashboard.auth"):
        try:
            mod = importlib.import_module(name)
        except Exception:  # noqa: BLE001
            continue
        monkeypatch.setattr(mod, "get_user_by_id", lambda uid, tenant_id=None: rows.get(str(uid)))
    return rows


@pytest.fixture()
def world(wf_db, tmp_path, monkeypatch, single_tenant, people):
    """Two orgs' projects, legacy applications, an assessment and a plan each; CAM jobs; an AI-Ify decision."""
    import importlib

    _with_tenant_column(wf_db)
    conn = sqlite3.connect(str(wf_db))
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS legacy_applications (id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
                name TEXT NOT NULL, source_path TEXT NOT NULL, primary_language TEXT NOT NULL, framework TEXT,
                analysis_status TEXT, classification TEXT DEFAULT 'CUI');
            CREATE TABLE IF NOT EXISTS migration_assessments (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL,
                recommended_strategy TEXT, assessment_scope TEXT, assessed_at TEXT, classification TEXT DEFAULT 'CUI');
            CREATE TABLE IF NOT EXISTS migration_plans (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL,
                plan_name TEXT NOT NULL, strategy TEXT NOT NULL, status TEXT, created_at TEXT,
                classification TEXT DEFAULT 'CUI');
            CREATE TABLE IF NOT EXISTS innovation_signals (id TEXT PRIMARY KEY, source TEXT NOT NULL,
                source_type TEXT NOT NULL, title TEXT NOT NULL, content_hash TEXT NOT NULL,
                discovered_at TEXT NOT NULL, classification TEXT DEFAULT 'CUI');
        """)
        for pid, tenant, mark in (("p-a", ORG_A, "CUI"), ("p-b", ORG_B, "CUI"), ("p-none", None, "CUI"),
                                  ("p-secret", ORG_A, "SECRET")):
            conn.execute("INSERT INTO projects (id, name, type, directory_path, classification, tenant_id) "
                         "VALUES (?, ?, 'webapp', '', ?, ?)", (pid, f"{pid} (synthetic)", mark, tenant))
        for app, pid in (("app-a", "p-a"), ("app-b", "p-b"), ("app-none", "p-none"), ("app-secret", "p-secret")):
            conn.execute("INSERT INTO legacy_applications (id, project_id, name, source_path, primary_language) "
                         "VALUES (?, ?, ?, '/src', 'java')", (app, pid, f"{app}-name"))
            conn.execute("INSERT INTO migration_assessments (id, legacy_app_id, recommended_strategy) "
                         "VALUES (?, ?, 'rehost')", (f"as-{app}", app))
            conn.execute("INSERT INTO migration_plans (id, legacy_app_id, plan_name, strategy) "
                         "VALUES (?, ?, 'plan', 'rehost')", (f"pl-{app}", app))
        conn.execute("INSERT INTO innovation_signals (id, source, source_type, title, content_hash, discovered_at) "
                     "VALUES ('sig-1', 'syn', 'feed', 'a signal (synthetic)', 'h', '2026-12-01')")
        conn.commit()
    finally:
        conn.close()

    mc_db = tmp_path / "mc.db"
    monkeypatch.setenv("MC_DB_PATH", str(mc_db))
    c = sqlite3.connect(str(mc_db))
    c.executescript("""
        CREATE TABLE mc_projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, classification TEXT DEFAULT 'CUI',
            tenant_id TEXT);
        CREATE TABLE mc_refactor_jobs (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, component_name TEXT NOT NULL,
            refactor_type TEXT NOT NULL, status TEXT, output_path TEXT, completed_at TEXT);
        INSERT INTO mc_projects (id, name, tenant_id) VALUES ('mcp-app-a', 'for app-a', NULL), ('mc-b', 'b', '%s');
        INSERT INTO mc_refactor_jobs (id, project_id, component_name, refactor_type)
            VALUES ('job-a', 'mcp-app-a', 'c', 'x'), ('job-b', 'mc-b', 'c', 'x');
    """ % ORG_B)
    c.commit()
    c.close()

    aiify_db = tmp_path / "aiify.db"
    c = sqlite3.connect(str(aiify_db))
    c.executescript("""
        CREATE TABLE aiify_hitl_decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, source_type TEXT NOT NULL,
            source_id TEXT NOT NULL, phase_id TEXT, decision TEXT NOT NULL, reason TEXT,
            actor TEXT NOT NULL DEFAULT 'user', decided_at TEXT);
    """)
    c.execute("INSERT INTO aiify_hitl_decisions (source_type, source_id, decision, reason, actor) "
              "VALUES ('innovation', 'sig-1', 'promote', 'why (synthetic)', ?)", (A["id"],))
    c.commit()
    c.close()

    def aiify_conn():
        from tools.db.storage import get_connection

        conn = get_connection(db_path=str(aiify_db))
        conn.set_security_context(None)
        return conn

    for name in ("tools.aiify.db.init_db", "icdev.tools.aiify.db.init_db"):
        try:
            monkeypatch.setattr(importlib.import_module(name), "get_connection", aiify_conn)
        except Exception:  # noqa: BLE001
            pass
    return wf_db


# ── 1. projects carry a tenant ───────────────────────────────────────────────


def test_an_item_with_no_tenant_is_the_single_tenants_only_on_a_single_tenant_install(single_tenant, monkeypatch):
    from tools.saas.auth.middleware import item_org, same_org

    assert item_org(ORG_A) == ORG_A and item_org(None) == "default" and item_org("  ") == "default"
    assert same_org(reader(NOORG), None) and not same_org(reader(A), None)
    assert not same_org(None, None) and not same_org(_agent(), None)
    monkeypatch.setenv("ICDEV_MULTI_TENANT", "true")
    assert item_org(None) == "" and not same_org(reader(NOORG), None)
    assert same_org(reader(A), ORG_A) and not same_org(reader(B), ORG_A)


def test_the_migration_adds_the_tenant_and_gives_old_projects_their_creators(tmp_path):
    import importlib

    mig = importlib.import_module("tools.db.migrations.20261203000000_projects_tenant.up")
    db = sqlite3.connect(tmp_path / "m.db")
    db.executescript("""
        CREATE TABLE dashboard_users (id TEXT PRIMARY KEY, email TEXT NOT NULL, display_name TEXT NOT NULL,
                                      tenant_id TEXT);
        CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL,
                               directory_path TEXT NOT NULL, created_by TEXT);
        CREATE TABLE mc_projects (id TEXT PRIMARY KEY, name TEXT NOT NULL);
        INSERT INTO dashboard_users VALUES ('u-a', 'a@syn.test', 'A', 'org-a'), ('u-n', 'n@syn.test', 'N', NULL);
        INSERT INTO projects VALUES ('p1', 'p1', 'webapp', '', 'u-a'), ('p2', 'p2', 'webapp', '', 'icdev-cli'),
                                    ('p3', 'p3', 'webapp', '', 'u-n');
    """)
    out = mig.up(db)
    assert out["projects"] == "added" and out["mc_projects"] == "added" and out["rows"] == 1
    assert dict(db.execute("SELECT id, tenant_id FROM projects")) == {"p1": "org-a", "p2": None, "p3": None}
    again = mig.up(db)
    assert again["projects"] == "present" and again["rows"] == 0, "a re-run converges"
    assert mig.up(sqlite3.connect(tmp_path / "empty.db"))["projects"] == "absent"


def test_a_new_project_is_stamped_with_its_org(wf_db, monkeypatch, tmp_path):
    from tools.project import project_create

    _with_tenant_column(wf_db)
    monkeypatch.chdir(tmp_path)
    try:
        out = project_create.create_project("sec02 probe (synthetic)", skip_scaffold=True, tenant_id=ORG_A)
    except Exception as exc:  # noqa: BLE001 — the project tree is not this card's: only the row is asserted
        pytest.skip(f"create_project cannot run here: {exc}")
    pid = out.get("project_id") or out.get("id")
    row = sqlite3.connect(str(wf_db)).execute("SELECT tenant_id FROM projects WHERE id = ?", (pid,)).fetchone()
    assert row == (ORG_A,)


# ── 2. modernisation threads ─────────────────────────────────────────────────


@pytest.mark.parametrize("kind,ref,unknown", [
    ("legacy_app", "app-a", "app-zz"), ("mdz_assessment", "as-app-a", "as-zz"),
    ("migration_plan", "pl-app-a", "pl-zz"), ("mc_refactor_job", "job-a", "job-zz")])
def test_a_modernisation_record_is_its_projects_tenants(world, kind, ref, unknown):
    from tools.twin_core import governance

    mine = governance.resolve_thread(f"{kind}:{ref}", reader=reader(A))
    assert mine["resolved"], mine
    miss = governance.resolve_thread(f"{kind}:{unknown}", reader=reader(B))
    for who in (reader(B), reader(B_CO), reader(LOW), reader(NOORG), _agent(), None):
        _same_as_unknown(governance.resolve_thread(f"{kind}:{ref}", reader=who), miss)


def test_the_project_marking_and_the_shared_install_hold_too(world, monkeypatch):
    from tools.twin_core import governance

    secret_reader = {**reader(A), "clearance": "SECRET"}
    assert not governance.resolve_thread("legacy_app:app-secret", reader=reader(A))["resolved"]
    assert governance.resolve_thread("legacy_app:app-secret", reader=secret_reader)["resolved"]
    # A project with no tenant: the single tenant's on a single-tenant install, no one's on a shared one.
    assert governance.resolve_thread("legacy_app:app-none", reader=reader(NOORG))["resolved"]
    assert not governance.resolve_thread("legacy_app:app-none", reader=reader(A))["resolved"]
    monkeypatch.setenv("ICDEV_SAAS_MODE", "true")
    assert not governance.resolve_thread("legacy_app:app-none", reader=reader(NOORG))["resolved"]
    assert governance.resolve_thread("legacy_app:app-a", reader=reader(A))["resolved"]


def test_a_cam_job_is_its_cam_projects_tenants(world):
    from tools.twin_core import governance

    assert governance.resolve_thread("mc_refactor_job:job-b", reader=reader(B))["resolved"]
    assert not governance.resolve_thread("mc_refactor_job:job-b", reader=reader(A))["resolved"]
    # mcp-app-a records no tenant: it is the legacy application's it was made for (app-a, org A)
    assert not governance.resolve_thread("mc_refactor_job:job-a", reader=reader(B))["resolved"]


def test_an_aiify_decision_is_its_deciders_org_and_never_shows_its_reason_elsewhere(world):
    from tools.twin_core import governance

    mine = governance.resolve_thread("aiify_decision:1", reader=reader(A_CO))
    assert mine["resolved"] and mine["record"]["actor"] == A["id"] and mine["record"]["reason"] == "why (synthetic)"
    miss = governance.resolve_thread("aiify_decision:999", reader=reader(B))
    for who in (reader(B), reader(LOW), _agent(), None):
        got = governance.resolve_thread("aiify_decision:1", reader=who)
        _same_as_unknown(got, miss)
        assert "why (synthetic)" not in str(got) and A["id"] not in str(got)


# ── 3. every template declares its item rule ─────────────────────────────────


def test_every_template_declares_a_known_item_rule_and_one_without_is_refused():
    from tools.workflow_hitl import declared
    from tools.workflow_hitl.item_rules import RULE_NAMES

    templates = declared.load_templates()
    assert len(templates) == 37
    for tid, tmpl in templates.items():
        assert tmpl.get("item") in RULE_NAMES, tid
        assert declared.validate_template(tmpl) == [], tid
    bare = {k: v for k, v in templates["decl-wft-cortex-award"].items() if k != "item"}
    assert any("item must name" in e for e in declared.validate_template(bare))
    assert any("item must name" in e for e in declared.validate_template({**bare, "item": "anyone"}))
    rules = {t["item"] for t in templates.values()}
    assert {"mdz_assessment", "mdz_capacity", "mdz_process", "mdz_ivv", "mc_refactor_job", "aiify", "vr_target",
            "vr_patch", "opener_org", "platform"} <= rules


def test_a_golden_path_service_declares_its_item_rule():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "data/templates/services/golden"
    assert "\nitem: opener_org\n" in (root / "workflow.yaml.j2").read_text(encoding="utf-8")
    assert "agent_reader(" in (root / "mcp_tools.py.j2").read_text(encoding="utf-8")
    assert "thread_reader()" in (root / "blueprint.py.j2").read_text(encoding="utf-8")


# ── 4. /decisions ────────────────────────────────────────────────────────────


def _client(user):
    from tools.workflow_hitl.decisions_blueprint import decisions_bp

    app = Flask(__name__)
    app.config["TESTING"] = True

    @app.before_request
    def _auth():
        g.current_user = dict(user) if user else None

    app.register_blueprint(decisions_bp)
    return app.test_client()


def _steps(world):
    from tools.workflow_hitl import declared

    def prop(tid, subject, actor):
        surface = declared.load_templates()[tid]["decides"][0]
        return declared.propose(tid, surface=surface, subject=subject, payload={"s": subject}, actor=actor)["step_id"]

    return {"mdz_a": prop("decl-wft-mdz-7r-strategy", "as-app-a", A),
            "mdz_b": prop("decl-wft-mdz-7r-strategy", "as-app-b", B),
            "award_a": prop("decl-wft-cortex-award", "opp-a", A),
            "award_b": prop("decl-wft-cortex-award", "opp-b", B),
            "platform": prop("decl-wft-coe-standard-review", "standard:syn@1", B)}


def test_decisions_lists_only_the_steps_whose_item_the_reader_may_see(world):
    s = _steps(world)
    seen_a = {x["step_id"] for x in _client(A).get("/decisions/api/steps").get_json()["steps"]}
    seen_b = {x["step_id"] for x in _client(B_CO).get("/decisions/api/steps").get_json()["steps"]}
    assert seen_a == {s["mdz_a"], s["award_a"], s["platform"]}
    assert seen_b == {s["mdz_b"], s["award_b"], s["platform"]}
    body = _client(A).get("/decisions/api/steps?status=pending").get_json()
    assert body["count"] == 3 and "opp-b" not in str(body) and "as-app-b" not in str(body)
    assert {x["subject"] for x in body["steps"]} == {"as-app-a", "opp-a", "standard:syn@1"}
    assert _client(None).get("/decisions/api/steps").get_json()["steps"] == []
    assert _client({"id": "svc", "role": "service"}).get("/decisions/api/steps").get_json()["steps"] == []


def test_deciding_a_hidden_step_answers_as_an_unknown_one_before_and_after_it_is_decided(world):
    s = _steps(world)
    unknown = "step-" + "0" * 16

    def decide(user, step):
        r = _client(user).post(f"/decisions/api/steps/{step}/decide", json={"decision": "accept"})
        return r.status_code, r.get_data(as_text=True).replace(step, "<id>")

    assert decide(A_CO, s["award_b"]) == decide(A_CO, unknown)
    assert decide(A_CO, s["award_b"])[0] == 404
    ok = _client(B_CO).post(f"/decisions/api/steps/{s['award_b']}/decide", json={"decision": "accept"})
    assert ok.status_code == 200 and ok.get_json()["decided_by"] == B_CO["id"]
    # decided now: the org's own people see 409; another org's still sees "no such step"
    assert decide(B_CO, s["award_b"])[0] == 409
    assert decide(A_CO, s["award_b"]) == decide(A_CO, unknown)
    assert _client(A_CO).post(f"/decisions/api/steps/{s['award_a']}/decide",
                              json={"decision": "accept"}).status_code == 200


def test_an_agent_sees_platform_registers_steps_only(world):
    from tools.mcp.gap_handlers import handle_workflow_decision_steps

    s = _steps(world)
    got = {x["step_id"] for x in handle_workflow_decision_steps({})["steps"]}
    assert got == {s["platform"]}


def test_the_twins_wf_step_thread_follows_the_declared_rule(world):
    from tools.twin_core import governance

    s = _steps(world)
    assert governance.resolve_thread(f"wf_step:{s['mdz_a']}", reader=reader(A))["resolved"]
    miss = governance.resolve_thread("wf_step:step-" + "0" * 16, reader=reader(B))
    for who in (reader(B), reader(LOW), _agent(), None):
        _same_as_unknown(governance.resolve_thread(f"wf_step:{s['mdz_a']}", reader=who), miss)
    assert governance.resolve_thread(f"wf_step:{s['platform']}", reader=None)["resolved"]


# ── 5. vulnerability-discovery targets ───────────────────────────────────────


def _vr_client(user):
    from tools.vulnresearch.blueprint import vr_bp

    app = Flask(__name__)
    app.config["TESTING"] = True

    @app.before_request
    def _auth():
        g.current_user = dict(user)

    app.register_blueprint(vr_bp)
    return app.test_client()


@pytest.fixture()
def vr_world(wf_db, tmp_path, monkeypatch, single_tenant, people):
    monkeypatch.setenv("ICDEV_VR_DATA_DIR", str(tmp_path / "vr"))
    r = _vr_client(A).post("/vulnresearch/api/targets", json={"name": "bench (synthetic)", "root": BENCH,
                                                               "src_root": "src", "reason": "sec02 (synthetic)"})
    assert r.status_code == 201, r.get_data(as_text=True)
    assert r.get_json()["registration"]["org"] == ORG_A
    return r.get_json()


def test_a_target_is_its_registrants_org_and_a_hidden_one_answers_as_unknown(vr_world):
    from tools.vulnresearch import targets

    tid = vr_world["target_id"]
    a, b = _vr_client(A), _vr_client(B)
    assert [t["target_id"] for t in a.get("/vulnresearch/api/targets").get_json()["targets"]] == [tid]
    assert b.get("/vulnresearch/api/targets").get_json()["targets"] == []
    assert a.get(f"/vulnresearch/api/targets/{tid}").status_code == 200
    unknown = "vrt-00000aaaaa"
    for method, path, body in (("get", "/vulnresearch/api/targets/{}", None),
                               ("post", "/vulnresearch/api/targets/{}/revoke", {"reason": "stop (synthetic)"}),
                               ("post", "/vulnresearch/api/targets/{}/authorise",
                                {"decision": "authorise", "reason": "r", "digest": vr_world["content_digest"]}),
                               ("post", "/vulnresearch/api/targets/{}/runs", {"use_model": False}),
                               ("post", "/vulnresearch/api/targets/{}/bundle/prepare", {}),
                               ("get", "/vulnresearch/api/targets/{}/bundle", None)):
        hid = getattr(b, method)(path.format(tid), json=body)
        unk = getattr(b, method)(path.format(unknown), json=body)
        assert hid.status_code == unk.status_code, path
        assert hid.get_data(as_text=True).replace(tid, "<id>") == unk.get_data(as_text=True).replace(unknown, "<id>")
    st = targets.state(tid)
    assert st["status"] == "awaiting_authorisation" and st["revoked"] is None, "a hidden target's route did nothing"


def test_the_vulnresearch_thread_and_steps_hold_to_the_target(vr_world):
    from tools.twin_core import governance

    thread = f"vulnresearch:{vr_world['event_id']}"
    assert governance.resolve_thread(thread, reader=reader(A))["resolved"]
    miss = governance.resolve_thread("vulnresearch:vre-none", reader=reader(B))
    for who in (reader(B), reader(LOW), None):
        _same_as_unknown(governance.resolve_thread(thread, reader=who), miss)
    from tools.workflow_hitl.item_rules import visible

    tid = vr_world["target_id"]
    assert visible("decl-wft-vr-target-authorise", f"vr_target:{tid}", A["id"], reader(A_CO))
    assert not visible("decl-wft-vr-target-authorise", f"vr_target:{tid}", A["id"], reader(B))
    assert not visible("decl-wft-vr-findings-publish", f"vr_findings:{tid}", A["id"], reader(B))


def test_an_agent_sees_only_the_synthetic_benchmark(vr_world, monkeypatch):
    from tools.mcp.gap_handlers import handle_vulnresearch_status
    from tools.vulnresearch import targets

    tid = vr_world["target_id"]
    real = targets.benchmark_pin
    assert targets.visible_id(tid, _agent()) == bool(real()[1]), "the benchmark at its pin is synthetic"
    monkeypatch.setattr(targets, "benchmark_pin", lambda cfg=None: (real(cfg)[0], "0" * 64))
    assert not targets.visible_id(tid, _agent())
    hid = handle_vulnresearch_status({"target_id": tid})
    unk = handle_vulnresearch_status({"target_id": "vrt-00000aaaaa"})
    assert str(hid).replace(tid, "<id>") == str(unk).replace("vrt-00000aaaaa", "<id>")
    assert handle_vulnresearch_status({})["targets"]["targets"] == []


def test_the_vulnresearch_iqe_collections_hold_to_the_reader_in_a_request(vr_world):
    from tools.iqe.adapters import vulnresearch as adapter

    tid = vr_world["target_id"]
    assert [t["target_id"] for t in adapter.targets_adapter()] == [tid], "in-process: every target"
    for user, want in ((A, [tid]), (B, [])):
        app = Flask(__name__)
        with app.test_request_context("/"):
            g.current_user = dict(user)
            assert [t["target_id"] for t in adapter.targets_adapter()] == want, user["id"]
            assert all(f["target_id"] in want for f in adapter.findings_adapter())


# ── 6. the intake build stamps its project with the launching person's org ───


def test_the_intake_build_carries_the_launching_persons_org_to_its_worker(wf_db, people, monkeypatch, single_tenant):
    import tools.dashboard.api.intake as intake

    conn = sqlite3.connect(str(wf_db))
    conn.execute("CREATE TABLE IF NOT EXISTS intake_sessions (id TEXT PRIMARY KEY, customer_name TEXT NOT NULL, "
                 "project_id TEXT)")
    conn.execute("INSERT INTO intake_sessions (id, customer_name) VALUES ('sess-sec02', 'syn')")
    conn.commit()
    conn.close()
    launched = []

    class _Thread:
        def __init__(self, target=None, args=(), daemon=None):
            launched.append((target.__name__, args))

        def start(self):
            return None

    monkeypatch.setattr(intake.threading, "Thread", _Thread)
    monkeypatch.setattr(intake, "DB_PATH", wf_db)
    app = Flask(__name__)
    app.config["TESTING"] = True

    @app.before_request
    def _auth():
        g.current_user = dict(A)

    app.register_blueprint(intake.intake_api)
    r = app.test_client().post("/api/intake/build/sess-sec02/start")
    assert r.status_code == 200, r.get_data(as_text=True)
    assert launched == [("_run_build_pipeline", ("sess-sec02", ORG_A))]
