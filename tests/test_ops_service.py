# CUI // SP-CTI
"""`icdev service` runs the start/stop order that lived only in a Claude slash command (svc-cli-01)."""
from __future__ import annotations

import pytest

import tools.ops.service as service


@pytest.fixture()
def steps(monkeypatch):
    seen = []

    def fake_run(argv, dry_run=False, check=False, quiet=False):
        seen.append(" ".join(str(a) for a in argv))
        return {"step": seen[-1], "rc": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(service, "_run", fake_run)
    monkeypatch.setattr(service, "_unit_owns_supervisor", lambda: False)
    monkeypatch.delenv("ICDEV_SERVICE_PROFILE", raising=False)
    return seen


def test_start_prepares_then_starts_the_supervisor_then_the_profile_services(steps):
    assert service.start("production") == 0
    assert steps == [
        "python -m tools.ops.pg_stale_cleanup",
        "python -m tools.kanban.startup_recovery --no-notify",
        "python tools/db/init_icdev_db.py",
        "python tools/saas/platform_db.py --init",  # the portal's database (svc-fu-02)
        "python tools/genesis/supervisor_status.py --ensure",
        "python -m tools.genesis.unsupervised_services --start --only portal",
    ]


def test_a_profile_without_the_portal_does_not_initialise_its_database(steps):
    service.start("dashboard")
    assert "python tools/db/init_icdev_db.py" in steps
    assert "python tools/saas/platform_db.py --init" not in steps


def test_the_units_preparation_follows_the_active_profile(steps, monkeypatch):
    monkeypatch.setattr(service, "_load_env", lambda: None)
    monkeypatch.setenv("ICDEV_SERVICE_PROFILE", "production")
    assert service.main(["prepare"]) == 0
    assert "python tools/saas/platform_db.py --init" in steps


def test_a_profile_given_on_the_command_line_reaches_the_supervisor(steps, monkeypatch):
    service.start("production")
    import os

    assert os.environ["ICDEV_SERVICE_PROFILE"] == "production"


def test_the_full_profile_also_starts_the_poll_trigger(steps):
    service.start("full", init_db=False)
    assert steps[-1] == "python -m tools.genesis.unsupervised_services --start --only portal --only poll_trigger"
    assert "python tools/db/init_icdev_db.py" not in steps


def test_an_undeclared_profile_starts_nothing(steps):
    with pytest.raises(SystemExit) as exc:
        service.start("prodution")
    assert exc.value.code == 2 and steps == []


def test_when_systemd_owns_the_supervisor_start_and_stop_go_through_it(steps, monkeypatch):
    monkeypatch.setattr(service, "_unit_owns_supervisor", lambda: True)
    service.start()
    service.stop()
    assert steps[0] == "systemctl --user start icdev-genesis.service"
    assert "systemctl --user stop icdev-genesis.service" in steps
    assert not any("supervisor_status.py --ensure" in s for s in steps)  # never a second supervisor


def test_stop_stops_the_supervisor_then_every_unsupervised_service(steps):
    service.stop()
    assert steps == ["python tools/genesis/shutdown_dashboard.py",
                     "python -m tools.genesis.unsupervised_services --stop"]


def test_the_units_preparation_never_keeps_icdev_down(monkeypatch):
    monkeypatch.setattr(service, "_run", lambda *a, **k: {"rc": 1, "stdout": "", "stderr": "boom"})
    monkeypatch.setattr(service, "_load_env", lambda: None)
    assert service.main(["prepare"]) == 0


def test_status_reads_the_unsupervised_services_pids(monkeypatch, capsys):
    rows = '[{"name": "portal", "pids": [1243]}, {"name": "poll_trigger", "pids": []}]'

    def fake_run(argv, dry_run=False, check=False, quiet=False):
        out = rows if "unsupervised_services" in " ".join(argv) else ""
        return {"step": "", "rc": 0, "stdout": out, "stderr": ""}

    monkeypatch.setattr(service, "_run", fake_run)
    monkeypatch.setattr(service, "_unit_owns_supervisor", lambda: False)
    monkeypatch.setattr(service.shutil, "which", lambda name: None)
    service.status()
    out = capsys.readouterr().out
    assert "portal         up (pid 1243)" in out and "poll_trigger   down" in out
