# CUI // SP-CTI
"""cnvopt-small-01: defects found by booting the smaller canvases on SQLite."""
from __future__ import annotations

import importlib
import sqlite3
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]

# (db module, SQLite-file attribute, backend attribute, factory, probe URL, probe table)
CANVASES = [
    ("ccc_canvas", "DB_PATH", "_CCC_BACKEND", "create_ccc_blueprint", "/api/ccc/circuits", "ccc_circuits"),
    ("noc_canvas", "_SQLITE_PATH", "_NOCC_BACKEND", "create_noc_canvas_blueprint", "/api/noc/incidents", "noc_incidents"),
    ("dsoc_canvas", "DB_PATH", "_DSOC_BACKEND", "create_dsoc_blueprint", "/api/dsoc/rtbh", "dsoc_rtbh_entries"),
]


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    monkeypatch.setenv("ICDEV_DATABASE_URL", "")
    return path


def _tables(path: Path) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()


@pytest.mark.parametrize("canvas,path_attr,backend_attr,factory,url,table", CANVASES)
def test_blueprint_creates_its_schema_on_first_request(
    fresh_db, monkeypatch, canvas, path_attr, backend_attr, factory, url, table
):
    db = importlib.import_module(f"tools.{canvas}.db.init_db")
    monkeypatch.setattr(db, path_attr, fresh_db)
    monkeypatch.setattr(db, backend_attr, "postgresql")  # the default; resolves to SQLite
    bp = getattr(importlib.import_module(f"tools.{canvas}.blueprint"), factory)()
    app = Flask(__name__)
    app.register_blueprint(bp)
    app.secret_key = "test"
    monkeypatch.setenv("ICDEV_AUTH_BYPASS", "1")  # dsoc authenticates per blueprint

    resp = app.test_client().get(url)

    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    assert table in _tables(fresh_db)


def test_aisg_blueprint_creates_its_schema(fresh_db, monkeypatch):
    db = importlib.import_module("tools.aisg.db.init_db")
    monkeypatch.setattr(db, "DB_PATH", fresh_db)
    blueprint = importlib.import_module("tools.aisg.blueprint")
    monkeypatch.setattr(blueprint, "_schema_ready", False, raising=False)
    app = Flask(__name__)
    app.register_blueprint(blueprint.bp)

    resp = app.test_client().get("/api/aisg/patterns")

    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    assert "aisg_patterns" in _tables(fresh_db)


@pytest.mark.parametrize("canvas,path_attr,backend_attr", [
    ("ccc_canvas", "DB_PATH", "_CCC_BACKEND"),
    ("noc_canvas", "_SQLITE_PATH", "_NOCC_BACKEND"),
    ("aisg", "DB_PATH", "_AISG_BACKEND"),
    ("pmc_canvas", "_SQLITE_PATH", "_PMC_BACKEND"),
    ("ops_hub", "DB_PATH", "_OHC_BACKEND"),
])
def test_sqlite_pinned_connection_accepts_runtime_placeholders(
    tmp_path, monkeypatch, canvas, path_attr, backend_attr
):
    """Runtime SQL is authored with %s; a raw sqlite3 connection cannot run it."""
    db = importlib.import_module(f"tools.{canvas}.db.init_db")
    monkeypatch.setattr(db, path_attr, tmp_path / "canvas.db")
    monkeypatch.setattr(db, backend_attr, "sqlite")
    conn = db.get_connection()
    try:
        assert conn.execute("SELECT %s AS v", (7,)).fetchone()["v"] == 7
    finally:
        conn.close()


def test_ops_hub_models_route_query_runs_on_sqlite(tmp_path, monkeypatch):
    db = importlib.import_module("tools.ops_hub.db.init_db")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "ohc.db")
    monkeypatch.setattr(db, "_OHC_BACKEND", "sqlite")
    db.init_db()
    from tools.ops_hub import mlops_engine

    assert mlops_engine.list_experiments() == []


def test_gameday_tables_carry_the_row_label_columns(fresh_db, monkeypatch):
    gd = importlib.import_module("apps.ai_gameday.db")
    monkeypatch.setattr(gd, "_migrated", False)
    gd.migrate()
    conn = sqlite3.connect(str(fresh_db))
    try:
        for table in ("ttx_sessions", "ttx_teams", "ttx_scenarios", "ttx_inject_templates",
                      "ttx_registrations", "ttx_formation_plan"):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            assert "classification" in cols, table
    finally:
        conn.close()


def test_migration_adds_row_label_columns_to_idr_and_gd_ai(tmp_path):
    from tools.db.storage import StorageConnection, _get_sqlite_connection

    found = list((ROOT / "tools/db/migrations").glob("*_sqlite_canvas_row_label_columns/up.py"))
    assert found, "migration missing"
    spec = importlib.util.spec_from_file_location("mig_cnvopt", found[0])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    path = tmp_path / "old.db"
    raw = sqlite3.connect(str(path))
    # pre-migration shape: the canonical NOT NULL columns, no row label yet
    raw.executescript(
        """
        CREATE TABLE idr_conflicts (id TEXT NOT NULL, session_id TEXT NOT NULL, node_label TEXT NOT NULL,
            conflict_type TEXT NOT NULL, source_a TEXT NOT NULL, source_b TEXT NOT NULL);
        CREATE TABLE gd_ai_teams (id INTEGER PRIMARY KEY, tournament_id INTEGER NOT NULL,
            team_key TEXT NOT NULL, name TEXT NOT NULL, domain TEXT NOT NULL,
            color TEXT NOT NULL DEFAULT '#6c6c80', total_score INTEGER NOT NULL DEFAULT 0,
            rounds_won INTEGER NOT NULL DEFAULT 0, artifacts_suggested INTEGER NOT NULL DEFAULT 0,
            training_pairs_contributed INTEGER NOT NULL DEFAULT 0, game_key TEXT NOT NULL DEFAULT 'gameday');
        CREATE TABLE genesis_audit (id TEXT NOT NULL, event_type TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE knowledge_patterns (id INTEGER PRIMARY KEY, pattern_type TEXT NOT NULL,
            pattern_signature TEXT NOT NULL, description TEXT NOT NULL);
        """
    )
    raw.commit()
    raw.close()
    conn = StorageConnection(_get_sqlite_connection(str(path)), "sqlite")
    mod.up(conn)
    mod.up(conn)  # idempotent
    for table in ("idr_conflicts", "gd_ai_teams", "genesis_audit", "knowledge_patterns"):
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        assert "classification" in cols, table
    conn.close()


def test_ai_league_tables_autoincrement_on_sqlite(tmp_path):
    from tools.db.storage import StorageConnection, _get_sqlite_connection

    spec = importlib.util.spec_from_file_location(
        "mig136", ROOT / "tools/db/migrations/136_gameday_ai_league/up.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    conn = StorageConnection(_get_sqlite_connection(str(tmp_path / "gd.db")), "sqlite")
    mod.up(conn)
    conn.execute("INSERT INTO gd_ai_tournaments (name, created_at) VALUES (%s, %s)", ("t", "now"))
    assert conn.execute("SELECT id FROM gd_ai_tournaments").fetchone()["id"] == 1
    conn.close()


def _aisg_client(monkeypatch, path):
    blueprint = importlib.import_module("tools.aisg.blueprint")
    monkeypatch.setattr(blueprint, "_schema_ready", True, raising=False)
    app = Flask(__name__)
    app.register_blueprint(blueprint.bp)
    return app.test_client()


def test_explain_heal_and_reflex_read_the_real_columns(fresh_db, monkeypatch):
    raw = sqlite3.connect(str(fresh_db))
    raw.executescript(
        """
        CREATE TABLE knowledge_patterns (id INTEGER PRIMARY KEY, pattern_type TEXT NOT NULL,
            pattern_signature TEXT NOT NULL, name TEXT, description TEXT NOT NULL,
            confidence REAL, classification TEXT DEFAULT 'CUI');
        CREATE TABLE self_healing_events (id INTEGER PRIMARY KEY, project_id TEXT, pattern_id INTEGER,
            trigger_source TEXT NOT NULL, trigger_data TEXT NOT NULL, action_taken TEXT, outcome TEXT, created_at TEXT,
            classification TEXT DEFAULT 'CUI');
        CREATE TABLE genesis_audit (id TEXT NOT NULL, event_type TEXT NOT NULL, reflex_name TEXT, details TEXT,
            success INTEGER, duration_ms INTEGER, created_at TEXT NOT NULL, classification TEXT DEFAULT 'CUI');
        INSERT INTO knowledge_patterns (id, pattern_type, pattern_signature, name, description, confidence)
            VALUES (3, 'failure', 'oom-kill', 'oom', 'memory <leak>', 0.9);
        INSERT INTO self_healing_events VALUES (1, 'p', 3, 'monitor', '{}', 'restart', 'failure', '2027-01-01', 'CUI');
        INSERT INTO genesis_audit VALUES ('a', 'run', 'sweep', 'boom', 0, 5, '2027-01-01T00:00:00', 'CUI');
        """
    )
    raw.commit()
    raw.close()
    client = _aisg_client(monkeypatch, fresh_db)

    heal = client.get("/api/explain/heal/1")
    assert heal.status_code == 200, heal.get_data(as_text=True)[:300]
    body = heal.get_json()
    assert body["pattern"] == "memory <leak>"
    assert "failed" in body["explanation"]["summary"]
    assert "<leak>" not in body["explanation"]["html"]

    reflex = client.get("/api/explain/reflex/sweep")
    assert reflex.status_code == 200, reflex.get_data(as_text=True)[:300]
    assert reflex.get_json()["outcome"] == "failed"
    unknown = client.get("/api/explain/reflex/<img src=x>")
    assert "<img" not in unknown.get_json()["explanation"]["html"]


def test_docgen_not_found_template_exists():
    templates = ROOT / "tools/dashboard/templates"
    source = (ROOT / "tools/docgen/blueprint.py").read_text(encoding="utf-8")
    import re

    names = set(re.findall(r'render_template\("([^"]+)"', source))
    assert [n for n in sorted(names) if not (templates / n).exists()] == []


def test_pmc_peers_page_calls_the_partner_api_that_exists():
    text = (ROOT / "tools/dashboard/templates/pmc_canvas/peers.html").read_text(encoding="utf-8")
    assert "fetch('/api/partners')" not in text
    assert "fetch('/network/api/partners')" in text


def _resolution_log(path: Path, completed: int, suggested: int, failed: int) -> None:
    from tools.monitor.auto_resolver import _ensure_table

    _ensure_table(path)
    conn = sqlite3.connect(str(path))
    rows = ([("auto_fix", "completed")] * completed + [("suggest", "suggested")] * suggested
            + [("auto_fix", "failed")] * failed)
    for i, (decision, status) in enumerate(rows):
        conn.execute(
            "INSERT INTO auto_resolution_log (id, alert_source, alert_type, alert_payload, "
            "confidence, decision, resolution_status) VALUES (?, 's', 'disk', '{}', 0.8, ?, ?)",
            (f"res-{i}", decision, status),
        )
    conn.commit()
    conn.close()


def test_self_healing_counts_cover_the_whole_log(fresh_db):
    _resolution_log(fresh_db, completed=120, suggested=10, failed=40)
    from tools.ops_hub import aiops_engine

    stats = aiops_engine.get_self_healing_stats()
    assert stats["total_resolutions"] == 170
    assert stats["success_rate_pct"] == 75.0  # 120 of 160 finished
    summary = aiops_engine.get_self_healing_summary()
    assert (summary["total_events"], summary["auto_resolved"], summary["suggested"]) == (170, 120, 10)
    assert summary["avg_confidence"] == pytest.approx(0.8)
    entry = aiops_engine.get_self_healing_log(limit=200)
    assert {e["outcome"] for e in entry} == {"auto_resolved", "suggested", "failed"}
    assert entry[0]["issue_type"] == "disk"


def test_self_healing_rate_is_unknown_with_nothing_finished(fresh_db):
    _resolution_log(fresh_db, completed=0, suggested=0, failed=0)
    from tools.ops_hub import aiops_engine

    assert aiops_engine.get_self_healing_stats()["success_rate_pct"] is None


def test_foundry_summary_counts_are_not_capped_by_the_concept_list():
    blueprint = importlib.import_module("tools.foundry.blueprint")
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE foundry_concepts (
            id INTEGER PRIMARY KEY,
            run_id TEXT NOT NULL,
            name TEXT NOT NULL,
            slug TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'proposed',
            tenant_id TEXT NOT NULL DEFAULT 'default',
            classification TEXT NOT NULL DEFAULT 'CUI',
            created_by TEXT NOT NULL DEFAULT 'system',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.executemany(
        "INSERT INTO foundry_concepts (run_id, name, slug, status) VALUES ('r', 'n', 's', ?)",
        [("proposed",)] * 130 + [("approved",)] * 7,
    )
    summary = blueprint._status_rollup(conn)
    assert summary["total"] == 137
    assert summary["by_status"]["proposed"] == 130
    assert summary["by_status"]["approved"] == 7
    conn.close()


def test_innovation_department_counts_are_not_capped(fresh_db):
    idb = importlib.import_module("apps.innovation.db")
    conn = sqlite3.connect(str(fresh_db))
    conn.execute(
        "CREATE TABLE innov_ideas (id INTEGER PRIMARY KEY, title TEXT NOT NULL, department TEXT, "
        "status TEXT NOT NULL DEFAULT 'spark', risk_flags_json TEXT NOT NULL DEFAULT '[]', "
        "learning_path_json TEXT NOT NULL DEFAULT '[]', phase_tag TEXT NOT NULL DEFAULT 'deferred', "
        "score_total REAL NOT NULL DEFAULT 0, score_breakdown_json TEXT NOT NULL DEFAULT '{}', "
        "intake_answers_json TEXT NOT NULL DEFAULT '{}', "
        "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, classification TEXT DEFAULT 'CUI')"
    )
    conn.executemany("INSERT INTO innov_ideas (title, department) VALUES ('t', ?)",
                     [("Ops",)] * 600 + [(None,)] * 2 + [("",)])
    conn.commit()
    conn.close()
    assert idb.department_counts() == [("Ops", 600), ("Unknown", 3)]


def test_self_healing_page_renders_the_whole_log_counts(fresh_db):
    _resolution_log(fresh_db, completed=60, suggested=1, failed=0)
    from tools.ops_hub.blueprint import create_ops_hub_blueprint

    app = Flask(__name__, template_folder=str(ROOT / "tools/dashboard/templates"))
    app.register_blueprint(create_ops_hub_blueprint())
    captured = {}
    import flask

    flask.template_rendered.connect(lambda s, template, context, **kw: captured.update(context), app, weak=False)
    app.jinja_loader = None
    from jinja2 import DictLoader

    app.jinja_env.loader = DictLoader({"ops_hub/self_healing.html": "{{ data.summary.total_events }}"})
    resp = app.test_client().get("/ops/self-healing")

    assert resp.get_data(as_text=True) == "61"


def test_innovation_sql_is_authored_for_postgresql():
    """psycopg2 raises on a bare ? placeholder."""
    import re

    for name in ("db.py", "reporting_engine.py"):
        text = (ROOT / "apps/innovation" / name).read_text(encoding="utf-8")
        assert not re.search(r"=\?|\(\?|\?,|LIMIT \?", text), name


def test_innovation_write_and_read_round_trip(fresh_db):
    idb = importlib.import_module("apps.innovation.db")
    idb.migrate()
    idea = idb.create_idea("t", "n", "n@x", "role", "Ops")
    assert idb.get_idea(idea["id"])["title"] == "t"
    idb.add_comment(idea["id"], "a", "b")
    assert idb.pipeline_stats()["total"] == 1
