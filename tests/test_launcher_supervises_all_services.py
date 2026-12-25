# CUI // SP-CTI
"""The launcher must fully supervise every service it defines.

A service is only autonomous if all three of these hold:

  1. it is STARTED in ``main()``
  2. it is RESTARTED when the monitor loop sees it exit
  3. it is TERMINATED on shutdown

Missing (1) is how ``pr_watcher`` came to be defined-but-never-started: the
Kanban scheduler kept building and opening PRs while nothing merged them, so
tasks piled up in ``pr_opened`` until the respawn guard withheld everything.
Board throughput went to zero for four days and presented as "the dispatcher
stopped working" — while the dispatcher was idle and correct.

Missing (2) is the same outage with a slower fuse: the service runs until its
first crash and is never seen again.

These are structural assertions over the launcher's AST rather than a live
process test, because starting the real services would bind ports 5050/5100 and
fight the running instance.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).resolve().parents[1] / "tools" / "genesis" / "launcher.py"


def _module() -> ast.Module:
    return ast.parse(LAUNCHER.read_text(encoding="utf-8"))


def _main_fn(mod: ast.Module) -> ast.FunctionDef:
    for node in mod.body:
        if isinstance(node, ast.FunctionDef) and node.name == "main":
            return node
    raise AssertionError("launcher.py defines no main()")


def _service_starters(mod: ast.Module) -> set[str]:
    """Every ``_start_*`` helper defined at module scope."""
    return {
        n.name
        for n in mod.body
        if isinstance(n, ast.FunctionDef) and n.name.startswith("_start_")
    }


def _calls_in(node: ast.AST) -> list[str]:
    return [
        c.func.id
        for c in ast.walk(node)
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
    ]


def _startup_calls(main_fn: ast.FunctionDef) -> list[str]:
    """Calls in the startup sequence only.

    Deliberately excludes the ``try``/``while`` monitor block: a service that is
    *only* referenced from the restart branch is never started in the first
    place, and counting those call sites would make this test vacuous.
    """
    out: list[str] = []
    for stmt in main_fn.body:
        if isinstance(stmt, (ast.Try, ast.While)):
            continue
        out.extend(_calls_in(stmt))
    return out


def _shutdown_lists(main_fn: ast.FunctionDef) -> list[set[str]]:
    """Every ``for proc in [...]`` process list in main()."""
    return [
        {e.id for e in node.iter.elts if isinstance(e, ast.Name)}
        for node in ast.walk(main_fn)
        if isinstance(node, ast.For) and isinstance(node.iter, ast.List)
    ]


def _proc_vars(main_fn: ast.FunctionDef) -> dict[str, str]:
    """Map ``_start_x`` -> the process variable its result is bound to.

    Matches ``proc_var, log_var = _start_x()``.
    """
    out: dict[str, str] = {}
    for node in ast.walk(main_fn):
        if not isinstance(node, ast.Assign):
            continue
        call = node.value
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)):
            continue
        if not call.func.id.startswith("_start_"):
            continue
        target = node.targets[0]
        if isinstance(target, ast.Tuple) and target.elts:
            first = target.elts[0]
            if isinstance(first, ast.Name):
                out.setdefault(call.func.id, first.id)
    return out


STARTERS = sorted(_service_starters(_module()))


def test_launcher_defines_services():
    """Guard the guard: if this list ever empties, the tests below go vacuous."""
    assert len(STARTERS) >= 5, STARTERS


def _children_table(mod: ast.Module) -> list[tuple[str, str]]:
    """(service name, starter) from the module-level ``_CHILDREN`` table (svc-core-01)."""
    for node in mod.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_CHILDREN" for t in node.targets):
            return [(e.elts[0].value, e.elts[1].id) for e in node.value.elts]
    raise AssertionError("launcher.py defines no _CHILDREN table")


@pytest.mark.parametrize("starter", STARTERS)
def test_every_service_is_in_the_supervised_table(starter):
    """Started, restarted and terminated are now ONE loop each over ``_CHILDREN``,
    so a helper that is not in the table is a service that never runs."""
    assert starter in {s for _n, s in _children_table(_module())}, (
        f"{starter}() is defined but absent from _CHILDREN -- the supervisor never runs it")


def test_the_table_the_profiles_and_the_status_report_name_the_same_services():
    from tools.genesis import supervisor_status
    from tools.ops import service_profile

    names = [n for n, _s in _children_table(_module())]
    assert names == list(service_profile.SUPERVISED)
    assert names == [s.name for s in supervisor_status.SERVICES]


def test_main_starts_polls_restarts_and_terminates_through_the_table():
    main_fn = _main_fn(_module())
    startup = _startup_calls(main_fn)
    loops = [n for n in ast.walk(main_fn) if isinstance(n, ast.While)]
    assert "start" in startup, "main() does not start the selected children"
    assert loops and "start" in {c for loop in loops for c in _calls_in(loop)}, "no restart in the monitor loop"
    attrs = {n.func.attr for n in ast.walk(main_fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert {"poll", "terminate", "wait", "kill"} <= attrs


def _service_signatures(mod: ast.Module) -> dict[str, tuple[str | None, str]]:
    """``_start_x`` -> (its _kill_stale_instances fragment, its Popen argv joined)."""
    out: dict[str, tuple[str | None, str]] = {}
    for node in mod.body:
        if not (isinstance(node, ast.FunctionDef) and node.name.startswith("_start_")):
            continue
        fragment: str | None = None
        argv = ""
        for call in ast.walk(node):
            if not isinstance(call, ast.Call):
                continue
            fn = call.func
            if isinstance(fn, ast.Name) and fn.id == "_kill_stale_instances":
                if call.args and isinstance(call.args[0], ast.Constant):
                    fragment = call.args[0].value
            elif isinstance(fn, ast.Attribute) and fn.attr == "Popen":
                for arg in call.args:
                    if isinstance(arg, ast.List):
                        argv = " ".join(
                            e.value for e in arg.elts
                            if isinstance(e, ast.Constant) and isinstance(e.value, str)
                        )
        out[node.name] = (fragment, argv)
    return out


def test_no_service_kill_fragment_matches_another_service():
    """A stale-kill fragment must identify exactly one service.

    ``_kill_stale_instances`` substring-matches, so an under-specified fragment
    takes down a sibling. Real instance: ``"genesis/daemon.py"`` is a substring
    of ``tools/proposal_genesis/daemon.py``, so every restart of the Genesis
    daemon also killed the healthy Proposal Genesis daemon — which the monitor
    loop then restarted, turning one crash into two.
    """
    sigs = _service_signatures(_module())
    collisions = []
    for starter, (fragment, _) in sigs.items():
        if not fragment:
            continue
        for other, (_, argv) in sigs.items():
            if other == starter or not argv:
                continue
            if fragment in argv:
                collisions.append(f"{starter}'s fragment {fragment!r} matches {other} ({argv!r})")
    assert not collisions, "under-specified stale-kill fragment(s):\n  " + "\n  ".join(collisions)


DECOY_PROBE = r'''
import importlib.util, subprocess, sys, time

spec = importlib.util.spec_from_file_location("_launcher", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)          # note: launcher chdir()s at import
from tools.compat.platform_utils import find_pids_by_cmdline

SENTINEL = "zzsentinel_not_a_real_service"
decoy = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(30)  # " + SENTINEL])
try:
    for _ in range(50):
        if decoy.pid in find_pids_by_cmdline(SENTINEL):
            break
        time.sleep(0.1)
    else:
        print("INCONCLUSIVE decoy never appeared"); raise SystemExit(0)
    # The naive matcher sees it; the launcher's predicate must spare it.
    print("SPARED" if mod._is_inline_snippet(decoy.pid, SENTINEL) else "WOULD_KILL")
finally:
    decoy.kill()
'''


def test_a_shell_merely_mentioning_a_service_is_not_killed():
    """``-c`` snippets that name a service must not be treated as that service.

    ``find_pids_by_cmdline`` substring-matches the joined command line, so a
    shell running ``bash -c '... pr_watcher ...'`` matches a service it only
    mentions. Measured on the live process table: the fragment "pr_watcher"
    matched 5 processes, 4 of them diagnostic shells. The same held for
    "kanban_scheduler.py" and "tools/dashboard/app.py" (4 matched, 3 spurious).

    Runs out-of-process because launcher.py calls os.chdir() at import, which
    would relocate the whole pytest session.
    """
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-c", DECOY_PROBE, str(LAUNCHER)],
        capture_output=True, text=True, timeout=120,
        cwd=str(LAUNCHER.parents[2]),
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    if "INCONCLUSIVE" in out:
        pytest.skip("decoy process was not observable on this host")
    assert "SPARED" in out, (
        "a process that merely mentions the service in a -c snippet would be "
        f"killed:\n{out[-1500:]}"
    )


def test_postgres_readiness_is_awaited_before_services_start():
    """PG-dependent services must not boot into a recovering database.

    With ICDEV_PG_NO_FALLBACK=true a service that connects during recovery dies
    on "the database system is starting up" and crash-loops until PG settles.
    """
    mod = _module()
    main_fn = _main_fn(mod)
    names = [n.name for n in mod.body if isinstance(n, ast.FunctionDef)]
    assert "_wait_for_postgres" in names, "launcher defines no PG readiness wait"

    body_calls = [
        (i, c.func.id)
        for i, stmt in enumerate(main_fn.body)
        if not isinstance(stmt, (ast.Try, ast.While))
        for c in ast.walk(stmt)
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
    ]
    wait_at = [i for i, n in body_calls if n == "_wait_for_postgres"]
    start_at = [i for i, n in body_calls if n == "start"]
    assert wait_at, "_wait_for_postgres() is defined but never called in main()"
    assert start_at and min(wait_at) < min(start_at), (
        "_wait_for_postgres() must run before the first service starts"
    )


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


@pytest.mark.skipif(not hasattr(__import__("signal"), "SIGKILL"), reason="POSIX signals")
def test_the_production_profile_starts_only_the_dashboard_and_sigterm_stops_it(tmp_path):
    children = _run_probe(tmp_path, "production")
    assert list(children) == ["dashboard"], f"production started {list(children)}"
    assert not _alive(int(children["dashboard"])), "SIGTERM left the dashboard running (orphaned)"


@pytest.mark.skipif(not hasattr(__import__("signal"), "SIGKILL"), reason="POSIX signals")
def test_sigterm_stops_every_child_of_the_full_profile(tmp_path):
    children = _run_probe(tmp_path, "full")
    assert set(children) == {"dashboard", "genesis_daemon", "proposal_genesis", "kanban_scheduler",
                             "pr_watcher", "trading_dashboard"}
    orphans = [n for n, pid in children.items() if _alive(int(pid))]
    assert not orphans, f"systemctl stop (SIGTERM) orphaned: {orphans}"
