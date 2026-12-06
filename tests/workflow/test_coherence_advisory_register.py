# [TEMPLATE: CUI // SP-CTI]
"""Every coherence check that can never fail is advisory by a dated decision (T2-11).

14 of the 70 registered checks could only return `pass` or `warn`, and `--gate` ignores
warns, so each was a gate that could never block -- with nothing saying whether that
was intended or for how long. "Warn forever" is not an option.

This finds warn-only checks statically (a registered check function, and the
module-level helpers it calls, contain no "fail" literal) and requires each to be in
args/coherence_advisory.yaml with a reason and an expiry date. A check that gains a
fail path must leave the register, so the register can only shrink by being honest.

An expired date WARNS that the register needs review; it does not fail. The owner
approved the 14 entries on 2026-12-06 and ruled that a lapsed review date must not
turn every PR red on the day it passes. A missing reason or an unreadable date
still fails: that is an entry nobody decided, not a decision that is due.
"""
from __future__ import annotations

import ast
import warnings
from datetime import date
from pathlib import Path

import pytest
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


def _due_for_review(register: dict, today: date) -> list:
    """Entries past their date. Raises AssertionError on an undecided entry."""
    due = []
    for cid, entry in register.items():
        assert str(entry.get("reason") or "").strip(), f"{cid}: no reason"
        expires = date.fromisoformat(str(entry.get("expires")))
        if expires < today:
            due.append(f"{cid} (expired {expires})")
    return due


def test_every_entry_has_a_reason_and_a_date_and_lapsed_ones_warn():
    due = _due_for_review(_register(), date.today())
    if due:
        warnings.warn(
            "args/coherence_advisory.yaml needs review -- advisory decisions past their "
            f"date: {', '.join(due)}. Give each a fail condition, re-decide it with a "
            "new date, or delete the check.",
            UserWarning,
        )


def test_a_lapsed_date_is_due_for_review_not_a_failure():
    reg = {"some_check": {"reason": "why", "expires": "2027-03-31"}}
    assert _due_for_review(reg, date(2027, 3, 31)) == []
    assert _due_for_review(reg, date(2027, 4, 1)) == ["some_check (expired 2027-03-31)"]


@pytest.mark.parametrize("entry", [{"reason": "", "expires": "2027-03-31"},
                                   {"reason": "why", "expires": "someday"}])
def test_an_undecided_entry_still_fails(entry):
    with pytest.raises((AssertionError, ValueError)):
        _due_for_review({"some_check": entry}, date(2026, 12, 6))


def test_the_register_has_its_packaged_twin():
    twin = ROOT / "icdev" / "data" / "args" / "coherence_advisory.yaml"
    assert twin.read_bytes() == REGISTER.read_bytes()
