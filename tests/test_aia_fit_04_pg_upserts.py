# CUI // SP-CTI
"""aia-fit-04: AI inventory, model cards and reassessment schedule write on PostgreSQL.

``INSERT OR REPLACE`` is rewritten by translate_sql to ``ON CONFLICT (project_id)`` on
PostgreSQL, a key none of these tables has, so every write raised -- registering an AI
system on the live database failed outright. Each upsert now names its real unique key.
"""
from __future__ import annotations

import importlib
import re
import sqlite3
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MODULES = {
    "tools/compliance/ai_inventory_manager.py": "ON CONFLICT (project_id, name)",
    "tools/compliance/model_card_generator.py": "ON CONFLICT (project_id, model_name, version)",
    "tools/compliance/ai_reassessment_scheduler.py": "ON CONFLICT (project_id, ai_system)",
}


@pytest.mark.parametrize("path, key", sorted(MODULES.items()))
def test_each_upsert_names_its_real_key(path, key):
    src = (REPO_ROOT / path).read_text(encoding="utf-8")
    assert "INSERT OR REPLACE" not in src
    assert key in src


def _inventory_db(tmp_path):
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    ddl = re.search(r"CREATE TABLE IF NOT EXISTS ai_use_case_inventory \(.*?\n\);", source, re.DOTALL).group(0)
    db = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(ddl + """
        CREATE TABLE audit_trail (id INTEGER PRIMARY KEY, project_id TEXT, event_type TEXT,
                                  actor TEXT, action TEXT, details TEXT, classification TEXT);
    """)
    conn.close()
    return db


def test_re_registering_updates_in_place_and_keeps_created_at(tmp_path):
    inv = importlib.import_module("tools.compliance.ai_inventory_manager")
    db = _inventory_db(tmp_path)
    inv.register_ai_component("p1", "triage", purpose="v1", db_path=db, decision_role="advisory", impact_areas=[])
    conn = sqlite3.connect(str(db))
    first = conn.execute("SELECT id, created_at FROM ai_use_case_inventory").fetchone()
    conn.close()
    inv.register_ai_component("p1", "triage", purpose="v2", db_path=db, decision_role="principal_basis",
                              impact_areas=["privacy"])
    conn = sqlite3.connect(str(db))
    rows = conn.execute("SELECT id, created_at, purpose, risk_level FROM ai_use_case_inventory").fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0][0] == first[0] and rows[0][1] == first[1]  # same row, created_at kept
    assert rows[0][2] == "v2" and rows[0][3] == "high_impact"
