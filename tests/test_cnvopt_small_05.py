# CUI // SP-CTI
"""cnvopt-small-05: SQLite tables the login row-label predicate could not read."""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest

from tools.db.storage import get_connection
from tools.security.security_context import SecurityContext

# One table of each origin: base schema, canvas-created, and a dashboard-only one
# PostgreSQL has no label column for.
TABLES = ["stig_findings", "sg_wargames", "security_scan_results"]


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    monkeypatch.setenv("ICDEV_DATABASE_URL", "")
    return path


def _make(path, tables=TABLES):
    with sqlite3.connect(str(path)) as conn:
        for t in tables:
            conn.execute(f"CREATE TABLE {t} (id TEXT)")
            conn.execute(f"INSERT INTO {t} VALUES ('a')")


def _columns(path, table):
    with sqlite3.connect(str(path)) as conn:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _reader(classification):
    conn = get_connection()
    conn.set_security_context(SecurityContext(user_id="u", classification=classification))
    return conn


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("sql", ["SELECT id FROM {t}", "SELECT e.id FROM {t} e JOIN {t} f ON f.id = e.id"])
def test_login_read_of_a_table_created_without_the_label(db, table, sql):
    _make(db)
    assert len(_reader("CUI").execute(sql.format(t=table)).fetchall()) == 1


def test_healed_rows_are_labelled_cui_and_not_readable_below_it(db):
    _make(db)
    assert _reader("UNCLASSIFIED").execute("SELECT id FROM stig_findings").fetchall() == []


def test_a_table_outside_the_label_list_is_not_altered(db):
    _make(db, ["my_scratch"])
    with pytest.raises(sqlite3.OperationalError, match="classification"):
        _reader("CUI").execute("SELECT id FROM my_scratch")
    assert "classification" not in _columns(db, "my_scratch")


def test_migration_labels_an_existing_database(db):
    _make(db, TABLES + ["my_scratch"])
    migration = next(
        (Path(__file__).resolve().parents[1] / "tools/db/migrations").glob("*_sqlite_remaining_row_labels")
    )
    spec = importlib.util.spec_from_file_location("m05", migration / "up.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with sqlite3.connect(str(db)) as conn:
        mod.up(conn)
        mod.up(conn)  # idempotent
    for table in TABLES:
        assert "classification" in _columns(db, table)
    assert "classification" not in _columns(db, "my_scratch")


def test_fresh_init_has_no_unlabelled_table(db):
    from tools.db.init_icdev_db import init_db
    from tools.db.row_labels import labelled_tables

    init_db(db)
    with sqlite3.connect(str(db)) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    missing = [t for t in names if t in labelled_tables() and "classification" not in _columns(db, t)]
    assert missing == []
    assert "stig_findings" in labelled_tables()


@pytest.mark.parametrize("table,column", [
    ("audit_trail", "hash"),
    ("sbom_records", "sbom_version"),
    ("wg_style_profiles", "content_type"),
    ("pulse_posts", "generated_video_path"),
    ("ni_devices", "source"),
    ("sg_vessel_tracks", "source"),
    ("studio_workflows", "source_doc_text"),
])
def test_column_added_by_a_migration_the_table_never_received(db, table, column):
    _make(db, [table])
    get_connection().execute(f"SELECT {column} FROM {table}").fetchall()
    assert column in _columns(db, table)


def test_a_missing_column_that_is_not_declared_still_fails(db):
    _make(db, ["audit_trail"])
    with pytest.raises(sqlite3.OperationalError, match="nonsense"):
        get_connection().execute("SELECT nonsense FROM audit_trail")


def _network_client(monkeypatch, *modules):
    """A Flask app serving the given network route modules over the SQLite file."""
    from flask import Blueprint, Flask

    import tools.network.db.init_db as nc_db

    monkeypatch.setattr(nc_db, "get_connection", get_connection)
    bp = Blueprint("nc", __name__)
    for name, register in modules:
        module = importlib.import_module(f"tools.network.routes.{name}")
        monkeypatch.setattr(module, "nc_login_required", lambda f: f)
        getattr(module, register)(bp)
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app.test_client()


def test_network_dashboards_query_columns_that_exist(db, monkeypatch):
    with sqlite3.connect(str(db)) as conn:
        conn.executescript("""
            CREATE TABLE nc_change_requests (id TEXT NOT NULL, title TEXT NOT NULL,
                topology_id TEXT, status TEXT);
            CREATE TABLE nc_intent_validations (id TEXT NOT NULL, topology_id TEXT,
                failed INTEGER, violations_json TEXT);
            CREATE TABLE nc_compliance_findings (id TEXT NOT NULL, topology_id TEXT,
                rule_id TEXT NOT NULL, regime TEXT NOT NULL, title TEXT NOT NULL,
                severity TEXT, status TEXT, description TEXT);
            CREATE TABLE nc_versions (id TEXT NOT NULL, topology_id TEXT,
                version_num INTEGER NOT NULL, graph_json TEXT NOT NULL, created_at TEXT);
            INSERT INTO nc_intent_validations (id, topology_id, failed, violations_json) VALUES
                ('a', 't', 1, '{"result": "fail"}'), ('b', 't', 1, '{"result": "error"}'),
                ('c', 't', 0, '[]');
            INSERT INTO nc_compliance_findings (id, topology_id, rule_id, regime, title,
                severity, status) VALUES ('f', 't', 'R-1', 'stig', 'Weak TLS', 'CAT1', 'open');
            INSERT INTO nc_versions (id, topology_id, version_num, graph_json, created_at)
                VALUES ('v', 't', 2, '{}', 'now');
        """)
    client = _network_client(
        monkeypatch, ("governance", "register_governance_routes"), ("analysis", "register_analysis_routes")
    )

    dashboard = client.get("/api/governance/dashboard").get_json()
    assert dashboard["overall_intent_status"] == "error"
    matrix = client.get("/api/topologies/t/analysis/risk-matrix").get_json()["matrix"]
    assert (matrix[0]["name"], matrix[0]["impact"]) == ("Weak TLS", 5)
    trend = client.get("/api/topologies/t/analysis/trend").get_json()["trend"]
    assert (trend[0]["version"], trend[0]["compliance_score"]) == (2, None)


def test_dataset_balance_reads_the_label_note(db):
    from flask import Flask

    from tools.dashboard.api.rag_eval import rag_eval_api

    with sqlite3.connect(str(db)) as conn:
        conn.execute("""
            CREATE TABLE ft_dataset_examples (id TEXT NOT NULL, dataset_id TEXT,
                system_prompt TEXT, user_input TEXT NOT NULL, expected_output TEXT NOT NULL,
                content_hash TEXT NOT NULL, classification TEXT)
        """)
        conn.execute(
            "INSERT INTO ft_dataset_examples VALUES ('e', 'd', 'x [taxonomy:fact_single]', 'q', 'a', 'h', 'CUI')"
        )
    app = Flask(__name__)
    app.register_blueprint(rag_eval_api)

    body = app.test_client().get("/api/rag-eval/dataset-balance").get_json()

    assert body["distribution"] == {"fact_single": 1}
