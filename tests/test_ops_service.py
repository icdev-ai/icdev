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


def _install_run(monkeypatch, tmp_path, backend="sqlite", bootstrap='{"tables": 0}', fail=None,
                 status='{"pending_count": 0}'):
    """A fake _run for install: answers the backend probe, bootstrap --check and migrate --status."""
    seen = []

    def fake_run(argv, dry_run=False, check=False, quiet=False):
        line = " ".join(str(a) for a in argv)
        if line.startswith("python -c"):
            return {"rc": 0, "stdout": backend, "stderr": ""}
        seen.append(line)
        out = {"bootstrap_pg.py --check": bootstrap, "migrate.py --status": status}
        stdout = next((v for k, v in out.items() if k in line), "")
        return {"rc": 1 if fail and fail in line else 0, "stdout": stdout, "stderr": ""}

    monkeypatch.setattr(service, "_run", fake_run)
    monkeypatch.setattr(service, "_unit_owns_supervisor", lambda: False)
    monkeypatch.setattr(service, "ROOT", tmp_path)
    monkeypatch.delenv("ICDEV_SERVICE_PROFILE", raising=False)
    return seen


def test_install_runs_the_setup_steps_in_order_without_the_smoke_suite(monkeypatch, tmp_path):
    seen = _install_run(monkeypatch, tmp_path)
    assert service.install() == 0
    assert seen == [
        "python -m pip install -r requirements.txt",
        "python tools/db/init_icdev_db.py",
        "python tools/saas/platform_db.py --init",
        "python tools/db/migrate.py --status --json",
        "python tools/testing/health_check.py --json",
    ]
    assert all((tmp_path / d).is_dir() for d in service.INSTALL_DIRS)


def test_an_empty_postgres_is_bootstrapped_before_the_init_modules(monkeypatch, tmp_path):
    seen = _install_run(monkeypatch, tmp_path, backend="postgresql")
    service.install(deps=False)
    assert seen[:3] == ["python tools/db/bootstrap_pg.py --check --json",
                        "python tools/db/bootstrap_pg.py",
                        "python tools/db/init_icdev_db.py"]


def test_a_populated_postgres_is_never_re_bootstrapped(monkeypatch, tmp_path):
    """bootstrap_pg MARKS every migration applied on a populated database -- that would skip real upgrades."""
    seen = _install_run(monkeypatch, tmp_path, backend="postgresql",
                        bootstrap='{"tables": 2400, "bootstrapped": true}')
    service.install(deps=False)
    assert "python tools/db/bootstrap_pg.py" not in seen


def test_pending_migrations_are_reported_and_applied_only_when_asked(monkeypatch, tmp_path, capsys):
    seen = _install_run(monkeypatch, tmp_path, status='{"pending_count": 31}')
    service.install(deps=False)
    assert "python tools/db/migrate.py --up" not in seen
    assert "31 pending" in capsys.readouterr().out
    seen = _install_run(monkeypatch, tmp_path)
    service.install(deps=False, migrate=True)
    assert "python tools/db/migrate.py --up" in seen


def test_a_failed_install_step_stops_the_install(monkeypatch, tmp_path):
    seen = _install_run(monkeypatch, tmp_path, fail="init_icdev_db")
    assert service.install(deps=False, start_after=True) == 1
    assert seen == ["python tools/db/init_icdev_db.py"]  # no platform DB, no start on a broken schema


def test_install_then_start_and_an_undeclared_profile_changes_nothing(monkeypatch, tmp_path):
    seen = _install_run(monkeypatch, tmp_path)
    service.install(deps=False, start_after=True, profile_name="dashboard")
    assert seen[-1] == "python tools/genesis/supervisor_status.py --ensure"
    seen.clear()
    with pytest.raises(SystemExit):
        service.install(profile_name="prodution")
    assert seen == []


def test_status_discovers_the_front_door_and_egress_urls(monkeypatch, capsys, tmp_path):
    """rpx-ops-03: the rotating port is discovered, never configured."""
    out = {"caddy_port.py": '{"url": "https://icdev.internal:8834", "entry_points": [{"server": "e", "ports": [9443], "redirects_to": [8834]}]}',
           "squid_port.py": '{"published_url": "http://127.0.0.1:3187"}'}

    def fake_run(argv, dry_run=False, check=False, quiet=False):
        line = " ".join(str(a) for a in argv)
        return {"step": "", "rc": 0, "stderr": "", "stdout": next((v for k, v in out.items() if k in line), "")}

    monkeypatch.setattr(service, "_run", fake_run)
    monkeypatch.setattr(service, "_unit_owns_supervisor", lambda: False)
    monkeypatch.setattr(service.shutil, "which", lambda name: None)
    service.status()
    text = capsys.readouterr().out
    assert "Front door:    https://icdev.internal:8834   (stable entry point: https://icdev.internal:9443)" in text
    assert "LLM egress:    http://127.0.0.1:3187" in text

    out["caddy_port.py"] = ""  # admin API down: fall back to the last published URL
    monkeypatch.setattr(service.Path, "home", lambda: tmp_path)
    (tmp_path / ".config" / "icdev-proxy").mkdir(parents=True)
    (tmp_path / ".config" / "icdev-proxy" / "front_url").write_text("https://icdev.internal:8811\n", encoding="utf-8")
    assert service._front_door()["url"] == "https://icdev.internal:8811"
