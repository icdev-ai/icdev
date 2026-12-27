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
    python tools/proxy/proxy_probe.py --port 8842 --tls      # https://icdev.internal:8842 (rpx-ops-02)
    python tools/proxy/proxy_probe.py                        # port + TLS discovered (rpx-ops-03)

Stdlib only. Exit 0 all pass (warn/skip allowed), 1 a check failed, 2 the proxy
port could not be reached at all -- a probe that ran nothing is never green.
"""
from __future__ import annotations

import argparse
import base64
import http.client
import importlib.util
import json
import os
import secrets
import socket
import ssl
import sys
from pathlib import Path
from urllib.parse import urlsplit

INTERNAL_MARKERS = ("localhost:5050", "127.0.0.1:5050")


#: The proxy's TLS endpoint, when --tls: its port, the name its certificate is for,
#: and the context that verifies it. The upstream is always plain HTTP on loopback.
_TLS: dict = {"port": None, "name": None, "context": None}

#: Caddy's local CA root under the unit's XDG_DATA_HOME (deploy/proxy/caddy/icdev-proxy.service).
DEFAULT_CAFILE = "~/.local/share/icdev-proxy/caddy/pki/authorities/local/root.crt"


class _NamedTLSConnection(http.client.HTTPSConnection):
    """Connect to an address, but present and verify the certificate's NAME (SNI)."""

    def __init__(self, host, port, name, context, timeout):
        super().__init__(host, port, timeout=timeout, context=context)
        self._name = name

    def connect(self):
        sock = socket.create_connection((self.host, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self._name)


def _is_tls(port: int) -> bool:
    return _TLS["port"] is not None and port == _TLS["port"]


def _http(host: str, port: int, timeout: float):
    if _is_tls(port):
        return _NamedTLSConnection(host, port, _TLS["name"], _TLS["context"], timeout)
    return http.client.HTTPConnection(host, port, timeout=timeout)


def _with_host(port: int, headers: dict | None) -> dict:
    """A TLS site is routed by name: send the certificate's name as Host."""
    out = dict(headers or {})
    if _is_tls(port):
        out.setdefault("Host", f"{_TLS['name']}:{port}")
    return out


def _get(host: str, port: int, path: str, headers: dict | None = None, timeout: float = 10.0):
    conn = _http(host, port, timeout)
    try:
        conn.request("GET", path, headers=_with_host(port, headers))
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
    name = _TLS["name"] if _is_tls(port) else host
    req = (f"GET /socket.io/?EIO=4&transport=websocket HTTP/1.1\r\nHost: {name}:{port}\r\n"
           f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
           "Sec-WebSocket-Version: 13\r\n\r\n")
    with socket.create_connection((host, port), timeout=5) as raw:
        sock = _TLS["context"].wrap_socket(raw, server_hostname=name) if _is_tls(port) else raw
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
    conn = _http(host, port, 10)
    try:
        conn.request("GET", "/api/events/stream", headers=_with_host(port, {"Authorization": f"Bearer {api_key}",
                                                                          "Accept": "text/event-stream"}))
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


def tls_context(cafile: str) -> ssl.SSLContext:
    """Verify the proxy's certificate against Caddy's local root (or your PKI's), nothing else."""
    return ssl.create_default_context(cafile=os.path.expanduser(cafile))


def run(host: str, port: int, upstream: str, expect_closed: int | None, api_key: str,
        tls: tuple | None = None) -> tuple[int, list[dict]]:
    """``tls`` = (name, ssl context): the proxy serves https for ``name`` on ``port``."""
    _TLS.update(port=port if tls else None, name=tls[0] if tls else None, context=tls[1] if tls else None)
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
        except (OSError, http.client.HTTPException) as exc:  # ssl.SSLError is an OSError
            results.append(_result(name, "fail", f"{type(exc).__name__}: {exc}"))
    return (1 if any(r["status"] == "fail" for r in results) else 0), results


def _caddy_port():
    try:
        from tools.proxy import caddy_port
    except ImportError:  # run by path, outside the package: load the sibling file
        spec = importlib.util.spec_from_file_location("caddy_port", Path(__file__).with_name("caddy_port.py"))
        caddy_port = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(caddy_port)
    return caddy_port


def discover(admin: str, upstream: str) -> tuple[str, str]:
    """(current public URL, where it came from): Caddy's admin API, else the URL the last
    port change published (rpx-ops-03). Raises LookupError when neither answers."""
    cp = _caddy_port()
    try:
        url = cp.show(admin, upstream).get("url")
        if url:
            return url, "caddy admin API"
    except Exception:  # noqa: BLE001 -- unreachable or unrecognised: try the published URL
        pass
    path = Path(os.environ.get("ICDEV_FRONT_URL_FILE") or cp.DEFAULT_URL_FILE)
    if path.exists() and path.read_text(encoding="utf-8").strip():
        return path.read_text(encoding="utf-8").strip(), str(path)
    raise LookupError("no --port given, Caddy's admin API did not answer and nothing is published at " + str(path))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, help="the proxy's current PUBLIC port (default: discovered)")
    ap.add_argument("--admin", default="http://127.0.0.1:2019", help="Caddy admin API, for discovery")
    ap.add_argument("--host", default="127.0.0.1", help="address the proxy listens on (default 127.0.0.1)")
    ap.add_argument("--upstream", default="127.0.0.1:5050", help="ICDEV upstream host:port")
    ap.add_argument("--expect-closed", type=int, metavar="PORT", help="a previous public port that must now refuse")
    ap.add_argument("--api-key-env", metavar="NAME", help="env var holding a dashboard API key, enables the SSE check")
    ap.add_argument("--tls", action="store_true", help="the proxy serves https (Caddy tls internal, rpx-ops-02)")
    ap.add_argument("--server-name", help="the name the certificate is for (default: discovered, else icdev.internal)")
    ap.add_argument("--cafile", default=DEFAULT_CAFILE, help=f"root to verify it against (default {DEFAULT_CAFILE})")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    api_key = os.environ.get(args.api_key_env, "") if args.api_key_env else ""
    found = None
    if args.port is None:
        try:
            url, source = discover(args.admin, args.upstream)
        except LookupError as exc:
            print(f"cannot discover the proxy: {exc}", file=sys.stderr)
            return 2
        parts = urlsplit(url)
        args.port = parts.port
        if parts.scheme == "https":
            args.tls = True
            args.server_name = args.server_name or parts.hostname
        found = {"url": url, "source": source}
        if not args.json:
            print(f"discovered {url} (from {source})")
    args.server_name = args.server_name or "icdev.internal"
    tls = None
    if args.tls:
        try:
            tls = (args.server_name, tls_context(args.cafile))
        except (OSError, ssl.SSLError) as exc:
            print(f"cannot load the CA to verify against ({args.cafile}): {exc}", file=sys.stderr)
            return 2
    code, results = run(args.host, args.port, args.upstream, args.expect_closed, api_key, tls)
    if args.json:
        print(json.dumps({"port": args.port, "tls": bool(tls), "discovered": found, "exit": code, "checks": results},
                         indent=2))
    else:
        for r in results:
            print(f"[{r['status'].upper():4}] {r['check']:<17} {r['detail']}")
        print(f"exit {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
