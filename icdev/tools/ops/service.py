# CUI // SP-CTI
"""Start, stop and inspect ICDEV's services with no Claude Code present (svc-cli-01).

The start/stop ORDER lived only in ``.claude/commands/start.md`` and ``stop.md``,
so a production host without Claude Code had no way to bring ICDEV up the
supported way. This is that order as a command; the slash commands now call it.

    icdev service start   [--profile NAME] [--dry-run] [--no-init-db]
    icdev service stop    [--dry-run]
    icdev service status  [--json]
    icdev service enable  # start at boot (systemd user units), then start now
    icdev service disable # stop starting at boot
    icdev service install [--no-deps] [--migrate] [--start] [--profile NAME] [--dry-run]
    (or: python -m tools.ops.service <action>)

start:  prepare (stale PG backends, interrupted kanban tasks, DB schema)
        -> the supervisor, which runs the profile's supervised children
        -> the profile's unsupervised services (portal, poll trigger).
stop:   the supervisor and its children (tools/genesis/shutdown_dashboard.py),
        then the unsupervised services.
install: first-time setup (svc-fu-01) -- dependencies, directories, an empty
        PostgreSQL bootstrapped from the snapshot, both databases' schema, a health
        check; --migrate applies pending migrations, --start then runs start.

WHICH services is the profile -- args/services.yaml, ICDEV_SERVICE_PROFILE.
When the systemd unit owns the supervisor (``icdev service enable``), start and
stop go through ``systemctl --user`` so the unit and a hand-started copy never
fight; the unit runs ``prepare`` / ``start-unsupervised`` / ``stop-unsupervised``
itself. Every step is an existing ICDEV CLI run as a subprocess: this module
only fixes the order.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# kax-conflict-05: run by path, sys.path[0] is this file's own directory -- bootstrap the import root first.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from icdev.core.paths import repo_root  # noqa: E402

ROOT = repo_root(__file__)
UNIT = "icdev-genesis.service"
TIMER = "icdev-genesis.timer"
PROXY_UNITS = ("icdev-proxy.service", "icdev-egress.service")


def _load_env() -> None:
    """The checkout's .env, as every ICDEV CLI loads it; the process env wins."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env", override=False)


def _run(argv: list, dry_run: bool = False, check: bool = False, quiet: bool = False) -> dict:
    """One step: an ICDEV CLI (python -m / path) or systemctl, run from the checkout."""
    if argv and argv[0] == "python":
        argv = [sys.executable, *argv[1:]]
    shown = " ".join(str(a) for a in argv).replace(sys.executable, "python")
    if dry_run:
        print(f"[dry-run] $ {shown}")
        return {"step": shown, "rc": 0, "dry_run": True}
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(argv, cwd=str(ROOT), env=env, capture_output=True, text=True)  # nosec B603 -- fixed argv
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if not quiet:
        print(f"$ {shown}  -> exit {proc.returncode}")
        for line in (out.splitlines()[-6:] if out else []):
            print(f"    {line}")
        if proc.returncode != 0 and err:
            for line in err.splitlines()[-4:]:
                print(f"    ! {line}")
    if check and proc.returncode != 0:
        raise SystemExit(proc.returncode)
    return {"step": shown, "rc": proc.returncode, "stdout": out[-2000:], "stderr": err[-2000:]}


def _systemctl(*args: str) -> list:
    return ["systemctl", "--user", *args]


def _unit_owns_supervisor() -> bool:
    """True when the systemd user unit is installed AND enabled to start at boot."""
    if not shutil.which("systemctl"):
        return False
    r = subprocess.run(_systemctl("is-enabled", TIMER), capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip() == "enabled"


def _profile(name: str | None):
    from tools.ops.service_profile import ProfileError, resolve

    try:
        return resolve(name)
    except ProfileError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


# --- the steps --------------------------------------------------------------

def prepare(dry_run: bool = False, init_db: bool = True, profile=None) -> list:
    """Make a clean start possible: free stale PG locks, re-queue interrupted tasks, schema.

    The portal reads the platform database, so a profile that runs the portal also
    gets its (idempotent) schema step (svc-fu-02).
    """
    steps = [_run(["python", "-m", "tools.ops.pg_stale_cleanup"], dry_run),
             _run(["python", "-m", "tools.kanban.startup_recovery", "--no-notify"], dry_run)]
    if init_db:
        steps.append(_run(["python", "tools/db/init_icdev_db.py"], dry_run, quiet=True))
        if profile is not None and "portal" in profile.unsupervised:
            steps.append(_run(["python", "tools/saas/platform_db.py", "--init"], dry_run, quiet=True))
    return steps


def start_unsupervised(profile, dry_run: bool = False) -> list:
    if not profile.unsupervised:
        return []
    only = [a for name in profile.unsupervised for a in ("--only", name)]
    return [_run(["python", "-m", "tools.genesis.unsupervised_services", "--start", *only], dry_run)]


def stop_unsupervised(dry_run: bool = False) -> list:
    # every unsupervised service, not just the profile's: a profile switch must not strand one
    return [_run(["python", "-m", "tools.genesis.unsupervised_services", "--stop"], dry_run)]


def start(profile_name: str | None = None, dry_run: bool = False, init_db: bool = True) -> int:
    profile = _profile(profile_name)
    if profile_name:
        os.environ["ICDEV_SERVICE_PROFILE"] = profile.name  # the supervisor reads it from the env
    print(f"ICDEV service start -- profile {profile.name}: "
          f"supervised {', '.join(profile.supervised) or '-'}; unsupervised {', '.join(profile.unsupervised) or '-'}")
    if _unit_owns_supervisor() and not profile_name:
        # the unit's ExecStartPre/Post run prepare and the unsupervised services
        r = _run(_systemctl("start", UNIT), dry_run)
        return r["rc"]
    if _unit_owns_supervisor():
        print("note: --profile given, so starting directly rather than through the systemd unit")
    prepare(dry_run, init_db, profile)
    sup = _run(["python", "tools/genesis/supervisor_status.py", "--ensure"], dry_run)
    start_unsupervised(profile, dry_run)
    return sup["rc"]


def stop(dry_run: bool = False) -> int:
    if _unit_owns_supervisor():
        r = _run(_systemctl("stop", UNIT), dry_run)
        stop_unsupervised(dry_run)  # also run by the unit's ExecStopPost; idempotent
        return r["rc"]
    r = _run(["python", "tools/genesis/shutdown_dashboard.py"] + (["--dry-run"] if dry_run else []))
    stop_unsupervised(dry_run)
    return r["rc"]


#: The directories /install created by hand (.claude/commands/install.md step 2).
INSTALL_DIRS = ("data", ".tmp/sessions", ".tmp/test_runs/screenshots", "agents", "memory/logs", "specs")


def install(dry_run: bool = False, deps: bool = True, start_after: bool = False,
            profile_name: str | None = None, migrate: bool = False) -> int:
    """First-time setup, every step idempotent. A failed step stops the install.

    Schema: an EMPTY PostgreSQL database is built by tools/db/bootstrap_pg.py (the
    consolidated snapshot plus the migrations newer than it) -- the historical chain
    does not replay on a fresh database. Then the init modules, which declare the
    current shape. Pending migrations on an existing database are applied only with
    ``migrate=True``: install.md ran ``migrate --up`` and hid its failure behind
    ``|| echo``; here it is reported, and applying it is the operator's call.

    The compliance smoke suite in install.md is not here: it writes a test project
    into the database, which a production install must not do.
    """
    _profile(profile_name)  # refuse an undeclared profile before changing anything
    if deps and not _required(["python", "-m", "pip", "install", "-r", "requirements.txt"], dry_run):
        return 1
    _make_dirs(dry_run)
    if _backend() == "postgresql" and _pg_is_empty(dry_run):
        if not _required(["python", "tools/db/bootstrap_pg.py"], dry_run):
            return 1
    for argv in (["python", "tools/db/init_icdev_db.py"],
                 ["python", "tools/saas/platform_db.py", "--init"]):
        if not _required(argv, dry_run):
            return 1
    if migrate:
        if not _required(["python", "tools/db/migrate.py", "--up"], dry_run):
            return 1
    else:
        pending = _json_or_text(_run(["python", "tools/db/migrate.py", "--status", "--json"], dry_run, quiet=True))
        if isinstance(pending, dict) and pending.get("pending_count"):
            print(f"migrations: {pending['pending_count']} pending -- review with "
                  "'python tools/db/migrate.py --status', apply with 'icdev service install --migrate'")
    health = _run(["python", "tools/testing/health_check.py", "--json"], dry_run, quiet=True)
    print(f"health check: exit {health['rc']}" + ("" if health["rc"] == 0 else " (see: python tools/testing/health_check.py)"))
    if start_after:
        return start(profile_name, dry_run)
    print("installed. start it with: icdev service start   (at boot: icdev service enable)")
    return 0


def _backend() -> str:
    out = _run(["python", "-c", "from tools.db.storage import get_backend; print(get_backend())"], quiet=True)
    return (out.get("stdout") or "").strip().lower()


def _pg_is_empty(dry_run: bool) -> bool:
    """True only when bootstrap_pg reports no schema at all (it marks, never builds, a populated one)."""
    state = _json_or_text(_run(["python", "tools/db/bootstrap_pg.py", "--check", "--json"], quiet=True))
    return isinstance(state, dict) and not state.get("bootstrapped") and not state.get("partial") \
        and not state.get("tables")


def _required(argv: list, dry_run: bool) -> bool:
    if _run(argv, dry_run)["rc"] == 0:
        return True
    print(f"install stopped: '{' '.join(argv)}' failed", file=sys.stderr)
    return False


def _make_dirs(dry_run: bool) -> None:
    for rel in INSTALL_DIRS:
        if dry_run:
            print(f"[dry-run] mkdir -p {rel}")
        else:
            (ROOT / rel).mkdir(parents=True, exist_ok=True)


def status(as_json: bool = False) -> int:
    sup = _run(["python", "tools/genesis/supervisor_status.py", "--json"], quiet=True)
    uns = _run(["python", "-m", "tools.genesis.unsupervised_services", "--status", "--json"], quiet=True)
    units = {}
    if shutil.which("systemctl"):
        for unit in (TIMER, UNIT, *PROXY_UNITS):
            active = subprocess.run(_systemctl("is-active", unit), capture_output=True, text=True).stdout.strip()
            enabled = subprocess.run(_systemctl("is-enabled", unit), capture_output=True, text=True).stdout.strip()
            units[unit] = {"active": active or "unknown", "enabled": enabled or "not-found"}
    report = {"supervisor": _json_or_text(sup), "unsupervised": _json_or_text(uns), "units": units,
              "boot": "systemd unit" if _unit_owns_supervisor() else "not enabled (run: icdev service enable)",
              "front_door": _front_door(), "egress": _egress()}
    if as_json:
        print(json.dumps(report, indent=2, default=str))
        return 0
    print(_run(["python", "tools/genesis/supervisor_status.py"], quiet=True)["stdout"])
    print()
    print("Unsupervised services:")
    for row in report["unsupervised"] if isinstance(report["unsupervised"], list) else []:
        print(f"  {row.get('name', '?'):14} {_unsupervised_state(row)}")
    if units:
        print()
        print("systemd user units:")
        for unit, st in units.items():
            print(f"  {unit:24} {st['active']:10} {st['enabled']}")
    print()
    print(f"Start at boot: {report['boot']}")
    front = report["front_door"]
    if front:
        entries = ", ".join(f"{front['url'].rsplit(':', 1)[0]}:{p}" for e in front.get("entry_points", []) for p in e["ports"])
        print(f"Front door:    {front['url']}" + (f"   (stable entry point: {entries})" if entries else ""))
    if report["egress"]:
        print(f"LLM egress:    {report['egress']}")
    return 0


def _unsupervised_state(row: dict) -> str:
    """unsupervised_services --status --json reports running pids, not a state word."""
    pids = row.get("pids") or []
    return f"up (pid {', '.join(str(p) for p in pids)})" if pids else "down"


def _front_door() -> dict | None:
    """The proxy's current public URL, discovered -- never configured (rpx-ops-03)."""
    shown = _json_or_text(_run(["python", "tools/proxy/caddy_port.py", "--show", "--json"], quiet=True))
    if isinstance(shown, dict) and shown.get("url"):
        return {"url": shown["url"], "entry_points": shown.get("entry_points", [])}
    published = Path.home() / ".config" / "icdev-proxy" / "front_url"  # admin API down: the last published URL
    if published.exists():
        return {"url": published.read_text(encoding="utf-8").strip(), "entry_points": [], "stale_ok": True}
    return None


def _egress() -> str | None:
    shown = _json_or_text(_run(["python", "tools/proxy/squid_port.py", "--show", "--json"], quiet=True))
    return shown.get("published_url") if isinstance(shown, dict) else None


def _json_or_text(step: dict):
    try:
        return json.loads(step.get("stdout") or "null")
    except ValueError:
        return step.get("stdout")


def enable(dry_run: bool = False) -> int:
    """Install the supervisor's systemd user units (pinned to THIS interpreter) and start them."""
    flags = ["--dry-run"] if dry_run else ["--enable"]
    r = _run(["python", "-m", "tools.genesis.install_units", "--platform", "linux", *flags])
    if r["rc"] == 0 and not dry_run:
        print("ICDEV now starts at boot (linger keeps it up without a login: loginctl enable-linger $USER)")
    return r["rc"]


def disable(dry_run: bool = False) -> int:
    return _run(_systemctl("disable", "--now", TIMER), dry_run)["rc"]


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(prog="icdev service", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="action", required=True)
    p_start = sub.add_parser("start", help="prepare, start the supervisor and the profile's services")
    p_start.add_argument("--profile", help="override ICDEV_SERVICE_PROFILE for this start")
    p_start.add_argument("--no-init-db", action="store_true", help="skip the (idempotent) schema step")
    p_start.add_argument("--dry-run", action="store_true")
    p_stop = sub.add_parser("stop", help="stop the supervisor, its children and the unsupervised services")
    p_stop.add_argument("--dry-run", action="store_true")
    p_status = sub.add_parser("status", help="what is running, against the active profile")
    p_status.add_argument("--json", action="store_true")
    p_inst = sub.add_parser("install", help="first-time setup: deps, directories, database schema, health check")
    p_inst.add_argument("--no-deps", action="store_true", help="skip pip install (air-gapped: install wheels first)")
    p_inst.add_argument("--migrate", action="store_true", help="also apply pending migrations (reported otherwise)")
    p_inst.add_argument("--start", action="store_true", help="run 'start' once installed")
    p_inst.add_argument("--profile", help="the profile --start uses (default: ICDEV_SERVICE_PROFILE)")
    p_inst.add_argument("--dry-run", action="store_true")
    for name, text in (("enable", "start at boot (systemd user units) and now"), ("disable", "stop starting at boot")):
        sub.add_parser(name, help=text).add_argument("--dry-run", action="store_true")
    # used by the systemd unit (ExecStartPre / ExecStartPost / ExecStopPost)
    p_prep = sub.add_parser("prepare", help=argparse.SUPPRESS)
    p_prep.add_argument("--no-init-db", action="store_true")
    sub.add_parser("start-unsupervised", help=argparse.SUPPRESS)
    sub.add_parser("stop-unsupervised", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    _load_env()
    if args.action == "start":
        return start(args.profile, args.dry_run, not args.no_init_db)
    if args.action == "stop":
        return stop(args.dry_run)
    if args.action == "status":
        return status(args.json)
    if args.action == "install":
        return install(args.dry_run, not args.no_deps, args.start, args.profile, args.migrate)
    if args.action == "enable":
        return enable(args.dry_run)
    if args.action == "disable":
        return disable(args.dry_run)
    if args.action == "prepare":
        prepare(init_db=not args.no_init_db, profile=_profile(None))
        return 0  # a failed preparation step must not keep ICDEV down
    if args.action == "start-unsupervised":
        start_unsupervised(_profile(None))
        return 0
    stop_unsupervised()
    return 0


if __name__ == "__main__":
    sys.exit(main())
