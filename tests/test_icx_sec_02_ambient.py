# CUI // SP-CTI
"""Modernisation records and decision steps held to their item, on whatever the platform database is (icx-sec-02).

In the PG tier (ICDEV_PYTEST_PG=1, tests/pg_tier_allowlist.txt) that is PostgreSQL: ``projects.tenant_id`` (migration
20261203000000), the visibility reads through ``legacy_applications``, ``migration_assessments`` and
``projects``, and ``wf_decision_steps`` filtered per item. In the normal suite it is the conftest SQLite database
(``wf_db``), with the modernisation tables made here. Fresh ids per run; nothing assumes a table empty.
"""
from __future__ import annotations

import json
import os
import uuid

import pytest


def _pg() -> bool:
    return os.environ.get("ICDEV_PYTEST_PG", "").lower() in ("1", "true", "yes")


_SQLITE_DDL = (
    """CREATE TABLE IF NOT EXISTS legacy_applications (id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
       name TEXT NOT NULL, source_path TEXT NOT NULL, primary_language TEXT NOT NULL, framework TEXT,
       analysis_status TEXT, classification TEXT DEFAULT 'CUI')""",
    """CREATE TABLE IF NOT EXISTS migration_assessments (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL,
       recommended_strategy TEXT, assessment_scope TEXT, assessed_at TEXT, classification TEXT DEFAULT 'CUI')""",
)


@pytest.fixture(autouse=True)
def platform_db(request, monkeypatch):
    monkeypatch.delenv("ICDEV_SAAS_MODE", raising=False)
    monkeypatch.delenv("ICDEV_MULTI_TENANT", raising=False)
    if _pg():
        return None
    db = request.getfixturevalue("wf_db")
    import importlib
    import sqlite3

    conn = sqlite3.connect(str(db))   # the conftest schema predates migration 20261203000000: run it, as a DB would
    try:
        importlib.import_module("tools.db.migrations.20261203000000_projects_tenant.up").up(conn)
    finally:
        conn.close()
    from tests._schema_compat import ensure_tables

    conn = sqlite3.connect(str(db))
    try:
        ensure_tables(conn, _SQLITE_DDL)
        conn.commit()
    finally:
        conn.close()
    return db


def _exec(sql: str, params: tuple):
    from tools.twin_core import governance

    conn = governance._thread_conn("core")
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _same(a: dict, b: dict) -> bool:
    def strip(d):
        return json.dumps({k: v for k, v in d.items() if k != "thread_id"}, sort_keys=True, default=str)
    return strip(a) == strip(b)


def test_a_projects_tenant_holds_its_modernisation_records_and_steps():
    from tools.twin_core import governance
    from tools.workflow_hitl import declared

    run = uuid.uuid4().hex[:8]
    org, other = f"syn-sec02-amb-{run}", f"syn-sec02-amb-other-{run}"
    pid, app, asm = f"p-sec02-amb-{run}", f"app-sec02-amb-{run}", f"as-sec02-amb-{run}"
    _exec("INSERT INTO projects (id, name, type, classification, directory_path, tenant_id) "
          "VALUES (%s, %s, 'webapp', 'CUI', '', %s)", (pid, "SYNTHETIC project", org))
    _exec("INSERT INTO legacy_applications (id, project_id, name, source_path, primary_language) "
          "VALUES (%s, %s, %s, '/src', 'java')", (app, pid, "SYNTHETIC app"))
    _exec("INSERT INTO migration_assessments (id, legacy_app_id, recommended_strategy) VALUES (%s, %s, 'rehost')",
          (asm, app))
    mine = {"id": f"u-sec02-amb-{run}", "role": "pm", "clearance": "CUI", "org": org}
    theirs = {**mine, "id": f"u-sec02-amb-o-{run}", "org": other}

    for kind, ref in (("legacy_app", app), ("mdz_assessment", asm)):
        assert governance.resolve_thread(f"{kind}:{ref}", reader=mine)["resolved"], kind
        unknown = governance.resolve_thread(f"{kind}:{ref}-none", reader=theirs)
        assert _same(governance.resolve_thread(f"{kind}:{ref}", reader=theirs), unknown), kind

    step = declared.propose("decl-wft-mdz-7r-strategy", surface="migration_api_v1.record_strategy", subject=asm,
                            payload={"assessment_id": asm}, actor={"id": mine["id"], "role": "pm"})["step_id"]
    assert step in {s["step_id"] for s in declared.list_steps(limit=2000, reader=mine)}
    assert step not in {s["step_id"] for s in declared.list_steps(limit=2000, reader=theirs)}
    with pytest.raises(declared.StepRefused) as hidden:
        declared.decide(step, decision="record", reason="r", actor={"id": theirs["id"], "role": "pm"},
                        reader=theirs)
    with pytest.raises(declared.StepRefused) as unknown:
        declared.decide("step-" + "0" * 16, decision="record", reason="r", actor={"id": theirs["id"], "role": "pm"},
                        reader=theirs)
    assert (hidden.value.status, hidden.value.code) == (unknown.value.status, unknown.value.code) == (404,
                                                                                                    "unknown_step")
