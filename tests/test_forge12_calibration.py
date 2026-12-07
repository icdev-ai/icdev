# CUI // SP-CTI
"""FORGE-12 counts real, unjustified raw SQLite connections -- and a default child passes (R30c).

A default generated child failed FORGE-12 with 46 "offending" files. Measured:
- 3 of the 5 files it named were FALSE POSITIVES: a text grep matched
  ``sqlite3.connect(`` in docstrings and comments (``coherence_checker.py``,
  ``forge_validator.py``, ``compat/db_utils.py``);
- most of the rest are the DB layer itself (``tools/db/**``: ``storage.py``, init,
  migrations, seeds, backup), where a raw connection is the point;
- the remaining 13 are justified (an explicit ``db_path`` test-isolation seam, a
  SQLite status probe, dedicated local cache databases), now marked on the call line
  with the repo's ``# sqlite3-ok: <reason>`` convention.

FORGE-12 is now an AST scan that exempts the DB layer and honours the markers.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from tools.builder import forge_validator as fv

ROOT = Path(__file__).resolve().parents[1]


def _hits(src):
    return fv._unjustified_sqlite_connects(textwrap.dedent(src))


def test_a_real_call_counts():
    assert _hits("import sqlite3\nc = sqlite3.connect('x.db')\n") == [2]


def test_an_aliased_import_counts():
    assert _hits("import sqlite3 as _s\nc = _s.connect('x.db')\n") == [2]


def test_docstrings_and_comments_do_not():
    assert _hits('''
        """Never call sqlite3.connect() here."""
        # sqlite3.connect( is banned
        x = "sqlite3.connect(path)"
    ''') == []


@pytest.mark.parametrize("marker", ["# sqlite3-ok: local cache", "# pg-ok: local buffer"])
def test_a_justified_call_line_does_not(marker):
    assert _hits(f"import sqlite3\nc = sqlite3.connect('x.db')  {marker}\n") == []


def test_another_module_connect_is_not_sqlite():
    assert _hits("import socket\ns = socket.connect(('h', 1))\n") == []


def _child_with(tmp_path, rel, text):
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    (fail,) = [c.to_dict() for c in fv._check_db_patterns(tmp_path) if c.to_dict()["check_id"] == "FORGE-12"]
    return fail["status"]


def test_the_db_layer_is_exempt(tmp_path):
    assert _child_with(tmp_path, "tools/db/storage.py", "import sqlite3\nsqlite3.connect('x')\n") == "pass"


def test_a_runtime_tool_still_fails(tmp_path):
    assert _child_with(tmp_path, "tools/x/thing.py", "import sqlite3\nsqlite3.connect('x')\n") == "fail"


@pytest.fixture(scope="module")
def default_child(tmp_path_factory):
    """What a DEFAULT generated child receives: step 2 with generate_blueprint's manifest."""
    from tools.builder import child_app_generator as cag
    from tools.builder.app_blueprint import generate_blueprint
    bp = generate_blueprint({}, {}, "probe-app")
    root = tmp_path_factory.mktemp("child") / "probe-app"
    root.mkdir()
    cag.step_02_copy_and_adapt_tools(root, bp, cag.BASE_DIR)
    return root


def test_a_default_child_passes_forge12(default_child):
    (c,) = [c.to_dict() for c in fv._check_db_patterns(default_child) if c.to_dict()["check_id"] == "FORGE-12"]
    assert c["status"] == "pass", c["actual"]
