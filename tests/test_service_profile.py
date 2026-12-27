# CUI // SP-CTI
"""Which ICDEV services run is DECLARED, and production runs no autonomous runner (svc-core-01).

The supervisor always started all six children, and the dashboard spawned the
kanban scheduler on its own -- so a host that only SERVES ICDEV still grew a
runner that spends LLM tokens and changes the board. args/services.yaml now
declares profiles; every reader asks tools/ops/service_profile.py.
"""
from __future__ import annotations

import importlib

import pytest

from tools.ops import service_profile as sp

RUNNERS = {"genesis_daemon", "proposal_genesis", "kanban_scheduler", "pr_watcher"}


@pytest.fixture(autouse=True)
def _no_profile_env(monkeypatch):
    monkeypatch.delenv(sp.ENV, raising=False)
    for var in ("GATEWAY_PORT", "ICDEV_PORTAL_DEBUG"):
        monkeypatch.delenv(var, raising=False)


def test_the_default_profile_keeps_the_historical_full_stack():
    prof = sp.resolve()
    assert prof.name == "full"
    assert set(prof.supervised) == set(sp.SUPERVISED)


def test_production_serves_icdev_and_runs_no_autonomous_runner(monkeypatch):
    monkeypatch.setenv(sp.ENV, "production")
    prof = sp.resolve()
    assert prof.supervised == ("dashboard",) and prof.unsupervised == ("portal",)
    assert not RUNNERS & set(prof.supervised)


def test_an_undeclared_profile_is_refused_not_defaulted(monkeypatch):
    monkeypatch.setenv(sp.ENV, "prodution")  # a typo must never start the runners
    with pytest.raises(sp.ProfileError, match="not declared"):
        sp.resolve()


def test_a_profile_naming_an_unknown_service_is_refused():
    cfg = {"default_profile": "x", "profiles": {"x": {"supervised": ["dashboard", "crypto_miner"]}}}
    with pytest.raises(sp.ProfileError, match="crypto_miner"):
        sp.resolve(config=cfg)


def test_the_dashboard_spawns_the_kanban_scheduler_only_when_the_profile_runs_it(monkeypatch):
    app = importlib.import_module("tools.dashboard.app")
    monkeypatch.setenv(sp.ENV, "full")
    assert app._kanban_scheduler_wanted() is True
    monkeypatch.setenv(sp.ENV, "production")
    assert app._kanban_scheduler_wanted() is False
    monkeypatch.setenv(sp.ENV, "prodution")
    assert app._kanban_scheduler_wanted() is False  # named but undeclared: refuse, never spawn


def _portal_argv(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    mod = importlib.import_module("tools.genesis.unsupervised_services")
    return mod._portal_argv()


def test_the_production_portal_runs_without_the_flask_debugger(monkeypatch):
    assert "--debug" not in _portal_argv(monkeypatch, ICDEV_SERVICE_PROFILE="production")


def test_development_keeps_debug_and_either_can_be_overridden(monkeypatch):
    assert "--debug" in _portal_argv(monkeypatch)
    assert "--debug" not in _portal_argv(monkeypatch, ICDEV_PORTAL_DEBUG="0")
    assert "--debug" in _portal_argv(monkeypatch, ICDEV_SERVICE_PROFILE="production", ICDEV_PORTAL_DEBUG="1")


def test_the_portal_port_comes_from_gateway_port(monkeypatch):
    argv = _portal_argv(monkeypatch, GATEWAY_PORT="8543")
    assert argv[argv.index("--port") + 1] == "8543"


def test_the_production_portal_binds_loopback_unless_gateway_host_says_otherwise(monkeypatch):
    """Production sits behind the front-door proxy, like the dashboard (svc-fu-02)."""
    monkeypatch.delenv("GATEWAY_HOST", raising=False)
    argv = _portal_argv(monkeypatch, ICDEV_SERVICE_PROFILE="production")
    assert argv[argv.index("--host") + 1] == "127.0.0.1"
    monkeypatch.delenv("ICDEV_SERVICE_PROFILE")
    assert "--host" not in _portal_argv(monkeypatch)  # full/dev keep the gateway's own default
    assert "--host" not in _portal_argv(monkeypatch, ICDEV_SERVICE_PROFILE="production", GATEWAY_HOST="0.0.0.0")
