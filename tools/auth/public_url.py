# CUI // SP-CTI
"""The URL a browser uses to reach ICDEV, for links handed to an IdP (rpx-auth-01).

Behind a reverse proxy whose public port changes often, a base URL frozen in
config goes stale on every change. ``ICDEV_BASE_URL`` still wins when set; when
it is unset the base is taken from the current request, which is correct behind
a proxy once ``ICDEV_TRUSTED_PROXY_HOPS`` applies ProxyFix (tools/dashboard/app.py).
"""
from __future__ import annotations

import os

_FALLBACK = "http://localhost:5050"


def public_base_url() -> str:
    """Return the public base URL with no trailing slash."""
    explicit = os.environ.get("ICDEV_BASE_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    try:
        from flask import has_request_context, request
    except ImportError:
        return _FALLBACK
    if has_request_context():
        return request.url_root.rstrip("/")
    return _FALLBACK
