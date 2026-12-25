# CUI // SP-CTI
"""Show, set or rotate the port of the Squid LLM egress proxy (rpx-egr-03).

ICDEV sends every LLM call through a forward proxy whose port may change. This
tool moves it make-before-break, so in-flight and new LLM calls never see a
refused port:

  1. add the new ``http_port`` beside the old one, ``squid -k reconfigure``,
     wait until the new port accepts;
  2. publish the new URL to the egress URL file, which ICDEV follows on every
     call via ``ICDEV_LLM_PROXY_CMD="cat <file>"`` (tools/llm/proxy_resolver.py);
  3. wait out the resolver's cache (``--drain``, default 3s > the 2s TTL);
  4. drop the old port, reconfigure, confirm it refuses.

    python tools/proxy/squid_port.py --show --json
    python tools/proxy/squid_port.py --rotate --range 3100-3199
    python tools/proxy/squid_port.py --set 3142

Only the line marked ``# icdev-egress-port`` is touched. Stdlib only.
Exit 0 ok, 1 refused (bad config / port), 2 squid could not be driven.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

MARK = "# icdev-egress-port"
DEFAULT_CONF = Path.home() / ".config" / "icdev-proxy" / "squid.conf"
DEFAULT_URL_FILE = Path.home() / ".config" / "icdev-proxy" / "egress_url"
DEFAULT_RANGE = (3100, 3199)
_LINE = re.compile(r"^http_port\s+(?P<host>[\w.:\[\]]+?):(?P<port>\d+)\s+" + re.escape(MARK) + r"\s*$")


class SquidUnavailable(RuntimeError):
    """squid could not be reconfigured, or never opened the port."""


def marked_ports(text: str) -> list[tuple[str, int]]:
    """(host, port) of every marked http_port line, in file order."""
    return [(m["host"], int(m["port"])) for m in map(_LINE.match, text.splitlines()) if m]


def with_ports(text: str, host: str, ports: list[int]) -> str:
    """``text`` with the marked lines replaced by one marked line per port, in place."""
    out, placed = [], False
    for line in text.splitlines():
        if _LINE.match(line):
            if not placed:
                out += [f"http_port {host}:{p}  {MARK}" for p in ports]
                placed = True
            continue
        out.append(line)
    if not placed:
        raise LookupError(f"no `http_port ... {MARK}` line in the squid config")
    return "\n".join(out) + "\n"


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _listening(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def _reconfigure(squid: str, conf: Path) -> None:
    try:
        out = subprocess.run([squid, "-k", "reconfigure", "-f", str(conf)],  # nosec B603 -- fixed argv
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SquidUnavailable(f"{squid} -k reconfigure: {exc}") from exc
    if out.returncode != 0:
        raise SquidUnavailable(f"{squid} -k reconfigure exited {out.returncode}: {out.stderr.strip()[:300]}")


def _wait(host: str, port: int, want_open: bool, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _listening(host, port) == want_open:
            return True
        time.sleep(0.2)
    return False


def show(conf: Path, url_file: Path) -> dict:
    ports = marked_ports(conf.read_text(encoding="utf-8"))
    if not ports:
        raise LookupError(f"no `http_port ... {MARK}` line in {conf}")
    url = url_file.read_text(encoding="utf-8").strip() if url_file.exists() else ""
    host, port = ports[-1]
    return {"conf": str(conf), "ports": [p for _, p in ports], "listening": _listening(host, port),
            "url_file": str(url_file), "published_url": url,
            "consistent": url == f"http://{host}:{port}" and len(ports) == 1}


def set_port(conf: Path, url_file: Path, port: int, squid: str = "squid", drain: float = 3.0) -> dict:
    if not 1024 <= port <= 65535:
        raise ValueError(f"port {port} outside 1024-65535")
    text = conf.read_text(encoding="utf-8")
    ports = marked_ports(text)
    if not ports:
        raise LookupError(f"no `http_port ... {MARK}` line in {conf}")
    host, old = ports[-1]
    if port == old:
        raise ValueError(f"squid already listens on {port}")
    # 1. make: listen on both
    _atomic_write(conf, with_ports(text, host, [old, port]))
    try:
        _reconfigure(squid, conf)
        if not _wait(host, port, want_open=True):
            raise SquidUnavailable(f"squid never opened {host}:{port}; config restored to {old}")
    except SquidUnavailable:
        _atomic_write(conf, text)  # the published URL was never changed
        try:
            _reconfigure(squid, conf)
        except SquidUnavailable:
            pass  # the original error is the one to report
        raise
    # 2. publish
    url = f"http://{host}:{port}"
    _atomic_write(url_file, url + "\n")
    # 3. drain callers still holding the old URL
    time.sleep(max(0.0, drain))
    # 4. break: drop the old port
    _atomic_write(conf, with_ports(text, host, [port]))
    _reconfigure(squid, conf)
    closed = _wait(host, old, want_open=False)
    return {"old_port": old, "new_port": port, "url": url, "old_port_closed": closed}


def pick_port(current: int | None, low: int, high: int, is_free=lambda p: not _listening("127.0.0.1", p)) -> int:
    candidates = [p for p in range(low, high + 1) if p != current]
    while candidates:
        port = secrets.choice(candidates)
        if is_free(port):
            return port
        candidates.remove(port)
    raise LookupError(f"no free port in {low}-{high}")


def _parse_range(text: str) -> tuple[int, int]:
    low, _, high = text.partition("-")
    lo, hi = int(low), int(high or low)
    if lo > hi:
        raise argparse.ArgumentTypeError(f"bad range {text!r}")
    return lo, hi


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--show", action="store_true")
    mode.add_argument("--set", type=int, metavar="PORT")
    mode.add_argument("--rotate", action="store_true")
    ap.add_argument("--range", type=_parse_range, default=DEFAULT_RANGE, metavar="LOW-HIGH")
    ap.add_argument("--conf", type=Path, default=DEFAULT_CONF)
    ap.add_argument("--url-file", type=Path, default=DEFAULT_URL_FILE)
    ap.add_argument("--squid", default="squid", help="squid binary (default: squid on PATH)")
    ap.add_argument("--drain", type=float, default=3.0, help="seconds both ports stay open (> resolver TTL)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.show:
            result = show(args.conf, args.url_file)
        else:
            port = args.set
            if port is None:
                current = marked_ports(args.conf.read_text(encoding="utf-8"))
                port = pick_port(current[-1][1] if current else None, *args.range)
            result = set_port(args.conf, args.url_file, port, args.squid, args.drain)
    except SquidUnavailable as exc:
        print(json.dumps({"error": str(exc)}) if args.json else f"ERROR: {exc}", file=sys.stderr)
        return 2
    except (LookupError, ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}) if args.json else f"REFUSED: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    elif "new_port" in result:
        print(f"egress proxy {result['old_port']} -> {result['new_port']} (published {result['url']}; "
              f"old port {'closed' if result['old_port_closed'] else 'STILL OPEN'})")
    else:
        print(f"egress proxy port(s) {result['ports']}, published {result['published_url'] or '(none)'}, "
              f"{'consistent' if result['consistent'] else 'INCONSISTENT'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
