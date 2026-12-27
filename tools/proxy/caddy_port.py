# CUI // SP-CTI
"""Show, set or rotate the public port of the Caddy front door (rpx-ops-01).

ICDEV runs behind a reverse proxy whose public port changes often. This tool
changes it LIVE through Caddy's admin API -- no Caddy restart, no ICDEV restart
-- so the change can be simulated on demand and verified with proxy_probe.py.
It finds the server whose reverse_proxy dials the ICDEV upstream and PATCHes
that server's ``listen``; any other site on the same Caddy is left alone.

Auto-detect (rpx-ops-03). People need never know the port: a fixed ENTRY site
(``redir https://{host}:<port>{uri} 307``, deploy/proxy/caddy/Caddyfile) is
retargeted in the SAME change that moves the port -- one PATCH of every server,
so the entry point never names a closed port. Tools need never know it either:
each change publishes the current URL to ~/.config/icdev-proxy/front_url (as
squid_port.py publishes egress_url), and ``--show`` reports it.

    python tools/proxy/caddy_port.py --show --json
    python tools/proxy/caddy_port.py --set 8842
    python tools/proxy/caddy_port.py --rotate --range 8800-8899 --json

Stdlib only. Exit 0 ok, 1 refused (no such server / bad port), 2 admin API unreachable.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_ADMIN = "http://127.0.0.1:2019"
DEFAULT_UPSTREAM = "127.0.0.1:5050"
DEFAULT_RANGE = (8800, 8899)
DEFAULT_URL_FILE = Path.home() / ".config" / "icdev-proxy" / "front_url"
#: An entry site's redirect, as Caddy adapts ``redir https://{host}:<port>{uri}``.
_ENTRY_LOCATION = re.compile(r"^(https?://\{http\.request\.host\}:)(\d+)(\{http\.request\.uri\})$")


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


def _entry_redirects(node: Any):
    """Every entry-site redirect handler (a static_response naming a port) under ``node``."""
    if isinstance(node, dict):
        loc = (node.get("headers") or {}).get("Location") if node.get("handler") == "static_response" else None
        if loc and _ENTRY_LOCATION.match(loc[0]):
            yield node
        for value in node.values():
            yield from _entry_redirects(value)
    elif isinstance(node, list):
        for value in node:
            yield from _entry_redirects(value)


def entry_points(servers: dict, icdev_server: str) -> list[dict]:
    """The fixed entry sites: every OTHER server whose redirect names a port."""
    out = []
    for name, srv in (servers or {}).items():
        targets = [int(_ENTRY_LOCATION.match(h["headers"]["Location"][0]).group(2)) for h in _entry_redirects(srv)]
        if name != icdev_server and targets:
            out.append({"server": name, "ports": [_port_of(entry) for entry in srv.get("listen", [])],
                        "redirects_to": sorted(set(targets))})
    return out


def _hosts(node: Any) -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        for m in node.get("match") or []:
            found += [h for h in (m.get("host") or []) if h not in found]
        for value in node.values():
            found += [h for h in _hosts(value) if h not in found]
    elif isinstance(node, list):
        for value in node:
            found += [h for h in _hosts(value) if h not in found]
    return found


def public_url(server: dict, port: int) -> str:
    """The URL people use for ``server`` on ``port``: its (first non-localhost) site name,
    https unless the site has no name or automatic HTTPS is off."""
    hosts = _hosts(server.get("routes", []))
    name = next((h for h in hosts if h != "localhost"), hosts[0] if hosts else "localhost")
    plain = not hosts or bool((server.get("automatic_https") or {}).get("disable"))
    return f"{'http' if plain else 'https'}://{name}:{port}"


def show(admin: str, upstream: str) -> dict:
    servers = _request(admin, "GET", "/config/apps/http/servers")
    name, listen = find_server(servers, upstream)
    ports = [_port_of(entry) for entry in listen]
    return {"server": name, "listen": listen, "ports": ports,
            "url": public_url(servers[name], ports[0]) if ports else None,
            "entry_points": entry_points(servers, name)}


def publish(url: str, path: Path | None = None) -> Path:
    """Write the current URL for tools to read (atomic: write, then rename)."""
    path = Path(os.environ.get("ICDEV_FRONT_URL_FILE") or path or DEFAULT_URL_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(url + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def set_port(admin: str, upstream: str, port: int) -> dict:
    if not 1024 <= port <= 65535:
        raise ValueError(f"port {port} outside 1024-65535")
    servers = _request(admin, "GET", "/config/apps/http/servers")
    name, listen = find_server(servers, upstream)
    old = _port_of(listen[0]) if listen else None
    listen = listen or [":0"]
    servers[name]["listen"] = [_with_port(listen[0], port)] + listen[1:]
    retargeted = 0
    for other, srv in servers.items():
        if other == name:
            continue
        for handler in _entry_redirects(srv):
            loc = handler["headers"]["Location"]
            loc[0] = _ENTRY_LOCATION.sub(rf"\g<1>{port}\g<3>", loc[0])
            retargeted += 1
    # ONE change: the port and every entry redirect move together, or neither does.
    _request(admin, "PATCH", "/config/apps/http/servers", servers)
    after = show(admin, upstream)
    if port not in after["ports"]:
        raise RuntimeError(f"caddy still listens on {after['ports']} after PATCH")
    stale = [e for e in after["entry_points"] if e["redirects_to"] != [port]]
    if stale:
        raise RuntimeError(f"entry point(s) still redirect elsewhere after PATCH: {stale}")
    published = publish(after["url"])
    return {"server": name, "old_port": old, "new_port": port, "listen": after["listen"],
            "url": after["url"], "entry_points": after["entry_points"], "retargeted": retargeted,
            "published": str(published)}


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
        print(f"{result['server']}: public port {result['old_port']} -> {result['new_port']}  ({result['url']})")
        for e in result["entry_points"]:
            print(f"  entry point :{','.join(map(str, e['ports']))} now redirects to :{result['new_port']}")
    else:
        print(f"{result['server']}: public port(s) {result['ports']}  ({result['url']})")
        for e in result["entry_points"]:
            print(f"  entry point :{','.join(map(str, e['ports']))} -> :{','.join(map(str, e['redirects_to']))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
