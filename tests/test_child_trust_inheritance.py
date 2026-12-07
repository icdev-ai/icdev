# CUI // SP-CTI
"""Every generated child app inherits the always-on TRUST modules (R30a).

``tools/quality`` (content + citation grounding: a CLAUDE.md TRUST invariant) and
``tools/workflow`` (the coherence engine) are in ``DIRECTORY_TREE``, so every child got
the DIRECTORY -- but the files are copied by step 2 from the blueprint's
``file_manifest``, which never listed them. A default generated app therefore failed
FORGE-03c and FORGE-11 while ``check_trust_coverage`` (a string match on
``DIRECTORY_TREE``) stayed green. Step 2 now inherits ``TRUST_REFRESH_DIRS``.

A full generation takes ~7 minutes, so this drives the REAL copy step on the manifest
shape ``generate_blueprint`` produces for these dirs (it lists none of them).
"""
from __future__ import annotations

import importlib

import pytest

cag = importlib.import_module("tools.builder.child_app_generator")


@pytest.fixture(scope="module")
def child(tmp_path_factory):
    root = tmp_path_factory.mktemp("child") / "probe-app"
    root.mkdir()
    out = cag.step_02_copy_and_adapt_tools(root, {"app_name": "probe-app", "file_manifest": []}, cag.BASE_DIR)
    return root, out


@pytest.mark.parametrize("rel", [
    "tools/quality/content_grounding.py",   # FORGE-03c
    "tools/quality/citation_grounding.py",  # FORGE-03c
    "tools/workflow/coherence_checker.py",  # FORGE-11
])
def test_the_always_on_modules_reach_the_child(child, rel):
    root, _ = child
    assert (root / rel).is_file(), rel


def test_every_trust_refresh_dir_is_inherited(child):
    _, out = child
    inherited = {e["source"] for e in out["entries"] if e.get("always_on")}
    assert inherited == set(cag.TRUST_REFRESH_DIRS) | set(cag.TRUST_REFRESH_FILES)  # R30g: + single files


def test_generation_tools_never_ship(child):
    root, _ = child
    shipped = {p.name for p in (root / "tools" / "builder").glob("*.py")}
    assert not shipped & set(cag.GENERATION_TOOLS)


def test_the_forge_validator_agrees_on_the_grounding_layer(child):
    """FORGE-03c, the validator's own check, passes on what step 2 produced."""
    from tools.builder import forge_validator as fv
    root, _ = child
    # the tools-layer checks only: the full validate() runs the coherence engine (~4 min)
    (c,) = [c.to_dict() for c in fv._check_tools(root) if c.to_dict()["check_id"] == "FORGE-03c"]
    assert c["status"] == "pass", c


def test_check_trust_coverage_requires_the_inheritance():
    from tools.workflow import coherence_checker as cc
    result = cc.check_trust_coverage()
    text = str(result)
    assert "inherited by every generated child" in text


# ── R30e: the child's guard, security and agent tools ───────────────────────

@pytest.mark.parametrize("rel,minimum", [("tools/hooks/shared_checks.py", 1), ("tools/security", 10),
                                         ("tools/agent", 5)])
def test_the_other_always_on_dirs_are_populated(child, rel, minimum):
    root, _ = child
    target = root / rel
    count = 1 if target.is_file() else len(list(target.glob("*.py")))
    assert count >= minimum, f"{rel}: {count}"


def test_a_generated_childs_guard_actually_blocks(child):
    """Measured before R30e: tools/hooks arrived empty, the child's pre_tool_use.py
    could not load shared_checks.py, and in its default report fail-mode it
    ALLOWED `rm -rf /` (exit 0). Step 9c installs the hook; step 2 must ship its
    implementation."""
    import json
    import os
    import subprocess
    import sys
    root, _ = child
    cag.step_09c_claude_code_config(root, {"app_name": "probe-app"}, cag.BASE_DIR)
    hook = root / ".claude" / "hooks" / "pre_tool_use.py"
    env = {k: v for k, v in os.environ.items() if not k.startswith("ICDEV_")}

    def run(cmd):
        return subprocess.run([sys.executable, str(hook)],
                              input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
                              capture_output=True, text=True, cwd=root, env=env, timeout=60)
    blocked = run("rm -rf " + "/")
    assert blocked.returncode == 2 and "failed internally" not in blocked.stderr, blocked.stderr
    assert run("ls").returncode == 0


def test_the_inherited_security_modules_can_import_their_shared_helpers(child):
    """Measured: 41 of 88 hooks/security/agent modules failed on `import tools.logging`
    in a child, 2 more on tools.common. Both are now inherited; tools.db (the child's
    storage layer) is a separate decision and is not asserted here."""
    import json
    import os
    import subprocess
    import sys
    root, _ = child
    code = ("import importlib,json\nbad=[]\nfor m in ('tools.logging.icdev_logger','tools.common.helpers'):\n"
            "    try: importlib.import_module(m)\n    except BaseException as e: bad.append(f'{m}: {e}')\nprint(json.dumps(bad))")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICDEV_", "PYTHONPATH"))}
    p = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert json.loads(p.stdout.strip().splitlines()[-1]) == [], p.stderr[-400:]
