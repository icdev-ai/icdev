# CUI // SP-CTI
"""Tenant-held lists and decision steps on whatever the platform database is (icx-sec-03).

In the PG tier (ICDEV_PYTEST_PG=1, tests/pg_tier_allowlist.txt) that is PostgreSQL: ``visibility.visible_ids`` (one
connection, projects -> legacy_applications -> migration_assessments), ``declared.list_steps`` paging whole steps
(GROUP BY step_id, MAX(created_at), IN (...)) and filtering before the limit, and ``declared.spend`` held to the
reader. In the normal suite it is the conftest SQLite database (``wf_db``). Fresh ids per run; nothing assumes a table
empty, and a reader's view is compared only over this run's ids.
"""
from __future__ import annotations

import os
import uuid

import pytest


def _pg() -> bool:
    return os.environ.get("ICDEV_PYTEST_PG", "").lower() in ("1", "true", "yes")


_SQLITE_DDL = (
    "CREATE TABLE IF NOT EXISTS legacy_applications (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL, source_path TEXT NOT NULL, primary_language TEXT NOT NULL, classification TEXT DEFAULT 'CUI')",
    "CREATE TABLE IF NOT EXISTS migration_assessments (id TEXT PRIMARY KEY, legacy_app_id TEXT NOT NULL, recommended_strategy TEXT, classification TEXT DEFAULT 'CUI')",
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

    conn = sqlite3.connect(str(db))
    try:
        importlib.import_module("tools.db.migrations.20261203000000_projects_tenant.up").up(conn)
        from tests._schema_compat import ensure_tables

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


@pytest.fixture()
def run():
    r = uuid.uuid4().hex[:8]
    org, other = f"syn-sec03-amb-{r}", f"syn-sec03-amb-o-{r}"
    for tag, tenant in (("a", org), ("b", other)):
        _exec("INSERT INTO projects (id, name, type, classification, directory_path, tenant_id) "
              "VALUES (%s, %s, 'webapp', 'CUI', '', %s)", (f"p-sec03-{tag}-{r}", "SYNTHETIC project", tenant))
        _exec("INSERT INTO legacy_applications (id, project_id, name, source_path, primary_language) "
              "VALUES (%s, %s, %s, '/src', 'java')", (f"app-sec03-{tag}-{r}", f"p-sec03-{tag}-{r}", "SYNTHETIC app"))
        _exec("INSERT INTO migration_assessments (id, legacy_app_id, recommended_strategy) VALUES (%s, %s, 'rehost')",
              (f"as-sec03-{tag}-{r}", f"app-sec03-{tag}-{r}"))
    mine = {"id": f"u-sec03-amb-{r}", "role": "pm", "clearance": "CUI", "org": org}
    theirs = {"id": f"u-sec03-amb-o-{r}", "role": "pm", "clearance": "CUI", "org": other}
    return r, mine, theirs


def test_a_batch_of_modernisation_ids_is_filtered_by_the_project_tenant(run):
    from tools.modernization import visibility

    r, mine, theirs = run
    apps = [f"app-sec03-a-{r}", f"app-sec03-b-{r}", f"app-sec03-zz-{r}"]
    assert visibility.visible_ids("legacy_app", apps, mine) == {f"app-sec03-a-{r}"}
    assert visibility.visible_ids("legacy_app", apps, theirs) == {f"app-sec03-b-{r}"}
    assessments = [f"as-sec03-a-{r}", f"as-sec03-b-{r}"]
    assert visibility.visible_ids("assessment", assessments, mine) == {f"as-sec03-a-{r}"}
    assert visibility.visible_ids("assessment", assessments, None) == set()
    assert visibility.visible_ids("legacy_app", apps, {**mine, "clearance": "PUBLIC"}) == set()


def test_steps_are_filtered_before_the_limit_and_a_hidden_step_spends_as_unknown(run):
    from tools.workflow_hitl import declared

    r, mine, theirs = run
    tid = "decl-wft-mdz-7r-strategy"
    surface = declared.load_templates()[tid]["decides"][0]

    def prop(asm, who):
        return declared.propose(tid, surface=surface, subject=asm, payload={"a": asm},
                                actor={"id": who["id"], "role": "pm"})["step_id"]

    own = prop(f"as-sec03-a-{r}", mine)
    for _ in range(12):                      # the other org's busier, later ledger
        prop(f"as-sec03-b-{r}", theirs)
    page = [s["step_id"] for s in declared.list_steps(limit=3, reader=mine)]
    assert own in page, "another tenant's 12 newer steps did not push the reader's own step off a 3-step page"
    assert all(s["subject"] == f"as-sec03-a-{r}" for s in declared.list_steps(limit=3, reader=mine)
               if s["subject"].startswith("as-sec03-"))
    hidden_ids = {s["step_id"] for s in declared.list_steps(limit=2000, reader=theirs)
                  if s["subject"] == f"as-sec03-b-{r}"}
    assert len(hidden_ids) == 12 and own not in hidden_ids

    def spend(step, who):
        with pytest.raises(declared.StepRefused) as exc:
            declared.spend(step, template_id=tid, surface=surface, payload={"a": "x"}, actor=who, reader=who)
        return exc.value.status, exc.value.code

    assert spend(own, theirs) == spend("step-" + "0" * 16, theirs) == (409, "not_decided")
