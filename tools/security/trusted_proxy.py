#!/usr/bin/env python3
# CUI // SP-CTI
"""Believe client-certificate headers only from the trusted proxy (R5).

A CAC/PIV deployment terminates TLS at a proxy (nginx/ALB) that validates the client
certificate and forwards ``X-Client-Cert-CN`` / ``X-Client-Cert-Serial``. Those are
ordinary request headers: a client that reaches the app directly can send any value.
This module is the ONLY place they are read, and it returns them only when BOTH:

  (a) the immediate peer -- ``request.remote_addr``, never ``X-Forwarded-For`` -- is
      in ``args/trusted_proxies.yaml`` (IPs or CIDRs; empty by default);
  (b) the request carries ``X-ICDEV-Proxy-Secret`` equal to
      ``$ICDEV_PROXY_SHARED_SECRET`` (constant-time; unset means never).

Otherwise the certificate headers are ignored (fail closed) and the reason is logged
once per process. The proxy must set the secret header and STRIP any client-supplied
``X-Client-Cert-*`` and ``X-ICDEV-Proxy-Secret`` -- docs/security/cac-trusted-proxy.md.
"""
from __future__ import annotations

import hmac
import ipaddress
import os
from pathlib import Path
from typing import Optional, Tuple

from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.security.trusted_proxy")

PROXY_SECRET_ENV = "ICDEV_PROXY_SHARED_SECRET"
PROXY_SECRET_HEADER = "X-ICDEV-Proxy-Secret"
CERT_CN_HEADER = "X-Client-Cert-CN"
CERT_SERIAL_HEADER = "X-Client-Cert-Serial"

#: Reasons already logged in this process (log once, not once per request).
_LOGGED: set = set()


def _log_once(reason: str) -> None:
    if reason not in _LOGGED:
        _LOGGED.add(reason)
        logger.warning("client-certificate headers ignored: %s (logged once)", reason)


def trusted_proxies(path=None) -> tuple:
    """The trusted proxy networks from ``args/trusted_proxies.yaml``.

    Fails CLOSED: a missing, unparseable or malformed list -- or any entry that is
    not an IP or CIDR -- yields ``()``, so no proxy is trusted (logged).
    """
    try:
        import yaml
        from icdev.core.paths import config_path
    except ImportError as exc:
        _log_once(f"trusted proxy list unavailable ({exc})")
        return ()
    try:
        path = path or config_path("args/trusted_proxies.yaml", anchor=__file__)
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        entries = data.get("trusted_proxies") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise ValueError(f"'trusted_proxies' must be a list, got {entries!r}")
        return tuple(ipaddress.ip_network(str(e), strict=False) for e in entries)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        _log_once(f"trusted proxy list invalid ({exc})")
        return ()


def _immediate_peer(request) -> str:
    """The socket peer, even behind ProxyFix (rpx-app-01).

    ``ICDEV_TRUSTED_PROXY_HOPS`` makes ``request.remote_addr`` the FORWARDED
    client, which is exactly the value this module must never trust. werkzeug's
    ProxyFix keeps the original under ``werkzeug.proxy_fix.orig``.
    """
    orig = request.environ.get("werkzeug.proxy_fix.orig") or {}
    return orig.get("REMOTE_ADDR") or request.remote_addr or ""


def from_trusted_proxy(request) -> bool:
    """True only when the immediate peer is a trusted proxy AND it presented the secret."""
    try:
        peer = ipaddress.ip_address(_immediate_peer(request))
    except ValueError:
        _log_once("peer address unknown")
        return False
    if not any(peer in net for net in trusted_proxies()):
        _log_once("untrusted peer")
        return False
    # Both sides stripped; a whitespace-only secret is UNSET and never matches
    # (otherwise " " on both sides was a match).
    expected = os.environ.get(PROXY_SECRET_ENV, "").strip()
    if not expected:
        _log_once(f"{PROXY_SECRET_ENV} is not set")
        return False
    presented = request.headers.get(PROXY_SECRET_HEADER, "").strip()
    if not hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8")):
        _log_once("trusted peer, wrong or missing proxy secret")
        return False
    return True


def client_cert(request) -> Tuple[Optional[str], Optional[str]]:
    """``(cn, serial)`` from the certificate headers, or ``(None, None)`` when there
    are none or they did not come from the trusted proxy."""
    cn = (request.headers.get(CERT_CN_HEADER) or "").strip()
    serial = (request.headers.get(CERT_SERIAL_HEADER) or "").strip()
    if not cn and not serial:
        return None, None
    if not from_trusted_proxy(request):
        return None, None
    return (cn or None), (serial or None)
