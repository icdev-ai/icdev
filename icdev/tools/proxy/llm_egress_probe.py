# CUI // SP-CTI
"""Prove ICDEV's LLM traffic leaves ONLY through the egress proxy (rpx-egr-04).

A configuration that names a proxy proves nothing about where the bytes went.
This probe makes REAL LLM calls through ``LLMRouter`` and checks the proxy's own
access log:

  through_proxy    a call succeeds AND a new access.log line names its upstream
  env_untouched    ICDEV set no process-wide HTTPS_PROXY (proxy scoped to LLM clients)
  no_direct_path   with the proxy pointed at a CLOSED port the call must FAIL --
                   success would mean a client reached the model directly
  rotation_followed  (--rotate) squid_port.py moves the proxy, and the next call in
                   the SAME process goes through the new port with no restart

    python tools/proxy/llm_egress_probe.py --json
    python tools/proxy/llm_egress_probe.py --function openai_compat_local --rotate

Reads ICDEV's .env like every ICDEV CLI, so it sees the dashboard's
ICDEV_LLM_PROXY_CMD. Exit 0 all pass, 1 a check failed, 2 could not run.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
from pathlib import Path

# kax-conflict-05: run by path, sys.path[0] is this file's own directory -- bootstrap the import root first.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from icdev.core.paths import repo_root  # noqa: E402

_REPO = repo_root(__file__)
DEFAULT_LOG = Path.home() / ".local" / "state" / "icdev-egress" / "access.log"
PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")


def _result(name: str, status: str, detail: str) -> dict:
    return {"check": name, "status": status, "detail": detail}


def _log_size(log: Path) -> int:
    return log.stat().st_size if log.exists() else 0


def _new_lines(log: Path, since: int) -> list[str]:
    if not log.exists():
        return []
    with log.open("rb") as fh:
        fh.seek(since)
        return fh.read().decode("utf-8", "replace").splitlines()


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]  # released on close: nothing listens there


def _call(router, function: str):
    from tools.llm.provider import LLMRequest

    # A fresh nonce per call: a router response-cache hit would answer without
    # egress at all and fake both a pass and a "no direct path".
    nonce = secrets.token_hex(6)
    req = LLMRequest(messages=[{"role": "user", "content": f"Reply with the single word: pong ({nonce})"}],
                     max_tokens=8, temperature=0.0, skip_injection_scan=True)
    return router.invoke(function, req, max_retries=0)


def _served_through(router, function: str, log: Path) -> tuple[bool, str]:
    before = _log_size(log)
    try:
        resp = _call(router, function)
    except Exception as exc:  # noqa: BLE001 -- the probe reports, never raises
        return False, f"call failed: {type(exc).__name__}: {str(exc)[:200]}"
    lines = [ln for ln in _new_lines(log, before) if "TCP_DENIED" not in ln]
    if not lines:
        return False, f"call answered by {resp.model_id!r} but {log} gained no line -- it did NOT go through the proxy"
    return True, f"{resp.model_id!r} answered; proxy logged: {lines[-1][:160]}"


def check_through(router, function, log):
    ok, detail = _served_through(router, function, log)
    return _result("through_proxy", "pass" if ok else "fail", detail)


def check_env_untouched(baseline: dict):
    changed = {v: os.environ.get(v) for v in PROXY_VARS if os.environ.get(v) != baseline.get(v)}
    return _result("env_untouched", "fail" if changed else "pass",
                   f"process env changed: {changed}" if changed else "no process-wide proxy variable set by ICDEV")


def check_no_direct_path(router, function):
    from tools.llm import proxy_resolver

    saved = {k: os.environ.get(k) for k in ("ICDEV_LLM_PROXY_CMD", "ICDEV_LLM_PROXY")}
    bogus = f"http://127.0.0.1:{_closed_port()}"
    os.environ["ICDEV_LLM_PROXY_CMD"] = f"echo {bogus}"
    proxy_resolver._reset_for_tests()
    try:
        resp = _call(router, function)
        return _result("no_direct_path", "fail",
                       f"proxy at closed {bogus} yet {resp.model_id!r} answered -- a DIRECT path exists")
    except Exception as exc:  # noqa: BLE001 -- failure is the expected outcome
        return _result("no_direct_path", "pass", f"proxy at closed {bogus}: call refused ({type(exc).__name__})")
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        proxy_resolver._reset_for_tests()


def check_rotation(router, function, log, squid_port_args: list[str]):
    from tools.llm import proxy_resolver

    out = subprocess.run([sys.executable, str(_REPO / "tools" / "proxy" / "squid_port.py"), "--rotate", "--json",
                          *squid_port_args], capture_output=True, text=True, timeout=120)  # nosec B603 -- fixed argv
    if out.returncode != 0:
        return _result("rotation_followed", "fail", f"squid_port.py --rotate exit {out.returncode}: {out.stderr[:200]}")
    moved = json.loads(out.stdout)
    proxy_resolver._reset_for_tests()  # drop the TTL cache instead of sleeping it out
    resolved = proxy_resolver.resolve_llm_proxy(router._config)
    if resolved != moved["url"]:
        return _result("rotation_followed", "fail", f"moved to {moved['url']} but ICDEV resolves {resolved}")
    ok, detail = _served_through(router, function, log)
    return _result("rotation_followed", "pass" if ok else "fail",
                   f"{moved['old_port']} -> {moved['new_port']} with no restart; {detail}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--function", default="openai_compat_local", help="routing function to call")
    ap.add_argument("--access-log", type=Path, default=DEFAULT_LOG)
    ap.add_argument("--rotate", action="store_true", help="also rotate the proxy port and re-check")
    ap.add_argument("--squid-port-arg", action="append", default=[], help="extra arg for squid_port.py (repeatable)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    from dotenv import load_dotenv

    load_dotenv(_REPO / ".env")
    from tools.llm.proxy_resolver import resolve_llm_proxy
    from tools.llm.router import LLMRouter

    baseline = {v: os.environ.get(v) for v in PROXY_VARS}
    router = LLMRouter()
    proxy = resolve_llm_proxy(router._config)
    if not proxy:
        print(json.dumps({"exit": 2, "error": "no egress proxy configured (ICDEV_LLM_PROXY_CMD / ICDEV_LLM_PROXY)"}))
        return 2
    results = [check_through(router, args.function, args.access_log), check_env_untouched(baseline),
               check_no_direct_path(router, args.function)]
    if args.rotate:
        results.append(check_rotation(router, args.function, args.access_log, args.squid_port_arg))
    code = 1 if any(r["status"] == "fail" for r in results) else 0
    if args.json:
        print(json.dumps({"proxy": proxy, "function": args.function, "exit": code, "checks": results}, indent=2))
    else:
        print(f"egress proxy {proxy}, function {args.function}")
        for r in results:
            print(f"[{r['status'].upper():4}] {r['check']:<17} {r['detail']}")
        print(f"exit {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
