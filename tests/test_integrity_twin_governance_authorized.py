"""twin_core/governance.py's one dynamic import is authorized, and stays the one (task-2a7ed75064-d3).

resolve_thread() calls importlib.import_module(_ITEM_ROWS[kind]) — the module name is a
value of a module-level literal dict, never caller input. The integrity scanner flags
any importlib.import_module as `dynamic_import`, so the file is listed under
known_safe_dynamic_import_modules in BOTH the repo and the packaged config. These tests
pin the authorization and the shape of the code it was granted for: a second dynamic
import, or one keyed by anything other than _ITEM_ROWS, was never reviewed.
"""

import ast
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIGS = [
    REPO_ROOT / "args" / "integrity_config.yaml",
    REPO_ROOT / "icdev" / "data" / "args" / "integrity_config.yaml",
]
GOVERNANCE = REPO_ROOT / "tools" / "twin_core" / "governance.py"


@pytest.mark.parametrize("config_path", CONFIGS, ids=lambda p: p.relative_to(REPO_ROOT).as_posix())
def test_governance_is_a_known_safe_dynamic_import_module(config_path):
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    entries = data.get("known_safe_dynamic_import_modules") or []
    assert any(str(e).endswith("twin_core/governance.py") for e in entries), (
        f"{config_path.name}: known_safe_dynamic_import_modules has no entry for twin_core/governance.py"
    )


def _import_module_calls(tree):
    calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "import_module"
            and isinstance(func.value, ast.Name)
            and func.value.id == "importlib"
        ):
            calls.append(node)
    return calls


def test_governance_has_exactly_one_import_module_keyed_by_item_rows():
    tree = ast.parse(GOVERNANCE.read_text(encoding="utf-8"), filename=str(GOVERNANCE))
    calls = _import_module_calls(tree)
    assert len(calls) == 1, f"expected exactly one importlib.import_module call, found {len(calls)}"
    (call,) = calls
    assert len(call.args) == 1 and not call.keywords
    arg = call.args[0]
    assert isinstance(arg, ast.Subscript), f"argument is {type(arg).__name__}, not a subscript of _ITEM_ROWS"
    assert isinstance(arg.value, ast.Name) and arg.value.id == "_ITEM_ROWS"
