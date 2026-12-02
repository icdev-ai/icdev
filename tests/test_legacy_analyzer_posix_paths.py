"""legacy_analyzer stores a source file's path in ONE spelling on every host (qa-fail-8df922ecef1ea7dc).

``str(fpath.relative_to(source_path))`` renders ``shop\\web.py`` on Windows and ``shop/web.py`` on Linux. That path
becomes ``legacy_components.file_path`` and, from there, a feature's ``<file>:<line>`` evidence -- so the
modernisation page showed ``shop\\web.py:12`` on a Windows host while CI (Linux) was green. The path is DATA, not a
filesystem handle, so it is always written ``.as_posix()``.

This is a source check rather than a behavioural one on purpose: a behavioural test run on the Linux CI host passes
whichever spelling the code uses, so it could never go RED there.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
COPIES = ["tools/modernization/legacy_analyzer.py", "icdev/tools/modernization/legacy_analyzer.py"]


def _relative_to_calls(tree: ast.AST):
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "relative_to":
            yield node, parents.get(node)


@pytest.mark.parametrize("rel", COPIES)
def test_every_relative_path_is_rendered_posix(rel):
    src = ROOT / rel
    tree = ast.parse(src.read_text(encoding="utf-8"))
    calls = list(_relative_to_calls(tree))
    assert calls, f"{rel}: no relative_to() call found -- the check is looking at the wrong thing"
    bad = []
    for call, parent in calls:
        posix = isinstance(parent, ast.Attribute) and parent.attr == "as_posix"
        if not posix:
            bad.append(call.lineno)
    assert not bad, f"{rel}: relative_to() not rendered .as_posix() at lines {bad}"
