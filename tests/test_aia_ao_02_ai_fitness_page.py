# CUI // SP-CTI
"""aia-ao-02: the authorizing official's page -- /security/ai-fitness.

Per AI use case: is it fit for its declared purpose RIGHT NOW, on what evidence, who
answers for it, and the two acts (suspend/resume, time-boxed risk acceptance). The page
RENDERS ``tools/compliance/ai_fitness.py``; the acts call ``ai_suspension`` /
``ai_risk_acceptance``, which enforce authority themselves. These tests drive the real
Security canvas blueprint on a temp SQLite DB built from shipped DDL (init_icdev_db.py,
the mission-measurements migration and the ledgers' SCHEMA_SQL), as aia-ao-01's do.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
mm = importlib.import_module("tools.compliance.ai_mission_metrics")
ra = importlib.import_module("tools.compliance.ai_risk_acceptance")
sus = importlib.import_module("tools.compliance.ai_suspension")
audit_logger = importlib.import_module("tools.audit.audit_logger")

MIGRATION = next((REPO_ROOT / "tools/db/migrations").glob("*_ai_mission_measurements")) / "up.sql"
TABLES = ("projects", "ai_use_case_inventory", "ai_caio_registry", "ai_oversight_plans", "ai_incident_log",
          "ai_reassessment_schedule", "ai_ethics_reviews", "model_cards", "fairness_assessments",
          "dashboard_users", "audit_trail", "compliance_controls", "poam_items", "cato_evidence")
NOW = datetime.now(timezone.utc).replace(microsecond=0)
PORTFOLIO = "/security/ai-fitness"
DETAIL = "/security/ai-fitness/p1/triage"


def _ddl(table: str) -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    block = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)
    if table == "audit_trail":
        block = block.replace("@@AUDIT_EVENT_TYPES@@", ", ".join(f"'{t}'" for t in audit_logger.VALID_EVENT_TYPES))
    return block


def _insert(path, table, **cols):
    conn = sqlite3.connect(str(path))
    conn.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                 tuple(cols.values()))
    conn.commit()
    conn.close()


def _count(path, table) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def empty_db(tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(";\n".join(_ddl(t) for t in TABLES) + ";\n" + MIGRATION.read_text(encoding="utf-8")
                       + "\n" + sus.SCHEMA_SQL + "\n" + ra.SCHEMA_SQL)
    conn.commit()
    conn.close()
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    specs = tmp_path / "specs"
    specs.mkdir()
    monkeypatch.setattr(mm, "metrics_dir", lambda: specs)
    sus.invalidate_cache()
    return path


@pytest.fixture
def db(empty_db, tmp_path):
    path = empty_db
    _insert(path, "projects", id="p1", name="p1", type="webapp", directory_path="/tmp/p1")
    for uid, role in (("u-owner", "developer"), ("u-ao", "ao"), ("u-dev", "developer")):
        _insert(path, "dashboard_users", id=uid, email=f"{uid}@x", display_name=uid, role=role)
    _insert(path, "ai_caio_registry", project_id="p1", official_name="Chief AI Officer")
    _insert(path, "ai_oversight_plans", project_id="p1", plan_name="HITL plan", approval_status="approved")
    _insert(path, "ai_ethics_reviews", project_id="p1", review_type="impact_assessment")
    _insert(path, "ai_use_case_inventory", project_id="p1", name="triage", mission="route benefit claims",
            impact_areas_json=json.dumps(["safety", "civil_rights"]), decision_role="principal_basis",
            risk_level="safety_impacting", safety_impacting=1, rights_impacting=1,
            classification_rationale="safety_impacting: principal basis", owner_user_id="u-owner",
            appeal_mechanism="ombudsman", llm_functions_json=json.dumps(["claims_triage"]))
    # a second system with no mission-metrics spec at all -> unknown, never fit
    _insert(path, "ai_use_case_inventory", project_id="p1", name="summarizer", mission="summarize memos",
            risk_level="minimal_risk", owner_user_id="u-dev")
    spec = {"project_id": "p1", "use_case": "triage", "metrics": [
        {"id": "accuracy", "kind": "eval", "source": "args/llm_evals/x.yaml",
         "direction": "higher_is_better", "threshold": 0.8, "evidence_max_age_days": 7},
        {"id": "resistance", "kind": "red_team", "direction": "higher_is_better",
         "threshold": 0.95, "evidence_max_age_days": 30}]}
    (tmp_path / "specs" / "triage.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")
    # accuracy fails on 2-day-old evidence; red team passes on 1-day-old evidence -> unfit
    for metric, kind, value, age in (("accuracy", "eval", 0.6, 2), ("resistance", "red_team", 1.0, 1)):
        at = NOW - timedelta(days=age)
        _insert(path, "ai_mission_measurements", id=f"{metric}-{at.isoformat()}", project_id="p1",
                use_case="triage", metric_id=metric, kind=kind, value=value, source="test",
                measured_at=at.isoformat())
    return path


# ── app fixture (same shape as tests/test_sdc_ai_transparency_page.py) ──────────

@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("ICDEV_SECURITY_ENABLED", "true")
    monkeypatch.setenv("ICDEV_SDC_ENABLED", "true")
    monkeypatch.setenv("SC_STORAGE_BACKEND", "sqlite")
    monkeypatch.delenv("ICDEV_AUTH_BYPASS", raising=False)
    monkeypatch.delenv("ICDEV_DASHBOARD_API_KEY", raising=False)
    monkeypatch.delenv("ICDEV_CSRF_GRACE", raising=False)
    monkeypatch.setenv("ICDEV_CSRF_ENFORCE", "true")
    from flask import Flask

    from tools.dashboard.app import app as dashboard_app
    from tools.security.csrf import register_csrf
    from tools.security_canvas.blueprint import create_security_blueprint

    bp = create_security_blueprint()
    assert bp is not None
    flask_app = Flask(__name__, template_folder=dashboard_app.template_folder,
                      static_folder=dashboard_app.static_folder)
    flask_app.config.update(dashboard_app.config)
    flask_app.jinja_env.filters.update(dashboard_app.jinja_env.filters)
    flask_app.jinja_env.globals.update(dashboard_app.jinja_env.globals)
    flask_app.template_context_processors[None].extend(dashboard_app.template_context_processors.get(None, []))
    flask_app.secret_key = dashboard_app.secret_key or "test-secret"
    flask_app.config["TESTING"] = True
    register_csrf(flask_app)
    flask_app.register_blueprint(bp, url_prefix="/security")
    return flask_app


def _client(app, user="u-ao"):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = user
        sess["_csrf_token"] = "tok"
    return client


def _post(client, url, **form):
    return client.post(url, data={"csrf_token": "tok", **form})


def _body(resp) -> str:
    return resp.data.decode("utf-8", errors="replace")


# ── GET: portfolio, empty state, detail ─────────────────────────────────────────

def test_portfolio_lists_each_system_with_its_verdict_owner_and_reason(app, db):
    resp = _client(app).get(PORTFOLIO)
    assert resp.status_code == 200, _body(resp)[:400]
    body = _body(resp)
    assert 'id="aif-portfolio"' in body
    assert 'href="/security/ai-fitness/p1/triage"' in body and "summarizer" in body
    assert 'data-verdict="unfit"' in body and 'data-verdict="unknown"' in body
    assert 'data-verdict="fit"' in body  # the counts row shows every verdict, fit included
    assert "u-owner" in body and "safety_impacting" in body
    assert "metric_fail" in body  # the reason that DROVE unfit, not merely the first one
    assert "2.0 d" in body  # oldest judged evidence for triage
    assert 'class="iqe-widget"' in body and "/security/api/iqe-query" in body
    # worst first: the unfit system is listed before the unknown one
    assert body.index("/security/ai-fitness/p1/triage") < body.index("/security/ai-fitness/p1/summarizer")


def test_empty_inventory_says_how_to_register_not_an_empty_table(app, empty_db):
    resp = _client(app).get(PORTFOLIO)
    assert resp.status_code == 200
    body = _body(resp)
    assert "No AI systems registered" in body
    assert "python tools/compliance/ai_inventory_manager.py --register" in body
    assert 'id="aif-portfolio"' not in body


def test_detail_shows_purpose_reasons_evidence_gate_and_acceptances(app, db):
    ra.accept("p1", "triage", "mission_metric:accuracy", "u-ao", "retraining underway",
              expires_at=NOW + timedelta(days=5), db_path=db)
    resp = _client(app).get(DETAIL)
    assert resp.status_code == 200, _body(resp)[:400]
    body = _body(resp)
    assert "route benefit claims" in body and "principal_basis" in body
    assert 'data-verdict="degraded"' in body  # the failure is covered -> degraded, says until when
    assert "accepted_failure" in body and "accepted until" in body
    assert "accuracy" in body and "resistance" in body and "2.0 d" in body and "1.0 d" in body
    assert 'id="aif-gate"' in body and 'id="aif-forecast"' in body and 'id="aif-drift"' in body
    assert "mission_metric:accuracy" in body and "retraining underway" in body
    assert 'id="aif-suspend-form"' in body and 'id="aif-accept-form"' in body
    assert 'name="csrf_token" value="tok"' in body
    assert 'class="iqe-widget"' in body


def test_unregistered_system_detail_is_unknown_and_offers_no_actions(app, db):
    resp = _client(app).get("/security/ai-fitness/p1/nope")
    body = _body(resp)
    assert resp.status_code == 200
    assert 'data-verdict="unknown"' in body and "not_registered" in body
    assert 'id="aif-actions"' not in body


def test_anonymous_get_is_refused_by_the_canvas_wrapper(app, db):
    resp = app.test_client().get(PORTFOLIO)
    assert resp.status_code in (301, 302, 401)
    assert "/login" in resp.headers.get("Location", "/login")
    assert app.test_client().get(DETAIL).status_code in (301, 302, 401)


# ── POST: suspend / resume ──────────────────────────────────────────────────────

def test_an_ao_suspends_then_resumes_and_the_verdict_follows(app, db):
    client = _client(app, "u-ao")
    resp = _post(client, DETAIL + "/suspension", action="suspend", reason="misrouting claims")
    assert resp.status_code == 302 and resp.headers["Location"].endswith(DETAIL)
    assert sus.is_suspended("p1", "triage", db_path=db)
    page = _body(client.get(DETAIL))
    assert "suspended by u-ao" in page and 'data-verdict="suspended"' in page
    assert "misrouting claims" in page and "Resume system" in page

    resp = _post(client, DETAIL + "/suspension", action="resume", reason="retrained")
    assert resp.status_code == 302
    assert not sus.is_suspended("p1", "triage", db_path=db)
    assert _count(db, "ai_system_suspensions") == 2


def test_an_unauthorised_user_is_refused_with_a_message_and_nothing_is_written(app, db):
    # the form names an AO; the verified session identity (u-dev) is what counts
    resp = _post(_client(app, "u-dev"), DETAIL + "/suspension", action="suspend", reason="x",
                 actor_user_id="u-ao")
    assert resp.status_code == 403
    body = _body(resp)
    assert "Refused:" in body and "u-dev" in body and "may not" in body
    assert _count(db, "ai_system_suspensions") == 0


def test_the_owner_may_suspend_their_own_system(app, db):
    resp = _post(_client(app, "u-owner"), DETAIL + "/suspension", action="suspend", reason="owner pulls it")
    assert resp.status_code == 302
    assert sus.current_state("p1", "triage", db_path=db)["authority"] == "owner"


def test_suspend_without_a_reason_is_a_400_message(app, db):
    resp = _post(_client(app), DETAIL + "/suspension", action="suspend", reason="  ")
    assert resp.status_code == 400 and "a reason is required" in _body(resp)


# ── POST: accept risk ───────────────────────────────────────────────────────────

def test_accept_risk_is_recorded_with_its_expiry_and_poam(app, db):
    expires = (NOW + timedelta(days=10)).date().isoformat()
    client = _client(app)
    resp = _post(client, DETAIL + "/accept-risk", scope="mission_metric:accuracy",
                 rationale="mission need", expires_at=expires, severity="high")
    assert resp.status_code == 302, _body(resp)[:400]
    active = ra.active_acceptances("p1", "triage", db_path=db)
    assert [a["scope"] for a in active] == ["mission_metric:accuracy"]
    assert active[0]["actor_user_id"] == "u-ao" and active[0]["poam_ref"]
    assert "Accepted mission_metric:accuracy until" in _body(client.get(DETAIL))


@pytest.mark.parametrize("form, message", [
    ({"scope": "mission_metric:accuracy", "rationale": "r", "expires_at": ""}, "expires_at is required"),
    ({"scope": "mission_metric:accuracy", "rationale": "r",
      "expires_at": (NOW + timedelta(days=400)).date().isoformat()}, "180-day maximum"),
    ({"scope": "mission_metric:accuracy", "rationale": "", "expires_at": "2099-01-01"}, "rationale is required"),
    ({"scope": "everything", "rationale": "r", "expires_at": "2099-01-01"}, "must be"),
])
def test_accept_risk_validation_refusals_are_messages(app, db, form, message):
    resp = _post(_client(app), DETAIL + "/accept-risk", **form)
    assert resp.status_code == 400
    assert message in _body(resp)
    assert _count(db, "ai_risk_acceptances") == 0


def test_accept_risk_by_an_unauthorised_user_is_refused(app, db):
    resp = _post(_client(app, "u-dev"), DETAIL + "/accept-risk", scope="mission_metric:accuracy",
                 rationale="r", expires_at=(NOW + timedelta(days=3)).date().isoformat())
    assert resp.status_code == 403 and "Refused:" in _body(resp)
    assert _count(db, "ai_risk_acceptances") == 0


# ── CSRF and auth on the mutations ──────────────────────────────────────────────

def test_a_post_without_the_csrf_token_is_rejected_before_anything_is_written(app, db):
    client = _client(app)
    resp = client.post(DETAIL + "/suspension", data={"action": "suspend", "reason": "forged"})
    assert resp.status_code == 403 and resp.get_json()["code"] == "CSRF_FAILED"
    resp = client.post(DETAIL + "/suspension", data={"action": "suspend", "reason": "forged",
                                                     "csrf_token": "wrong"})
    assert resp.status_code == 403
    assert _count(db, "ai_system_suspensions") == 0


def test_anonymous_post_is_401(app, db):
    resp = app.test_client().post(DETAIL + "/suspension", data={"action": "suspend", "reason": "x"})
    assert resp.status_code == 401
    assert _count(db, "ai_system_suspensions") == 0


# ── the 8-component gate: IQE collection, nav link, mirrors ─────────────────────

def test_iqe_collection_flattens_the_portfolio(db):
    from tools.iqe.adapters.security import ai_fitness_adapter
    from tools.iqe.executor import execute_query
    from tools.iqe.parser import parse

    rows = {r["use_case"]: r for r in ai_fitness_adapter(None)}
    assert rows["triage"]["verdict"] == "unfit" and rows["triage"]["oldest_evidence_days"] == 2.0
    assert rows["summarizer"]["verdict"] == "unknown" and rows["summarizer"]["oldest_evidence_days"] is None
    seed = (REPO_ROOT / "context/iqe/queries/security/07_ai_fitness_unfit.iqe").read_text(encoding="utf-8")
    assert [r["use_case"] for r in execute_query(parse(seed), None)] == ["triage"]


def test_page_is_wired_into_nav_registry_and_mirrors():
    registry = yaml.safe_load((REPO_ROOT / "args/component_registry.yaml").read_text(encoding="utf-8-sig"))
    sdc = next(c for c in registry["components"] if c["key"] == "sdc")
    assert "security.ai_fitness" in sdc["iqe"]["collections"]
    for base in ("tools/dashboard/templates/base.html", "icdev/tools/dashboard/templates/base.html"):
        text = (REPO_ROOT / base).read_text(encoding="utf-8")
        assert '<a href="/security/ai-fitness">' in text and "'/security/ai-fitness'," in text
    rel = "tools/dashboard/templates/security_canvas/ai_fitness.html"
    assert (REPO_ROOT / rel).read_bytes() == (REPO_ROOT / "icdev" / rel).read_bytes()
    seeds = sorted((REPO_ROOT / "context/iqe/queries/security").glob("*_ai_fitness_*.iqe"))
    assert len(seeds) >= 3
