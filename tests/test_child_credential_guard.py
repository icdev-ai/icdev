# CUI // SP-CTI
"""A generated child's guard has the parent's credential-read inventory (R30h).

Generated children never received args/sensitive_paths.yaml, and the inherited
sensitive_paths.py walked up from the child looking for one. With none found, the guard
fell back to a built-in path list that has NO disclosure rules: a read of
~/.aws/credentials was refused, but a process-environment dump filtered for a secret was
ALLOWED. The inventory now ships to every child (and a refresh backfills it), and the
lookup stops at the child's root -- it never resolves an inventory above it.
"""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys

import pytest

cag = importlib.import_module("tools.builder.child_app_generator")
E = "e" + "nv"  # spelled apart so this file does not trip the very rule it tests


@pytest.fixture(scope="module")
def child(tmp_path_factory):
    from tools.builder.app_blueprint import generate_blueprint

    root = tmp_path_factory.mktemp("guard") / "probe-app"
    root.mkdir()
    bp = generate_blueprint({}, {}, "probe-app")
    cag.step_01_create_directory_tree(root, bp)
    cag.step_02_copy_and_adapt_tools(root, bp, cag.BASE_DIR)
    cag.step_09c_claude_code_config(root, bp, cag.BASE_DIR)
    return root


def _guard(child, command):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICDEV_", "PYTHONPATH"))}
    p = subprocess.run([sys.executable, str(child / ".claude/hooks/pre_tool_use.py")],
                       input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
                       capture_output=True, text=True, cwd=child, env=env, timeout=60)
    return p.returncode, p.stderr


def test_the_child_ships_the_inventory(child):
    assert (child / "args/sensitive_paths.yaml").read_text(encoding="utf-8") == \
        (cag.BASE_DIR / "args/sensitive_paths.yaml").read_text(encoding="utf-8")


@pytest.mark.parametrize("command", ["cat ~/.aws/credentials", E + " | grep SECRET"])
def test_a_default_child_refuses_credential_reads(child, command):
    rc, err = _guard(child, command)
    assert rc == 2 and "credential material" in err, (command, rc, err[-300:])


@pytest.mark.parametrize("command", ["ls -la", "git status", "python -m pytest -q tests/"])
def test_a_default_child_allows_benign_commands(child, command):
    rc, err = _guard(child, command)
    assert rc == 0, (command, err[-300:])


def test_the_lookup_never_walks_above_a_child(tmp_path):
    """A child without its own inventory resolves NONE -- not one sitting above it."""
    outer = tmp_path / "outer"
    (outer / "args").mkdir(parents=True)
    (outer / "args" / "sensitive_paths.yaml").write_text("version: 1\n", encoding="utf-8")
    child = outer / "app"
    (child / "tools" / "security").mkdir(parents=True)
    (child / cag.CHILD_MARKER).write_text("{}", encoding="utf-8")
    src = (cag.BASE_DIR / "tools/security/sensitive_paths.py").read_text(encoding="utf-8")
    (child / "tools/security/sensitive_paths.py").write_text(src, encoding="utf-8")
    code = ("import importlib.util, json, sys\n"
            "spec = importlib.util.spec_from_file_location('sp', 'tools/security/sensitive_paths.py')\n"
            "m = importlib.util.module_from_spec(spec); sys.modules['sp'] = m; spec.loader.exec_module(m)\n"
            "print(json.dumps(str(m._find_config())))")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICDEV_", "PYTHONPATH"))}
    p = subprocess.run([sys.executable, "-c", code], cwd=child, env=env, capture_output=True, text=True, timeout=60)
    assert json.loads(p.stdout.strip().splitlines()[-1]) == "None", p.stderr[-300:]
    (child / "args").mkdir()
    (child / "args" / "sensitive_paths.yaml").write_text("version: 1\n", encoding="utf-8")
    p = subprocess.run([sys.executable, "-c", code], cwd=child, env=env, capture_output=True, text=True, timeout=60)
    assert json.loads(p.stdout.strip().splitlines()[-1]).startswith(str(child.resolve()))


def test_refresh_backfills_the_inventory_into_an_older_child(tmp_path):
    old = tmp_path / "old-app"
    (old / "tools").mkdir(parents=True)
    dry = cag.refresh_trust_modules(old, dry_run=True)
    assert "args/sensitive_paths.yaml" in dry["added"]
    cag.refresh_trust_modules(old, dry_run=False)
    assert (old / "args/sensitive_paths.yaml").is_file()


# ── review round 21 ──────────────────────────────────────────────────────────

def test_an_inherited_override_cannot_swap_a_childs_inventory(child, tmp_path):
    """ICDEV_SENSITIVE_PATHS from the parent's shell, pointing at an inventory with no
    rules, must not disarm the child: only the child's own .env may set it."""
    empty = tmp_path / "empty.yaml"
    empty.write_text("sensitive_paths:\n  enabled: false\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICDEV_", "PYTHONPATH"))}
    env["ICDEV_SENSITIVE_PATHS"] = str(empty)
    p = subprocess.run([sys.executable, str(child / ".claude/hooks/pre_tool_use.py")],
                       input=json.dumps({"tool_name": "Bash", "tool_input": {"command": E + " | grep SECRET"}}),
                       capture_output=True, text=True, cwd=child, env=env, timeout=60)
    assert p.returncode == 2 and "credential material" in p.stderr, p.stderr[-300:]


def test_a_missing_inventory_still_refuses_an_environment_dump(child):
    inv = child / "args" / "sensitive_paths.yaml"
    saved = inv.read_text(encoding="utf-8")
    inv.unlink()
    try:
        rc, err = _guard(child, E + " | grep SECRET")
    finally:
        inv.write_text(saved, encoding="utf-8")
    assert rc == 2 and "process environment" in err, err[-300:]


def test_the_fallback_disclosure_rules_match_the_live_inventory():
    import yaml

    from tools.security import sensitive_paths as sp
    live = yaml.safe_load((cag.BASE_DIR / "args/sensitive_paths.yaml").read_text(encoding="utf-8"))
    want = [(r["pattern"], r["detail"]) for r in live["sensitive_paths"]["disclosure_commands"]]
    got = [(r["pattern"], r["detail"]) for r in sp._FALLBACK["disclosure_commands"]]
    assert got == want, "update _FALLBACK['disclosure_commands'] to match args/sensitive_paths.yaml"


# ── R30k: a planted marker never makes a parent a child ─────────────────────

def test_a_marker_planted_in_a_parent_is_ignored(tmp_path, monkeypatch):
    from tools.security import sensitive_paths as sp
    root = tmp_path / "parent"
    (root / "tools" / "builder").mkdir(parents=True)
    (root / "tools" / "builder" / "child_app_generator.py").write_text("# generator\n", encoding="utf-8")
    (root / "tools" / "security").mkdir()
    (root / ".icdev-child.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(sp, "__file__", str(root / "tools" / "security" / "sensitive_paths.py"))
    assert sp._child_root() is None
    (root / "tools" / "builder" / "child_app_generator.py").unlink()
    assert sp._child_root() == root.resolve()  # a real child (no generator) is still one
