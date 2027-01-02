# CUI // SP-CTI
"""cnvopt-small-07: code errors behind GET 500s (and 200s carrying an error)."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]


def _mod(name: str):
    return importlib.import_module(name)


def _get(blueprint, url: str, **environ):
    app = Flask(__name__)
    app.register_blueprint(blueprint)
    return app.test_client().get(url, **environ)


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    conn = _mod("tools.db.storage").get_connection(str(path))
    yield conn
    conn.close()


# ── Row-level predicate ──────────────────────────────────────────────────────

def test_predicate_is_not_injected_into_a_subquery_group_by():
    inject = _mod("tools.security.row_security").inject_row_predicate
    sql = ("SELECT s.a FROM t s INNER JOIN (SELECT a, MAX(b) AS m FROM t GROUP BY a) x "
           "ON s.a = x.a ORDER BY s.b")
    out, _, _ = inject(sql, tenant_id=None, classification="CUI")
    assert "GROUP BY a) x ON s.a = x.a" in out
    assert out.index("WHERE (s.classification") > out.index(") x ON")


# ── Ops hub adapters call functions that exist ───────────────────────────────

def test_ops_cost_uses_the_cost_intelligence_functions(monkeypatch):
    cost = _mod("tools.llm.cost_intelligence")
    monkeypatch.setattr(cost, "get_cost_dashboard", lambda: {"month_spend_usd": 2.5})
    monkeypatch.setattr(cost, "get_cost_alerts", lambda: {"alerts": []})
    monkeypatch.setattr(cost, "recommend_optimizations", list)
    ops = _mod("tools.ops_hub.llmops_engine")
    assert ops.get_cost_report() == {"month_spend_usd": 2.5}
    assert ops.get_cost_anomalies() == []
    assert ops.get_cost_recommendations() == []


def test_ops_slos_do_not_call_an_unmeasured_slo_met(monkeypatch):
    rows = [{"id": "a", "service_name": "api", "status": "healthy", "current_value": None},
            {"id": "b", "service_name": "api", "status": "healthy", "current_value": 0.99}]
    monkeypatch.setattr(_mod("tools.sre.slo_manager"), "get_slo_dashboard", lambda: rows)
    out = _mod("tools.ops_hub.aiops_engine").get_slo_dashboard()
    assert [s["status"] for s in out["slos"]] == ["unmeasured", "met"]


def test_ops_incidents_and_runbooks(monkeypatch):
    incidents = _mod("tools.sre.incident_commander")
    books = _mod("tools.sre.runbook_executor")
    monkeypatch.setattr(incidents, "list_incidents",
                        lambda status_filter=None: [{"id": "i1", "status": "detected"}])
    monkeypatch.setattr(incidents, "get_mttr_stats", lambda: {"mttr_by_severity": {}})
    monkeypatch.setattr(books, "list_runbooks", lambda: [{"id": "r1", "auto_execute": 1}])
    monkeypatch.setattr(books, "get_execution_history", lambda limit=20: [])
    ops = _mod("tools.ops_hub.aiops_engine")
    assert ops.get_incidents()[0]["status"] == "open"
    assert ops.get_incident_dashboard()["open_count"] == 1
    assert ops.get_runbooks()[0]["auto_executable"] is True
    assert ops.get_runbook_executions() == []


def test_ops_topology_feeds_the_page(monkeypatch):
    topo = _mod("tools.agent.topology")
    monkeypatch.setattr(topo, "build_topology", lambda: {"nodes": [{"id": "n"}], "edges": []})
    monkeypatch.setattr(topo, "find_single_points_of_failure", lambda graph=None: ["n"])
    monkeypatch.setattr(topo, "find_air_gap_paths", lambda graph=None: {"f": {}})
    ops = _mod("tools.ops_hub.aiops_engine")
    assert ops.get_topology()["topology"]["spof_nodes"] == [{"id": "n"}]
    assert ops.get_airgap_paths() == {"f": {}}


# ── Dashboard APIs ───────────────────────────────────────────────────────────

def test_evidence_stats_answers(db):
    resp = _get(_mod("tools.dashboard.api.evidence").evidence_api, "/api/evidence/stats")
    assert resp.status_code == 200
    assert resp.get_json()["total_frameworks"] > 0


def test_oracle_summary_reads_sqlite_rows(db):
    from tests._schema_compat import ensure_table

    ensure_table(
        db,
        """
        CREATE TABLE IF NOT EXISTS oracle_predictions (
            id TEXT PRIMARY KEY NOT NULL,
            lens_id TEXT NOT NULL,
            lens_name TEXT NOT NULL,
            prediction_text TEXT NOT NULL,
            confidence REAL NOT NULL,
            created_at TEXT NOT NULL,
            severity TEXT NOT NULL,
            horizon_days INTEGER NOT NULL,
            scoring_weights TEXT,
            outcome TEXT
        )
        """
    )
    db.execute(
        "INSERT INTO oracle_predictions (id, lens_id, lens_name, prediction_text, confidence, "
        "created_at, severity, horizon_days, scoring_weights) "
        "VALUES ('p1', 'l1', 'Lens', 'text', 0.9, '2999-01-01', 'High', 4, '{\"Convergence\": 1}')"
    )
    db.commit()
    body = _get(_mod("tools.dashboard.api.oracle").oracle_api, "/api/oracle/summary").get_json()
    assert "error" not in body
    assert (body["total_24h"], body["unresolved_convergence"], body["severity"]["high"]) == (1, 1, 1)


def test_sandbox_log_without_the_table_is_empty_not_500(db):
    resp = _get(_mod("tools.dashboard.api.sandbox").sandbox_api, "/api/sandbox/log")
    assert resp.status_code == 200
    assert resp.get_json()["rows"] == []


def test_readiness_of_an_unknown_project_is_404(monkeypatch):
    def missing(project_id):
        raise ValueError(f"Project '{project_id}' not found")

    monkeypatch.setattr(_mod("tools.canvas.orchestrator"), "compute_readiness", missing)
    api = _mod("tools.dashboard.api.canvas_projects").canvas_projects_api
    assert _get(api, "/api/canvas-projects/nope/readiness").status_code == 404


def test_nlq_schema_survives_a_table_it_cannot_count(monkeypatch):
    nlq = _mod("tools.dashboard.nlq_processor")

    class Conn:
        rolled_back = False

        def execute(self, sql):
            if sql.startswith("SELECT COUNT"):
                raise RuntimeError('column "classification" does not exist')
            return type("C", (), {"fetchall": lambda _: []})()

        def rollback(self):
            self.rolled_back = True

        def close(self):
            pass

    fake = Conn()
    monkeypatch.setattr(nlq, "get_connection", lambda **kw: fake)
    monkeypatch.setattr(nlq, "list_tables", lambda c: ["a"])
    assert nlq.extract_schema()["a"]["row_count"] is None
    assert fake.rolled_back


# ── Strategos ────────────────────────────────────────────────────────────────

def test_darkweb_signals_filters_by_status_on_sqlite(db):
    db.execute("CREATE TABLE sg_darkweb_signals "
               "(id TEXT, relevance_score REAL, status TEXT, classification TEXT)")
    for row in (("a", "new"), ("b", "done")):
        db.execute("INSERT INTO sg_darkweb_signals VALUES (%s, 1, %s, 'CUI')", row)
    db.commit()
    api = _mod("apps.strategos.blueprint").create_strategos_api_blueprint()
    app = Flask(__name__)
    app.register_blueprint(api, url_prefix="/s")
    client = app.test_client()
    assert client.get("/s/darkweb/signals").get_json()["total"] == 2
    assert client.get("/s/darkweb/signals?status=new").get_json()["total"] == 1


def test_safe_fetch_recognises_a_postgresql_missing_table(monkeypatch):
    sg = _mod("apps.strategos.blueprint")

    def conn_raising(message):
        class Conn:
            def execute(self, *a):
                raise RuntimeError(message)

            def close(self):
                pass

        return lambda: Conn()

    monkeypatch.setattr(sg, "get_connection", conn_raising('relation "sg_x" does not exist'))
    assert sg._safe_fetch("SELECT 1") == []
    monkeypatch.setattr(sg, "get_connection",
                        conn_raising('column "c" of relation "sg_x" does not exist'))
    with pytest.raises(RuntimeError):
        sg._safe_fetch("SELECT 1")


# ── Network ──────────────────────────────────────────────────────────────────

def test_ip_space_reports_the_real_postgresql_error():
    ips = _mod("tools.network.ip_address_space")

    class Conn:
        _backend = "postgresql"
        calls = 0

        def execute(self, sql, params=()):
            self.calls += 1
            raise RuntimeError("real error" if self.calls == 1 else "transaction is aborted")

    with pytest.raises(RuntimeError, match="real error"):
        ips.list_ip_space_definitions(Conn())


def test_naming_conventions_use_a_canvas_connection(monkeypatch):
    naming = _mod("tools.network.naming_engine")
    seen = []
    monkeypatch.setattr(naming, "get_canvas_connection",
                        lambda **kw: seen.append(kw) or "conn", raising=False)
    assert naming._get_conn() == "conn"
    assert seen == [{"sqlite_path": naming.DB_PATH}]


def test_geo_sites_groups_or_aggregates_every_column():
    src = (ROOT / "tools/network/routes/import_io.py").read_text(encoding="utf-8")
    assert "MAX(city) AS city" in src and "MAX(facility) AS facility" in src


def test_collab_manager_has_what_the_canvas_routes_call(monkeypatch):
    mgr = _mod("tools.canvas.collaboration").CanvasCollabManager("zz", db_path=":memory:")
    real_poll = type(mgr).poll
    assert callable(mgr.update_cursor)
    monkeypatch.setattr(mgr, "participants", lambda design_id: ["p"])
    assert mgr.get_participants("d") == ["p"]
    monkeypatch.setattr(mgr, "poll", lambda design_id: {"participants": ["p"]})
    assert real_poll(mgr, "d", 7) == ([], ["p"], 7)


# ── Pages ────────────────────────────────────────────────────────────────────

def test_geospatial_renders_its_own_template(monkeypatch):
    geo = _mod("src.routes.dashboard")
    names = []
    monkeypatch.setattr(geo, "render_template", lambda name, **kw: names.append(name) or "")
    geo.geospatial_page()
    assert names[0] != "index.html"  # the dashboard home page wins that name
    assert (ROOT / "templates" / names[0]).is_file()


def test_migration_page_renders_without_the_migration_canvas():
    from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader

    env = Environment(loader=ChoiceLoader([
        DictLoader({"base.html": "{% block content %}{% endblock %}"}),
        FileSystemLoader(str(ROOT / "tools/dashboard/templates")),
    ]))

    def url_for(endpoint, **kw):
        raise LookupError(endpoint)

    env.globals["url_for"] = url_for
    head = env.get_template("migration.html").render(mc_enabled=False)
    assert "7R Assessment" in head


def test_workflow_canvas_error_template_exists():
    src = (ROOT / "tools/workflow_canvas/blueprint.py").read_text(encoding="utf-8")
    for name in re.findall(r'render_template\("([^"]*404[^"]*)"', src):
        assert (ROOT / "tools/dashboard/templates" / name).is_file(), name


def test_workflow_canvas_unknown_chain_is_404(monkeypatch):
    def missing(chain_id):
        raise ValueError(f"Chain {chain_id} not found")

    monkeypatch.setattr(_mod("tools.workflow_canvas.roi_calculator"), "chain_roi_from_db", missing)
    wfc = _mod("tools.workflow_canvas.blueprint")
    monkeypatch.setattr(wfc, "_ensure_init", lambda: None)
    resp = _get(wfc.create_wfc_blueprint(), "/workflow-canvas/api/chains/nope/roi")
    assert resp.status_code == 404


def test_security_canvas_opens_no_private_sqlite_connection():
    src = (ROOT / "tools/security_canvas/blueprint.py").read_text(encoding="utf-8")
    assert "_sq.connect(" not in src


def test_unknown_stig_check_is_404(monkeypatch):
    govlift = _mod("tools.migration_canvas.govlift.blueprint")
    monkeypatch.setattr(_mod("tools.migration_canvas.govlift.stig_checker"),
                        "get_stig_check", lambda check_id: None)
    monkeypatch.setattr(govlift, "render_template", lambda name, **kw: name)
    resp = _get(govlift.create_govlift_blueprint(), "/govlift/stig/nope")
    assert (resp.status_code, resp.get_data(as_text=True)) == (404, "404.html")


@pytest.mark.parametrize("name", ["cicd", "filesync", "nlq"])
def test_dashboard_api_reads_the_configured_database(name, monkeypatch, tmp_path):
    import importlib.util

    monkeypatch.setenv("ICDEV_DB_PATH", str(tmp_path / "configured.db"))
    source = _mod(f"tools.dashboard.api.{name}").__file__
    spec = importlib.util.spec_from_file_location(f"_cnvopt_{name}", source)
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)

    assert fresh.DB_PATH == tmp_path / "configured.db"


def test_findings_union_keeps_the_row_label_for_the_outer_filter(monkeypatch):
    api = _mod("tools.dashboard.api.security_scan")
    statements = []

    class Conn:
        def execute(self, sql, params=()):
            statements.append(sql)
            return type("R", (), {"fetchone": lambda s: [0], "fetchall": lambda s: []})()

        def close(self):
            pass

    monkeypatch.setattr(api, "_get_db", Conn)
    monkeypatch.setattr(api, "_table_exists", lambda conn, table: True)
    assert _get(api.security_scan_api, "/api/security-scan/findings").status_code == 200

    assert len(statements) == 2
    for sql in statements:
        assert sql.count("created_at, classification") == 2, sql
        assert ") AS findings" in sql


def test_brief_status_selects_only_columns_the_table_has():
    source = (ROOT / "apps" / "strategos" / "blueprint.py").read_text(encoding="utf-8")
    start = source.index("def api_intel_brief_status")
    assert "escalation_rung" not in source[start:start + 900]
