# [TEMPLATE: CUI // SP-CTI]
"""Every coherence check that can never fail is advisory by a dated decision (T2-11).

14 of the 70 registered checks could only return `pass` or `warn`, and `--gate` ignores
warns, so each was a gate that could never block -- with nothing saying whether that
was intended or for how long. "Warn forever" is not an option.

This finds warn-only checks statically (a registered check function, and the
module-level helpers it calls, contain no "fail" literal) and requires each to be in
args/coherence_advisory.yaml with a reason and an unexpired date. A check that gains a
fail path must leave the register, so the register can only shrink by being honest.
"""
from __future__ import annotations

import ast
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "tools" / "workflow" / "coherence_checker.py"
REGISTER = ROOT / "args" / "coherence_advisory.yaml"


def _warn_only_checks() -> set:
    tree = ast.parse(CHECKER.read_text(encoding="utf-8"))
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    reg = next(n for n in tree.body if isinstance(n, ast.Assign)
               and getattr(n.targets[0], "id", "") == "CHECK_REGISTRY")
    registry = {k.value: v.id for k, v in zip(reg.value.keys, reg.value.values)}

    def strings(name, seen):
        if name in seen or name not in funcs:
            return set()
        seen.add(name)
        out = set()
        for node in ast.walk(funcs[name]):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                out.add(node.value)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                out |= strings(node.func.id, seen)
        return out

    return {cid for cid, fn in registry.items() if "fail" not in strings(fn, set())}


def _register() -> dict:
    return (yaml.safe_load(REGISTER.read_text(encoding="utf-8")) or {}).get("advisory") or {}


def test_every_warn_only_check_is_declared_advisory():
    undeclared = sorted(_warn_only_checks() - set(_register()))
    assert not undeclared, (
        f"coherence checks that can never fail, with no advisory decision: {undeclared}. "
        "Give each a fail condition (with a known-bad fixture), or add it to "
        "args/coherence_advisory.yaml with a reason and an expiry."
    )


def test_a_check_that_can_fail_is_not_in_the_register():
    stale = sorted(set(_register()) - _warn_only_checks())
    assert not stale, f"listed as advisory but able to fail (or no longer registered): {stale}"


def test_every_entry_has_a_reason_and_an_unexpired_date():
    today = date.today()
    for cid, entry in _register().items():
        assert str(entry.get("reason") or "").strip(), f"{cid}: no reason"
        expires = date.fromisoformat(str(entry.get("expires")))
        assert expires >= today, (
            f"{cid}: advisory decision expired {expires}. Give it a fail condition, "
            "re-decide it with a new date, or delete the check."
        )
