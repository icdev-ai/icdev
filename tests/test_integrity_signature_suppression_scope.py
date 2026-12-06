# [TEMPLATE: CUI // SP-CTI]
"""Signature suppression: exact paths, and first-party self-scans only (T2-14).

`scanners.run_signature_scan` drops `known_bad_signature` hits for modules listed in
`known_safe_dynamic_import_modules` / `known_safe_persistence_modules`. The config and
docstrings say that happens "in Mode A self-scans only ... no effect on external-artifact
assessments". In fact it ran on every scan, and matched with `str.endswith`, so ANY path
ending like an allowlisted one -- `vendor/evil/cli/omarchy.py`, `mycli/omarchy.py` -- was
silently exempt.

Now the match is exact on the normalised staged-relative path (the allowlist holds every
module in both its tools/-relative and repo-relative spelling, so real modules still
match under either staging layout), and suppression runs only when the caller declares a
first-party self-scan: Mode A (provenance-aware) in engine.assess, or the PR gate over this
repository.
"""
from __future__ import annotations

import sqlite3

import pytest

from tools.db.storage import StorageConnection
from tools.integrity import scanners
from tools.integrity.db import init_db as init_db_mod

DYN = frozenset({"rag/toggle_harness.py", "tools/rag/toggle_harness.py",
                 "document_intelligence/search_engine.py"})
PERSIST = frozenset({"cli/omarchy.py", "tools/cli/omarchy.py"})


@pytest.mark.parametrize("path", [
    "rag/toggle_harness.py", "tools/rag/toggle_harness.py", "document_intelligence\\search_engine.py",
    # The packaged mirror IS the same module (xit-decl-02), and every PR that
    # changes tools/X also changes icdev/tools/X; suffix matching covered it by
    # accident, so the exact matcher must name the mapping explicitly.
    "icdev/tools/rag/toggle_harness.py",
])
def test_an_allowlisted_module_matches_exactly(path):
    assert scanners._is_safe_dynamic_import(path, DYN)


@pytest.mark.parametrize("path", [
    "vendor/evil/rag/toggle_harness.py", "myrag/toggle_harness.py", "x/tools/rag/toggle_harness.py",
    "x/icdev/tools/rag/toggle_harness.py",
])
def test_a_look_alike_path_is_not_exempt(path):
    assert not scanners._is_safe_dynamic_import(path, DYN)


def test_persistence_allowlist_is_exact_too():
    assert scanners._is_safe_persistence_module("tools/cli/omarchy.py", PERSIST)
    assert not scanners._is_safe_persistence_module("mycli/omarchy.py", PERSIST)
    assert not scanners._is_safe_persistence_module("vendor/cli/omarchy.py", PERSIST)
    assert scanners._is_safe_persistence_module("icdev/tools/cli/omarchy.py", PERSIST)


@pytest.fixture
def conn():
    raw = sqlite3.connect(":memory:")
    raw.row_factory = sqlite3.Row
    init_db_mod.init_db(raw)
    yield StorageConnection(raw, "sqlite")
    raw.close()


@pytest.fixture
def allowlisted_hit(tmp_path, monkeypatch):
    staged = tmp_path / "staged"
    (staged / "tools" / "rag").mkdir(parents=True)
    target = staged / "tools" / "rag" / "toggle_harness.py"
    target.write_text("import importlib\n", encoding="utf-8")
    monkeypatch.setattr(scanners, "_load_safe_dynamic_import_modules", lambda: DYN)
    monkeypatch.setattr(scanners, "_detect_signatures", lambda s: [
        {"file": str(target), "category": "dynamic_import", "rule_id": "dyn-import", "line": 1, "message": "m"}])
    return staged


def test_external_scan_keeps_the_finding(conn, allowlisted_hit):
    res = scanners.run_signature_scan(1, staged_path=str(allowlisted_hit), conn=conn)
    assert res["findings_persisted"] == 1


def test_self_scan_suppresses_it(conn, allowlisted_hit):
    res = scanners.run_signature_scan(1, staged_path=str(allowlisted_hit), conn=conn, self_scan=True)
    assert res["findings_persisted"] == 0
