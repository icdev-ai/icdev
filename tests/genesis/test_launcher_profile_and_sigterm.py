# CUI // SP-CTI
"""The supervisor runs ONLY its profile's children, and SIGTERM stops them (svc-core-01).

Behavioural, not structural: the real ``launcher.main()`` runs in a subprocess with
its six starters replaced by stubs that spawn ``sleep`` processes, then receives the
SIGTERM ``systemctl stop`` sends. Before svc-core-01 the supervisor started all six
children whatever was asked, and died on SIGTERM without reaching the ``finally``
that terminates them -- under the unit's ``KillMode=process`` every child was
orphaned. POSIX-only by nature (signals, /proc); the core list runs on Linux.
"""
from __future__ import annotations

from pathlib import Path

LAUNCHER = Path(__file__).resolve().parents[2] / "tools" / "genesis" / "launcher.py"


PROFILE_PROBE = r'''
import importlib.util, os, subprocess, sys, time
spec = importlib.util.spec_from_file_location("_launcher", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
started = sys.argv[2]

def fake(name):
    def _start():
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        with open(started, "a") as fh:
            fh.write(f"{name} {p.pid}\n")
        return p, None
    return _start

mod._CHILDREN = tuple((n, fake(n), 0) for n, _s, _d in mod._CHILDREN)
mod._acquire_pid_lock = lambda: True
mod._release_pid_lock = lambda: None
mod._wait_for_ollama = lambda max_wait=0: None
mod._wait_for_postgres = lambda: None
mod._log = lambda msg: None
mod.main()
'''


def _run_probe(tmp_path, profile):
    import os
    import signal
    import subprocess
    import sys
    import time

    started = tmp_path / "started.txt"
    env = dict(os.environ, ICDEV_SERVICE_PROFILE=profile, PYTHONPATH=str(LAUNCHER.parents[2]))
    proc = subprocess.Popen([sys.executable, "-c", PROFILE_PROBE, str(LAUNCHER), str(started)],
                            cwd=str(LAUNCHER.parents[2]), env=env)
    try:
        for _ in range(100):  # the dashboard is followed by a 3s settle
            if started.exists() and (profile == "production" or len(started.read_text().split("\n")) > 6):
                break
            time.sleep(0.1)
        time.sleep(3.5)
        children = dict(line.split() for line in started.read_text().splitlines())
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
    return children


def _alive(pid: int) -> bool:
    import os

    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # a zombie is a terminated child nobody reaped -- dead for our purpose
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
            return fh.read().split()[2] != "Z"
    except OSError:
        return True


def test_the_production_profile_starts_only_the_dashboard_and_sigterm_stops_it(tmp_path):
    children = _run_probe(tmp_path, "production")
    assert list(children) == ["dashboard"], f"production started {list(children)}"
    assert not _alive(int(children["dashboard"])), "SIGTERM left the dashboard running (orphaned)"


def test_sigterm_stops_every_child_of_the_full_profile(tmp_path):
    children = _run_probe(tmp_path, "full")
    assert set(children) == {"dashboard", "genesis_daemon", "proposal_genesis", "kanban_scheduler",
                             "pr_watcher", "trading_dashboard"}
    orphans = [n for n, pid in children.items() if _alive(int(pid))]
    assert not orphans, f"systemctl stop (SIGTERM) orphaned: {orphans}"
