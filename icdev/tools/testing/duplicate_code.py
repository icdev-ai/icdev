#!/usr/bin/env python3
# [TEMPLATE: CUI // SP-CTI]
"""Duplicate-code WARNING for changed files (/feature step 11b, T1-03 follow-up).

For each changed Python file, every function or method of at least
``--min-statements`` statements whose body is structurally identical to another
function under ``tools/`` is reported, with where the other copy lives. "Identical"
means the same AST once the docstring and positions are dropped; names of the
functions themselves do not matter, everything inside the body does.

It is a warning, by the owner's decision: exit 0 whatever it finds. Exit 2 means it
could not run (a changed file that does not exist or does not parse) -- a check that
did not run must not read as "no duplicates".

``icdev/tools/`` is the byte-identical packaged twin of ``tools/`` and is not indexed;
every function would otherwise duplicate its own mirror.

Usage:
    python tools/testing/duplicate_code.py --files tools/a.py,tools/b.py [--json]
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

# Run by path (step 11b), sys.path[0] is this file's directory, never the import
# root: <repo> for tools/, <repo>/icdev for the packaged icdev/tools/ copy.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from icdev.core.paths import repo_root  # noqa: E402

ROOT = repo_root(__file__)
MIN_STATEMENTS = 6
INDEXED = ("tools",)
SKIP_PARTS = {"__pycache__", "tests", "migrations"}  # migrations: frozen, self-contained by design

Key = Tuple[str, int]  # (repo-relative file, line)

#: A file the AST cannot hold (a 200k-term expression raises RecursionError).
PARSE_ERRORS = (OSError, SyntaxError, ValueError, UnicodeDecodeError, RecursionError)
#: The packaged twin of tools/: a PR changing tools/X changes its twin too, and
#: "import it instead" would tell it to break mirror parity.
TWIN_PREFIX = "icdev" + "/"


def _functions(tree: ast.AST) -> Iterable[Tuple[str, ast.AST]]:
    """``(qualified name, node)`` for every function and method."""
    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{child.name}"
                yield name, child
                yield from walk(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                yield from walk(child, f"{prefix}{child.name}.")
            else:
                yield from walk(child, prefix)
    yield from walk(tree, "")


def _fingerprint(func: ast.AST, min_statements: int) -> Optional[str]:
    body = list(func.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    statements = sum(isinstance(n, ast.stmt) for stmt in body for n in ast.walk(stmt))
    if statements < min_statements:
        return None
    dumped = "\n".join(ast.dump(stmt, include_attributes=False) for stmt in body)
    return hashlib.sha256(dumped.encode("utf-8")).hexdigest()


def _fingerprints(path: Path, rel: str, min_statements: int) -> List[Tuple[str, str, int, str]]:
    """``(hash, rel, line, name)``; raises OSError/SyntaxError/ValueError."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
    out = []
    for name, func in _functions(tree):
        fp = _fingerprint(func, min_statements)
        if fp:
            out.append((fp, rel, func.lineno, name))
    return out


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def build_index(root: Path, min_statements: int = MIN_STATEMENTS) -> Dict[str, List[Tuple[str, int, str]]]:
    """``{hash: [(rel, line, name), ...]}`` over ``tools/``. A file that does not
    parse is not indexed: it holds nothing a changed file could have copied."""
    index: Dict[str, List[Tuple[str, int, str]]] = {}
    for top in INDEXED:
        for path in sorted((root / top).rglob("*.py")):
            if SKIP_PARTS & set(path.relative_to(root).parts):
                continue
            try:
                rows = _fingerprints(path, _rel(path, root), min_statements)
            except PARSE_ERRORS:
                continue  # unparseable legacy file: indexed as holding no functions
            for fp, rel, line, name in rows:
                index.setdefault(fp, []).append((rel, line, name))
    return index


def skip_reason(path: Path, root: Path) -> Optional[str]:
    """Why a changed file is not checked: deleted in the change, or the packaged twin."""
    if _rel(path, root).startswith(TWIN_PREFIX):
        return "packaged twin"
    if not path.exists():
        return "missing"
    return None


def find_duplicates(files: List[Path], root: Path = ROOT, min_statements: int = MIN_STATEMENTS,
                    index: Optional[dict] = None) -> List[dict]:
    """One row per changed-file function that has a copy elsewhere. A file with a
    ``skip_reason`` is not checked. Raises one of PARSE_ERRORS when a changed file
    cannot be read or parsed."""
    index = build_index(root, min_statements) if index is None else index
    found = []
    for path in files:
        if skip_reason(path, root):
            continue
        rel = _rel(path, root)
        for fp, _, line, name in _fingerprints(path, rel, min_statements):
            others = [o for o in index.get(fp, []) if o[:2] != (rel, line)]
            if others:
                o_rel, o_line, o_name = sorted(others)[0]
                found.append({"file": rel, "line": line, "function": name,
                              "duplicate_of": {"file": o_rel, "line": o_line, "function": o_name},
                              "other_copies": len(others) - 1})
    return found


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Warn on functions copied from elsewhere in tools/")
    parser.add_argument("--files", required=True, help="comma-separated changed .py files")
    parser.add_argument("--root", default=str(ROOT), help="repository root (default: this checkout)")
    parser.add_argument("--min-statements", type=int, default=MIN_STATEMENTS)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root)
    files = [root / f.strip() for f in args.files.split(",") if f.strip().endswith(".py")]
    skipped = {_rel(f, root): why for f in files if (why := skip_reason(f, root))}
    checked = [f for f in files if _rel(f, root) not in skipped]
    index = build_index(root, args.min_statements) if checked else {}
    found = []
    for path in checked:
        try:
            found += find_duplicates([path], root, args.min_statements, index=index)
        except PARSE_ERRORS as exc:
            print(f"duplicate-code: could not run - {_rel(path, root)}: {type(exc).__name__}: "
                  f"{str(exc)[:200]}", file=sys.stderr)
            return 2
    if args.json:
        print(json.dumps({"blocking": False, "files": len(files), "skipped": skipped,
                          "duplicates": found}, indent=2))
    for d in found:
        o = d["duplicate_of"]
        more = f" (+{d['other_copies']} more)" if d["other_copies"] else ""
        print(f"WARNING duplicate code: {d['file']}:{d['line']} {d['function']} is identical to "
              f"{o['file']}:{o['line']} {o['function']}{more} - import it instead", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
