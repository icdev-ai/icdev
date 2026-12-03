# CUI // SP-CTI
"""Test people and agents of the single tenant, for tests of what a modernisation surface CARRIES (icx-sec-03).

Import the fixtures into a test module (``from tests._tenancy_fixtures import tenantless_people  # noqa: F401``) and
use them by name (``pytest.mark.usefixtures``). A test of who may NOT see an item builds its own people
(tests/test_icx_sec_02_item_rules.py, tests/test_icx_sec_03_tenant_held.py).
"""
from __future__ import annotations

import pytest


@pytest.fixture
def tenantless_people(monkeypatch):
    """Every test person has their own row, in NO tenant and cleared for CUI (icx-sec-03).

    The module consoles read their reader fresh from the person's own row (``governance.thread_reader``); a person
    with no row reads nothing. On a single-tenant install (this suite) a person and a project that record no tenant
    are both the single tenant's (``default``), so a test that only needs "the person may see the project" uses this.
    A test of who may NOT see an item builds its own people (tests/test_icx_sec_02_item_rules.py, ..._sec_03_...)."""
    import importlib

    monkeypatch.delenv("ICDEV_SAAS_MODE", raising=False)
    monkeypatch.delenv("ICDEV_MULTI_TENANT", raising=False)

    def row(uid, tenant_id=None):
        return {"id": str(uid), "role": "", "tenant_id": None, "clearance_level": "CUI", "status": "active"}

    for name in ("tools.dashboard.auth", "icdev.tools.dashboard.auth"):
        try:
            monkeypatch.setattr(importlib.import_module(name), "get_user_by_id", row)
        except Exception:  # noqa: BLE001 — a namespace that does not load has nothing to patch
            pass


@pytest.fixture
def mcp_agent_in_single_tenant(monkeypatch):
    """An MCP agent bound to the single tenant (icx-sec-03), for a test of what a modernisation MCP tool CARRIES.

    A real agent is in no org and sees no tenant's modernisation records (tests/test_icx_sec_03_tenant_held.py holds
    that); a test of the tools' fields reads them as an agent that may see the application."""
    import importlib

    agent = {"id": "agent:test-modernisation", "role": "service", "clearance": "CUI", "org": "default"}
    for name in ("tools.mcp.gap_handlers", "icdev.tools.mcp.gap_handlers"):
        try:
            monkeypatch.setattr(importlib.import_module(name), "_mdz_agent", lambda: dict(agent))
        except Exception:  # noqa: BLE001
            pass
