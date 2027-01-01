#!/usr/bin/env python3
# CUI // SP-CTI
"""SSRF-safe egress gate (oss-filter-03).

ICDEV already had a correct outbound-request gate — and almost nothing used it.
It lived in ``tools/doc_modernization/link_check.py``, a link-rot checker, which
is not a location anyone writing a new fetch path would think to look. This
module is that gate, moved to where fetch code lives, unchanged in behaviour.

``tools/doc_modernization/link_check.py`` re-exports from here, so its own
callers are unaffected.

What it enforces, in order — and the order matters:

  1. **https only.** Not a style preference: a plaintext fetch of a URL an
     attacker influenced is a downgrade they can exploit.
  2. **Denylist beats allowlist**, suffix-matched, so ``example.com`` covers
     every subdomain. Deny-wins is the only safe precedence.
  3. **Resolve, then check every answer.** This is the part naive SSRF guards
     miss: a hostname that passes a string check can still resolve to
     ``169.254.169.254`` (cloud instance metadata), ``127.0.0.1``, or an RFC1918
     address. The check is on the RESOLVED addresses, and if ANY answer is
     non-routable the request is refused — a multi-A-record host cannot smuggle
     one internal address past the gate.
  4. **Literal IPs skip DNS but are still range-checked**, so ``https://10.0.0.1``
     is refused just as ``https://internal.example`` resolving there would be.

``egress_guard`` itself does not cover redirects: each hop must be re-validated,
which is why ``link_check`` pairs it with a no-follow opener. A caller that wants
to follow them uses ``safe_urlopen``, which checks every hop and every connection.

Usage::

    from tools.http.egress_guard import egress_guard

    allowed, reason, ips = egress_guard(url, {"allowlist": [...], "denylist": [...]})
    if not allowed:
        raise PermissionError(f"egress refused: {reason}")

Default-off semantics are preserved: this module decides nothing on its own —
the CALLER supplies the allow/deny config, and an empty allowlist means "no
allowlist restriction", matching the original behaviour that
``tools/browser/scope.py`` already depends on.
"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import urllib.parse
import urllib.request

from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.http.egress_guard")


def _ip_is_denied(ip: ipaddress._BaseAddress) -> bool:
    """True for any address that is not globally routable public space.

    The union below covers loopback, private/unique-local, link-local (incl. the
    instance-metadata address), multicast, unspecified and reserved ranges for
    both IPv4 and IPv6, plus shared space (100.64.0.0/10), which Python calls
    neither private nor global.
    """
    return bool(
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def host_allowed(host: str, cfg: dict) -> tuple[bool, str]:
    """Apply ONLY the allow/deny HOST rules to *host*. No scheme, no DNS.

    Factored out of ``egress_guard`` so the rule has one statement rather than
    two. ``egress_guard`` is an INTERNET gate: https-only, and every resolved
    address range-checked, which by construction refuses loopback. A destination
    that is loopback ON PURPOSE -- a local service emulator reached over plain
    http -- can therefore never pass it, so a connector talking to one either
    calls no guard at all (declared allowlist, nothing enforcing it: the defect
    cef-fnd-03 named) or calls a guard that refuses every legitimate call.

    This is the part of the decision that still applies: WHICH HOST may be
    contacted. Deny beats allow, suffix-matched, identical to the rules inside
    ``egress_guard`` because it IS those rules. An empty allowlist means "no
    allowlist restriction", preserving the module's default-off semantics.

    It is deliberately NOT an SSRF gate and must not be described as one: it
    performs no DNS resolution, so a hostname that passes here can still resolve
    to 169.254.169.254. Use it only where the range check is known to be the
    wrong instrument, and say so at the call site.
    """
    host_l = str(host or "").lower()
    if not host_l:
        return (False, "no_host")
    denylist = [str(h).lower() for h in (cfg.get("denylist") or [])]
    if any(host_l == d or host_l.endswith("." + d) for d in denylist):
        return (False, "denylisted")
    allowlist = [str(h).lower() for h in (cfg.get("allowlist") or [])]
    if allowlist and not any(host_l == a or host_l.endswith("." + a) for a in allowlist):
        return (False, "not_allowlisted")
    return (True, "ok")


def egress_guard(url: str, cfg: dict, resolver=None,
                 schemes: tuple = ("https",)) -> tuple[bool, str, list[str]]:
    """Decide whether ``url`` may be contacted. Returns (allowed, reason, ips).

    Enforced before any outbound connection. ``resolver`` defaults to
    ``socket.getaddrinfo`` and is injectable for testing. ``schemes`` widens the
    https-only default for a caller that must accept plain http.
    """
    resolver = resolver or socket.getaddrinfo
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port  # raises on a non-numeric or out-of-range port
    except Exception:
        return (False, "malformed", [])

    scheme = (parts.scheme or "").lower()
    if scheme not in schemes:
        return (False, "scheme_not_https", [])
    host = parts.hostname
    if not host:
        return (False, "no_host", [])
    # Denylist beats allowlist. Suffix match so "example.com" covers subdomains.
    # One statement of that rule, shared with host_allowed() above.
    ok, reason = host_allowed(host, cfg)
    if not ok:
        return (False, reason, [])

    # A literal-IP host skips DNS but is still range-checked.
    try:
        lit = ipaddress.ip_address(host)
    except ValueError:
        lit = None
    if lit is not None:
        if _ip_is_denied(lit):
            return (False, "denied_ip_range", [str(lit)])
        return (True, "ok", [str(lit)])

    # Resolve, then check EVERY answer. One non-public address anywhere in the
    # answer set fails the whole URL — the resolve-then-check step.
    port = port or (80 if scheme == "http" else 443)
    try:
        infos = resolver(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        # Unresolvable: a dead domain and a missing network are indistinguishable
        # here, so we refuse to call it rotted — mapped to 'not_checked' upstream.
        return (False, "unresolved", [])
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("link_check: resolver error for %s: %s", host, exc)
        return (False, "unresolved", [])

    ips: list[str] = []
    for info in infos:
        try:
            ip_str = info[4][0]
        except (IndexError, TypeError):
            continue
        ips.append(ip_str)
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            return (False, "denied_ip_range", ips)
        if _ip_is_denied(ip_obj):
            return (False, "denied_ip_range", ips)
    if not ips:
        return (False, "unresolved", [])
    return (True, "ok", ips)

def _public_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    """``socket.create_connection`` that dials only the addresses it has just checked.

    Checking a URL and then letting the client resolve the name again leaves a
    window for DNS rebinding; here the checked address IS the one dialled.
    """
    host, port = address
    ips = [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not ips or any(_ip_is_denied(ipaddress.ip_address(ip)) for ip in ips):
        raise PermissionError(f"egress refused: denied_ip_range for {host}")
    for ip in ips[:-1]:
        try:
            return socket.create_connection((ip, port), timeout, source_address)
        except OSError:
            continue
    return socket.create_connection((ips[-1], port), timeout, source_address)


def _proxied(scheme: str, host: str) -> bool:
    return bool(urllib.request.getproxies().get(scheme)) and not urllib.request.proxy_bypass(host)


def _connection_class(base, scheme: str, req):
    """``base``, pinned to checked addresses unless an operator proxy carries the request."""
    if _proxied(scheme, urllib.parse.urlsplit(req.full_url).netloc):
        return base  # the proxy is the operator's own address and does the resolving

    def build(*args, **kwargs):
        conn = base(*args, **kwargs)
        conn._create_connection = _public_connection
        return conn

    return build


class _PublicHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_connection_class(http.client.HTTPConnection, "http", req), req)


class _PublicHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_connection_class(http.client.HTTPSConnection, "https", req), req,
                            context=self._context)


def safe_urlopen(url: str, timeout: float = 10, cfg: dict | None = None):
    """GET an untrusted ``url``: http/https to public addresses only.

    The URL and every redirect target pass ``egress_guard``, and the connection
    itself is made to a checked address. Raises ``PermissionError`` on refusal.
    """
    def check(target: str) -> None:
        ok, reason, _ = egress_guard(target, cfg or {}, schemes=("http", "https"))
        if not ok:
            raise PermissionError(f"egress refused: {reason}")

    class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            check(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    check(url)
    opener = urllib.request.build_opener(_PublicHTTPHandler, _PublicHTTPSHandler, _CheckedRedirects)
    return opener.open(url, timeout=timeout)


__all__ = ["egress_guard", "host_allowed", "safe_urlopen"]
