# CUI // SP-CTI
"""A generated child carries a storage layer, and its database is its OWN (R30g).

Measured on a default child (R30e follow-up): 28 of the 97 inherited hooks /
security / agent modules failed on ``import tools.db`` -- the child had no storage
layer. ``tools/db`` is 11M of migrations, so only ``storage.py`` and its import
closure ship (``TRUST_REFRESH_FILES``). But storage.py reads ICDEV_DATABASE_URL /
ICDEV_PG_* / ICDEV_DB_PATH from the process environment and defaults to
PostgreSQL: a child started from a shell carrying the parent's environment would
have opened the PARENT's live database. In a child (marked by
``.icdev-child.json``), the database settings come from the child's own ``.env``
only, defaulting to SQLite inside the child.

Also pinned: every module inherited into a child imports there, except an
enumerated, reasoned allowlist that may only shrink.
"""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys

import pytest

cag = importlib.import_module("tools.builder.child_app_generator")
ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]

#: Inherited modules that do not import in a child, each with why. SHRINK-ONLY: a
#: module that starts importing must leave (stale entries fail), and a new failure
#: fails until it is fixed or reasoned here in review.
CHILD_IMPORT_ALLOWLIST = {
    "tools.observability.sigma_generator":
        "renders Sigma rules for the Observability Design Canvas (tools/observability_canvas), "
        "which is a parent canvas a child does not carry",
    "tools.workflow.pipeline_grader":
        "grades a build through tools.llm.agent_loop, which a child with an EMPTY manifest "
        "(this fixture) does not carry; a default child carries it and imports it (R30j pin below)",
    "tools.quality.hitl_delta":
        "resolves approvals through tools.agent_runtime.approval_gate, the parent's agent-runtime "
        "subsystem (its paths call tools.airgap and the runtime config)",
}

#: What a parent operator's shell plausibly exports -- none of it may reach a child.
PARENT_ENV = {
    "ICDEV_STORAGE_BACKEND": "postgresql",
    "ICDEV_DATABASE_URL": "postgresql://icdev:secret@parent-db:5432/icdev",
    "ICDEV_PG_HOST": "parent-db",
    "ICDEV_DB_PATH": "/srv/parent/data/icdev.db",
    "NC_DATABASE_URL": "postgresql://icdev:secret@parent-db:5432/ndc",
    "AIIFY_DB_PATH": "/srv/parent/data/aiify_canvas.db",
}


@pytest.fixture(scope="module")
def child(tmp_path_factory):
    root = tmp_path_factory.mktemp("child") / "probe-app"
    root.mkdir()
    bp = {"app_name": "probe-app", "file_manifest": []}
    cag.step_01_create_directory_tree(root, bp)
    cag.step_02_copy_and_adapt_tools(root, bp, cag.BASE_DIR)
    cag.step_09c_claude_code_config(root, bp, cag.BASE_DIR)
    return root


def _run_in(child, code, extra_env=None):
    # The PARENT stays importable, as in CI (PYTHONPATH=<workspace>) or with ICDEV
    # installed: the child's own tools/ must still be the one imported (round 19).
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICDEV_", "PYTHONPATH"))}
    env["PYTHONPATH"] = str(ROOT)
    env.update(extra_env or {})
    p = subprocess.run([sys.executable, "-c", code], cwd=child, env=env, capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr[-800:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_the_child_is_marked_and_its_env_names_its_own_database(child):
    assert (child / cag.CHILD_MARKER).is_file()
    env = (child / ".env").read_text(encoding="utf-8")
    assert "ICDEV_STORAGE_BACKEND=sqlite" in env and "ICDEV_DB_PATH=data/probe-app.db" in env


def test_a_childs_storage_resolves_inside_the_child_never_the_parent(child):
    code = (
        "import json, os\n"
        "from tools.db import storage as s\n"
        "conn = s.get_connection()\n"
        "path = conn.execute('PRAGMA database_list').fetchall()[0][2]\n"
        "conn.close()\n"
        "print(json.dumps({'backend': s.get_backend(), 'db_path': s.DB_PATH, 'opened': path,\n"
        "  'leaked': sorted(k for k in os.environ if k in %r)}))\n" % (sorted(PARENT_ENV),)
    )
    out = _run_in(child, code, PARENT_ENV)
    assert out["backend"] == "sqlite"
    inside = str(child.resolve())
    assert out["db_path"].startswith(inside) and out["db_path"].endswith("probe-app.db")
    assert out["opened"].startswith(inside)
    # Settings the child's .env names are the child's own (rewritten); the rest are gone.
    assert out["leaked"] == ["ICDEV_DB_PATH", "ICDEV_STORAGE_BACKEND"]


def test_a_child_may_choose_postgres_only_in_its_own_env(tmp_path):
    from tools.db import storage
    (tmp_path / storage.CHILD_MARKER).write_text("{}", encoding="utf-8")
    (tmp_path / ".env").write_text("ICDEV_STORAGE_BACKEND=postgresql\n"
                                   "ICDEV_DATABASE_URL=postgresql://child@child-db/app\n", encoding="utf-8")
    environ = dict(PARENT_ENV)
    storage._isolate_child_database(tmp_path, environ)
    assert environ["ICDEV_DATABASE_URL"] == "postgresql://child@child-db/app"
    assert "ICDEV_PG_HOST" not in environ and "NC_DATABASE_URL" not in environ
    assert environ["ICDEV_DB_PATH"] == str((tmp_path / "data/icdev.db").resolve())


def test_outside_a_child_nothing_is_touched(tmp_path):
    from tools.db import storage
    environ = dict(PARENT_ENV)
    assert storage._isolate_child_database(tmp_path, environ) is None
    assert environ == PARENT_ENV


def _inherited_modules(child):
    mods = set()
    rels = list(cag.TRUST_REFRESH_DIRS) + [f for f in cag.TRUST_REFRESH_FILES if f.endswith(".py")]
    for rel in rels:
        target = child / rel
        files = [target] if target.is_file() else sorted(target.rglob("*.py")) if target.is_dir() else []
        for f in files:
            if "__pycache__" in f.parts or f.name == "__init__.py":
                continue
            mods.add(".".join(f.relative_to(child).with_suffix("").parts))
    return sorted(mods)


#: Run first in the child's import check: ``icdev.tools`` -- the PARENT's package -- is
#: refused, whether or not an ICDEV happens to be installed where the test runs. Round
#: 21: CI's installed icdev made tools.workflow.pipeline_grader importable there and
#: not here, so the pin's verdict depended on the machine. A child must not need the
#: parent's package; icdev.core (a separate distribution) is unaffected.
_NO_PARENT_PACKAGE = (
    "import sys, importlib.abc\n"
    "class _NoParent(importlib.abc.MetaPathFinder):\n"
    "    def find_spec(self, name, path=None, target=None):\n"
    "        if name == 'icdev.tools' or name.startswith('icdev.tools.'):\n"
    "            raise ModuleNotFoundError(f'{name}: the parent package is not available to a child')\n"
    "        return None\n"
    "sys.meta_path.insert(0, _NoParent())\n"
)


def test_every_inherited_module_imports_in_the_child_or_is_reasoned(child):
    mods = _inherited_modules(child)
    assert len(mods) > 100
    code = (_NO_PARENT_PACKAGE
            + "import importlib, json, sys\nbad = {}\nfor m in sys.argv[1:]:\n"
            "    try:\n        importlib.import_module(m)\n"
            "    except BaseException as e:\n        bad[m] = f'{type(e).__name__}: {e}'[:200]\n"
            "print(json.dumps(bad))")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICDEV_", "PYTHONPATH"))}
    p = subprocess.run([sys.executable, "-c", code, *mods], cwd=child, env=env, capture_output=True,
                       text=True, timeout=600)
    bad = json.loads(p.stdout.strip().splitlines()[-1])
    unexplained = {m: why for m, why in bad.items() if m not in CHILD_IMPORT_ALLOWLIST}
    assert not unexplained, f"inherited modules that do not import in a child: {unexplained}"
    stale = sorted(set(CHILD_IMPORT_ALLOWLIST) - set(bad))
    assert not stale, f"these import now -- remove them from CHILD_IMPORT_ALLOWLIST: {stale}"


def test_every_allowlist_entry_has_a_reason():
    assert all(len(why.strip()) > 20 for why in CHILD_IMPORT_ALLOWLIST.values())


def test_the_resume_inbox_degrades_without_airgap(child):
    out = _run_in(child, "import json\nfrom tools.hooks import resume_inbox as r\n"
                         "d = r.deliver('task-x')\nprint(json.dumps({'error': d.error, 'text': d.text}))")
    assert "tools.airgap" in out["error"] and not out["text"]


def test_refreshing_an_older_child_ships_the_marker_with_the_storage_layer(tmp_path):
    """An older child refreshed into a storage layer must get the marker too, or that
    storage layer would read the PARENT's database settings."""
    old = tmp_path / "old-app"
    old.mkdir()
    dry = cag.refresh_trust_modules(old, dry_run=True)
    assert cag.CHILD_MARKER in dry["added"] and "tools/db/storage.py" in dry["added"]
    assert not (old / cag.CHILD_MARKER).exists()  # a dry run writes nothing
    cag.refresh_trust_modules(old, dry_run=False)
    assert (old / cag.CHILD_MARKER).is_file() and (old / "tools/db/storage.py").is_file()


# ── review round 19: a parent root can never be made, or read as, a child ───

def _fake_parent(tmp_path):
    """A directory shaped like an ICDEV parent: it holds the child generator, which
    GENERATION_TOOLS keeps out of every child."""
    root = tmp_path / "parent"
    (root / "tools" / "builder").mkdir(parents=True)
    (root / "tools" / "builder" / "child_app_generator.py").write_text("# the generator\n", encoding="utf-8")
    return root


def test_refresh_refuses_a_parent_root_and_writes_nothing(tmp_path):
    parent = _fake_parent(tmp_path)
    for kwargs in ({}, {"icdev_root": parent}):
        out = cag.refresh_trust_modules(parent, dry_run=False, **kwargs)
        assert out["status"] == "error" and "parent" in out["error"]
    assert not (parent / cag.CHILD_MARKER).exists()
    assert not (parent / "tools" / "db").exists()


def test_generate_refuses_a_parent_root_before_any_step(tmp_path):
    parent = _fake_parent(tmp_path)
    out = cag.generate_child_app({"app_name": "parent", "file_manifest": []}, str(parent.parent), "parent",
                                 icdev_root=parent)
    assert out["status"] == "failed" and "parent" in " ".join(out["errors"])
    assert out["steps"] == {} and not (parent / cag.CHILD_MARKER).exists()


def test_storage_ignores_a_marker_planted_at_a_parent_root(tmp_path):
    from tools.db import storage
    parent = _fake_parent(tmp_path)
    (parent / storage.CHILD_MARKER).write_text("{}", encoding="utf-8")
    environ = dict(PARENT_ENV)
    assert storage._isolate_child_database(parent, environ) is None
    assert environ == PARENT_ENV  # the parent's PostgreSQL settings are NOT dropped


# ── review round 19: the child's tools/ is a regular package ───────────────

def test_the_child_has_its_own_regular_tools_package(child):
    init = child / "tools" / "__init__.py"
    assert init.is_file() and "REGULAR package" in init.read_text(encoding="utf-8")
    assert "_alias_tools_namespace" not in init.read_text(encoding="utf-8")  # never the parent's shim
    for sub in ("db", "hooks", "security", "logging"):
        assert (child / "tools" / sub / "__init__.py").is_file(), sub


def test_with_the_parent_importable_the_child_imports_its_own_storage(child):
    out = _run_in(child, "import json\nfrom tools.db import storage as s\n"
                         "print(json.dumps({'file': s.__file__}))", PARENT_ENV)
    assert out["file"].startswith(str(child.resolve())), out


def test_refresh_backfills_the_package_inits_of_an_older_child(tmp_path):
    old = tmp_path / "old-app"
    (old / "tools" / "x").mkdir(parents=True)
    (old / "tools" / "x" / "mod.py").write_text("X = 1\n", encoding="utf-8")
    dry = cag.refresh_trust_modules(old, dry_run=True)
    assert "tools/__init__.py" in dry["added"] and not (old / "tools" / "__init__.py").exists()
    cag.refresh_trust_modules(old, dry_run=False)
    assert (old / "tools" / "__init__.py").is_file() and (old / "tools" / "x" / "__init__.py").is_file()


def test_no_package_init_in_a_child_redirects_to_the_parent(child):
    """The parent's tools/db/__init__.py resolves submodules through icdev.tools.db
    (PEP 562 __getattr__); shipped to a child, `from tools.db import storage` returned
    the PARENT's storage even with the child's own tools/ package in place."""
    bad = [str(p.relative_to(child)) for p in (child / "tools").rglob("__init__.py")
           if "icdev.tools" in (t := p.read_text(encoding="utf-8")) or "def __getattr__" in t]
    assert not bad, bad


# ── review round 20: the DEFAULT blueprint, not an empty manifest ──────────

@pytest.fixture(scope="module")
def default_child(tmp_path_factory):
    """A child from generate_blueprint's default manifest -- which copies the parent's
    whole tools/db, its redirecting __init__.py included."""
    from tools.builder.app_blueprint import generate_blueprint

    root = tmp_path_factory.mktemp("default") / "probe-app"
    root.mkdir()
    bp = generate_blueprint({}, {}, "probe-app")
    cag.step_01_create_directory_tree(root, bp)
    cag.step_02_copy_and_adapt_tools(root, bp, cag.BASE_DIR)
    return root


def test_a_default_child_imports_its_own_storage_with_the_parent_importable(default_child):
    out = _run_in(default_child, "import json\nfrom tools.db import storage as s\n"
                                 "print(json.dumps({'file': s.__file__}))", PARENT_ENV)
    assert out["file"].startswith(str(default_child.resolve())), out


def test_no_init_in_a_default_child_redirects_to_the_parent(default_child):
    bad = [str(p.relative_to(default_child)) for p in (default_child / "tools").rglob("__init__.py")
           if cag._redirects_to_parent(p.read_text(encoding="utf-8", errors="replace"))]
    assert not bad, bad


def test_refresh_replaces_a_redirecting_init_in_an_older_child(tmp_path):
    old = tmp_path / "old-app"
    (old / "tools" / "db").mkdir(parents=True)
    (old / "tools" / "db" / "storage.py").write_text("X = 1\n", encoding="utf-8")
    shim = (ROOT / "tools" / "db" / "__init__.py").read_text(encoding="utf-8")
    (old / "tools" / "db" / "__init__.py").write_text(shim, encoding="utf-8")
    (old / "tools" / "reexp").mkdir()
    (old / "tools" / "reexp" / "registry.py").write_text("Y = 2\n", encoding="utf-8")
    (old / "tools" / "reexp" / "__init__.py").write_text(
        '"""Mentions icdev.tools in a docstring only."""\nfrom icdev.tools.reexp.registry import Y  # noqa\n',
        encoding="utf-8")
    dry = cag.refresh_trust_modules(old, dry_run=True)
    assert "tools/db/__init__.py" in dry["added"]
    cag.refresh_trust_modules(old, dry_run=False)
    assert (old / "tools" / "db" / "__init__.py").read_text(encoding="utf-8") == ""
    reexp = (old / "tools" / "reexp" / "__init__.py").read_text(encoding="utf-8")
    assert "from tools.reexp.registry import Y" in reexp and not cag._redirects_to_parent(reexp)


def test_a_docstring_mention_is_not_a_redirect():
    assert not cag._redirects_to_parent('"""See icdev.tools.llm.agent_loop."""\nfrom tools.x import y\n')
    assert cag._redirects_to_parent("from icdev.tools.x import y\n")


def test_the_child_import_check_refuses_the_parent_package_deterministically(child):
    """Whatever is installed, the check sees icdev.tools as unavailable in a child."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICDEV_", "PYTHONPATH"))}
    env["PYTHONPATH"] = str(ROOT)  # even with the parent importable
    code = _NO_PARENT_PACKAGE + "import importlib\ntry:\n    importlib.import_module('icdev.tools.db.storage')\n    print('IMPORTED')\nexcept ModuleNotFoundError:\n    print('REFUSED')\n"
    p = subprocess.run([sys.executable, "-c", code], cwd=child, env=env, capture_output=True, text=True, timeout=120)
    assert p.stdout.strip().splitlines()[-1] == "REFUSED", p.stderr[-300:]


# ── R30i: inherited code never imports the parent's package ────────────────

def _parent_imports(root):
    import ast
    hits = []
    for f in sorted(root.rglob("*.py")):
        if "__pycache__" in f.parts:
            continue
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            mods = ([n.module] if isinstance(n, ast.ImportFrom) else
                    [a.name for a in n.names] if isinstance(n, ast.Import) else [])
            hits += [f"{f.relative_to(root)}:{n.lineno} {m}" for m in mods if (m or "").startswith("icdev.tools")]
    return hits


def test_no_inherited_module_in_a_default_child_imports_the_parent_package(default_child):
    """Any level: module, try/if, or inside a function (migration 271's is_pg was)."""
    assert _parent_imports(default_child) == []


def test_refresh_rewrites_parent_imports_in_an_older_child(tmp_path):
    old = tmp_path / "old-app"
    (old / "tools" / "x").mkdir(parents=True)
    (old / "tools" / "x" / "m.py").write_text(
        '"""Mentions icdev.tools.db in prose."""\n'
        "from icdev.tools.db.storage import get_connection\n"
        "def f():\n    import icdev.tools.audit.chain as c\n    from icdev.tools import x\n    return c\n",
        encoding="utf-8")
    dry = cag.refresh_trust_modules(old, dry_run=True)
    assert "tools/x/m.py" in dry["updated"]
    cag.refresh_trust_modules(old, dry_run=False)
    text = (old / "tools/x/m.py").read_text(encoding="utf-8")
    assert _parent_imports(old) == []
    assert "from tools.db.storage import get_connection" in text and "import tools.audit.chain as c" in text
    assert "Mentions icdev.tools.db in prose" in text  # a docstring is not an import


# ── R30j: the app-name substitution spares package paths; the rewrite is token-based ──

def test_a_default_child_names_no_package_after_the_app(default_child):
    """`icdev.core` / `icdev.tools` renamed to `<app>.core` / `<app>.tools` named a package
    that does not exist (31 files, the LLM router among them)."""
    import re as _re
    pat = _re.compile(r"\bprobe_app\.(?:core|tools|data)\b")
    bad = sorted(str(f.relative_to(default_child)) for f in default_child.rglob("*.py")
                 if "__pycache__" not in f.parts and pat.search(f.read_text(encoding="utf-8", errors="replace")))
    assert bad == []


def test_the_app_name_substitution_keeps_package_paths():
    out = cag._apply_adaptations(
        "from icdev.core.paths import x\nimport icdev.tools.y\nfrom icdev import tools\n"
        "# the icdev platform\nNAME = 'icdev'\n",
        ["app_name_replace"], {"app_name": "probe-app"})
    assert "from icdev.core.paths import x" in out and "import icdev.tools.y" in out
    assert "from icdev import tools" in out
    assert "# the probe_app platform" in out and "NAME = 'probe_app'" in out


def test_the_rewrite_covers_every_import_shape():
    src = (
        "import os, icdev.tools.a.b\n"
        "import sys; from icdev.tools.c import d\n"
        "from icdev.tools.e import \\\n    f\n"
        "from icdev.tools.g import (\n    h,\n)\n"
        "import icdev.tools.i.j\n"
        "icdev.tools.i.j.run()\n"
        "s = 'icdev.tools.k'  # icdev.tools.l in a comment\n"
        "obj.icdev.tools = 1\n"
    )
    out = cag._rewrite_parent_imports_text(src)
    assert "import os, tools.a.b" in out
    assert "import sys; from tools.c import d" in out
    assert "from tools.e import \\\n    f" in out and "from tools.g import (" in out
    assert "import tools.i.j\ntools.i.j.run()" in out
    assert "s = 'icdev.tools.k'  # icdev.tools.l in a comment" in out  # strings, comments
    assert "obj.icdev.tools = 1" in out  # an attribute, not the package
    compile(out, "<rewritten>", "exec")


def test_no_inherited_module_uses_icdev_tools_in_code(default_child):
    """Token-level pin: no NAME chain `icdev . tools` outside strings and comments,
    whatever the statement shape."""
    import io
    import tokenize
    hits = []
    for f in sorted(default_child.rglob("*.py")):
        if "__pycache__" in f.parts:
            continue
        try:
            toks = [t for t in tokenize.generate_tokens(io.StringIO(f.read_text(encoding="utf-8")).readline)
                    if t.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT)]
        except (tokenize.TokenError, IndentationError, SyntaxError, UnicodeDecodeError):
            continue
        for a, b, c in zip(toks, toks[1:], toks[2:]):
            if a.string == "icdev" and b.string == "." and c.string == "tools":
                hits.append(f"{f.relative_to(default_child)}:{a.start[0]}")
    assert hits == []


def test_a_child_carries_the_implementation_not_a_shim_of_the_parent(default_child):
    """tools/llm/agent_loop.py is a parent shim over icdev/tools/llm/agent_loop.py; a child
    gets the implementation, so it neither imports the parent nor itself -- and
    pipeline_grader, which needs it, imports with the parent package refused."""
    text = (default_child / "tools/llm/agent_loop.py").read_text(encoding="utf-8")
    assert not cag._imports_own_twin(text, "llm.agent_loop")
    assert "def run_agent_loop" in text
    code = (_NO_PARENT_PACKAGE + "import json, importlib\nbad = {}\n"
            "for m in ('tools.workflow.pipeline_grader', 'tools.llm.agent_loop', 'tools.llm.router'):\n"
            "    try:\n        importlib.import_module(m)\n"
            "    except BaseException as e:\n        bad[m] = f'{type(e).__name__}: {e}'[:200]\n"
            "print(json.dumps(bad))")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICDEV_", "PYTHONPATH"))}
    p = subprocess.run([sys.executable, "-c", code], cwd=default_child, env=env,
                       capture_output=True, text=True, timeout=300)
    assert json.loads(p.stdout.strip().splitlines()[-1]) == {}, p.stderr[-500:]


def test_a_docstring_that_quotes_an_import_is_not_a_shim():
    assert not cag._imports_own_twin('"""Use: from icdev.tools.audit.chain import x"""\n', "audit.chain")
    assert cag._imports_own_twin("from icdev.tools.audit.chain import *\n", "audit.chain")
    assert cag._imports_own_twin("from tools.audit.chain import x\n", "audit.chain")


# ── R30l: the #2795 minors (review round 23) ────────────────────────────────

def test_prose_after_from_is_renamed_but_an_icdev_import_is_kept():
    out = cag._apply_adaptations(
        "# Companion config from icdev.yaml\n"
        '"""Generate CI configs from icdev.yaml (D192)."""\n'
        "from icdev import _shim\n"
        "import icdev\n",
        ["app_name_replace"], {"app_name": "probe-app"})
    assert "# Companion config from probe_app.yaml" in out
    assert "from probe_app.yaml (D192)" in out
    assert "from icdev import _shim\n" in out and "import icdev\n" in out


def test_no_renamed_file_in_a_default_child_still_says_from_icdev(default_child):
    """Only files the app-name adaptation ran on (they name the app); always-on
    directories are copied verbatim and keep their prose by design."""
    import re as _re
    pat = _re.compile(r"\bfrom icdev\b(?!\s+import\b|\.(?:core|tools|data|_shim)\b)")
    bad = []
    for f in sorted(default_child.rglob("*.py")):
        if "__pycache__" in f.parts:
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        if "probe_app" not in text:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if pat.search(line):
                bad.append(f"{f.relative_to(default_child)}:{n}")
    assert bad == []


def test_a_materialised_implementation_is_named_for_the_app(default_child):
    text = (default_child / "tools/llm/agent_loop.py").read_text(encoding="utf-8")
    assert 'get_logger("probe_app.llm.agent_loop")' in text
    assert 'get_logger("icdev.llm.agent_loop")' not in text


def test_from_icdev_import_tools_is_rewritten():
    out = cag._rewrite_parent_imports_text(
        "from icdev import tools\nfrom icdev import tools as t\nfrom icdev import _shim\nx = tools.a\n")
    assert out.splitlines()[:3] == ["import tools", "import tools as t", "from icdev import _shim"]
    compile(out, "<rewritten>", "exec")


def test_the_parent_release_smoke_script_is_not_shipped_to_a_child(default_child, tmp_path):
    assert not (default_child / "tools/ci/arch_package_smoke.sh").exists()
    old = tmp_path / "old-app"
    (old / "tools" / "ci").mkdir(parents=True)
    cag.refresh_trust_modules(old, dirs=["tools/ci"], dry_run=False)
    assert not (old / "tools/ci/arch_package_smoke.sh").exists()
