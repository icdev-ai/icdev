# CUI // SP-CTI
"""cnvopt-app-02: defects found on the request paths of six dashboard apps."""

import importlib.util
import sqlite3
import types
from pathlib import Path

import pytest
from flask import Flask, g
from jinja2 import Environment

# Imported at collection: tools.dashboard.config fixes the database path at import,
# so a first import under a temporary ICDEV_DB_PATH would follow every later test.
from apps.forge_academy import db as academy
from tools.db import init_icdev_db
from tools.db.storage import StorageConnection
from tools.second_brain import blueprint as brain_bp
from tools.second_brain import profile
from tools.slides import blueprint as slides_bp
from tools.workflow_hitl import team_manager

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "tools" / "dashboard" / "templates"


def _sql(name: str) -> str:
    return (ROOT / "tools" / "db" / "migrations" / name).read_text(encoding="utf-8")


def _call(view, path="/", method="GET", json=None, **kwargs):
    """Run a view as an admin, without registering its shared blueprint (that would
    stop the real dashboard, in a later test, from setting the blueprint up)."""
    app = Flask(__name__)
    app.secret_key = "t"
    with app.test_request_context(path, method=method, json=json):
        g.current_user = {"id": "u1", "role": "admin", "tenant_id": "default"}
        return app.make_response(view(**kwargs))


def _cui():
    return types.SimpleNamespace(tenant_id=None, classification="CUI", compartments=frozenset(), user_id="u1")


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    return path


# ── Second Brain ────────────────────────────────────────────────────────────

@pytest.fixture
def brain(db, monkeypatch):
    conn = sqlite3.connect(db)
    conn.executescript(_sql("223_user_identity.sql"))
    conn.executescript(_sql("233_customer_expectations.sql").replace("IF NOT EXISTS ", ""))
    conn.close()
    monkeypatch.setattr(brain_bp, "_authenticated_user_id", lambda: "u1")

    def save(payload):
        return _call(brain_bp.api_save_profile, method="POST", json=payload).get_json()

    return types.SimpleNamespace(module=brain_bp, save=save, profile=profile, uid="u1", tid="default")


@pytest.mark.parametrize("section,item,getter", [
    ("relationships", {"name": "Ann"}, "get_relationships"),
    ("objectives", {"title": "Ship", "horizon": "week"}, "get_objectives"),
    ("challenges", {"challenge_key": "meetings"}, "get_challenges"),
])
def test_page_save_persists_the_list_and_can_empty_it(brain, section, item, getter):
    """Each page posts only its own list, with no "profile" key."""
    assert brain.save({section: [item]})["ok"]
    rows = getattr(brain.profile, getter)(brain.uid, brain.tid)
    assert len(rows) == 1
    assert brain.save({section: []})["ok"]
    assert getattr(brain.profile, getter)(brain.uid, brain.tid) == []


def test_resaving_relationships_keeps_what_the_page_does_not_send(brain, db):
    brain.profile.save_relationships(brain.uid, [{
        "id": "rel-1", "name": "Ann", "expectations_json": '{"sla": "1d"}',
        "commitment_date": "2027-03-01",
    }], brain.tid)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE user_relationships SET last_contact_at='2026-12-01', created_at='2026-01-01'")
    conn.commit()
    conn.close()
    brain.profile.save_relationships(brain.uid, [{"id": "rel-1", "name": "Ann B"}], brain.tid)
    row = brain.profile.get_relationships(brain.uid, brain.tid)[0]
    assert row["name"] == "Ann B"
    assert row["last_contact_at"] == "2026-12-01"
    assert row["created_at"] == "2026-01-01"
    assert row["expectations_json"] == '{"sla": "1d"}'
    assert row["commitment_date"] == "2027-03-01"


def test_challenges_page_prefills_the_custom_challenge():
    """The textarea is posted back whole: left empty, a save deletes the custom challenge."""
    src = (TEMPLATES / "second_brain" / "challenges.html").read_text(encoding="utf-8")
    start = src.index('<textarea name="custom_challenge"')
    block = src[start:src.index("</textarea>", start)]
    challenges = [{"challenge_key": "", "custom_description": "slow reviews"},
                  {"challenge_key": "meetings", "custom_description": ""}]
    assert "slow reviews" in Environment(autoescape=True).from_string(block).render(challenges=challenges)


def test_oauth_state_mismatch_is_a_400(brain):
    for service in ("msgraph", "slack"):
        view = brain.module.api_oauth_callback
        assert _call(view, service=service).status_code == 400, service


# ── Slides ──────────────────────────────────────────────────────────────────

@pytest.fixture
def slides(db):
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE slides_decks (deck_id INTEGER PRIMARY KEY, title TEXT, deck_type TEXT, theme TEXT,
            tone TEXT, occasion TEXT, status TEXT, slide_count INTEGER, created_at TEXT, completed_at TEXT);
        CREATE TABLE slides_slides (slide_id INTEGER PRIMARY KEY, deck_id INTEGER, position INTEGER,
            slide_type TEXT, title TEXT, bullets TEXT, speaker_notes TEXT, mermaid_code TEXT,
            three_scene_config TEXT, excalidraw_elements TEXT);
    """)
    conn.commit()
    conn.close()
    return types.SimpleNamespace(module=slides_bp)


def test_slides_index_totals_count_every_deck_not_the_newest_fifty(slides, db, monkeypatch):
    conn = sqlite3.connect(db)
    for i in range(60):
        conn.execute("INSERT INTO slides_decks (title, status, slide_count, created_at) VALUES ('d',?,2,?)",
                     ("completed" if i < 55 else "auto", f"2026-01-01T00:{i:02d}"))
    conn.commit()
    conn.close()
    seen = {}
    monkeypatch.setattr(slides.module, "render_template", lambda name, **kw: seen.update(kw) or "")
    _call(slides.module.index)
    assert seen["stats"] == {"decks": 60, "slides": 120, "completed": 55, "auto": 5}
    assert len(seen["decks"]) == 50


@pytest.mark.parametrize("view", ["detail", "present"])
def test_missing_deck_page_still_gets_the_totals_its_template_reads(slides, monkeypatch, view):
    seen = {}
    monkeypatch.setattr(slides.module, "render_template", lambda name, **kw: seen.update(kw) or "")
    assert _call(getattr(slides.module, view), deck_id=999).status_code == 404
    assert seen["stats"]["decks"] == 0


def test_slide_save_keeps_the_fields_it_was_not_sent(slides, db):
    """The editor posts no bullets for a card_grid slide."""
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO slides_slides VALUES (1, 7, 1, 'card_grid', 'Cards', '[\"a\"]', 'n', NULL, NULL, NULL)")
    conn.commit()
    conn.close()
    res = _call(slides.module.api_update_slide, method="PUT", deck_id=7, slide_id=1,
                json={"title": "New", "slide_type": "card_grid", "speaker_notes": "n"})
    assert res.get_json()["ok"]
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT title, bullets FROM slides_slides").fetchone() == ("New", '["a"]')
    conn.close()


# ── FORGE Academy ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("page", ["index.html", "oracle.html"])
def test_oracle_run_button_calls_the_route_and_reads_its_fields(page):
    src = (TEMPLATES / "forge_academy" / page).read_text(encoding="utf-8")
    assert "fetch('/api/academy/oracle/run'" in src
    assert "d.persisted " in src and "d.convergence_events" in src


def test_academy_reads_work_under_a_security_context_on_sqlite(db):
    academy.migrate()
    with Flask(__name__).test_request_context():
        g.security_context = _cui()
        assert academy.get_leaderboard() == []
        conn = academy.get_connection()
        for table in ("fa_missions", "fa_certificates", "fa_guilds"):
            assert conn.execute(f"SELECT * FROM {table}").fetchall() == []


def test_first_request_creates_every_academy_table(db):
    """migrate() runs inside whichever request arrives first."""
    with Flask(__name__).test_request_context():
        g.security_context = _cui()
        academy.migrate()
    for table in ("fa_xp_ledger", "fa_assessment_items", "fa_step_attempts"):
        assert "classification" in _columns(db, table), table
    conn = sqlite3.connect(db)
    indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    conn.close()
    assert {"idx_fa_certs_user", "idx_fa_user_competencies_class"} <= indexes


# ── HITL Workflow ───────────────────────────────────────────────────────────

_WF_TABLES = (
    "wf_approvals", "wf_citations", "wf_document_submissions", "wf_document_templates",
    "wf_external_steps", "wf_feedback", "wf_feedback_insights", "wf_generated_reports",
    "wf_ingested_files", "wf_instances", "wf_report_section_chunks", "wf_report_section_defs",
    "wf_team_assignments", "wf_team_members", "wf_teams", "wf_templates",
)


def _columns(path, table):
    conn = sqlite3.connect(path)
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def test_fresh_and_existing_sqlite_databases_label_workflow_rows(db, tmp_path):
    init_icdev_db.init_db(db)
    for table in _WF_TABLES:
        assert "classification" in _columns(db, table), table

    old = tmp_path / "old.db"
    conn = sqlite3.connect(old)
    for table in _WF_TABLES:
        conn.execute(f"CREATE TABLE {table} (id TEXT)")
    conn.commit()
    found = list((ROOT / "tools" / "db" / "migrations").glob("*_sqlite_workflow_row_label_columns/up.py"))
    assert found, "migration for existing databases is missing"
    spec = importlib.util.spec_from_file_location("wf_labels", found[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.up(conn)
    module.up(conn)
    conn.close()
    for table in _WF_TABLES:
        assert "classification" in _columns(old, table), table


def test_list_teams_does_not_query_once_per_team(db, monkeypatch):
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE wf_teams (
            id text NOT NULL,
            name text NOT NULL,
            description text,
            canvas_type text,
            created_by text,
            created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
            classification character varying(50) DEFAULT 'CUI'
        );
        CREATE TABLE wf_team_members (
            id text NOT NULL,
            team_id text NOT NULL,
            user_id text NOT NULL,
            role_label text NOT NULL,
            created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
            classification character varying(50) DEFAULT 'CUI'
        );
        INSERT INTO wf_teams (id, name) VALUES ('a','A'), ('b','B'), ('c','C');
        INSERT INTO wf_team_members (id, team_id, user_id, role_label)
            VALUES ('1','a','u1','r'), ('2','a','u2','r'), ('3','b','u3','r');
    """)
    conn.commit()
    conn.close()
    statements = []
    execute = StorageConnection.execute
    monkeypatch.setattr(StorageConnection, "execute",
                        lambda self, sql, *a: statements.append(sql) or execute(self, sql, *a))
    assert [t["member_count"] for t in team_manager.list_teams()] == [2, 1, 0]
    assert len(statements) == 2  # the teams, then every count at once
