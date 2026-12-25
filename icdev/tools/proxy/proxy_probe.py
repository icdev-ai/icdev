# CUI // SP-CTI
"""End-to-end checks that ICDEV works THROUGH the reverse proxy (rpx-ops-01).

Run after every public-port change (tools/proxy/caddy_port.py --rotate). Each
check answers one question a browser on the internal network would ask:

  health        GET /api/health answers through the proxy
  no_port_leak  redirects and the login page never name the internal :5050
  socketio      the Socket.IO polling handshake is proxied (auth-gated: same
                redirect as the upstream, on the PUBLIC port)
  websocket     an Upgrade request is proxied (101); if the UPSTREAM itself
                refuses the upgrade the proxy is not at fault -> warn
  sse           an event stream delivers its first chunk unbuffered
                (needs a dashboard API key from --api-key-env; skipped without)
  upstream_private  the upstream port is NOT reachable on this host's LAN address
  old_port_closed   --expect-closed PORT refuses connections (after a rotation)

    python tools/proxy/proxy_probe.py --port 8842 --json
    python tools/proxy/proxy_probe.py --port 8842 --expect-closed 8817

Stdlib only. Exit 0 all pass (warn/skip allowed), 1 a check failed, 2 the proxy
port could not be reached at all -- a probe that ran nothing is never green.
"""
from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import secrets
import socket
import sys
from urllib.parse import urlsplit

INTERNAL_MARKERS = ("localhost:5050", "127.0.0.1:5050")


def _get(host: str, port: int, path: str, headers: dict | None = None, timeout: float = 10.0):
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, dict(resp.getheaders()), resp.read(65536)
    finally:
        conn.close()


def _connects(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _lan_ip() -> str | None:
    """This host's primary non-loopback IPv4 address (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("10.255.255.255", 1))
            ip = sock.getsockname()[0]
        except OSError:
            return None
    return None if ip.startswith("127.") else ip


def _result(name: str, status: str, detail: str) -> dict:
    return {"check": name, "status": status, "detail": detail}


def check_health(host, port):
    status, _, body = _get(host, port, "/api/health")
    ok = status == 200 and b'"status"' in body
    return _result("health", "pass" if ok else "fail", f"HTTP {status}")


def check_no_port_leak(host, port):
    leaks = []
    for path in ("/", "/login"):
        status, headers, body = _get(host, port, path)
        location = headers.get("Location", "")
        if location:
            netloc = urlsplit(location).netloc
            if ":5050" in location or (netloc and urlsplit(f"//{netloc}").port not in (None, port)):
                leaks.append(f"{path} -> Location {location}")
        text = body.decode("utf-8", "replace")
        leaks += [f"{path} body names {m}" for m in INTERNAL_MARKERS if m in text]
    return _result("no_port_leak", "fail" if leaks else "pass", "; ".join(leaks) or "no internal URL in / or /login")


def check_socketio(host, port, upstream_host, upstream_port):
    """The polling handshake is proxied. Behind login it is a redirect -- then the
    proxy must answer exactly as the upstream does, on the PUBLIC port."""
    path = "/socket.io/?EIO=4&transport=polling"
    status, headers, body = _get(host, port, path)
    if status == 200 and body[:1] == b"0":
        return _result("socketio", "pass", "handshake 200 through the proxy")
    direct, _, _ = _get(upstream_host, upstream_port, path)
    location = headers.get("Location", "")
    loc_port = urlsplit(location).port if urlsplit(location).netloc else None
    if 300 <= status < 400 and status == direct and loc_port in (None, port):
        return _result("socketio", "pass", f"auth-gated: {status} -> {location} (same as upstream, public port)")
    return _result("socketio", "fail", f"proxy {status} {location or body[:40]!r}, upstream {direct}")


def _upgrade_status(host, port) -> str:
    key = base64.b64encode(secrets.token_bytes(16)).decode()
    req = (f"GET /socket.io/?EIO=4&transport=websocket HTTP/1.1\r\nHost: {host}:{port}\r\n"
           f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
           "Sec-WebSocket-Version: 13\r\n\r\n")
    with socket.create_connection((host, port), timeout=5) as sock:
        sock.sendall(req.encode())
        line = sock.recv(256).split(b"\r\n", 1)[0].decode("latin-1")
    return line.split(" ", 2)[1] if line.count(" ") >= 1 else line


def check_websocket(host, port, upstream_host, upstream_port):
    via_proxy = _upgrade_status(host, port)
    if via_proxy == "101":
        return _result("websocket", "pass", "101 Switching Protocols through the proxy")
    direct = _upgrade_status(upstream_host, upstream_port) if _connects(upstream_host, upstream_port) else "n/a"
    if direct == via_proxy:
        return _result("websocket", "warn", f"proxy {via_proxy} == upstream {direct}: upstream does not upgrade "
                       "(Socket.IO falls back to polling); the proxy is transparent")
    return _result("websocket", "fail", f"proxy answered {via_proxy}, upstream answered {direct}")


def check_sse(host, port, api_key):
    if not api_key:
        return _result("sse", "skip", "no API key (pass --api-key-env NAME)")
    conn = http.client.HTTPConnection(host, port, timeout=10)
    try:
        conn.request("GET", "/api/events/stream", headers={"Authorization": f"Bearer {api_key}",
                                                            "Accept": "text/event-stream"})
        resp = conn.getresponse()
        if resp.status != 200:
            return _result("sse", "fail", f"HTTP {resp.status}")
        first = resp.fp.readline()  # returns as soon as the first line is FLUSHED through the proxy
        return _result("sse", "pass" if first else "fail", f"first line {first[:60]!r}")
    except OSError as exc:
        return _result("sse", "fail", f"no first chunk within 10s ({exc}) -- is the proxy buffering?")
    finally:
        conn.close()


def check_upstream_private(upstream_port):
    ip = _lan_ip()
    if ip is None:
        return _result("upstream_private", "skip", "no non-loopback address on this host")
    exposed = _connects(ip, upstream_port)
    return _result("upstream_private", "fail" if exposed else "pass",
                   f"{ip}:{upstream_port} {'ACCEPTS connections -- bypasses the proxy' if exposed else 'refused'}")


def check_old_port_closed(host, old_port):
    still = _connects(host, old_port)
    return _result("old_port_closed", "fail" if still else "pass", f"{host}:{old_port} {'still open' if still else 'refused'}")


def run(host: str, port: int, upstream: str, expect_closed: int | None, api_key: str) -> tuple[int, list[dict]]:
    if not _connects(host, port):
        return 2, [_result("reachable", "fail", f"{host}:{port} refused -- proxy not listening there")]
    up_host, _, up_port = upstream.rpartition(":")
    checks = [
        ("health", lambda: check_health(host, port)),
        ("no_port_leak", lambda: check_no_port_leak(host, port)),
        ("socketio", lambda: check_socketio(host, port, up_host, int(up_port))),
        ("websocket", lambda: check_websocket(host, port, up_host, int(up_port))),
        ("sse", lambda: check_sse(host, port, api_key)),
        ("upstream_private", lambda: check_upstream_private(int(up_port))),
    ]
    if expect_closed:
        checks.append(("old_port_closed", lambda: check_old_port_closed(host, expect_closed)))
    results = []
    for name, check in checks:
        try:
            results.append(check())
        except (OSError, http.client.HTTPException) as exc:
            results.append(_result(name, "fail", f"{type(exc).__name__}: {exc}"))
    return (1 if any(r["status"] == "fail" for r in results) else 0), results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, required=True, help="the proxy's current PUBLIC port")
    ap.add_argument("--host", default="127.0.0.1", help="address the proxy listens on (default 127.0.0.1)")
    ap.add_argument("--upstream", default="127.0.0.1:5050", help="ICDEV upstream host:port")
    ap.add_argument("--expect-closed", type=int, metavar="PORT", help="a previous public port that must now refuse")
    ap.add_argument("--api-key-env", metavar="NAME", help="env var holding a dashboard API key, enables the SSE check")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    api_key = os.environ.get(args.api_key_env, "") if args.api_key_env else ""
    code, results = run(args.host, args.port, args.upstream, args.expect_closed, api_key)
    if args.json:
        print(json.dumps({"port": args.port, "exit": code, "checks": results}, indent=2))
    else:
        for r in results:
            print(f"[{r['status'].upper():4}] {r['check']:<17} {r['detail']}")
        print(f"exit {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
