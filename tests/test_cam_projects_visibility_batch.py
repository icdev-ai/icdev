# CUI // SP-CTI
"""The CAM project hub judges every project on two connections, not two per project (qa-fail-ca036187adfa8ce1).

``/migration-canvas/projects`` and ``/migration-canvas/api/projects`` filtered the full project list through
``mc_project_visible``, which opens a canvas connection and (for a ``mcp-<legacy app>`` project) a core connection
PER ROW. With 90 projects on a pool that had fallen back to direct connects (~67ms each) the page took 10-12s and the
QA sweep's 10s request timed out. ``visible_mc_projects`` answers the same question for a whole list: it must agree
with ``mc_project_visible`` item for item, and its connection count must not grow with the list.

People and orgs are the synthetic test persons of tests/test_icx_sec_02_item_rules.py.
"""
from __future__ import annotations

import importlib
import sqlite3

from tests import test_icx_sec_02_item_rules as sec02

A, B, LOW, NOORG, ORG_A, ORG_B, reader = sec02.A, sec02.B, sec02.LOW, sec02.NOORG, sec02.ORG_A, sec02.ORG_B, sec02.reader
# the two-org world and its test persons, used by name as fixtures
world, people, single_tenant = sec02.world, sec02.people, sec02.single_tenant

# (id, tenant, marking): beside the fixture's mcp-app-a (no tenant -> app-a's project, org A) and mc-b (org B)
_EXTRA = (("mc-a", ORG_A, "CUI"), ("mc-a-secret", ORG_A, "SECRET"), ("mcp-app-secret", None, "CUI"),
          ("mcp-app-b", None, "CUI"), ("mcp-app-missing", None, "CUI"), ("mc-none", None, "CUI"))
_IDS = ["mcp-app-a", "mc-b", *(i for i, _, _ in _EXTRA), "mc-unknown"]


def _add_mc_projects(monkeypatch, n_bulk: int = 0) -> list[str]:
    import os

    c = sqlite3.connect(os.environ["MC_DB_PATH"])
    try:
        for pid, tenant, mark in _EXTRA:
            c.execute("INSERT INTO mc_projects (id, name, tenant_id, classification) VALUES (?, ?, ?, ?)",
                      (pid, f"{pid} (synthetic)", tenant, mark))
        bulk = [f"mc-bulk-{i}" for i in range(n_bulk)]
        c.executemany("INSERT INTO mc_projects (id, name, tenant_id) VALUES (?, 'bulk (synthetic)', ?)",
                      [(b, ORG_A) for b in bulk])
        c.commit()
    finally:
        c.close()
    return bulk


def test_the_batch_agrees_with_the_single_rule_for_every_reader(world, monkeypatch):
    from tools.modernization.visibility import mc_project_visible, visible_mc_projects

    _add_mc_projects(monkeypatch)
    for person in (A, B, LOW, NOORG):
        r = reader(person)
        expected = {i for i in _IDS if mc_project_visible(i, r)}
        assert visible_mc_projects(_IDS, r) == expected, person["id"]
    # not vacuous: A sees its own and the one deferring to its application -- not B's, SECRET, or a no-tenant one
    assert visible_mc_projects(_IDS, reader(A)) == {"mcp-app-a", "mc-a"}
    assert visible_mc_projects(_IDS, reader(B)) == {"mc-b", "mcp-app-b"}


def test_no_reader_and_no_ids_see_nothing(world):
    from tools.modernization.visibility import visible_mc_projects

    assert visible_mc_projects(_IDS, None) == set()
    assert visible_mc_projects([], reader(A)) == set()


def test_the_connection_count_does_not_grow_with_the_list(world, monkeypatch):
    from tools.modernization import visibility

    bulk = _add_mc_projects(monkeypatch, n_bulk=40)
    opened = {"mc": 0, "core": 0}
    # both spellings are one module object in a source checkout (xit-decl-02): wrap each distinct object once
    mods = {id(m): m for m in (importlib.import_module(n) for n in
                               ("tools.migration_canvas.db.init_db", "icdev.tools.migration_canvas.db.init_db"))}
    for mod in mods.values():
        def counting_mc(_real=mod.get_connection):
            opened["mc"] += 1
            return _real()

        monkeypatch.setattr(mod, "get_connection", counting_mc)
    real_core = visibility._core

    def counting_core():
        opened["core"] += 1
        return real_core()

    monkeypatch.setattr(visibility, "_core", counting_core)

    seen = visibility.visible_mc_projects(_IDS + bulk, reader(A))
    assert set(bulk) <= seen
    assert opened == {"mc": 1, "core": 1}, opened
