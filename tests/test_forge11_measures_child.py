# CUI // SP-CTI
"""FORGE-11 measures the CHILD, a check that cannot run never passes, and every coherence
check is classed child or parent-only (R30b).

Measured on a default generated app:
- ``forge_validator._check_coherence`` imported ``tools.workflow.coherence_checker``
  after prepending the child to ``sys.path``. In the generator process ``tools`` is
  already the PARENT's package, so FORGE-11 ran ICDEV's own checks on ICDEV's own root.
- Any exception there recorded FORGE-11 as ``pass``. FORGE-13 did the same when its
  validator could not be imported.
Now FORGE-11 runs ``tools/workflow/app_coherence.py`` (the generic profile pointed at a
target) on the child, a crash is ``fail``, and ``args/child_coherence_checks.yaml``
classes every registered check, which this file enforces.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest
import yaml

from tools.builder import forge_validator as fv
from tools.workflow import app_coherence
from tools.workflow import coherence_checker as cc

ROOT = Path(__file__).resolve().parents[1]
CLASSES = yaml.safe_load((ROOT / "args" / "child_coherence_checks.yaml").read_text(encoding="utf-8"))


# ── the classification cannot go stale ──────────────────────────────────────

def test_every_registered_check_is_classed_exactly_once():
    child, parent = set(CLASSES["child"]), set(CLASSES["parent_only"])
    assert not child & parent
    unclassed = set(cc.CHECK_REGISTRY) - child - parent
    assert unclassed == set(), f"register these in args/child_coherence_checks.yaml: {sorted(unclassed)}"
    assert (child | parent) - set(cc.CHECK_REGISTRY) == set()


def test_every_parent_only_check_has_a_reason():
    assert all(str((v or {}).get("reason", "")).strip() for v in CLASSES["parent_only"].values())


def test_the_child_set_is_what_the_app_profile_runs():
    profile = {fn.__name__.removeprefix("check_") for fn in app_coherence.CHECKS}
    assert set(CLASSES["child"]) == profile


# ── FORGE-11 measures the target ────────────────────────────────────────────

def _child(tmp_path, body=""):
    (tmp_path / "tools" / "workflow").mkdir(parents=True)
    (tmp_path / "tools" / "workflow" / "coherence_checker.py").write_text("# shipped\n", encoding="utf-8")
    (tmp_path / "tools" / "app").mkdir()
    (tmp_path / "tools" / "app" / "store.py").write_text(body or "def f():\n    return 1\n", encoding="utf-8")
    return tmp_path


def _forge11(root):
    (c,) = [c.to_dict() for c in fv._check_coherence(root)]
    return c


def test_a_clean_child_passes_whatever_the_parent_holds(tmp_path):
    assert _forge11(_child(tmp_path))["status"] in ("pass", "warn")


def test_a_defect_in_the_child_fails_forge11(tmp_path):
    root = _child(tmp_path, "def save(conn):\n    try:\n        conn.execute('INSERT INTO t VALUES (1)')\n"
                            "    except Exception:\n        pass\n")
    c = _forge11(root)
    assert c["status"] == "fail" and "swallowed_persistence" in c["message"]


def test_a_crash_is_a_fail_never_a_pass(tmp_path, monkeypatch):
    def boom(target):
        raise RuntimeError("profile exploded")
    monkeypatch.setattr(app_coherence, "run", boom)
    c = _forge11(_child(tmp_path))
    assert c["status"] == "fail" and "profile exploded" in c["actual"]


def test_a_missing_checker_still_fails(tmp_path):
    assert _forge11(tmp_path)["status"] == "fail"


# ── no FORGE check passes on an exception ────────────────────────────────────

def test_forge13_fails_when_its_validator_cannot_be_imported(tmp_path, monkeypatch):
    (tmp_path / "args").mkdir()
    (tmp_path / "args" / "component_registry.yaml").write_text("canvases: {}\n", encoding="utf-8")
    monkeypatch.setitem(sys.modules, "tools.config.component_registry", None)
    checks = [c.to_dict() for c in fv._check_canvas_completeness(tmp_path)]
    assert checks and all(c["status"] == "fail" for c in checks)


def test_no_exception_handler_records_a_pass():
    tree = ast.parse((ROOT / "tools" / "builder" / "forge_validator.py").read_text(encoding="utf-8"))
    bad = [h.lineno for h in ast.walk(tree) if isinstance(h, ast.ExceptHandler)
           and any(isinstance(k, ast.keyword) and k.arg == "status"
                   and isinstance(k.value, ast.Constant) and k.value.value == "pass"
                   for k in ast.walk(h) if isinstance(k, ast.keyword))]
    assert bad == []
