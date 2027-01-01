# CUI // SP-CTI
"""KANBAN_SCHEDULER_ENABLED=false disables the dispatcher on EVERY path (cnvopt-app-03).

A dashboard started for testing with the switch set to false still spawned the
scheduler: nothing anywhere read the variable. Every test here stubs the step
that would dispatch, so a regression fails without starting anything.
"""
from __future__ import annotations

import importlib
import subprocess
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


@pytest.fixture
def linked_worktree(tmp_path):
    """A real main checkout plus a linked worktree of it."""
    main, linked = tmp_path / "main", tmp_path / "linked"

    def git(*args):
        subprocess.run(["git", "-C", str(main), "-c", "user.name=t", "-c", "user.email=t@t",
                        *args], check=True, capture_output=True)

    main.mkdir()
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "x", "--no-verify")
    git("worktree", "add", "-q", str(linked))
    return main, linked


def test_the_dashboard_knows_a_linked_worktree_scheduler_would_refuse(monkeypatch, linked_worktree):
    app = importlib.import_module("tools.dashboard.app")
    main, linked = linked_worktree
    monkeypatch.delenv("KANBAN_ALLOW_WORKTREE_SCHEDULER", raising=False)
    monkeypatch.setattr(app, "BASE_DIR", linked)
    assert "linked git worktree" in app._kanban_scheduler_refusal()
    monkeypatch.setattr(app, "BASE_DIR", main)
    assert app._kanban_scheduler_refusal() == ""
    monkeypatch.setattr(app, "BASE_DIR", linked)
    monkeypatch.setenv("KANBAN_ALLOW_WORKTREE_SCHEDULER", "1")
    assert app._kanban_scheduler_refusal() == ""


class _Proc:
    pid = 4242


def _launcher(monkeypatch):
    """Import it with load_dotenv stubbed: its module body loads the repo .env."""
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    return importlib.import_module("tools.launch_dashboard")


def _run_launcher(monkeypatch, tmp_path, **settings):
    """launch_dashboard.main() with every process, probe and database stubbed."""
    ld = _launcher(monkeypatch)
    started, polled = [], []
    monkeypatch.setattr(ld, "LOG_DIR", tmp_path)
    monkeypatch.setattr(ld, "_check_postgresql", lambda: True)
    monkeypatch.setattr(ld, "_probe_settings", lambda: settings, raising=False)
    monkeypatch.setattr(ld, "_start_process",
                        lambda script, *a, **k: started.append(script) or _Proc())
    monkeypatch.setattr(ld, "_poll_health", lambda *a, **k: polled.append(a) or True)
    monkeypatch.setattr(sys, "argv", ["launch_dashboard.py", "--no-kill"])
    return ld.main(), started, polled


def test_the_launcher_says_all_interfaces_and_health_checks_loopback(monkeypatch, tmp_path, capsys):
    _, _, polled = _run_launcher(monkeypatch, tmp_path, host="0.0.0.0", port=5999, refusal="")
    assert "listening on ALL interfaces, 0.0.0.0:5999" in capsys.readouterr().out
    assert polled == [("127.0.0.1", 5999)]


def test_the_launcher_reports_a_refusal_and_starts_no_scheduler(monkeypatch, tmp_path, capsys):
    code, started, _ = _run_launcher(
        monkeypatch, tmp_path, host="127.0.0.1", port=5999, refusal="Refusing to start: linked")
    assert code == 1
    assert len(started) == 1 and started[0].endswith("app.py")
    assert "Kanban Scheduler NOT started. Refusing to start: linked" in capsys.readouterr().out


def test_the_launcher_reads_the_bind_the_dashboard_itself_resolves(monkeypatch):
    ld = _launcher(monkeypatch)
    monkeypatch.setenv("ICDEV_DASHBOARD_HOST", "127.0.0.2")
    monkeypatch.setenv("ICDEV_DASHBOARD_PORT", "5998")
    got = ld._probe_settings()
    assert (got["host"], got["port"]) == ("127.0.0.2", 5998)
