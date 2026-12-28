# CUI // SP-CTI
"""coe04_seed retires only DEAD runs' synthetic standards, never a live one (qa-fail-f8c64f37ef677683).

The golden paths e2e retires every earlier run's ENG-COE* standard still in force. Measured on the ledger: it
deprecated a coe_journey run's ENG-COE02J standard 22 seconds after that run adopted it, and the journey then
read its own standard as ``not_scored`` instead of ``fail``. A standard adopted inside the grace window is a run
that may still be going, and is left alone; an old one is still retired.
"""
from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 9, 2, 14, 22, tzinfo=timezone.utc)


def _seed():
    spec = importlib.util.spec_from_file_location("coe04_seed_under_test", ROOT / "tests/e2e/fixtures/coe04_seed.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _view(sid: str, adopted_at: str) -> dict:
    return {"id": sid, "in_force": "1.0", "entry_digest": "d" * 64,
            "history": [{"event": "proposed", "version": "1.0", "created_at": "2026-01-01T00:00:00Z"},
                        {"event": "adopted", "version": "1.0", "created_at": adopted_at}]}


def _run(monkeypatch, views: dict) -> tuple[list, list]:
    import importlib

    gp = importlib.import_module("tools.idp.golden_paths")
    st = importlib.import_module("tools.idp.standards")
    deprecated = []
    monkeypatch.setattr(gp, "in_force", lambda *_a, **_k: [{"id": sid} for sid in views])
    monkeypatch.setattr(st, "standard_view", lambda sid: views[sid])
    monkeypatch.setattr(st, "deprecate", lambda sid, ver, **_k: deprecated.append(sid))
    retired = _seed().retire_prior_standards("steward-1", "abcd1234", now=NOW)
    return retired, deprecated


def test_a_standard_adopted_seconds_ago_is_a_live_run_and_is_not_retired(monkeypatch):
    live = "ENG-COE02J-6F468343"
    retired, deprecated = _run(monkeypatch, {live: _view(live, "2026-12-09T02:14:00.362138Z")})
    assert retired == [] and deprecated == []


def test_a_standard_adopted_long_ago_is_a_dead_run_and_is_retired(monkeypatch):
    dead = "ENG-COE04-DEADBEEF"
    old = (NOW - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    retired, deprecated = _run(monkeypatch, {dead: _view(dead, old)})
    assert retired == [dead] and deprecated == [dead]


def test_only_card_named_synthetic_standards_are_touched(monkeypatch):
    real = "ENG-SEC-001"
    retired, deprecated = _run(monkeypatch, {real: _view(real, "2020-01-01T00:00:00Z")})
    assert retired == [] and deprecated == []


def test_sqlite_space_separated_timestamps_are_read(monkeypatch):
    live = "ENG-COE01-E2E-0000AAAA"
    retired, _ = _run(monkeypatch, {live: _view(live, "2026-12-09 02:13:30")})
    assert retired == []

