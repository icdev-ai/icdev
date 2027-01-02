"""Startup configuration parses through libyaml (tokopt-hyg-01)."""

import ast
import importlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]

#: Modules that parse configuration while the dashboard starts.
STARTUP_LOADERS = (
    "tools/config/component_registry.py",
    "tools/airgap/detector.py",
    "tools/dashboard/auth.py",
)


def test_same_result_as_safe_load_for_the_large_configs():
    fast = importlib.import_module("tools.config.fast_yaml")
    for name in ("component_registry.yaml", "llm_config.yaml"):
        text = (ROOT / "args" / name).read_text(encoding="utf-8")
        assert fast.safe_load(text) == yaml.safe_load(text)


def test_unsafe_tags_are_still_refused():
    fast = importlib.import_module("tools.config.fast_yaml")
    try:
        fast.safe_load("!!python/object/apply:os.getcwd []")
    except yaml.YAMLError:
        return
    raise AssertionError("a python tag was constructed")


def test_startup_loaders_do_not_use_the_python_parser():
    for rel in STARTUP_LOADERS:
        for node in ast.walk(ast.parse((ROOT / rel).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute) and node.attr == "safe_load":
                assert getattr(node.value, "id", "") == "fast_yaml", f"{rel}:{node.lineno}"
