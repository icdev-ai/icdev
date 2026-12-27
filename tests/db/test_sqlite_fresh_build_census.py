# CUI // SP-CTI
"""A fresh SQLite build fails only the migrations args/sqlite_fresh_build_census.txt names (svc-fu-12).

init_icdev_db.py + migrate.py --up --converge on an empty file is how a SQLite install (and the
test suite's own databases) gets its schema. On 2026-12-27 it ended with 60 migrations failing on
main, and nothing measured it, so the count could only drift. This builds one, reads the runner's
own structured result (``--json``), and holds the set of failures to the census BY NAME: a new
failure is refused, and a listed migration that now succeeds must leave the list. ~12 s.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CENSUS = REPO_ROOT / "args" / "sqlite_fresh_build_census.txt"


def _census() -> set[str]:
    names = set()
    for line in CENSUS.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            names.add(line)
    return names


def _fresh_build_failures(db: Path) -> set[str]:
    env = {k: v for k, v in os.environ.items() if k != "ICDEV_DATABASE_URL"}
    env["ICDEV_STORAGE_BACKEND"] = "sqlite"
    for argv in (["tools/db/init_icdev_db.py", "--db-path", str(db)],
                 ["tools/db/migrate.py", "--db-path", str(db), "--up", "--converge", "--json"]):
        out = subprocess.run([sys.executable, *argv], cwd=REPO_ROOT, env=env, capture_output=True,
                             text=True, timeout=600)
    # migrations print progress lines first; the runner's JSON is the last object on stdout
    text = out.stdout
    start = 0 if text.startswith("{") else text.rfind("\n{") + 1
    result = json.loads(text[start:])
    (conv,) = result.values()
    return {f"{f['version']}_{f['name']}" for f in conv["remaining_failures"]}


def test_a_fresh_sqlite_build_fails_only_what_the_census_names(tmp_path):
    failures = _fresh_build_failures(tmp_path / "fresh.db")
    census = _census()
    new = sorted(failures - census)
    fixed = sorted(census - failures)
    assert not new, f"migrations newly failing on a fresh SQLite build -- fix them, do not list them: {new}"
    assert not fixed, f"these now succeed on a fresh SQLite build -- remove them from {CENSUS.name}: {fixed}"
