# CUI // SP-CTI
"""aia-fit-01: an AI use case declares its purpose, its impact is determined by rule, and
a named, real person owns it.

Before: risk_level was whatever the registrant typed, defaulting to 'minimal_risk', and the
M25-CLS-1 check passed when that column was non-empty -- so a default row satisfied it. The
responsible official was free text linked to no account.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
inv = importlib.import_module("tools.compliance.ai_inventory_manager")


def _shipped_inventory_ddl() -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    return re.search(r"CREATE TABLE IF NOT EXISTS ai_use_case_inventory \(.*?\n\);", source, re.DOTALL).group(0)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(_shipped_inventory_ddl() + """
        CREATE TABLE dashboard_users (id TEXT PRIMARY KEY, email TEXT, display_name TEXT,
                                      role TEXT, status TEXT);
        INSERT INTO dashboard_users VALUES ('u-ao', 'ao@agency.gov', 'Pat AO', 'ao', 'active');
        INSERT INTO dashboard_users VALUES ('u-gone', 'x@agency.gov', 'Former', 'isso', 'disabled');
        CREATE TABLE audit_trail (id INTEGER PRIMARY KEY, project_id TEXT, event_type TEXT,
                                  actor TEXT, action TEXT, details TEXT, classification TEXT);
    """)
    conn.close()
    return path


def _row(db, name):
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM ai_use_case_inventory WHERE name = ?", (name,)).fetchone())
    finally:
        conn.close()


@pytest.mark.parametrize("areas, role, level, rights, safety", [
    (["safety"], "principal_basis", "safety_impacting", False, True),
    (["critical_access"], "material_input", "high_impact", True, False),
    (["privacy", "safety"], "material_input", "safety_impacting", True, True),
    (["civil_rights"], "advisory", "minimal_risk", False, False),
    ([], "principal_basis", "minimal_risk", False, False),
])
def test_the_cls1_rule(areas, role, level, rights, safety):
    d = inv.determine_impact(areas, role)
    assert (d["risk_level"], d["rights_impacting"], d["safety_impacting"]) == (level, rights, safety)
    assert d["rationale"].startswith(level) and "M25-CLS-1" in d["rationale"]


def test_unknown_areas_and_roles_are_refused():
    with pytest.raises(ValueError):
        inv.determine_impact(["vibes"], "advisory")
    with pytest.raises(ValueError):
        inv.determine_impact([], "maybe")


def test_a_determination_cannot_be_lowered_by_the_declared_level(db):
    result = inv.register_ai_component(
        "p1", "benefits-triage", risk_level="minimal_risk", db_path=db,
        mission="rank benefit claims for review", decision_role="principal_basis",
        impact_areas=["critical_access"], owner_user_id="u-ao", llm_functions=["claims_triage"],
    )
    assert result["risk_level"] == "high_impact"
    row = _row(db, "benefits-triage")
    assert row["risk_level"] == "high_impact" and row["rights_impacting"] == 1
    assert json.loads(row["impact_areas_json"]) == ["critical_access"]
    assert json.loads(row["llm_functions_json"]) == ["claims_triage"]
    assert row["owner_user_id"] == "u-ao" and row["mission"] == "rank benefit claims for review"
    assert "critical_access" in row["classification_rationale"]


def test_a_declared_level_may_raise_the_determination(db):
    inv.register_ai_component("p1", "doc-summary", risk_level="high_impact", db_path=db,
                              decision_role="advisory", impact_areas=[])
    assert _row(db, "doc-summary")["risk_level"] == "high_impact"


def test_registering_without_impact_areas_leaves_it_unassessed(db):
    inv.register_ai_component("p1", "legacy", db_path=db)
    row = _row(db, "legacy")
    assert row["impact_areas_json"] is None and row["classification_rationale"] is None


@pytest.mark.parametrize("owner", ["u-nobody", "u-gone"])
def test_the_owner_must_be_an_active_dashboard_user(db, owner):
    with pytest.raises(ValueError):
        inv.register_ai_component("p1", "x", db_path=db, owner_user_id=owner)


def test_export_carries_the_declared_purpose_and_owner(db):
    inv.register_ai_component("p1", "triage", db_path=db, mission="m", decision_role="material_input",
                              impact_areas=["safety"], owner_user_id="u-ao")
    (case,) = inv.export_inventory("p1", db)["use_cases"]
    assert case["mission"] == "m" and case["owner_user_id"] == "u-ao"
    assert case["safety_impacting"] is True and case["impact_areas"] == ["safety"]


def _cls1(db):
    omb = importlib.import_module("tools.compliance.omb_m25_21_assessor")
    return omb.OMBM2521Assessor(db_path=db).get_automated_checks({"id": "p1"}).get("M25-CLS-1")


def test_cls1_is_not_met_by_a_default_row(db):
    inv.register_ai_component("p1", "legacy", db_path=db)  # risk_level defaults to minimal_risk
    assert _cls1(db) != "satisfied"


def test_cls1_is_met_once_every_use_case_is_assessed(db):
    inv.register_ai_component("p1", "a", db_path=db, decision_role="advisory", impact_areas=[])
    inv.register_ai_component("p1", "b", db_path=db, decision_role="principal_basis", impact_areas=["privacy"])
    assert _cls1(db) == "satisfied"
    inv.register_ai_component("p1", "c", db_path=db)  # one unassessed use case breaks it
    assert _cls1(db) != "satisfied"


def test_the_mcp_tool_passes_the_declaration_through(db, monkeypatch):
    handlers = importlib.import_module("tools.mcp.gap_handlers")
    monkeypatch.setattr(handlers, "DB_PATH", db)
    result = handlers.handle_ai_inventory_register({
        "project_id": "p1", "name": "via-mcp", "decision_role": "principal_basis",
        "impact_areas": ["safety"], "owner_user_id": "u-ao", "mission": "dispatch triage",
    })
    assert result.get("risk_level") == "safety_impacting", result
    assert _row(db, "via-mcp")["owner_user_id"] == "u-ao"
    registry = importlib.import_module("tools.mcp.tool_registry")
    props = registry.TOOL_REGISTRY["ai_inventory_register"]["input_schema"]["properties"]
    assert {"impact_areas", "decision_role", "owner_user_id", "mission"} <= set(props)
