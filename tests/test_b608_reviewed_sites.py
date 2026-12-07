# CUI // SP-CTI
"""The B608 sites the bandit new-findings survey found are reviewed, each with its reason.

Item 7 (bandit_new_findings, report-only) fired on 4 of the last 100 merges, every
finding B608. Each site in these files was read: the SQL interpolates only a
module-constant table/column name, a WHERE built from literal clauses, or a
placeholder list, and binds every value. Bandit reports the line where the SQL
STRING begins, so the marker goes there -- and so does this check, which walks the
AST for every dynamically built SQL string (f-string or ``+``) in these files.

server_migration.get_cloud_instances_advanced is deliberately NOT marked: its
``filters`` keys are spliced in as column names. No caller passes filters today,
so it is latent rather than live, and it gets a real fix, not a nosec.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MARK = re.compile(r"#\s*nosec\s+B608\s*(-|—|--)\s*\S.{10,}$")
SQL = re.compile(r"^\s*(SELECT|INSERT|UPDATE|DELETE)\b", re.I)

FILES = [
    "tools/compliance/aibom_bundle.py", "tools/data_canvas/discovery_bundle.py", "tools/finops/focus_bundle.py",
    "tools/govcon/tbm_feed_import.py", "tools/idp/cop_tracks.py", "tools/workflow_hitl/declared.py",
    "tools/migration_canvas/govlift/audit_engine.py", "tools/migration_canvas/govlift/marketplace.py",
    "tools/migration_canvas/govlift/migration_executor.py", "tools/migration_canvas/govlift/performance_benchmark.py",
    "tools/migration_canvas/govlift/runbook_engine.py", "tools/migration_canvas/govlift/stig_checker.py",
    "tools/migration_canvas/govlift/workload_scanner.py", "tools/migration_canvas/server_migration.py",
    "tools/modernization/value_case.py",
]
#: (file, function) whose dynamic SQL must stay UNMARKED until it is fixed.
NOT_WAVED = {("tools/migration_canvas/server_migration.py", "get_cloud_instances_advanced")}


def _leading_text(node) -> str:
    """The literal text a string expression starts with ('' when it starts with a value)."""
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        node = node.left
    if isinstance(node, ast.JoinedStr):
        node = node.values[0] if node.values else None
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _is_dynamic(node) -> bool:
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    return isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)


def _sites(path: str):
    """(line, function) of each outermost dynamically built SQL string."""
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    out, inner = [], set()
    for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        for node in ast.walk(fn):
            if id(node) in inner or not _is_dynamic(node) or not SQL.match(_leading_text(node)):
                continue
            inner.update(id(n) for n in ast.walk(node) if n is not node)
            out.append((node.lineno, fn.name))
    return sorted(set(out))


@pytest.mark.parametrize("path", FILES)
def test_every_dynamic_sql_string_is_reviewed(path):
    lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
    sites = _sites(path)
    assert sites, f"{path}: no dynamic SQL found -- the walker or the file changed"
    unmarked = [f"{path}:{n} ({fn}) {lines[n - 1].strip()}" for n, fn in sites
                if (path, fn) not in NOT_WAVED and not MARK.search(lines[n - 1])]
    assert not unmarked, "dynamic SQL without '# nosec B608 - <reason>':\n" + "\n".join(unmarked)


def test_the_filter_splice_is_not_waved_through():
    path = "tools/migration_canvas/server_migration.py"
    lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
    held = [n for n, fn in _sites(path) if (path, fn) in NOT_WAVED]
    assert held and all("nosec" not in lines[n - 1] for n in held)
