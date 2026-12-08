# CUI // SP-CTI
"""NDC init_db on an EMPTY database must not recurse through the SOP auto-seed.

init_db() auto-seeds the SOP library when fewer than 20 SOPs are approved, by calling
seed_sops.seed() -- and seed() begins by calling init_db(). On a fresh database the
inner call still saw fewer than 20 (nothing was seeded yet), so the two recursed
~195 levels until RecursionError, which the auto-seed's `except Exception` reported
as "seed_sops auto-seed skipped": the library was never seeded on a fresh install.
The stack sat at 992 of 1000 frames, so a finalizer the garbage collector ran there
overflowed too -- the unraisable RecursionError that failed red-first on #2761.
"""
from __future__ import annotations

import sys

import pytest


@pytest.fixture()
def empty_ndc(tmp_path, monkeypatch):
    from tools.network.db import init_db as nc_init

    monkeypatch.setattr(nc_init, "_NC_BACKEND", "sqlite")
    monkeypatch.setattr(nc_init, "DB_PATH", tmp_path / "nc.db")
    return nc_init


def test_init_db_on_an_empty_database_seeds_once_without_recursing(empty_ndc, monkeypatch):
    import tools.network.seed_sops as seed_sops

    calls, depths = [], []
    real_seed = seed_sops.seed

    def counting_seed(*a, **kw):
        calls.append(kw.get("status"))
        f, n = sys._getframe(), 0
        while f is not None:
            f, n = f.f_back, n + 1
        depths.append(n)
        return real_seed(*a, **kw)

    monkeypatch.setattr(seed_sops, "seed", counting_seed)
    empty_ndc.init_db()

    assert len(calls) == 1, f"seed() ran {len(calls)} times (deepest stack {max(depths)})"
    conn = empty_ndc.get_connection()
    try:
        approved = conn.execute("SELECT COUNT(*) FROM ndc_sops WHERE status='approved'").fetchone()[0]
    finally:
        conn.close()
    assert approved >= 20, "the auto-seed must actually seed the library on a fresh database"


def test_a_second_init_db_does_not_seed_again(empty_ndc, monkeypatch):
    import tools.network.seed_sops as seed_sops

    empty_ndc.init_db()
    calls = []
    real_seed = seed_sops.seed
    monkeypatch.setattr(seed_sops, "seed", lambda *a, **kw: calls.append(1) or real_seed(*a, **kw))
    empty_ndc.init_db()
    assert calls == []
