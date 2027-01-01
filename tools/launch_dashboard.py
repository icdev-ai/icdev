#!/usr/bin/env python3
# CUI // SP-CTI
"""launch_dashboard.py — One-shot launcher for the ICDEV™ Dashboard + Kanban Scheduler.

Usage:
    python tools/launch_dashboard.py [--no-kill] [--wait 30]

Steps:
    1. Stop the running ICDEV stack by verified pid (tools/genesis/shutdown_dashboard.py).
    2. Verify PostgreSQL is reachable (required by kanban scheduler).
    3. Start Dashboard (tools/dashboard/app.py) on ICDEV_DASHBOARD_PORT.
    4. Poll /health until the dashboard is responding.
    5. Start Kanban Scheduler (tools/genesis/kanban_scheduler.py).
    6. Print PIDs and URLs.

Logs are written to .tmp/dashboard*.log and .tmp/kanban_scheduler*.log.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
# NOTE: we deliberately do NOT add BASE_DIR to sys.path here.
# The repo's `tools/` package shadows stdlib names (http, logging, etc.).
# Child processes get PYTHONPATH explicitly; the parent script only uses
# stdlib + pip packages (dotenv, psycopg2).

# ---------------------------------------------------------------------------
# Environment / .env
# ---------------------------------------------------------------------------
try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass

PG_HOST = os.environ.get("ICDEV_PG_HOST", "127.0.0.1")
if PG_HOST == "localhost":
    PG_HOST = "127.0.0.1"
PG_PORT = int(os.environ.get("ICDEV_PG_PORT", "5432"))
PG_DB = os.environ.get("ICDEV_PG_DB", "icdev")
PG_USER = os.environ.get("ICDEV_PG_USER", "icdev")
PG_PASSWORD = os.environ.get("ICDEV_PG_PASSWORD", "")

LOG_DIR = BASE_DIR / ".tmp"
LOG_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Run in a child (this script keeps the repo off sys.path): the dashboard's own
# config says where it binds, and the scheduler's own guard whether it would run.
_PROBE = (
    "import json; from tools.dashboard.config import BASE_DIR, HOST, PORT; "
    "from tools.kanban.scheduler_control import linked_worktree_refusal; "
    "print(json.dumps({'host': HOST, 'port': PORT, 'refusal': linked_worktree_refusal(BASE_DIR)}))"
)


def _probe_settings() -> dict:
    """Bind host, port and scheduler refusal as the children will resolve them."""
    env = dict(os.environ, PYTHONPATH=str(BASE_DIR))
    try:
        done = subprocess.run([sys.executable, "-c", _PROBE], cwd=str(BASE_DIR), env=env,  # nosec B603 - fixed argv
                              capture_output=True, text=True, timeout=120, check=True)
        return json.loads(done.stdout.strip().splitlines()[-1])
    except Exception as exc:  # noqa: BLE001
        print(f"[launch] Could not read the dashboard's settings ({exc}); assuming its defaults")
        return {"host": os.environ.get("ICDEV_DASHBOARD_HOST") or "0.0.0.0",  # nosec B104
                "port": int(os.environ.get("ICDEV_DASHBOARD_PORT") or "5050"), "refusal": ""}


def _connect_host(bind_host: str) -> str:
    """The address to reach a server bound to *bind_host* from this machine."""
    return {"0.0.0.0": "127.0.0.1", "": "127.0.0.1", "::": "::1"}.get(bind_host, bind_host)  # nosec B104


def _describe_address(bind_host: str, port: int) -> str:
    host = _connect_host(bind_host)
    url = f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"
    if host == bind_host:
        return url
    return f"{url} (listening on ALL interfaces, {bind_host or '0.0.0.0'}:{port})"


def _stop_stack() -> None:
    """Stop the running ICDEV stack by VERIFIED pid, never by process name.

    This used to run ``taskkill /f /im python.exe`` (Windows) or
    ``pkill -9 python`` (POSIX): every Python process the user owned, including
    unrelated tooling and -- on a Linux desktop -- the session's own Python
    services (omx-linux-01). ``shutdown_dashboard`` stops the supervisor from
    its pid lock and then its recorded children, on every OS. ICDEV[FT]/[RT]
    and agent workers mid-build are left running, as `/stop` does by default.
    """
    # A subprocess, not an import: this script keeps the repo off sys.path (above).
    cmd = [sys.executable, str(BASE_DIR / "tools" / "genesis" / "shutdown_dashboard.py"),
           "--keep-ft", "--keep-rt"]
    print("[launch] Stopping the running stack by verified pid: shutdown_dashboard.py")
    env = dict(os.environ, PYTHONPATH=str(BASE_DIR))
    done = subprocess.run(cmd, cwd=str(BASE_DIR), env=env, check=False)  # nosec B603 - fixed argv
    if done.returncode != 0:
        print(f"[launch] shutdown_dashboard exit {done.returncode} -- read its report above")
    # Allow processes to release ports/files
    time.sleep(2)


def _check_postgresql() -> bool:
    """Verify PG is accepting connections. Returns True/False."""
    try:
        import psycopg2
        conn = psycopg2.connect(
            host=PG_HOST,
            port=PG_PORT,
            dbname=PG_DB,
            user=PG_USER,
            password=PG_PASSWORD,
            connect_timeout=5,
        )
        conn.close()
        return True
    except Exception as exc:
        print(f"[launch] PostgreSQL check FAILED: {exc}")
        return False


def _start_process(
    script: str,
    stdout_log: Path,
    stderr_log: Path,
    extra_args: list[str] | None = None,
) -> subprocess.Popen:
    """Launch a python script in the background with redirected logs."""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BASE_DIR)
    # Prevent stale bytecode from shadowing edits in long-running processes
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    args = [sys.executable, script]
    if extra_args:
        args.extend(extra_args)

    stdout_log.parent.mkdir(parents=True, exist_ok=True)
    stderr_log.parent.mkdir(parents=True, exist_ok=True)

    with open(stdout_log, "w", encoding="utf-8") as out_fh, \
         open(stderr_log, "w", encoding="utf-8") as err_fh:
        proc = subprocess.Popen(
            args,
            stdout=out_fh,
            stderr=err_fh,
            env=env,
            cwd=str(BASE_DIR),
        )
    return proc


def _poll_health(host: str, port: int, timeout: int = 30) -> bool:
    """Wait for dashboard TCP port to become accepting (Flask is up)."""
    addr = (host, port)
    print(f"[launch] Polling dashboard port {addr} ...")
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(addr, timeout=2):
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def _cleanup_stale_lockfiles() -> None:
    """Remove stale scheduler lockfiles and orphaned kanban PID files."""
    lock = LOG_DIR / "kanban_scheduler.pid"
    if lock.exists():
        lock.unlink(missing_ok=True)
        print("[launch] Removed stale kanban_scheduler.pid lockfile")
    kanban_dir = LOG_DIR / "kanban"
    if kanban_dir.exists():
        for pid_file in kanban_dir.glob("*.pid"):
            pid_file.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Launch ICDEV Dashboard + Kanban Scheduler")
    parser.add_argument("--no-kill", action="store_true", help="Skip stopping the running ICDEV stack")
    parser.add_argument("--wait", type=int, default=30, help="Seconds to wait for dashboard health (default: 30)")
    parser.add_argument("--json", action="store_true", help="Emit JSON status output")
    args = parser.parse_args()

    status: dict = {"ok": False, "dashboard_pid": None, "scheduler_pid": None, "error": None}

    # 1. Kill
    if not args.no_kill:
        _stop_stack()
    else:
        print("[launch] --no-kill set; skipping process termination")

    # 2. PostgreSQL check
    if not _check_postgresql():
        msg = (
            "PostgreSQL is not reachable. "
            f"Host={PG_HOST}:{PG_PORT} DB={PG_DB} User={PG_USER}. "
            "Ensure PG is running and .env credentials are correct."
        )
        status["error"] = msg
        print(f"[launch] ERROR: {msg}")
        if args.json:
            print(json.dumps(status))
        return 1
    print("[launch] PostgreSQL connectivity OK")

    # 3. Clean stale locks
    _cleanup_stale_lockfiles()

    # 4. Start Dashboard
    settings = _probe_settings()
    address = _describe_address(settings["host"], settings["port"])
    dash_stdout = LOG_DIR / "dashboard.log"
    dash_stderr = LOG_DIR / "dashboard_err.log"
    dash_proc = _start_process(
        str(BASE_DIR / "tools" / "dashboard" / "app.py"),
        dash_stdout,
        dash_stderr,
    )
    status["dashboard_pid"] = dash_proc.pid
    print(f"[launch] Dashboard started (PID {dash_proc.pid}) → {address}")
    print(f"[launch] Dashboard logs: {dash_stdout} | {dash_stderr}")

    # 5. Wait for dashboard health
    if _poll_health(_connect_host(settings["host"]), settings["port"], timeout=args.wait):
        print("[launch] Dashboard health check PASSED")
    else:
        msg = f"Dashboard did not respond on /health within {args.wait}s. Check {dash_stderr}"
        status["error"] = msg
        print(f"[launch] WARNING: {msg}")

    # 6. Start Kanban Scheduler. Same false spellings as
    # tools/ops/service_profile.py, which this script does not import (see the
    # sys.path note above). The scheduler re-checks it on its own start.
    if os.environ.get("KANBAN_SCHEDULER_ENABLED", "").strip().lower() in ("0", "false", "no", "off"):
        status["ok"] = True
        print("[launch] Kanban Scheduler disabled (KANBAN_SCHEDULER_ENABLED is false)")
        print(f"  Dashboard       : {address}  (PID {dash_proc.pid})")
        if args.json:
            print(json.dumps(status))
        return 0
    if settings["refusal"]:
        status["error"] = settings["refusal"]
        print(f"[launch] Kanban Scheduler NOT started. {settings['refusal']}")
        print(f"  Dashboard       : {address}  (PID {dash_proc.pid})")
        if args.json:
            print(json.dumps(status))
        return 1
    sched_stdout = LOG_DIR / "kanban_scheduler.log"
    sched_stderr = LOG_DIR / "kanban_scheduler_err.log"
    sched_proc = _start_process(
        str(BASE_DIR / "tools" / "genesis" / "kanban_scheduler.py"),
        sched_stdout,
        sched_stderr,
    )
    status["scheduler_pid"] = sched_proc.pid
    status["ok"] = True
    print(f"[launch] Kanban Scheduler started (PID {sched_proc.pid})")
    print(f"[launch] Scheduler logs: {sched_stdout} | {sched_stderr}")

    # 7. Summary
    print("\n[launch] All services started:")
    print(f"  Dashboard       : {address}  (PID {dash_proc.pid})")
    print(f"  Kanban Scheduler: (PID {sched_proc.pid})")
    if args.json:
        print(json.dumps(status))
    return 0


if __name__ == "__main__":
    sys.exit(main())
