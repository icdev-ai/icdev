"""qa-fail-21565706440a0cf8-d3: the Playwright env of a REUSED-server sweep.

A sweep that attaches to an already-running dashboard must tell the specs so
(ENV_REUSED_SERVER=1) and must not forward an ambient CI that does not come
from GitHub Actions -- the factory_builds no_key guard keys on GITHUB_ACTIONS.
"""
from tools.testing.qa_agent_runner import ENV_REUSED_SERVER, build_playwright_env


def test_reused_server_env_has_signal_and_no_stray_ci():
    env = build_playwright_env({"CI": "1", "PATH": "x"}, server_reused=True)
    assert env[ENV_REUSED_SERVER] == "1"
    assert "CI" not in env
    assert env["PATH"] == "x"


def test_reused_server_on_github_actions_keeps_ci():
    env = build_playwright_env({"CI": "true", "GITHUB_ACTIONS": "true"}, server_reused=True)
    assert env[ENV_REUSED_SERVER] == "1"
    assert env["CI"] == "true"


def test_own_server_run_carries_no_signal_and_leaves_ci_alone():
    env = build_playwright_env({"CI": "1", ENV_REUSED_SERVER: "1"}, server_reused=False)
    assert ENV_REUSED_SERVER not in env
    assert env["CI"] == "1"
