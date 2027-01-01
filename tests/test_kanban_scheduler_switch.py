# CUI // SP-CTI
"""KANBAN_SCHEDULER_ENABLED=false disables the dispatcher on EVERY path (cnvopt-app-03).

A dashboard started for testing with the switch set to false still spawned the
scheduler: nothing anywhere read the variable. Every test here stubs the step
that would dispatch, so a regression fails without starting anything.
"""
from __future__ import annotations

import importlib
import sys

import pytest

from tools.ops import service_profile as sp

VAR = "KANBAN_SCHEDULER_ENABLED"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv(VAR, raising=False)
    monkeypatch.delenv("ICDEV_SERVICE_PROFILE", raising=False)
    monkeypatch.setattr(sp, "_SCHEDULER_AT_START", "", raising=False)


@pytest.mark.parametrize("value", ["false", "FALSE", " 0 ", "no", "off"])
def test_a_false_value_removes_the_scheduler_from_every_profile_reader(monkeypatch, value):
    monkeypatch.setenv(VAR, value)
    assert "kanban_scheduler" not in sp.resolve().supervised
    assert "pr_watcher" in sp.resolve().supervised  # only the dispatcher is switched off


@pytest.mark.parametrize("value", ["", "true", "1"])
def test_unset_or_true_keeps_the_scheduler(monkeypatch, value):
    monkeypatch.setenv(VAR, value)
    assert "kanban_scheduler" in sp.resolve().supervised


def test_a_dotenv_override_cannot_undo_the_value_the_process_started_with(monkeypatch):
    monkeypatch.setattr(sp, "_SCHEDULER_AT_START", "false", raising=False)
    monkeypatch.setenv(VAR, "true")  # what load_dotenv(override=True) would leave
    assert "kanban_scheduler" not in sp.resolve().supervised


def test_the_dashboard_does_not_want_a_disabled_scheduler(monkeypatch):
    app = importlib.import_module("tools.dashboard.app")
    monkeypatch.setenv(VAR, "false")
    assert app._kanban_scheduler_wanted() is False


def test_the_genesis_kanban_reflex_dispatches_nothing_when_disabled(monkeypatch):
    kanban = importlib.import_module("tools.genesis.reflexes.kanban")
    ran = []
    monkeypatch.setattr(kanban, "_run_cycle", lambda *a: ran.append("cycle"))
    monkeypatch.setattr(kanban, "_tend_worktree_pool", lambda: ran.append("pool"))
    monkeypatch.setenv(VAR, "false")
    result = kanban.run({}, None)
    assert ran == []
    assert result["details"]["status"] == "disabled"


class _Reached(Exception):
    """The script got as far as the single-instance lock, i.e. it was starting."""


def test_the_scheduler_script_exits_before_taking_the_lock(monkeypatch, tmp_path):
    ks = importlib.import_module("tools.genesis.kanban_scheduler")
    control = importlib.import_module("tools.kanban.scheduler_control")

    def _reached():
        raise _Reached

    monkeypatch.setattr(ks, "BASE_DIR", tmp_path)  # no .env is read
    monkeypatch.setattr(ks, "_canonical_repo_root", lambda: tmp_path)
    monkeypatch.setattr(ks, "_running_from_linked_worktree", lambda: False)
    monkeypatch.setattr(control, "scheduler_lock_owner_pid", _reached)
    monkeypatch.setattr(sys, "argv", ["kanban_scheduler.py"])
    monkeypatch.setenv(VAR, "false")
    ks.main()
    assert not (tmp_path / ".tmp" / "kanban_scheduler.pid").exists()
