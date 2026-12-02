# CUI // SP-CTI
"""tbm-value-case -- AI-Ify and Process-Ify emit ``icdev.value_case/1``; ICDEV[TBM]'s value estimates come back.

1. Export: one value case per AI-Ify opportunity / Process-Ify chain, validated against the schema vendored from
   ICDEV[TBM] (context/contracts/). Unknown inputs are absent, never 0: a case whose hours saved, run cost,
   one-time effort or go-live is unknown is NOT exported, and says why. Tokens are filed only under a model IT
   recorded (from config), never one written in code.
2. Import: ``icdev_tbm.value_estimate/1`` files (ICDEV_TBM_VALUE_ESTIMATES) put net savings / NPV / payback beside
   the opportunity's score (AI-Ify CLI report, scan API, dashboard; Process-Ify chain ROI). No estimate, or an
   estimate with unknowns, is "unmeasured" -- never $0. Restricted labels and float money are refused.

All values are SYNTHETIC.
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from tools.modernization import tbm_value, value_case

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "icdev.value_case.v1.schema.json"
MODEL = "synthetic-model-a"     # stands in for the value args/aiify_config.yaml paradigm_models would record

OPP = {"opportunity_id": 11, "scan_id": 7, "module_path": "app/triage.py", "function_name": "route",
       "pattern_type": "nested_conditionals", "ai_paradigm": "ml_classifier", "il_recommended_model": MODEL}
AIIFY_SIZING = {"hours_saved_per_month_by_role": {"engineer": "40", "project_manager": 10},
                "tokens_per_month": "20000000", "other_monthly_usd": "150",
                "source": "SYNTHETIC time study, triage desk"}
CHAIN = {"id": "ch-1", "name": "Access requests (SYNTHETIC)"}
PROC_SIZING = {"hours_saved_per_month_by_role": {"help_desk": "60"}, "other_monthly_usd": "40",
               "one_time_hours_by_role": {"engineer": "80"}, "go_live_month": 2, "horizon_months": 24,
               "source": "SYNTHETIC Process-Ify ROI review"}


def _estimate(case_id, **over):
    est = {"format": "icdev_tbm.value_estimate/1", "case_id": case_id, "kind": "ai_ify", "case_sha256": "ab" * 32,
           "horizon_months": 24, "go_live_month": 1,
           "benefit": {"monthly_micros": 7_400_000_000}, "run_cost": {"monthly_micros": 450_000_000},
           "one_time": {"micros": 12_000_000_000}, "unknown": [], "cash_flow": [],
           "net_savings_micros": 150_000_000_000, "npv_micros": 130_000_000_000, "payback_month": 3,
           "citation": {"classification": "internal", "rates_source": "example"}}
    est.update(over)
    return est


class _Conn:
    """sqlite3 with the ``%s`` placeholders the canvas connections translate."""

    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        return self.c.execute(sql.replace("%s", "?"), params)

    def close(self):
        pass


@pytest.fixture()
def conn():
    c = _Conn()
    yield c
    c.c.close()


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    for var in (tbm_value.ENV, value_case.SIZING_ENV):
        monkeypatch.delenv(var, raising=False)


# ── 1. the vendored contract ──────────────────────────────────────────────────


def test_schema_is_vendored_with_its_packaged_twin():
    src = ROOT / "context" / "contracts" / SCHEMA
    twin = ROOT / "icdev" / "data" / "context" / "contracts" / SCHEMA
    assert json.loads(src.read_text(encoding="utf-8"))["$id"] == "icdev.value_case/1"
    assert src.read_bytes() == twin.read_bytes()
    assert set(json.loads(src.read_text(encoding="utf-8"))["properties"]["kind"]["enum"]) == {"ai_ify", "process_ify"}


# ── 2. export ─────────────────────────────────────────────────────────────────


def test_aiify_case_validates_and_files_tokens_under_the_recorded_model():
    case, note = value_case.aiify_case(OPP, 7, AIIFY_SIZING)
    assert note["status"] == "exported" and value_case.validate_case(case) == []
    assert case["case_id"] == "aiify-7-11" and case["kind"] == "ai_ify"
    assert case["benefit"]["hours_saved_per_month_by_role"] == {"engineer": "40", "project_manager": "10"}
    assert case["benefit"]["source"] == "SYNTHETIC time study, triage desk"
    assert case["run_cost"] == {"tokens_per_month": {MODEL: "20000000"}, "other_monthly_usd": "150"}
    # nested_conditionals: catalogue effort 5-15 days -> midpoint 10 days x 8 h, role engineer; live in month 1
    assert case["one_time"]["labor_hours_by_role"] == {"engineer": "80"}
    assert "pattern catalogue" in case["one_time"]["source"]
    assert case["go_live_month"] == 1 and "horizon_months" not in case


def test_aiify_case_without_sizing_is_not_exported_never_zero():
    case, note = value_case.aiify_case(OPP, 7, None)
    assert case is None and note["status"] == "not_exported"
    assert any("hours saved unmeasured" in m for m in note["missing"])
    assert any("run cost unmeasured" in m for m in note["missing"])


def test_aiify_case_with_no_recorded_model_is_not_exported():
    case, note = value_case.aiify_case({**OPP, "il_recommended_model": None}, 7, AIIFY_SIZING)
    assert case is None and any("no recommended model" in m for m in note["missing"])


def test_aiify_case_for_an_unsized_pattern_needs_sized_effort():
    opp = {**OPP, "pattern_type": "document_routing"}       # not in the pattern catalogue
    case, note = value_case.aiify_case(opp, 7, AIIFY_SIZING)
    assert case is None and any("one-time effort unmeasured" in m for m in note["missing"])
    case, _ = value_case.aiify_case(opp, 7, {**AIIFY_SIZING, "one_time_hours_by_role": {"engineer": "120"},
                                             "go_live_month": 4})
    assert case["one_time"]["labor_hours_by_role"] == {"engineer": "120"} and case["go_live_month"] == 4


def test_float_or_negative_sizing_is_treated_as_unknown():
    sizing = {**AIIFY_SIZING, "hours_saved_per_month_by_role": {"engineer": 40.5, "tester": "-3"}}
    case, note = value_case.aiify_case(OPP, 7, sizing)
    assert case is None and any("hours saved unmeasured" in m for m in note["missing"])


def test_processify_case_validates_and_needs_a_stated_run_cost():
    case, note = value_case.processify_case(CHAIN, PROC_SIZING)
    assert note["status"] == "exported" and value_case.validate_case(case) == []
    assert case["case_id"] == "processify-ch-1" and case["kind"] == "process_ify"
    assert case["run_cost"] == {"other_monthly_usd": "40"} and case["horizon_months"] == 24
    no_run = {k: v for k, v in PROC_SIZING.items() if k != "other_monthly_usd"}
    case, note = value_case.processify_case(CHAIN, no_run)
    assert case is None and any("run cost unmeasured" in m for m in note["missing"])
    case, note = value_case.processify_case(CHAIN, {**PROC_SIZING, "tokens_per_month": "1000"})
    assert case is None and any("no model is recorded" in m for m in note["missing"])


def test_validate_case_reports_schema_and_float_defects():
    case, _ = value_case.processify_case(CHAIN, PROC_SIZING)
    bad = {**case, "kind": "other", "go_live_month": 0.5}
    errs = value_case.validate_case(bad)
    assert any(e.startswith("kind") for e in errs) and any("float" in e for e in errs)


def test_export_aiify_reads_the_scan_and_writes_one_file_per_priced_case(tmp_path, conn):
    # the canonical columns (tools/db/schema/pg_consolidated.sql), so the schema drift census agrees
    conn.c.execute("""CREATE TABLE aiify_opportunities (
        opportunity_id INTEGER PRIMARY KEY, scan_id INTEGER NOT NULL, module_path TEXT NOT NULL,
        function_name TEXT NOT NULL, line_start INTEGER, line_end INTEGER, language TEXT NOT NULL,
        pattern_type TEXT NOT NULL, pattern_detail TEXT, ai_paradigm TEXT NOT NULL, il_recommended_model TEXT,
        data_requirements TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    for oid in (11, 12):
        conn.c.execute("INSERT INTO aiify_opportunities (opportunity_id, scan_id, module_path, function_name, "
                       "language, pattern_type, ai_paradigm, il_recommended_model) VALUES (?, 7, 'app/triage.py', "
                       "'route', 'python', 'nested_conditionals', 'ml_classifier', ?)", (oid, MODEL))
    conn.c.commit()
    sizing = tmp_path / "sizing.json"
    sizing.write_text(json.dumps({"cases": {"aiify-7-11": AIIFY_SIZING}}), encoding="utf-8")
    res = value_case.export_aiify(7, str(sizing), conn=conn)
    assert [c["case_id"] for c in res["cases"]] == ["aiify-7-11"]
    assert {n["case_id"]: n["status"] for n in res["notes"]} == {"aiify-7-11": "exported",
                                                                 "aiify-7-12": "not_exported"}
    paths = value_case.write_cases(res["cases"], tmp_path / "out")
    written = json.loads(Path(paths[0]).read_text(encoding="utf-8"))
    assert value_case.validate_case(written) == [] and written["case_id"] == "aiify-7-11"


def test_export_processify_reads_the_sizing_from_the_environment(tmp_path, monkeypatch, conn):
    conn.c.execute("CREATE TABLE wfc_process_chains (id TEXT PRIMARY KEY, name TEXT)")
    conn.c.execute("INSERT INTO wfc_process_chains VALUES ('ch-1', 'Access requests (SYNTHETIC)')")
    conn.c.commit()
    sizing = tmp_path / "sizing.json"
    sizing.write_text(json.dumps({"cases": {"processify-ch-1": PROC_SIZING}}), encoding="utf-8")
    monkeypatch.setenv(value_case.SIZING_ENV, str(sizing))
    res = value_case.export_processify("ch-1", conn=conn)
    assert len(res["cases"]) == 1 and value_case.validate_case(res["cases"][0]) == []
    with pytest.raises(ValueError):
        value_case.export_processify("nope", conn=conn)


# ── 3. import ─────────────────────────────────────────────────────────────────


def test_value_for_is_unmeasured_without_an_estimate():
    v = tbm_value.value_for("aiify-7-11")
    assert v["status"] == "unmeasured" and "not configured" in v["reason"]
    assert v["net_savings_micros"] is None and v["npv_micros"] is None and v["payback_month"] is None


def test_estimates_are_loaded_refused_and_superseded(tmp_path):
    d = tmp_path / "est"
    d.mkdir()
    (d / "a.json").write_text(json.dumps(_estimate("aiify-7-11", net_savings_micros=1)), encoding="utf-8")
    (d / "b.json").write_text(json.dumps(_estimate("aiify-7-11")), encoding="utf-8")
    os.utime(d / "a.json", (1, 1))
    (d / "float.json").write_text(json.dumps(_estimate("aiify-7-12", npv_micros=1.5)), encoding="utf-8")
    (d / "cui.json").write_text(json.dumps(_estimate("aiify-7-13", citation={"classification": "contract_pricing"})),
                                encoding="utf-8")
    (d / "fmt.json").write_text(json.dumps(_estimate("aiify-7-14", format="icdev_tbm.migration_estimate/1")),
                                encoding="utf-8")
    loaded = tbm_value.load_estimates(str(d))
    assert set(loaded["estimates"]) == {"aiify-7-11"}
    assert {r["file"] for r in loaded["refused"]} == {"float.json", "cui.json", "fmt.json"}
    assert loaded["superseded"] == [{"file": "a.json", "by": "b.json"}]
    v = tbm_value.value_for("aiify-7-11", loaded)
    assert v["status"] == "measured" and v["net_savings_micros"] == 150_000_000_000
    assert v["npv_micros"] == 130_000_000_000 and v["payback_month"] == 3 and v["estimate"]["file"] == "b.json"
    assert tbm_value.value_for("aiify-7-12", loaded)["status"] == "unmeasured"


def test_an_estimate_with_unknowns_is_unmeasured_not_zero():
    loaded = tbm_value.load_estimates([_estimate("aiify-7-11", unknown=["run_cost"], net_savings_micros=None,
                                                 npv_micros=None, payback_month=None)])
    v = tbm_value.value_for("aiify-7-11", loaded)
    assert v["status"] == "unmeasured" and "run_cost" in v["reason"] and v["net_savings_micros"] is None


def test_aiify_cli_report_carries_the_value_beside_the_score(tmp_path, monkeypatch):
    from tools.aiify.engine import opportunity_report

    (tmp_path / "e.json").write_text(json.dumps(_estimate("aiify-7-11")), encoding="utf-8")
    monkeypatch.setenv(tbm_value.ENV, str(tmp_path))
    rows = [{**OPP}, {**OPP, "opportunity_id": 12}]
    scores = [{"opportunity_id": 11, "composite_score": 0.8}]
    out = opportunity_report(rows, scores, 7)
    assert out[0]["score"]["composite_score"] == 0.8
    assert out[0]["tbm_value"]["status"] == "measured" and out[0]["tbm_value"]["npv_micros"] == 130_000_000_000
    assert out[1]["tbm_value"]["status"] == "unmeasured" and out[1]["tbm_value"]["net_savings_micros"] is None
    assert "tbm_value" not in opportunity_report(rows, scores)[0]


def test_processify_chain_roi_carries_the_value(tmp_path, monkeypatch):
    from tools.workflow_canvas.roi_calculator import calculate_chain_roi

    (tmp_path / "e.json").write_text(json.dumps(_estimate("processify-ch-1", kind="process_ify")), encoding="utf-8")
    monkeypatch.setenv(tbm_value.ENV, str(tmp_path))
    roi = calculate_chain_roi(CHAIN, [], [])
    assert roi["tbm_value"]["status"] == "measured" and roi["tbm_value"]["payback_month"] == 3
    other = calculate_chain_roi({"id": "ch-2", "name": "x"}, [], [])
    assert other["tbm_value"]["status"] == "unmeasured"


@pytest.mark.parametrize("rel", ["tools/dashboard/templates/aiify/page.html",
                                 "icdev/tools/dashboard/templates/aiify/page.html"])
def test_dashboard_shows_unmeasured_never_zero(rel):
    html = (ROOT / rel).read_text(encoding="utf-8")
    assert "tbmValue(o.tbm_value)" in html and "Value: unmeasured" in html
