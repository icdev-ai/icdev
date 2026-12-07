# CUI // SP-CTI
"""Production code never UPDATEs or DELETEs these audit logs (R37, append-only (c)).

The append-only survey found real audit logs mutated by production code:
- ``DELETE FROM aac_audit_log`` / ``aiify_audit_log``: "delete all scans" wiped the
  audit log with them;
- ``UPDATE remediation_audit_log SET report_json ... WHERE id = (SELECT MAX(id) ...)``:
  a run's report rewrote the newest row (not necessarily its own), inside
  ``except: pass``.
The two other hits were not mutations: string literals listing dangerous statements
(``tools/genesis/reflexes/kanban.py``, the aiify append-only pillar).
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TABLES = ("aac_audit_log", "aiify_audit_log", "remediation_audit_log", "audit")


def _sql_strings(path):
    """SQL passed to a call (``.execute("…")`` and friends) -- not string data in lists."""
    tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in ("execute", "executemany", "executescript"):
            for arg in node.args[:1]:
                for c in ast.walk(arg):
                    if isinstance(c, ast.Constant) and isinstance(c.value, str):
                        yield node.lineno, c.value


@pytest.fixture(scope="module")
def production_sql():
    """Every (file:line, sql) passed to execute() in production tools/, parsed once."""
    out = []
    for p in sorted((ROOT / "tools").rglob("*.py")):
        rel = p.relative_to(ROOT).as_posix()
        if "__pycache__" in rel or "/migrations/" in rel or "/tests/" in rel or p.name.startswith("test_"):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if "UPDATE" not in text.upper() and "DELETE" not in text.upper():
            continue
        try:
            out += [(f"{rel}:{ln}", sql) for ln, sql in _sql_strings(p)]
        except SyntaxError:
            continue
    return out


@pytest.mark.parametrize("table", TABLES)
def test_no_production_code_mutates_the_audit_log(production_sql, table):
    pat = re.compile(rf"\b(UPDATE\s+{table}\b|DELETE\s+FROM\s+{table}\b)", re.I)
    assert [where for where, sql in production_sql if pat.search(sql)] == []


def test_the_remediation_report_is_appended():
    src = (ROOT / "tools/testing/production_remediate.py").read_text(encoding="utf-8")
    assert "__run_report__" in src and "UPDATE remediation_audit_log" not in src
