"""cnvopt-app-01: request-path defects in the DIC, Cortex and ACE canvases."""
from __future__ import annotations

import importlib
import json
import sqlite3

import pytest
from flask import Flask, g

from tools.db import storage


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "cnvopt.db"
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    monkeypatch.setenv("ACE_DB_PATH", str(path))
    monkeypatch.setattr(storage, "DB_PATH", str(path))
    return path


def _script(path, sql):
    conn = sqlite3.connect(path)
    conn.executescript(sql)
    conn.commit()
    conn.close()


class _Counting:
    """Wraps a storage connection and records the SQL it is asked to run."""

    def __init__(self, conn, log):
        self._conn, self._log = conn, log

    def execute(self, sql, *args):
        self._log.append(sql)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


# ── Cortex ──────────────────────────────────────────────────────────────────

def test_service_keys_list_inside_a_request_with_a_security_context(db):
    keys = importlib.import_module("tools.cortex.service_keys")
    _script(db, """CREATE TABLE cortex_service_keys (id TEXT PRIMARY KEY, label TEXT,
        key_hash TEXT, key_prefix TEXT, tenant_id TEXT, classification_ceiling TEXT,
        scopes TEXT, status TEXT, created_by TEXT, created_at TEXT, last_used_at TEXT,
        revoked_at TEXT, revoked_by TEXT);
        INSERT INTO cortex_service_keys (id, label, tenant_id, status, scopes)
        VALUES ('k1', 'compass', 'compass', 'active', '[]');""")
    from tools.security.security_context import SecurityContext

    app = Flask(__name__)
    with app.test_request_context("/"):
        g.security_context = SecurityContext(user_id="u", tenant_id="default")
        assert [k["id"] for k in keys.list_keys()] == ["k1"]


_INTAKE_SQL = """
CREATE TABLE intake_sessions (id TEXT PRIMARY KEY, customer_name TEXT, customer_org TEXT,
    session_status TEXT, classification TEXT, impact_level TEXT, readiness_score REAL,
    context_summary TEXT, created_at TEXT);
CREATE TABLE intake_requirements (
    id text NOT NULL,
    session_id text NOT NULL,
    project_id text,
    source_turn integer,
    raw_text text NOT NULL,
    refined_text text,
    requirement_type text DEFAULT 'functional',
    priority text DEFAULT 'medium',
    status text DEFAULT 'draft',
    clarity_score real DEFAULT 0.0,
    completeness_score real DEFAULT 0.0,
    testability_score real DEFAULT 0.0,
    feasibility_score real DEFAULT 0.0,
    compliance_impact text,
    gaps text,
    ambiguities text,
    acceptance_criteria text,
    source_document text,
    source_section text,
    classification text DEFAULT 'CUI',
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE intake_conversation (
    id integer NOT NULL,
    session_id text NOT NULL,
    turn_number integer NOT NULL,
    role text NOT NULL,
    content text NOT NULL,
    content_type text DEFAULT 'text',
    extracted_requirements text,
    metadata text,
    classification text DEFAULT 'CUI',
    created_at text DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE safe_decomposition (
    id text NOT NULL,
    session_id text NOT NULL,
    project_id text,
    parent_id text,
    level text NOT NULL,
    title text NOT NULL,
    description text,
    acceptance_criteria text,
    story_points integer,
    t_shirt_size text,
    pi_target text,
    team text,
    wsjf_score real,
    source_requirement_ids text,
    nist_controls text,
    ato_impact_tier text,
    status text DEFAULT 'draft',
    classification text DEFAULT 'CUI',
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE intake_documents (
    id text NOT NULL,
    session_id text NOT NULL,
    document_type text NOT NULL,
    file_name text NOT NULL,
    file_path text NOT NULL,
    file_hash text NOT NULL,
    file_size_bytes integer,
    mime_type text,
    extraction_status text DEFAULT 'pending',
    extracted_sections text,
    extracted_requirements_count integer DEFAULT 0,
    classification text DEFAULT 'CUI',
    uploaded_at text DEFAULT CURRENT_TIMESTAMP);
"""


def test_intake_sessions_read_the_real_schema(db):
    console = importlib.import_module("tools.cortex.console")
    _script(db, _INTAKE_SQL)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO intake_sessions VALUES ('s1','PMO','org','active','CUI','IL5',0.4,?,'2026-01-01')",
        (json.dumps({"bridge_tenant": "compass"}),))
    conn.execute("INSERT INTO intake_requirements (id, session_id, raw_text) VALUES ('r1','s1','ask')")
    # Newer non-bridge sessions must not push the bridge session out of the window.
    conn.executemany(
        "INSERT INTO intake_sessions (id, context_summary, created_at) VALUES (?, '{}', '2026-02-01')",
        [(f"x{i}",) for i in range(console._MAX_LIMIT * 5)])
    conn.commit()
    conn.close()

    result = console.intake_sessions()

    assert result["status"] == "ok", result
    session = result["sessions"][0]
    assert (session["id"], session["status"], session["requirement_count"]) == ("s1", "active", 1)


def test_bridge_session_get_reports_the_status(monkeypatch):
    rest_intake = importlib.import_module("tools.cortex.rest_intake")
    monkeypatch.setattr(rest_intake, "_bridge_tenant_ok", lambda sid: True)
    monkeypatch.setattr(rest_intake, "_get_session",
                        lambda sid: {"id": sid, "session_status": "paused"})

    class _Conn:
        def execute(self, *a):
            return type("C", (), {"fetchall": lambda self: []})()

        def close(self):
            pass

    monkeypatch.setattr(rest_intake, "_db", _Conn)
    view = rest_intake.api_v1_intake_session_get
    while hasattr(view, "__wrapped__"):
        view = view.__wrapped__
    assert view({}, "s1")["session"]["status"] == "paused"


# ── ACE ─────────────────────────────────────────────────────────────────────

def test_coworker_index_counts_all_instances_and_old_active_teams(db, monkeypatch):
    ace = importlib.import_module("tools.ace.blueprint")
    _script(db, """CREATE TABLE ace_instances (id TEXT PRIMARY KEY, name TEXT, role_id TEXT,
        state TEXT, trust_tier TEXT, created_at TEXT, updated_at TEXT);
        CREATE TABLE ace_coworkers (
            id text NOT NULL,
            instance_id text NOT NULL,
            role_id text NOT NULL,
            display_name text DEFAULT '' NOT NULL,
            state text DEFAULT 'idle' NOT NULL,
            trust_tier text DEFAULT 'yellow' NOT NULL,
            assigned_step text DEFAULT '',
            last_active_at text,
            created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
            trust_score real DEFAULT 0.5);""")
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO ace_instances (id, state, created_at) VALUES ('old','active','2020')")
    conn.executemany(
        "INSERT INTO ace_instances (id, state, created_at) VALUES (?, 'done', '2026')",
        [(f"d{i}",) for i in range(ace._DEFAULT_LIMIT)])
    conn.commit()
    conn.close()
    seen = {}
    monkeypatch.setattr(ace, "_render_page", lambda template, **ctx: seen.update(ctx) or "ok")

    ace.index()

    assert seen.get("total_instances") == ace._DEFAULT_LIMIT + 1
    assert [i["id"] for i in seen["active"]] == ["old"]


# ── Document Intelligence ───────────────────────────────────────────────────

@pytest.fixture
def dic(db, monkeypatch):
    bp = importlib.import_module("tools.document_intelligence.blueprint")
    orch = importlib.import_module("tools.document_intelligence.ingest_orchestrator")
    conn = storage.get_connection()
    orch._ensure_schema(conn)
    conn.close()
    sql = ["""CREATE TABLE IF NOT EXISTS dic_team_access (
        access_id text NOT NULL,
        collection_id text NOT NULL,
        user_id text NOT NULL,
        role text DEFAULT 'viewer' NOT NULL,
        granted_by text DEFAULT '',
        tenant_id text DEFAULT 'default',
        created_at text DEFAULT CURRENT_TIMESTAMP,
        classification text DEFAULT 'CUI');"""]
    for i in range(20):
        sql.append(
            f"INSERT INTO dic_documents (doc_id, collection_id, title, created_at, tenant_id, classification)"
            f" VALUES ('d{i}','c1','T{i}','2026-01-{i + 1:02d}','default','CUI');")
    for n, status in ((1, "approved"), (2, "draft")):
        sql.append(
            f"INSERT INTO dic_versions (version_id, doc_id, version_no, status, origin, created_at, tenant_id, classification)"
            f" VALUES ('v{n}','d0',{n},'{status}','human_authored','2026','default','CUI');")
    sql.append("INSERT INTO dic_chunk_links (link_id, doc_id, version_id, rag_chunk_id, collection_id,"
               " chunk_index, created_at, tenant_id, classification)"
               " VALUES ('l1','d0','v2','r','c1',0,'2026','default','CUI');")
    _script(db, "\n".join(sql))
    log: list = []
    real = bp._conn
    monkeypatch.setattr(bp, "_conn", lambda: _Counting(real(), log))
    monkeypatch.setattr(bp, "_security_context", lambda: ("default", "CUI"))
    return bp, log


def test_collection_documents_is_not_n_plus_one(dic):
    bp, log = dic
    app = Flask(__name__)
    from tools.security.security_context import SecurityContext

    with app.test_request_context("/"):
        # A logged-in request carries RLS predicates, which are injected into the SQL.
        g.security_context = SecurityContext(user_id="u", tenant_id="default", clearance_level=2)
        body = bp.api_collection_documents("c1").get_json()

    docs = {d["doc_id"]: d for d in body["documents"]}
    d0 = docs["d0"]
    assert (d0["latest_version_id"], d0["latest_status"], d0["version_count"], d0["chunk_count"]) \
        == ("v2", "draft", 2, 1)
    assert (docs["d1"]["latest_version_id"], docs["d1"]["version_count"]) == ("", 0)
    assert len([q for q in log if "dic_versions" in q or "dic_chunk_links" in q]) <= 2


def test_collections_page_counts_are_grouped(dic, db, monkeypatch):
    bp, log = dic
    from tools.security.security_context import SecurityContext

    _script(db, "\n".join(
        f"INSERT INTO dic_collections (collection_id, name, created_at, tenant_id, classification)"
        f" VALUES ('c{i}','n{i}','2026-01-0{i}','default','CUI');" for i in (1, 2, 3)))
    seen = {}
    monkeypatch.setattr(bp, "render_template", lambda template, **ctx: seen.update(ctx) or "ok")
    app = Flask(__name__)
    with app.test_request_context("/"):
        g.security_context = SecurityContext(user_id="u", tenant_id="default", clearance_level=2)
        bp.collections()

    assert {c["collection_id"]: c["doc_count"] for c in seen["collections"]} \
        == {"c1": 20, "c2": 0, "c3": 0}
    assert len([q for q in log if "dic_documents" in q]) == 1


def test_doc_titles_are_read_in_one_query(dic):
    bp, log = dic
    mod = importlib.import_module("tools.document_intelligence.modernization_routes")
    app = Flask(__name__)
    with app.test_request_context("/"):
        mod._open_findings, saved = (lambda doc_id=None: [
            {"doc_id": f"d{i}", "finding_type": "t", "severity": "low"} for i in range(5)
        ]), mod._open_findings
        saved_conn, mod._conn = mod._conn, bp._conn
        try:
            body = mod.api_modernization_summary().get_json()
        finally:
            mod._open_findings, mod._conn = saved, saved_conn

    assert sorted(d["title"] for d in body["documents"]) == ["T0", "T1", "T2", "T3", "T4"]
    assert len([q for q in log if "dic_documents" in q]) == 1


def test_dic_parent_id_lookups_are_indexed(dic, db):
    conn = sqlite3.connect(db)
    for table, column in (("dic_documents", "collection_id"), ("dic_versions", "doc_id"),
                          ("dic_chunk_links", "doc_id"), ("dic_sections", "doc_id"),
                          ("dic_sections", "version_id")):
        plan = " ".join(r[-1] for r in conn.execute(
            f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE {column} = 'x'"))
        assert "USING INDEX" in plan, f"{table}.{column}: {plan}"
    conn.close()


# ── Cortex governance lists: role gate and tenant scope ─────────────────────

def _cortex_client(role, tenant):
    from tools.cortex.blueprint import cortex_bp

    app = Flask(__name__)
    app.config["TESTING"] = True

    @app.before_request
    def _sign_in():
        g.current_user = {"id": "u", "role": role, "tenant_id": tenant}

    app.register_blueprint(cortex_bp)
    return app.test_client()


@pytest.fixture
def two_tenants(db):
    _script(db, """CREATE TABLE cortex_service_keys (id TEXT PRIMARY KEY, label TEXT,
        key_hash TEXT, key_prefix TEXT, tenant_id TEXT, classification_ceiling TEXT,
        scopes TEXT, status TEXT, created_by TEXT, created_at TEXT, last_used_at TEXT,
        revoked_at TEXT, revoked_by TEXT);
        INSERT INTO cortex_service_keys (id, label, tenant_id, status, scopes)
        VALUES ('ka','a','tenant-a','active','[]'), ('kb','b','tenant-b','active','[]');"""
            + _INTAKE_SQL)
    conn = sqlite3.connect(db)
    for sid, tenant in (("sa", "tenant-a"), ("sb", "tenant-b")):
        conn.execute("INSERT INTO intake_sessions (id, context_summary, created_at) VALUES (?,?,'2026')",
                     (sid, json.dumps({"bridge_tenant": tenant})))
    conn.commit()
    conn.close()


@pytest.mark.parametrize("url,key,mine", [
    ("/cortex/api/intake/sessions", "sessions", "sa"),
    ("/cortex/api/service-keys", "keys", "ka"),
])
def test_governance_lists_show_only_the_callers_tenant(two_tenants, url, key, mine):
    # A query string must not pick the tenant.
    body = _cortex_client("admin", "tenant-a").get(url + "?tenant_id=tenant-b").get_json()
    assert [row["id"] for row in body[key]] == [mine], body


@pytest.mark.parametrize("url,key", [
    ("/cortex/api/intake/sessions", "sessions"),
    ("/cortex/api/service-keys", "keys"),
])
def test_governance_lists_fail_closed_without_a_tenant(two_tenants, url, key):
    body = _cortex_client("admin", None).get(url).get_json()
    assert body[key] == [] and body["status"] == "unavailable", body
    assert "tenant" in body["error"]


def test_intake_list_is_for_admin_and_isso_only(two_tenants):
    assert _cortex_client("developer", "tenant-a").get("/cortex/api/intake/sessions").status_code == 403
    assert _cortex_client("isso", "tenant-a").get("/cortex/api/intake/sessions").status_code == 200
