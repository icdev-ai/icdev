# [TEMPLATE: CUI // SP-CTI]
"""A failed generation step stops the run, and the CLI says so (T2-02).

`generate_child_app` caught each step's exception, recorded `error`, and carried on
with the next step; the run ended `partial`. Later steps ran on top of a broken
earlier one, and `main()` exited 0 whatever the status, so a caller saw success.

Now:
* the first failing step stops generation; every later step is listed `not_run` and
  is never called; the overall status is `failed`;
* a step may continue past its own failure only if it is declared in
  `OPTIONAL_STEPS` (empty today -- nothing in the code says which steps are optional);
  its failure is still recorded, in `optional_failures`;
* `main()` exits 1 unless the status is `success`.
"""
from __future__ import annotations

import importlib
import json
import sys

import pytest

cag = importlib.import_module("tools.builder.child_app_generator")

STEP_FUNCS = [
    "step_01_create_directory_tree", "step_02_copy_and_adapt_tools", "step_03_agent_infrastructure",
    "step_04_memory_bootstrap", "step_05_db_init_script", "step_06_goals_and_hardprompts",
    "step_07_args_and_context", "step_08_a2a_callback_client", "step_09_cicd_setup",
    "_copy_license_files", "step_09c_claude_code_config", "step_10_csp_mcp_config",
    "step_11_dynamic_claude_md", "_generate_readme", "step_12_audit_and_registration",
    "step_13_production_audit", "step_14_gotcha_validation", "step_15_syntax_validation",
    "step_16_db_execution", "step_17_agent_card_validation",
]


@pytest.fixture
def calls(monkeypatch):
    called = []
    for fn in STEP_FUNCS:
        monkeypatch.setattr(cag, fn, lambda *a, _fn=fn, **k: called.append(_fn) or {})
    return called


def _fail(monkeypatch, calls, fn):
    def _boom(*_a, **_k):
        calls.append(fn)
        raise RuntimeError(f"{fn} exploded")
    monkeypatch.setattr(cag, fn, _boom)


def _gen(tmp_path):
    return cag.generate_child_app({"app_name": "demo"}, str(tmp_path), "demo", legacy=True)


def test_all_steps_succeed(tmp_path, calls):
    res = _gen(tmp_path)
    assert res["status"] == "success"
    assert calls == STEP_FUNCS
    assert res["not_run_steps"] == []


def test_a_failed_step_stops_generation_and_lists_the_rest_as_not_run(tmp_path, monkeypatch, calls):
    _fail(monkeypatch, calls, "step_05_db_init_script")
    res = _gen(tmp_path)
    assert res["status"] == "failed"
    assert res["failed_steps"] == ["05_db_init_script"]
    assert calls == STEP_FUNCS[:5], "no step after the failure may run"
    assert res["not_run_steps"][0] == "06_goals_hardprompts"
    assert len(res["not_run_steps"]) == len(STEP_FUNCS) - 5
    assert all(res["steps"][s]["status"] == "not_run" for s in res["not_run_steps"])


def test_a_declared_optional_step_may_fail_without_stopping(tmp_path, monkeypatch, calls):
    monkeypatch.setattr(cag, "OPTIONAL_STEPS", frozenset({"11b_readme"}))
    _fail(monkeypatch, calls, "_generate_readme")
    res = _gen(tmp_path)
    assert calls == STEP_FUNCS
    assert res["status"] == "success"
    assert res["optional_failures"] == ["11b_readme"]
    assert res["steps"]["11b_readme"]["status"] == "error"


def test_no_step_is_optional_by_default():
    assert cag.OPTIONAL_STEPS == frozenset()


@pytest.mark.parametrize("status,code", [("success", 0), ("failed", 1)])
def test_cli_exit_code_follows_the_status(tmp_path, monkeypatch, capsys, status, code):
    bp = tmp_path / "bp.json"
    bp.write_text(json.dumps({"app_name": "demo"}), encoding="utf-8")
    monkeypatch.setattr(cag, "generate_child_app", lambda **kw: {
        "app_name": "demo", "child_root": str(tmp_path / "demo"), "steps": {}, "status": status, "errors": []})
    monkeypatch.setattr(sys, "argv", ["child_app_generator.py", "--blueprint", str(bp),
                                      "--project-path", str(tmp_path), "--name", "demo", "--legacy", "--json"])
    with pytest.raises(SystemExit) as exc:
        cag.main()
    assert exc.value.code == code
