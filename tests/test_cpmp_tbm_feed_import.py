# CUI // SP-CTI
"""ICDEV[TBM] contract feed -> CPMP importer (tools/govcon/tbm_feed_import.py).

All data is synthetic: the contract number ``SYN-TBM-0001`` and every amount are made up.
"""
from __future__ import annotations

import json
from decimal import Decimal

import pytest
from flask import Flask

import tools.govcon.contract_manager as cm
from tools.govcon import tbm_feed_import as tfi

_NUMBER = "SYN-TBM-0001"


@pytest.fixture
def cpmp_db(tmp_path, monkeypatch):
    """Isolated SQLite DB with the real CPMP tables (built by init_cpmp_tables)."""
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(tmp_path / "cpmp_tbm.db"))
    from tools.govcon.init_db import init_cpmp_tables

    init_cpmp_tables()
    yield tmp_path / "cpmp_tbm.db"


@pytest.fixture
def contract_id(cpmp_db):
    result = cm.create_contract({"contract_number": _NUMBER, "title": "Synthetic TBM feed contract"})
    assert result["status"] == "ok"
    return result["contract_id"]


def _feed(months=None, contracts=None, evm=True):
    months = months if months is not None else [
        {"period": "2026-08", "run_id": "run-syn-08", "micros": 1_250_000_000, "lines": 4,
         "cumulative_micros": 1_250_000_000},
        {"period": "2026-09", "run_id": None, "micros": None, "cumulative_micros": None},
        {"period": "2026-10", "run_id": "run-syn-10", "micros": 2_000_005_000, "lines": 6,
         "cumulative_micros": None},
    ]
    entry = {"contract_number": _NUMBER, "selector": {"solution": "syn-app"},
             "mapping_source": "synthetic test", "actuals": months}
    if evm:
        entry["evm"] = [{"control_account_id": "CA-SYN-1", "bac_micros": 10_000_000_000,
                         "pv_micros": 3_000_000_000, "ev_micros": 2_700_000_000,
                         "ac_micros": 3_250_005_000, "cpi": "0.8308", "spi": "0.9000",
                         "cv_micros": -550_005_000, "sv_micros": -300_000_000,
                         "eac_micros": 12_036_000_000}]
        entry["funds"] = [{"appropriation_id": "APPN-SYN", "status": "not_found"}]
    return {"format": tfi.FORMAT, "period": "2026-10", "months": 3, "status": "ok",
            "contracts": contracts if contracts is not None else [entry],
            "citation": {"classification": "cui", "map": "args/contract_map.yaml",
                         "allocation_runs": ["run-syn-08", "run-syn-10"]}}


def _rows(db, contract_id):
    import sqlite3

    c = sqlite3.connect(str(db))
    c.row_factory = sqlite3.Row
    out = [dict(r) for r in c.execute(
        "SELECT * FROM cpmp_evm_periods WHERE contract_id = ? ORDER BY period_date, created_at", (contract_id,))]
    c.close()
    return out


def _manual_row(db, contract_id, period, ac=999.0, cpi=0.97):
    import sqlite3

    c = sqlite3.connect(str(db))
    c.execute("INSERT INTO cpmp_evm_periods (id, contract_id, wbs_id, period_date, pv, ev, ac, cpi, source, "
              "created_at) VALUES (?, ?, 'wbs-syn', ?, 100.0, 97.0, ?, ?, 'manual', '2026-11-01T00:00:00+00:00')",
              (f"manual-{period}", contract_id, period, ac, cpi))
    c.commit()
    c.close()


def _import(feed, **kw):
    raw = json.dumps(feed).encode("utf-8")
    parsed, digest = tfi.parse_feed(raw)
    return tfi.import_feed(parsed, digest, **kw)


# ── Money ────────────────────────────────────────────────────────────


class TestMicrosToDollars:
    def test_exact_decimal_half_even_at_the_cent(self):
        assert tfi.micros_to_dollars(1_250_000_000) == Decimal("1250.00")
        assert tfi.micros_to_dollars(5_000) == Decimal("0.00")        # 0.005 -> even 0.00
        assert tfi.micros_to_dollars(15_000) == Decimal("0.02")       # 0.015 -> even 0.02
        assert tfi.micros_to_dollars(25_000) == Decimal("0.02")       # 0.025 -> even 0.02
        assert tfi.micros_to_dollars(2_000_005_000) == Decimal("2000.00")
        assert tfi.micros_to_dollars(-35_000) == Decimal("-0.04")
        assert tfi.micros_to_dollars(123_456_789_015_000) == Decimal("123456789.02")
        assert isinstance(tfi.micros_to_dollars(1), Decimal)

    def test_unknown_stays_unknown_and_floats_are_refused(self):
        assert tfi.micros_to_dollars(None) is None
        with pytest.raises(tfi.FeedError):
            tfi.micros_to_dollars(1.5)
        with pytest.raises(tfi.FeedError):
            tfi.micros_to_dollars(True)


# ── Validation ───────────────────────────────────────────────────────


class TestValidation:
    def test_wrong_format_is_refused_and_nothing_written(self, cpmp_db, contract_id):
        bad = _feed()
        bad["format"] = "icdev_tbm.contract_feed/2"
        with pytest.raises(tfi.FeedError, match="unsupported format"):
            tfi.parse_feed(json.dumps(bad).encode())
        with pytest.raises(tfi.FeedError):
            tfi.import_feed(bad, "digest")
        assert _rows(cpmp_db, contract_id) == []

    def test_float_money_and_bad_json_are_refused(self):
        bad = _feed()
        bad["contracts"][0]["actuals"][0]["micros"] = 1250.0
        with pytest.raises(tfi.FeedError, match="integer micros"):
            tfi.validate_feed(bad)
        bad = _feed()
        bad["contracts"][0]["evm"][0]["ac_micros"] = 1.5
        with pytest.raises(tfi.FeedError, match="integer micros"):
            tfi.validate_feed(bad)
        with pytest.raises(tfi.FeedError, match="JSON"):
            tfi.parse_feed(b"{not json")


# ── Import ───────────────────────────────────────────────────────────


class TestImport:
    def test_happy_path_writes_actual_cost_with_provenance(self, cpmp_db, contract_id):
        report = _import(_feed())
        assert report["status"] == "ok" and report["classification"] == "CUI"
        c = report["contracts"][0]
        assert c["contract_id"] == contract_id and c["status"] == "matched"
        assert c["written"] == ["2026-08", "2026-10"]
        rows = _rows(cpmp_db, contract_id)
        assert [r["period_date"] for r in rows] == ["2026-08", "2026-10"]
        aug, octo = rows
        assert aug["source"] == "icdev_tbm" and aug["classification"] == "CUI" and aug["wbs_id"] is None
        assert aug["ac"] == 1250.0 and aug["actual_cost"] == 1250.0 and aug["acwp"] == 1250.0
        assert octo["ac"] == 2000.0
        assert aug["pv"] is None and aug["ev"] is None and aug["cpi"] is None  # unknown here, never 0
        meta = json.loads(octo["metadata"])
        assert meta["micros"] == 2_000_005_000 and meta["run_id"] == "run-syn-10"
        assert meta["feed_period"] == "2026-10" and meta["tbm_classification"] == "cui"
        assert meta["ac_basis"] == "period" and meta["feed_digest"] == report["feed_digest"]
        # The report names periods and counts, never amounts.
        assert "1250" not in json.dumps(report) and "2000005000" not in json.dumps(report)

    def test_unknown_month_is_skipped_and_reported_never_zero(self, cpmp_db, contract_id):
        report = _import(_feed())
        assert report["contracts"][0]["skipped_unknown"] == ["2026-09"]
        assert report["counts"]["skipped_unknown"] == 1
        assert "2026-09" not in [r["period_date"] for r in _rows(cpmp_db, contract_id)]

    def test_reimport_is_unchanged_and_restatement_supersedes(self, cpmp_db, contract_id):
        _import(_feed())
        again = _import(_feed())
        assert again["contracts"][0]["unchanged"] == ["2026-08", "2026-10"]
        assert again["contracts"][0]["snapshot"] == "unchanged"
        restated = _feed()
        restated["contracts"][0]["actuals"][0]["micros"] = 1_300_000_000
        report = _import(restated)
        assert report["contracts"][0]["restated"] == ["2026-08"]
        aug = [r for r in _rows(cpmp_db, contract_id) if r["period_date"] == "2026-08"]
        assert len(aug) == 2  # append-only: the first row is still there
        assert json.loads(aug[1]["metadata"])["supersedes"] == aug[0]["id"]

    def test_manual_period_is_protected_unless_override_is_recorded(self, cpmp_db, contract_id):
        _manual_row(cpmp_db, contract_id, "2026-08")
        report = _import(_feed())
        assert report["contracts"][0]["manual_protected"] == ["2026-08"]
        assert report["contracts"][0]["written"] == ["2026-10"]
        aug = [r for r in _rows(cpmp_db, contract_id) if r["period_date"] == "2026-08"]
        assert [r["source"] for r in aug] == ["manual"] and aug[0]["ac"] == 999.0

        with pytest.raises(tfi.FeedError, match="reason"):
            _import(_feed(), override=True)
        report = _import(_feed(), override=True, override_reason="COR confirmed ledger actuals", actor="pm.syn")
        assert report["contracts"][0]["overridden"] == ["2026-08"]
        aug = [r for r in _rows(cpmp_db, contract_id) if r["period_date"] == "2026-08"]
        assert [r["source"] for r in aug] == ["manual", "icdev_tbm"]
        assert aug[0]["ac"] == 999.0  # the person's row is untouched
        meta = json.loads(aug[1]["metadata"])
        assert meta["overrides"] == ["manual-2026-08"]
        assert meta["override_reason"] == "COR confirmed ledger actuals" and meta["override_by"] == "pm.syn"

    def test_unmatched_contract_is_reported_not_written(self, cpmp_db, contract_id):
        feed = _feed()
        other = json.loads(json.dumps(feed["contracts"][0]))
        other["contract_number"] = "SYN-TBM-9999"
        feed["contracts"].append(other)
        report = _import(feed)
        assert report["unmatched"] == ["SYN-TBM-9999"]
        assert report["counts"]["contracts_unmatched"] == 1
        miss = report["contracts"][1]
        assert miss["status"] == "unmatched" and miss["contract_id"] is None and miss["written"] == []

    def test_cpmp_own_evm_readers_ignore_tbm_rows(self, cpmp_db, contract_id):
        from tools.govcon import cpars_predictor, evm_engine

        _manual_row(cpmp_db, contract_id, "2026-07", cpi=0.91)
        _import(_feed())
        scurve = evm_engine.generate_scurve_data(contract_id)
        assert [p["period_date"] for p in scurve["s_curve"]] == ["2026-07"]
        conn = tfi._connect()
        try:
            assert cpars_predictor._score_cost(conn, contract_id) == pytest.approx(0.91)
        finally:
            conn.close()
        from tools.govcon.pmo_ai_advisor import _gather_contract_context

        assert _gather_contract_context(contract_id)["evm"]["cpi"] == pytest.approx(0.91)


# ── Read: contract detail ────────────────────────────────────────────


def _app(role="admin"):
    from tools.dashboard.api.cpmp import cpmp_api

    app = Flask(__name__)
    app.config["TESTING"] = True

    @app.before_request
    def _auth():
        from flask import g

        g.current_user = {"username": "syn", "role": role, "email": "syn@example.test", "classification": "CUI"}

    app.register_blueprint(cpmp_api)
    return app


class TestContractDetail:
    def test_snapshot_shown_beside_cpmp_evm_in_contract_detail(self, cpmp_db, contract_id):
        _import(_feed())
        resp = _app().test_client().get(f"/api/cpmp/contracts/{contract_id}")
        assert resp.status_code == 200
        body = resp.get_json()
        tbm = body["tbm_feed"]
        assert tbm["classification"] == "CUI"
        snap = tbm["tbm"]["snapshot"]
        assert snap["period"] == "2026-10" and snap["allocation_runs"] == ["run-syn-08", "run-syn-10"]
        assert snap["evm"][0]["ac_micros"] == 3_250_005_000 and snap["evm"][0]["cpi"] == "0.8308"
        assert snap["funds"] == [{"appropriation_id": "APPN-SYN", "status": "not_found"}]
        assert [a["period"] for a in tbm["tbm"]["actuals"]] == ["2026-08", "2026-10"]
        assert tbm["tbm"]["actuals"][1]["micros"] == 2_000_005_000 and tbm["tbm"]["actuals"][1]["usd"] == "2000.00"
        assert tbm["cpmp"]["evm"]["status"] == "ok"  # CPMP's own aggregate, from evm_engine

    def test_roles_denied_cost_columns_see_no_tbm_amounts(self, cpmp_db, contract_id):
        _import(_feed())
        body = _app(role="co").test_client().get(f"/api/cpmp/contracts/{contract_id}").get_json()
        tbm = body["tbm_feed"]["tbm"]
        assert tbm["amounts_withheld"] is True
        assert tbm["snapshot"]["masked"] is True and tbm["snapshot"]["evm"] is None
        assert [a["micros"] for a in tbm["actuals"]] == [None, None]
        assert "3250005000" not in json.dumps(body)

    def test_import_route_takes_an_upload(self, cpmp_db, contract_id):
        import io

        client = _app().test_client()
        raw = json.dumps(_feed()).encode()
        resp = client.post("/api/cpmp/tbm-feed/import",
                           data={"feed": (io.BytesIO(raw), "feed.json")}, content_type="multipart/form-data")
        assert resp.status_code == 200, resp.get_json()
        assert resp.get_json()["counts"]["written"] == 2
        bad = json.dumps({**_feed(), "format": "nope"}).encode()
        resp = client.post("/api/cpmp/tbm-feed/import",
                           data={"feed": (io.BytesIO(bad), "feed.json")}, content_type="multipart/form-data")
        assert resp.status_code == 400
        resp = _app(role="viewer").test_client().post(
            "/api/cpmp/tbm-feed/import", data={"feed": (io.BytesIO(raw), "feed.json")},
            content_type="multipart/form-data")
        assert resp.status_code == 403
