# CUI // SP-CTI
"""Show, set or rotate the public port of the Caddy front door (rpx-ops-01).

ICDEV runs behind a reverse proxy whose public port changes often. This tool
changes it LIVE through Caddy's admin API -- no Caddy restart, no ICDEV restart
-- so the change can be simulated on demand and verified with proxy_probe.py.
It finds the server whose reverse_proxy dials the ICDEV upstream and PATCHes
that server's ``listen``; any other site on the same Caddy is left alone.

    python tools/proxy/caddy_port.py --show --json
    python tools/proxy/caddy_port.py --set 8842
    python tools/proxy/caddy_port.py --rotate --range 8800-8899 --json

Stdlib only. Exit 0 ok, 1 refused (no such server / bad port), 2 admin API unreachable.
"""
from __future__ import annotations

import argparse
import json
import secrets
import socket
import sys
import urllib.error
import urllib.request
from typing import Any

DEFAULT_ADMIN = "http://127.0.0.1:2019"
DEFAULT_UPSTREAM = "127.0.0.1:5050"
DEFAULT_RANGE = (8800, 8899)


class AdminUnreachable(RuntimeError):
    """The Caddy admin API did not answer."""


def _request(admin: str, method: str, path: str, body: Any = None) -> Any:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(f"{admin.rstrip('/')}{path}", data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:  # nosec B310 # operator-supplied admin URL
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"caddy admin {method} {path}: HTTP {exc.code} {exc.read()[:300]!r}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise AdminUnreachable(f"caddy admin API at {admin} unreachable: {exc}") from exc
    return json.loads(raw) if raw.strip() else None


def _dials(node: Any) -> set[str]:
    """Every reverse_proxy upstream ``dial`` anywhere under ``node``."""
    found: set[str] = set()
    if isinstance(node, dict):
        if node.get("handler") == "reverse_proxy":
            found.update(u.get("dial", "") for u in node.get("upstreams", []) if isinstance(u, dict))
        for value in node.values():
            found |= _dials(value)
    elif isinstance(node, list):
        for value in node:
            found |= _dials(value)
    return found


def find_server(servers: dict, upstream: str) -> tuple[str, list[str]]:
    """Return (server name, listen list) of the one server proxying to ``upstream``."""
    hits = [(name, srv.get("listen", [])) for name, srv in (servers or {}).items() if upstream in _dials(srv)]
    if len(hits) != 1:
        raise LookupError(f"expected exactly one Caddy server proxying to {upstream}, found {len(hits)}")
    return hits[0]


def _port_of(listen: str) -> int:
    return int(listen.rsplit(":", 1)[1].split("-", 1)[0])


def _with_port(listen: str, port: int) -> str:
    return f"{listen.rsplit(':', 1)[0]}:{port}"


def port_is_free(port: int, host: str = "0.0.0.0") -> bool:  # nosec B104 # probing, not serving
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def show(admin: str, upstream: str) -> dict:
    name, listen = find_server(_request(admin, "GET", "/config/apps/http/servers"), upstream)
    return {"server": name, "listen": listen, "ports": [_port_of(entry) for entry in listen]}


def set_port(admin: str, upstream: str, port: int) -> dict:
    if not 1024 <= port <= 65535:
        raise ValueError(f"port {port} outside 1024-65535")
    before = show(admin, upstream)
    listen = before["listen"] or [":0"]
    new_listen = [_with_port(listen[0], port)] + listen[1:]
    _request(admin, "PATCH", f"/config/apps/http/servers/{before['server']}/listen", new_listen)
    after = show(admin, upstream)
    if port not in after["ports"]:
        raise RuntimeError(f"caddy still listens on {after['ports']} after PATCH")
    return {"server": before["server"], "old_port": before["ports"][0] if before["ports"] else None,
            "new_port": port, "listen": after["listen"]}


def pick_port(current: int | None, low: int, high: int, is_free=port_is_free) -> int:
    candidates = [p for p in range(low, high + 1) if p != current]
    while candidates:
        port = secrets.choice(candidates)
        if is_free(port):
            return port
        candidates.remove(port)
    raise LookupError(f"no free port in {low}-{high}")


def rotate(admin: str, upstream: str, low: int, high: int) -> dict:
    current = show(admin, upstream)["ports"]
    return set_port(admin, upstream, pick_port(current[0] if current else None, low, high))


def _parse_range(text: str) -> tuple[int, int]:
    low, _, high = text.partition("-")
    lo, hi = int(low), int(high or low)
    if lo > hi:
        raise argparse.ArgumentTypeError(f"bad range {text!r}")
    return lo, hi


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--show", action="store_true", help="print the current public port")
    mode.add_argument("--set", type=int, metavar="PORT", help="move the public port to PORT")
    mode.add_argument("--rotate", action="store_true", help="move to a random free port in --range")
    ap.add_argument("--range", type=_parse_range, default=DEFAULT_RANGE, metavar="LOW-HIGH")
    ap.add_argument("--admin", default=DEFAULT_ADMIN, help=f"Caddy admin API (default {DEFAULT_ADMIN})")
    ap.add_argument("--upstream", default=DEFAULT_UPSTREAM, help=f"ICDEV upstream dial (default {DEFAULT_UPSTREAM})")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.show:
            result = show(args.admin, args.upstream)
        elif args.set is not None:
            result = set_port(args.admin, args.upstream, args.set)
        else:
            result = rotate(args.admin, args.upstream, *args.range)
    except AdminUnreachable as exc:
        print(json.dumps({"error": str(exc)}) if args.json else f"ERROR: {exc}", file=sys.stderr)
        return 2
    except (LookupError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}) if args.json else f"REFUSED: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    elif "new_port" in result:
        print(f"{result['server']}: public port {result['old_port']} -> {result['new_port']}")
    else:
        print(f"{result['server']}: public port(s) {result['ports']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
