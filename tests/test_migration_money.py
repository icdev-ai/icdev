# CUI // SP-CTI
"""migration-money -- ICDEV[IT] <-> ICDEV[TBM] migration money (Phase 2), and three review fixes.

1. BOM export: the canvas builds an ``icdev.migration_bom/1`` per application, one option per assessed 7R
   strategy, validated against the schema vendored from ICDEV[TBM] (context/contracts/).
2. Estimate import: ICDEV[TBM]'s ``icdev_tbm.migration_estimate/1`` (ICDEV_TBM_MIGRATION_ESTIMATES) measures the
   7R cost criteria that were always None; anything not public_list, restricted or float money is refused.
3. Price-aware recommendations: recommend_target / compute_rightsizing prefer the cheapest comparable fit and
   expose the public-list monthly price; an unpriced instance stays eligible and is never $0.
4. (a) the catalogue fetchers asserted GovCloud / IL 2-4-5 / FedRAMP on every type -- now unknown (NULL);
   (b) MDC readiness reported a VPC, subnets, IAM and SCT as present with no evidence -- now not assessed;
   (c) auto_assign_waves ignored dependencies -- now a server never lands before what it depends on, and
       dependency cycles are reported.

All values are SYNTHETIC.
"""
from __future__ import annotations

import importlib
import io
import json
import sqlite3
from pathlib import Path

import pytest

from tests._schema_compat import ensure_tables

# icx-sec-03: the consoles read their reader from the person's own row, and a modernisation record is its
# project's tenant's; these tests' people and agent are the single tenant's (tests/_tenancy_fixtures.py).
from tests._tenancy_fixtures import tenantless_people  # noqa: E402,F401 — fixtures, used by name
pytestmark = pytest.mark.usefixtures("tenantless_people")

ROOT = Path(__file__).resolve().parents[1]

DDL = (
    "CREATE TABLE IF NOT EXISTS legacy_applications (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL, source_path TEXT NOT NULL, primary_language TEXT NOT NULL, language_version TEXT, framework TEXT, framework_version TEXT, app_type TEXT DEFAULT 'monolith', analysis_status TEXT DEFAULT 'registered', loc_total INTEGER DEFAULT 0, loc_code INTEGER DEFAULT 0, file_count INTEGER DEFAULT 0, complexity_score REAL DEFAULT 0.0, tech_debt_hours REAL DEFAULT 0.0, maintainability_index REAL DEFAULT 0.0)",
    "CREATE TABLE IF NOT EXISTS legacy_components (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL, name TEXT NOT NULL, component_type TEXT NOT NULL, file_path TEXT NOT NULL, qualified_name TEXT, loc INTEGER DEFAULT 0, cyclomatic_complexity REAL DEFAULT 0.0, coupling_score REAL DEFAULT 0.0, cohesion_score REAL DEFAULT 0.0, dependencies_in INTEGER DEFAULT 0, dependencies_out INTEGER DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS legacy_dependencies (id INTEGER PRIMARY KEY AUTOINCREMENT, legacy_app_id TEXT NOT NULL, source_component_id TEXT NOT NULL, target_component_id TEXT, dependency_type TEXT NOT NULL, evidence TEXT)",
    "CREATE TABLE IF NOT EXISTS legacy_apis (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL, component_id TEXT, method TEXT, path TEXT NOT NULL, handler_function TEXT)",
    "CREATE TABLE IF NOT EXISTS legacy_db_schemas (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL, db_type TEXT NOT NULL, table_name TEXT NOT NULL, column_name TEXT NOT NULL, data_type TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS migration_assessments (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL, component_id TEXT, assessment_scope TEXT DEFAULT 'application', rehost_score REAL DEFAULT 0.0, replatform_score REAL DEFAULT 0.0, refactor_score REAL DEFAULT 0.0, rearchitect_score REAL DEFAULT 0.0, repurchase_score REAL DEFAULT 0.0, retire_score REAL DEFAULT 0.0, retain_score REAL DEFAULT 0.0, recommended_strategy TEXT, cost_estimate_hours REAL, risk_score REAL DEFAULT 0.0, timeline_weeks INTEGER, ato_impact TEXT, tech_debt_reduction REAL DEFAULT 0.0, scoring_weights TEXT, evidence TEXT, assessed_at TEXT)",
)
APP = "app-shop"


@pytest.fixture()
def core(wf_db, monkeypatch):
    """The platform DB with one analysed legacy application (Java 8 / Struts, PostgreSQL schema)."""
    conn = sqlite3.connect(str(wf_db))
    try:
        ensure_tables(conn, DDL)
        # icx-sec-03: the application's project (a modernisation record is its project's; no tenant recorded).
        conn.execute("INSERT OR IGNORE INTO projects (id, name, type, directory_path) VALUES ('proj-1', 'Shop', 'webapp', '')")
        conn.execute("INSERT INTO legacy_applications (id, project_id, name, source_path, primary_language, "
                     "language_version, framework, analysis_status, loc_total, loc_code, tech_debt_hours, "
                     "maintainability_index) VALUES (?, 'proj-1', 'Shop', '/src/shop', 'java', '8', 'struts', "
                     "'analyzed', 4000, 3500, 40, 62)", (APP,))
        for cid, kind in (("c1", "class"), ("c2", "class"), ("c3", "test")):
            conn.execute("INSERT INTO legacy_components (id, legacy_app_id, name, component_type, file_path) "
                         "VALUES (?, ?, ?, ?, 'x.java')", (f"{APP}-{cid}", APP, cid, kind))
        conn.execute("INSERT INTO legacy_db_schemas (id, legacy_app_id, db_type, table_name, column_name, data_type) "
                     "VALUES ('s1', ?, 'postgresql', 'cart', 'id', 'int')", (APP,))
        conn.commit()
    finally:
        conn.close()
    sr = importlib.import_module("tools.modernization.seven_r_assessor")
    monkeypatch.setattr(sr, "DB_PATH", Path(wf_db))
    for var in ("ICDEV_ICOS_DECISIONS", "ICDEV_ICOS_JWKS", "ICDEV_TBM_MIGRATION_ESTIMATES", "ICDEV_TBM_PRICE_CATALOG"):
        monkeypatch.delenv(var, raising=False)
    return wf_db


@pytest.fixture()
def mc(tmp_path, monkeypatch):
    """The migration canvas's own SQLite DB, seeded."""
    monkeypatch.setenv("ICDEV_CANVAS_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("MC_DB_PATH", str(tmp_path / "migration_canvas.db"))
    monkeypatch.delenv("ICDEV_TBM_PRICE_CATALOG", raising=False)
    from tools.migration_canvas.db.init_db import get_connection, init_db

    init_db()
    return get_connection


def _exec(get_conn, sql, params=()):
    c = get_conn()
    try:
        cur = c.execute(sql, params)
        c.commit()
        return cur
    finally:
        c.close()


def _server(mc, sid, *, readiness=None, host=None, platform="aws", region="us-gov-west-1", vcpus=2, ram=8, disk=100,
            os_family="linux"):
    _exec(mc, "INSERT INTO mc_srv_sessions (id, src_hostname, tgt_platform, tgt_region, readiness_score) "
              "VALUES (%s,%s,%s,%s,%s)", (sid, host or sid, platform, region, readiness))
    _exec(mc, "INSERT INTO mc_srv_inventory (session_id, vcpus, ram_gb, total_disk_gb, os_family) "
              "VALUES (%s,%s,%s,%s,%s)", (sid, vcpus, ram, disk, os_family))
    c = mc()
    try:
        return str(c.execute("SELECT id FROM mc_srv_inventory WHERE session_id=%s", (sid,)).fetchone()[0])
    finally:
        c.close()


def _canvas_app(mc, app_id, name, server_inv_ids):
    _exec(mc, "INSERT INTO mc_app_inventory (id, name) VALUES (%s,%s)", (app_id, name))
    for i, inv in enumerate(server_inv_ids):
        _exec(mc, "INSERT INTO mc_app_server_bindings (id, app_id, server_id, role) VALUES (%s,%s,%s,'primary')",
              (f"{app_id}-b{i}", app_id, inv))


def _assess(estimates=None):
    from tools.modernization import seven_r_assessor as sr

    return sr.run_seven_r_assessment("proj-1", APP, estimates=estimates)


# ── 1. the vendored contract ──────────────────────────────────────────────────


def test_vendored_schema_is_tbms_migration_bom_v1_and_its_twin_is_identical():
    from tools.migration_canvas import migration_bom as mb

    schema = mb.load_schema()
    assert schema["$id"] == "icdev.migration_bom/1" == mb.BOM_FORMAT
    assert schema["properties"]["format"]["const"] == "icdev.migration_bom/1"
    assert tuple(schema["$defs"]["Option"]["properties"]["strategy"]["enum"]) == mb.STRATEGY_ORDER
    twin = ROOT / "icdev" / "data" / "context" / "contracts" / mb.SCHEMA_NAME
    assert twin.read_bytes() == (ROOT / "context" / "contracts" / mb.SCHEMA_NAME).read_bytes()


def test_validate_refuses_floats_two_selectors_and_unknown_fields():
    from tools.migration_canvas import migration_bom as mb

    ok = {"format": "icdev.migration_bom/1", "app_id": "a", "source": "s", "baseline": {"tag": {"Application": "a"}},
          "options": [{"strategy": "retire", "one_time": {"labor_hours_by_role": {"engineer": "8"}, "source": "x"},
                       "cutover_month": 1}]}
    assert mb.validate_bom(ok) == []
    bad = json.loads(json.dumps(ok))
    bad["options"][0]["retire_fraction"] = 1.0
    assert any("float" in e for e in mb.validate_bom(bad))
    bad = json.loads(json.dumps(ok))
    bad["baseline"]["solution"] = "erp"
    assert any("exactly one selector" in e for e in mb.validate_bom(bad))
    bad = json.loads(json.dumps(ok))
    bad["surprise"] = 1
    assert mb.validate_bom(bad)


# ── 1. BOM export ─────────────────────────────────────────────────────────────


def test_bom_has_one_option_per_assessed_strategy_with_canvas_resources(core, mc):
    from tools.migration_canvas import migration_bom as mb

    inv = _server(mc, "srv-1", vcpus=2, ram=8, disk=100)
    _canvas_app(mc, "cap-1", "Shop Portal", [inv])
    assessment = _assess()
    res = mb.build_bom(APP, "cap-1")
    bom = res["bom"]
    assert mb.validate_bom(bom) == []
    assert bom["app_id"] == APP and bom["baseline"] == {"tag": {"Application": "Shop Portal"}, "months": 3}
    assert assessment["id"] in bom["source"]
    got = {o["strategy"]: o for o in bom["options"]}
    assert set(got) == {"rehost", "replatform", "retire", "retain"}
    assert {o["strategy"] for o in res["omitted"]} == {"refactor", "rearchitect", "repurchase"}
    rehost = got["rehost"]
    assert rehost["target"] == {"provider": "aws", "book": "govcloud", "region": "us-gov-west-1"}
    types = {r["type"]: r for r in rehost["resources"]}
    assert types["aws_ebs_volume"]["values"] == {"type": "gp3", "size": 100}
    assert types["aws_instance"]["values"]["instance_type"] and types["aws_instance"]["count"] == 1
    for o in bom["options"]:                                      # one role, decimal-string hours
        hours = o["one_time"]["labor_hours_by_role"]
        assert list(hours) == ["engineer"] and isinstance(hours["engineer"], str) and int(hours["engineer"]) >= 8
    assert got["retain"]["retire_fraction"] == "0" and "target" not in got["retain"]
    assert got["retire"]["retire_fraction"] == "1"
    rec = assessment["recommended_strategy"]
    if rec in got:
        assert got[rec]["one_time"]["labor_hours_by_role"]["engineer"] == str(int(assessment["cost_estimate_hours"]))


def test_bom_without_canvas_servers_omits_migrating_options_never_prices_them_at_zero(core, mc):
    from tools.migration_canvas import migration_bom as mb

    _assess()
    res = mb.build_bom(APP)
    assert {o["strategy"] for o in res["bom"]["options"]} == {"retire", "retain"}
    assert all(o.get("resources", []) == [] for o in res["bom"]["options"])
    assert {o["strategy"] for o in res["omitted"]} >= {"rehost", "replatform"}
    assert res["bom"]["baseline"]["tag"] == {"Application": "Shop"}


def test_bom_refuses_an_unassessed_app_and_servers_split_across_providers(core, mc):
    from tools.migration_canvas import migration_bom as mb

    with pytest.raises(mb.BomError, match="no 7R assessment"):
        mb.build_bom(APP)
    _assess()
    a = _server(mc, "srv-a", platform="aws")
    b = _server(mc, "srv-b", platform="azure", region="usgovvirginia")
    _canvas_app(mc, "cap-2", "Split", [a, b])
    res = mb.build_bom(APP, "cap-2")
    assert "more than one provider" in next(o["reason"] for o in res["omitted"] if o["strategy"] == "rehost")


def test_bom_route_and_cli_download_the_validated_bom(core, mc, tmp_path):
    from flask import Blueprint, Flask

    from tools.migration_canvas import migration_bom as mb
    from tools.migration_canvas.modernisation import register_modernisation_routes

    inv = _server(mc, "srv-1")
    _canvas_app(mc, "cap-1", "Shop Portal", [inv])
    _assess()
    bp = Blueprint("mc_test", __name__)
    register_modernisation_routes(bp, lambda f: f)
    app = Flask(__name__)

    @app.before_request
    def _person():   # icx-sec-03: the route holds to the signed-in reader (a test person of the single tenant)
        from flask import g

        g.current_user = {"id": "u-money-pm", "role": "pm"}

    app.register_blueprint(bp, url_prefix="/migration-canvas")
    client = app.test_client()
    r = client.get(f"/migration-canvas/api/modernisation/apps/{APP}/migration-bom?canvas_app_id=cap-1&download=1")
    assert r.status_code == 200 and "attachment" in r.headers["Content-Disposition"]
    assert mb.validate_bom(r.get_json()) == [] and r.get_json()["format"] == "icdev.migration_bom/1"
    assert client.get("/migration-canvas/api/modernisation/apps/nope/migration-bom").status_code == 404
    out = tmp_path / "bom.json"
    assert mb.main(["--app-id", APP, "--canvas-app-id", "cap-1", "--out", str(out)]) == 0
    assert mb.validate_bom(json.loads(out.read_text(encoding="utf-8"))) == []


# ── 2. estimate import ────────────────────────────────────────────────────────


def _cf(months, status_quo):
    return [{"month": m, "status_quo_micros": status_quo} for m in range(1, months + 1)]


def _estimate(**over):
    """A SYNTHETIC icdev_tbm.migration_estimate/1: status quo $1,000/month for 12 months ($12,000)."""
    est = {"format": "icdev_tbm.migration_estimate/1", "app_id": APP, "bom_sha256": "ab" * 32,
           "basis": "public_list", "horizon_months": 12, "estimate_id": "me-synthetic",
           "baseline": {"monthly_micros": 1_000_000_000},
           "citation": {"classification": "cost_record", "bom_sha256": "ab" * 32},
           "options": [
               {"strategy": "replatform", "net_savings_micros": 3_000_000_000, "npv_micros": 2_800_000_000,
                "payback_month": 5, "unknown": [], "cash_flow": _cf(12, 1_000_000_000)},        # 25%: 1.0
               {"strategy": "retire", "net_savings_micros": 600_000_000, "npv_micros": 500_000_000,
                "payback_month": 9, "unknown": [], "cash_flow": _cf(12, 1_000_000_000)},        # 5%: 0.5
               {"strategy": "repurchase", "net_savings_micros": None, "npv_micros": None, "payback_month": None,
                "unknown": ["target"], "cash_flow": None},                                      # unknown: None
           ]}
    est.update(over)
    return est


def test_estimate_measures_the_cost_criteria_and_unknown_stays_unmeasured():
    from tools.modernization import tbm_estimate as te

    got = te.cost_criteria(APP, [_estimate()])
    c = got["criteria"]
    assert c["replatform"]["cost_optimization"] == 1.0
    assert c["retire"]["cost_savings"] == 0.5
    assert c["repurchase"]["total_cost_of_ownership"] is None
    assert c["retain"]["cost_justification"] == 0.0                     # a migrating option saves 25%
    assert got["provenance"]["estimate"]["bom_sha256"] == "ab" * 32
    assert got["provenance"]["estimate"]["basis"] == "public_list"
    assert te.cost_criteria("other-app", [_estimate()])["criteria"]["replatform"]["cost_optimization"] is None


def test_retain_is_justified_only_when_every_other_option_is_known_and_none_saves():
    from tools.modernization import tbm_estimate as te

    losing = {"strategy": "rehost", "net_savings_micros": -500_000_000, "npv_micros": -1, "payback_month": None,
              "unknown": [], "cash_flow": _cf(12, 1_000_000_000)}
    assert te.cost_criteria(APP, [_estimate(options=[losing])])["criteria"]["retain"]["cost_justification"] == 1.0
    unknown = {"strategy": "replatform", "net_savings_micros": None, "unknown": ["one_time"], "cash_flow": None}
    assert te.cost_criteria(APP, [_estimate(options=[losing, unknown])])["criteria"]["retain"][
        "cost_justification"] is None


@pytest.mark.parametrize("over,match", [
    ({"basis": "effective"}, "public_list"),
    ({"citation": {"classification": "contract_pricing"}}, "contract_pricing"),
    ({"citation": {"classification": "cui"}}, "cui"),
    ({"format": "icdev_tbm.migration_estimate/2"}, "format"),
    ({"options": [{"strategy": "replatform", "net_savings_micros": 3000.5, "cash_flow": []}]}, "float"),
])
def test_an_estimate_that_is_not_public_list_or_is_restricted_is_refused(over, match):
    from tools.modernization import tbm_estimate as te

    with pytest.raises(te.EstimateRefused, match=match):
        te.check(_estimate(**over))
    got = te.cost_criteria(APP, [_estimate(**over)])
    assert all(v is None for crit in got["criteria"].values() for v in crit.values())
    assert match in got["provenance"]["refused"][0]["reason"]


def test_assessment_reads_estimates_from_the_env_dir_and_records_provenance(core, tmp_path, monkeypatch):
    before = _assess()
    ev = json.loads(before["evidence"])
    assert ev["fitness_results"]["replatform"]["cost_optimization"] is None              # not configured
    assert ev["tbm_estimate"]["status"] == "not_configured"
    d = tmp_path / "estimates"
    d.mkdir()
    (d / "shop.json").write_text(json.dumps(_estimate()), encoding="utf-8")
    (d / "negotiated.json").write_text(json.dumps(_estimate(basis="effective")), encoding="utf-8")
    monkeypatch.setenv("ICDEV_TBM_MIGRATION_ESTIMATES", str(d))
    after = _assess()
    ev = json.loads(after["evidence"])
    assert ev["fitness_results"]["replatform"]["cost_optimization"] == 1.0
    assert ev["fitness_results"]["retire"]["cost_savings"] == 0.5
    assert ev["fitness_results"]["repurchase"]["total_cost_of_ownership"] is None
    assert "cost_optimization" in ev["strategies"]["replatform"]["measured"]
    assert ev["tbm_estimate"]["estimate"] == {"file": "shop.json", "bom_sha256": "ab" * 32, "basis": "public_list",
                                              "estimate_id": "me-synthetic", "classification": "cost_record",
                                              "horizon_months": 12}
    assert [r["file"] for r in ev["tbm_estimate"]["refused"]] == ["negotiated.json"]
    assert ev["strategies"]["replatform"]["confidence"] > json.loads(before["evidence"])["strategies"][
        "replatform"]["confidence"]


# ── 3. price-aware recommendations ────────────────────────────────────────────


def _priced_catalogue(mc):
    for itype, vcpus, ram, price in (("tc.a", 4, 16, 0.20), ("tc.b", 4, 16, 0.10), ("tc.c", 4, 16, None),
                                     ("tc.huge", 16, 128, 0.01)):
        _exec(mc, "INSERT INTO mc_cloud_instances (provider, instance_type, family, vcpus, ram_gb, on_demand_price, "
                  "price_source, price_as_of) VALUES ('testcloud',%s,'tc',%s,%s,%s,%s,%s)",
              (itype, vcpus, ram, price, "SYNTHETIC book" if price else None, "2026-11-28" if price else None))


def test_recommend_target_prefers_the_cheapest_comparable_fit_and_never_prices_unpriced_at_zero(mc):
    from tools.migration_canvas import server_migration as sm

    _priced_catalogue(mc)
    recs = sm.recommend_target({"vcpus": 4, "ram_gb": 16}, "p2v_cloud", "testcloud",
                               {"cpu_avg_pct": 75, "ram_avg_pct": 75})
    assert [r["instance_type"] for r in recs] == ["tc.b", "tc.a", "tc.c"]
    assert recs[0]["monthly_price_micros"] == 73_000_000 and recs[0]["monthly_price_usd"] == "73.00"
    assert recs[0]["on_demand_hourly_usd"] == "0.1" and recs[0]["price_source"] == "SYNTHETIC book"
    assert recs[2]["monthly_price_micros"] is None and recs[2]["monthly_price_usd"] is None
    assert all(r["fits"] for r in recs) and "unpriced" in recs[2]["rationale"]


def test_compute_rightsizing_exposes_the_monthly_price(mc):
    from tools.migration_canvas import server_migration as sm

    _priced_catalogue(mc)
    _server(mc, "srv-rs", platform="testcloud", vcpus=3, ram=12)   # x1.2 headroom: 3.6 vCPU, 14.4 GB
    out = sm.compute_rightsizing("srv-rs")
    assert out["recommendations"][0]["instance_type"] == "tc.b"
    assert out["recommendations"][0]["monthly_price_micros"] == 73_000_000


# ── 4a. compliance fields are unknown, never asserted ─────────────────────────


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_aws_fetch_marks_govcloud_il_and_fedramp_unknown(monkeypatch):
    import urllib.request

    from tools.migration_canvas import server_migration as sm

    index = {"products": {"SKU1": {"attributes": {"operatingSystem": "Linux", "tenancy": "Shared",
                                                  "instanceType": "zz1.large", "vcpu": "2", "memory": "8 GiB",
                                                  "storage": "EBS only", "networkPerformance": "Up to 10 Gigabit"}}}}
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Resp(json.dumps(index).encode("utf-8")))
    rows = sm._fetch_aws_instances()
    assert len(rows) == 1
    assert rows[0]["govcloud"] is None and rows[0]["il_support"] is None and rows[0]["compliance_certs"] is None


def test_sync_keeps_seeded_compliance_and_leaves_new_types_unknown(mc, monkeypatch):
    from tools.migration_canvas import server_migration as sm

    def fake():
        return [{"provider": "aws", "instance_type": t, "family": t.split(".")[0], "vcpus": 2, "ram_gb": 8.0,
                 "storage_type": "EBS-only", "network_gbps": 5.0, "premium_disk_opt": 1, "cost_tier": "low",
                 "use_case_tags": '["general"]', "eol_status": "active", **sm._COMPLIANCE_UNKNOWN}
                for t in ("t3.large", "zz1.large")]

    monkeypatch.setattr(sm, "_fetch_aws_instances", fake)
    for _ in range(2):                                         # a second sync keeps them too
        assert sm.sync_cloud_catalog(providers=["aws"], force=True)["rows_upserted"] == 2
    c = mc()
    try:
        seeded = dict(c.execute("SELECT govcloud, il_support, source FROM mc_cloud_instances "
                                "WHERE provider='aws' AND instance_type='t3.large'").fetchone())
        new = dict(c.execute("SELECT govcloud, il_support, compliance_certs FROM mc_cloud_instances "
                             "WHERE provider='aws' AND instance_type='zz1.large'").fetchone())
    finally:
        c.close()
    assert seeded["govcloud"] == 1 and seeded["source"] == "api+seed"
    assert new == {"govcloud": None, "il_support": None, "compliance_certs": None}
    il4 = {r["instance_type"] for r in sm.get_cloud_instances("aws", {"il_required": "4"})}
    assert "t3.large" in il4 and "zz1.large" not in il4                # unknown IL is never a match


# ── 4b. readiness without evidence is not assessed ────────────────────────────


def test_readiness_with_no_evidence_is_not_assessed_never_met(wf_db):
    from tools.migration_canvas.workflow import readiness as rc

    res = rc.run_readiness_checks("proj-none")
    assert res["checks"]["landing_zone_vpc"] is None and res["checks"]["migration_user_iam"] is None
    assert res["gate"] == "NOT_ASSESSED"
    assert not any(f["severity"] == "fail" for f in res["findings"])
    report = rc.build_report(res)
    assert "| VPC (172.16.0.0/16) present | NOT ASSESSED |" in report and "| YES |" not in report


def test_readiness_uses_the_newest_recorded_evidence(wf_db):
    from tools.migration_canvas.workflow import readiness as rc

    conn = sqlite3.connect(str(wf_db))
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS mdc_readiness (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT "
                     "NOT NULL, check_key TEXT NOT NULL, check_value TEXT NOT NULL, created_at TEXT NOT NULL)")
        rows = [(k, "true", "2026-11-01T00:00:00Z") for k in rc._BOOL_CHECKS]
        rows += [("compliance_gate_status", "pass", "2026-11-01T00:00:00Z")]
        conn.executemany("INSERT INTO mdc_readiness (project_id, check_key, check_value, created_at) "
                         "VALUES ('proj-ev', ?, ?, ?)", rows)
        conn.commit()
        assert rc.run_readiness_checks("proj-ev")["gate"] == "PASS"
        conn.execute("INSERT INTO mdc_readiness (project_id, check_key, check_value, created_at) "
                     "VALUES ('proj-ev', 'landing_zone_vpc', 'false', '2026-11-20T00:00:00Z')")
        conn.commit()
    finally:
        conn.close()
    res = rc.run_readiness_checks("proj-ev")
    assert res["checks"]["landing_zone_vpc"] is False and res["gate"] == "FAIL"


# ── 4c. waves respect dependencies ────────────────────────────────────────────


def _wave_of(result):
    return {srv: w["wave_number"] for w in result["waves"] for srv in w["server_ids"]}


def test_a_server_never_lands_before_what_it_depends_on(mc):
    from tools.migration_canvas import wave_planner as wp

    _server(mc, "s-web", readiness=90)
    _server(mc, "s-db", readiness=10)
    wp.upsert_dependency("plan-1", {"source_server_id": "s-web", "target_server_id": "s-db", "direction": "outbound"})
    res = wp.auto_assign_waves("plan-1")
    wave = _wave_of(res)
    assert wave["s-db"] == 3 and wave["s-web"] == 3                  # readiness alone said wave 1
    assert {"server_id": "s-web", "readiness_wave": 1, "wave": 3, "because": "depends on s-db"} in res["moved"]
    assert res["cycles"] == []


def test_dependency_cycles_move_together_and_are_reported(mc):
    from tools.migration_canvas import wave_planner as wp

    _server(mc, "s-a", readiness=80)
    _server(mc, "s-b", readiness=50)
    wp.upsert_dependency("plan-2", {"source_server_id": "s-a", "target_server_id": "s-b", "direction": "outbound"})
    wp.upsert_dependency("plan-2", {"source_server_id": "s-b", "target_server_id": "s-a", "direction": "outbound"})
    res = wp.auto_assign_waves("plan-2")
    assert res["cycles"] == [["s-a", "s-b"]]
    assert _wave_of(res)["s-a"] == _wave_of(res)["s-b"] == 2


def test_app_and_discovered_server_dependencies_order_waves_and_unknown_hosts_are_reported(mc):
    from tools.migration_canvas import wave_planner as wp

    front = _server(mc, "s-front", readiness=95)
    back = _server(mc, "s-back", readiness=50)
    _canvas_app(mc, "app-front", "Front", [front])
    _canvas_app(mc, "app-back", "Back", [back])
    _exec(mc, "INSERT INTO mc_app_dependencies (id, source_app_id, target_app_id, dep_type) "
              "VALUES ('ad1','app-front','app-back','hard')")
    _server(mc, "s-batch", readiness=95)
    _server(mc, "s-files", readiness=45, host="files01")
    _exec(mc, "INSERT INTO mc_srv_dependencies (session_id, dep_hostname, dep_type) VALUES ('s-batch','FILES01','outbound')")
    _exec(mc, "INSERT INTO mc_srv_dependencies (session_id, dep_hostname, dep_type) VALUES ('s-batch','ghost','outbound')")
    res = wp.auto_assign_waves("plan-3")
    wave = _wave_of(res)
    assert wave["s-front"] == 2 and wave["s-back"] == 2
    assert wave["s-batch"] == 2 and wave["s-files"] == 2
    assert [u["dep_hostname"] for u in res["unresolved_dependencies"]] == ["ghost"]


def test_plan_waves_is_pure_and_topological():
    from tools.migration_canvas import wave_planner as wp

    plan = wp.plan_waves([("a", 90), ("b", 90), ("c", None)], {("a", "b"), ("b", "c")})
    assert plan["wave"] == {"a": 3, "b": 3, "c": 3} and plan["cycles"] == []
