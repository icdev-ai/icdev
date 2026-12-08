# [TEMPLATE: CUI // SP-CTI]
"""The child-app hook adapter filters APPEND_ONLY_TABLES from data, not by regex (T2-01).

`child_app_generator._adapt_pre_tool_use_for_child` looked for
`APPEND_ONLY_TABLES = {` with a regex, but the parent hook defines a LIST (`= [`).
The regex never matched, the function returned the hook unchanged, and every child
inherited the parent's full ~390-table list -- tables its database does not have.

Now the assignment is found with `ast` (list or set, wherever it sits), its string
elements are read as data, and the literal is regenerated with only the child's
tables. A hook with no such assignment is an error, never a silent copy.
"""
from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

cag = importlib.import_module("tools.builder.child_app_generator")
dbg = importlib.import_module("tools.builder.db_init_generator")

ROOT = Path(__file__).resolve().parents[1]
PARENT_HOOK = ROOT / ".claude" / "hooks" / "pre_tool_use.py"


def _tables(content: str):
    """(container type, [table names]) of the one APPEND_ONLY_TABLES assignment."""
    found = [
        n.value for n in ast.walk(ast.parse(content))
        if isinstance(n, ast.Assign)
        and any(getattr(t, "id", None) == "APPEND_ONLY_TABLES" for t in n.targets)
    ]
    assert len(found) == 1
    node = found[0]
    return type(node).__name__, [e.value for e in node.elts]


@pytest.fixture
def schema(monkeypatch):
    monkeypatch.setattr(dbg, "CORE_TABLES", {"audit_trail": "", "core_b": ""})
    monkeypatch.setattr(dbg, "CAPABILITY_TABLE_MAP", {"security": {"sec_log": ""}, "extra": {"extra_t": ""}})


def test_the_real_parent_hook_list_is_filtered(schema):
    child = cag._adapt_pre_tool_use_for_child(PARENT_HOOK.read_text(encoding="utf-8"), {"capabilities": {}})
    kind, tables = _tables(child)
    assert kind == "List"
    assert set(tables) <= {"audit_trail", "core_b", "sec_log"}
    assert "audit_trail" in tables
    _kind, parent_tables = _tables(PARENT_HOOK.read_text(encoding="utf-8"))
    assert len(tables) < len(parent_tables)


LIST_HOOK = '''\
def is_mod():
    APPEND_ONLY_TABLES = [
        "audit_trail",   # D6: never "update" this one
        "cpmp_tbm_feed_snapshots",  # tbm: ICDEV[TBM] EVM/funds as imported
        # "sec_log" mentioned only in a comment must not be read as an entry
        "extra_t",
        "parent_only",
    ]
    return APPEND_ONLY_TABLES
'''

SET_HOOK = 'APPEND_ONLY_TABLES = {"parent_only", "audit_trail", "sec_log"}\n'


def test_list_form_with_brackets_and_quotes_in_comments(schema):
    child = cag._adapt_pre_tool_use_for_child(LIST_HOOK, {"capabilities": {"extra": True}})
    assert _tables(child) == ("List", ["audit_trail", "extra_t"])
    ns = {}
    exec(compile(child, "<child-hook>", "exec"), ns)  # nosec B102 -- test-local literal
    assert ns["is_mod"]() == ["audit_trail", "extra_t"]


def test_set_form_keeps_its_container(schema):
    child = cag._adapt_pre_tool_use_for_child(SET_HOOK, {"capabilities": {}})
    kind, tables = _tables(child)
    assert kind == "Set" and sorted(tables) == ["audit_trail", "sec_log"]


def test_a_disabled_capability_contributes_nothing(schema):
    child = cag._adapt_pre_tool_use_for_child(LIST_HOOK, {"capabilities": {"extra": False}})
    assert _tables(child)[1] == ["audit_trail"]


def test_a_hook_without_the_assignment_is_an_error(schema):
    with pytest.raises(ValueError, match="APPEND_ONLY_TABLES"):
        cag._adapt_pre_tool_use_for_child("x = 1\n", {"capabilities": {}})


def test_two_assignments_are_an_error(schema):
    with pytest.raises(ValueError, match="APPEND_ONLY_TABLES"):
        cag._adapt_pre_tool_use_for_child(SET_HOOK + SET_HOOK, {"capabilities": {}})


# ── offsets are UTF-8 bytes, not characters (review of #2689) ──────────────

def test_non_ascii_before_the_opener_or_closer_keeps_the_surrounding_code(schema):
    """ast's col_offset / end_col_offset count UTF-8 BYTES. Slicing a str line with
    them cut the wrong number of characters once anything non-ASCII sat before
    ``[`` or ``]`` on that line, corrupting the code around the literal."""
    hook = (
        'ÉTAT = APPEND_ONLY_TABLES = [\n'
        '    "audit_trail", "zoë_log"]  # fin — tables\n'
        'after = 1\n'
    )
    child = cag._adapt_pre_tool_use_for_child(hook, {"capabilities": {}})
    assert child.startswith('ÉTAT = APPEND_ONLY_TABLES = [\n')
    assert ']  # fin — tables\nafter = 1\n' in child
    assert _tables(child) == ("List", ["audit_trail"])


def test_a_form_feed_above_the_list_does_not_shift_the_line_numbers(schema):
    """``str.splitlines`` also breaks on form feed and U+2028; ast's line numbers
    count only \\n, \\r\\n and \\r, so the literal was spliced over the wrong lines."""
    hook = 'x = 1  # page\x0cbreak\nAPPEND_ONLY_TABLES = [\n    "audit_trail",\n    "gone"]\nafter = 1\n'
    child = cag._adapt_pre_tool_use_for_child(hook, {"capabilities": {}})
    assert child.startswith('x = 1  # page\x0cbreak\nAPPEND_ONLY_TABLES = [\n')
    assert child.endswith(']\nafter = 1\n')
    assert _tables(child) == ("List", ["audit_trail"])
