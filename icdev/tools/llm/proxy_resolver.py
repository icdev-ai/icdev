"""Resolve a (possibly constantly-changing) egress proxy for LLM provider calls.

Some environments route LLM traffic through an HTTP(S) proxy whose URL rotates
frequently. The current proxy is resolved FRESH at each call (cheap) so a
rotating value is always applied, from these sources in priority order:

  1. ``ICDEV_LLM_PROXY_CMD`` env / ``proxy.command`` config — a command whose
     stdout is the CURRENT proxy URL. Run per call, cached for
     ``command_ttl_seconds`` (``ICDEV_LLM_PROXY_CMD_TTL``) to bound subprocess
     cost. Best for a proxy supplied by an external rotator/agent.
  2. ``ICDEV_LLM_PROXY`` env — a static-but-updatable URL your rotator writes.
  3. ``proxy.url`` config — a fixed proxy URL.
  4. ``None`` — no ICDEV-specific proxy. The caller then leaves the OS
     ``HTTPS_PROXY``/``HTTP_PROXY`` env untouched (SDKs read it as usual).

:func:`apply_llm_proxy` pushes the resolved value into the standard proxy env
vars so every provider picks it up: ``requests``-based providers (Ollama) read
env per request automatically; SDK clients (Anthropic/OpenAI) read env at
construction, so callers must invalidate a cached client when this reports the
proxy changed — see ``LLMProvider.reset_client``.

Resolving ``None`` never clobbers an existing OS proxy: the feature is fully
opt-in and zero-overhead until one of the ICDEV sources above is set.

Scope (rpx-egr-01). Writing the proxy into ``os.environ`` routes EVERY HTTP call
the process makes through it, not just LLM calls -- and with no ``NO_PROXY``
(internal LLMs must use the proxy too) that includes ICDEV's own localhost calls.
So the default scope is ``llm``: the router hands the proxy to each provider
(:meth:`LLMProvider.set_proxy`), which builds its client with it explicitly, and
the environment is left alone. ``scope: process`` (``ICDEV_LLM_PROXY_SCOPE``)
restores the old env-wide behaviour. ``require: true``
(``ICDEV_LLM_EGRESS_REQUIRE_PROXY``) makes egress fail closed: no resolvable
proxy, or a provider that cannot take one explicitly, refuses the call instead of
sending it direct (rpx-egr-02).
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from typing import Optional

# Env vars we mirror the resolved proxy into (both cases, for maximum coverage).
_PROXY_ENV_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")

_CMD_LOCK = threading.Lock()
_cmd_cache_value: Optional[str] = None
_cmd_cache_at: float = 0.0
# Tracks what we last pushed into the env so apply_llm_proxy can report changes
# and skip redundant writes.
_last_applied: Optional[str] = None


def _run_proxy_command(command: str, ttl: float) -> Optional[str]:
    """Run *command*, returning its stdout (first line) as the proxy URL.

    Cached for *ttl* seconds. Any failure returns the last cached value if
    present, else ``None`` — a broken resolver must never crash an LLM call.
    """
    global _cmd_cache_value, _cmd_cache_at
    now = time.time()
    with _CMD_LOCK:
        if _cmd_cache_value is not None and (now - _cmd_cache_at) < ttl:
            return _cmd_cache_value
    try:
        # nosec B602 — `command` is operator-configured infrastructure (the
        # ICDEV_LLM_PROXY_CMD env / proxy.command config, same trust tier as
        # .env / llm_config.yaml), NOT end-user input. shell=True is intentional
        # so operators can pipe a proxy lookup, e.g. `aws ssm get-parameter … |
        # jq -r .Value`. Bounded by a 10s timeout; output is used only as a
        # proxy URL string, never executed. See sandbox-coverage.md Gap 28.
        out = subprocess.run(  # nosec B602
            command,
            shell=True,  # nosec B602
            capture_output=True,
            text=True,
            timeout=10,
        )
        value = (out.stdout or "").strip().splitlines()
        resolved = value[0].strip() if value else ""
        resolved = resolved or None
    except Exception:
        # Keep whatever we had; degrade to None on the very first failure.
        with _CMD_LOCK:
            return _cmd_cache_value
    with _CMD_LOCK:
        _cmd_cache_value = resolved
        _cmd_cache_at = now
    return resolved


def resolve_llm_proxy(config: dict | None) -> Optional[str]:
    """Return the current LLM egress proxy URL, or ``None`` if none configured.

    Resolved fresh each call (command path is TTL-cached) so a constantly
    changing proxy is always current. Env overrides win over *config*.
    """
    pcfg = {}
    if isinstance(config, dict):
        pcfg = config.get("proxy") or {}

    # 1) Resolver command (env > config).
    command = os.environ.get("ICDEV_LLM_PROXY_CMD", "").strip() or str(pcfg.get("command", "")).strip()
    if command:
        ttl_raw = os.environ.get("ICDEV_LLM_PROXY_CMD_TTL", "").strip()
        if ttl_raw:
            try:
                ttl = float(ttl_raw)
            except ValueError:
                ttl = 2.0
        else:
            try:
                ttl = float(pcfg.get("command_ttl_seconds", 2.0))
            except (TypeError, ValueError):
                ttl = 2.0
        resolved = _run_proxy_command(command, max(0.0, ttl))
        if resolved:
            return resolved

    # 2) Static-but-updatable env URL.
    env_url = os.environ.get("ICDEV_LLM_PROXY", "").strip()
    if env_url:
        return env_url

    # 3) Fixed config URL.
    cfg_url = str(pcfg.get("url", "")).strip()
    if cfg_url:
        return cfg_url

    # 4) Nothing ICDEV-specific — leave the OS proxy env as-is.
    return None


def _truthy(value: object) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def resolve_proxy_scope(config: dict | None) -> str:
    """``llm`` (default: per-client, env untouched) or ``process`` (legacy env-wide)."""
    pcfg = (config or {}).get("proxy") or {} if isinstance(config, dict) else {}
    scope = os.environ.get("ICDEV_LLM_PROXY_SCOPE", "").strip().lower() or str(pcfg.get("scope", "")).strip().lower()
    return "process" if scope == "process" else "llm"


def proxy_required(config: dict | None) -> bool:
    """True when LLM egress must go through a proxy or not at all."""
    env = os.environ.get("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "").strip()
    if env:
        return _truthy(env)
    pcfg = (config or {}).get("proxy") or {} if isinstance(config, dict) else {}
    return _truthy(pcfg.get("require", False))


def httpx_client(proxy: Optional[str]):
    """An ``httpx.Client`` pinned to *proxy* for an SDK's ``http_client=``, or ``None``.

    ``trust_env=False`` so a stray OS ``NO_PROXY``/``HTTPS_PROXY`` can neither
    bypass nor redirect it: this client goes through *proxy* and nowhere else.
    """
    if not proxy:
        return None
    import httpx

    return httpx.Client(proxy=proxy, trust_env=False, timeout=httpx.Timeout(600.0, connect=10.0))


def requests_proxies(proxy: Optional[str]) -> dict:
    """``proxies=`` for a requests call; empty when no proxy."""
    return {"http": proxy, "https": proxy} if proxy else {}


def urlopen(req, timeout: float, proxy: Optional[str]):
    """``urllib.request.urlopen`` through *proxy* only; plain urlopen when no proxy."""
    import urllib.request

    if not proxy:
        return urllib.request.urlopen(req, timeout=timeout)  # nosec B310 -- caller validates the URL
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return opener.open(req, timeout=timeout)  # nosec B310 -- caller validates the URL


class EgressRefused(RuntimeError):
    """An embedding call that must go through the egress proxy cannot (rpx-egr-02)."""


def direct_llm_proxy(config: dict | None = None) -> Optional[str]:
    """The proxy a direct (non-router) LLM call must use; None when none is configured.

    Raises :class:`EgressRefused` when egress REQUIRES a proxy and none resolves --
    a fallback call must never become the direct path around it (rpx-egr-05).
    """
    proxy = resolve_llm_proxy(config)
    if proxy:
        return proxy
    if proxy_required(config):
        raise EgressRefused("a direct LLM call was refused: egress requires a proxy and none resolved "
                            "(ICDEV_LLM_PROXY_CMD / ICDEV_LLM_PROXY)")
    return None


def direct_llm_client_kwargs(config: dict | None = None) -> dict:
    """SDK kwargs for code that builds its OWN LLM client instead of using the router (rpx-egr-05).

    Returns ``{"http_client": <client pinned to the egress proxy>}`` when a proxy
    resolves, ``{}`` when none is configured (unchanged behaviour), and raises
    :class:`EgressRefused` when egress requires a proxy and none resolves.
    """
    proxy = direct_llm_proxy(config)
    return {"http_client": httpx_client(proxy)} if proxy else {}


def direct_llm_request_kwargs(config: dict | None = None) -> dict:
    """``proxies=`` for a requests-style LLM call made outside the router (rpx-egr-06).

    The same contract as :func:`direct_llm_client_kwargs`: ``{}`` with no proxy
    configured, the pinned proxies when one resolves, :class:`EgressRefused` when
    one is required and none resolves. An explicit ``proxies=`` wins over the
    process environment, so ``NO_PROXY`` cannot route an LLM call around it.
    """
    proxy = direct_llm_proxy(config)
    return {"proxies": requests_proxies(proxy)} if proxy else {}


def direct_llm_boto_kwargs(config: dict | None = None) -> dict:
    """``config=`` for a boto3 ``bedrock-runtime`` client built outside the router (rpx-egr-08).

    The router's Bedrock provider pins botocore the same way (``Config(proxies=...)``).
    Same contract as :func:`direct_llm_client_kwargs`.
    """
    proxy = direct_llm_proxy(config)
    if not proxy:
        return {}
    from botocore.config import Config

    return {"config": Config(proxies=requests_proxies(proxy))}


def direct_llm_urlopen(req, timeout: float, config: dict | None = None):
    """``urllib.request.urlopen`` for an LLM call made outside the router (rpx-egr-06)."""
    return urlopen(req, timeout, direct_llm_proxy(config))


def apply_llm_proxy(proxy: Optional[str]) -> bool:
    """Push *proxy* into the standard proxy env vars. Returns True if it changed.

    ``None`` is a no-op that does NOT clear existing OS proxy env (the feature is
    opt-in). When the value changes, the caller should invalidate cached SDK
    clients so they rebuild against the new proxy.
    """
    global _last_applied
    if proxy is None:
        return False
    if proxy == _last_applied:
        return False
    for var in _PROXY_ENV_VARS:
        os.environ[var] = proxy
    _last_applied = proxy
    return True


def _reset_for_tests() -> None:
    global _cmd_cache_value, _cmd_cache_at, _last_applied
    with _CMD_LOCK:
        _cmd_cache_value = None
        _cmd_cache_at = 0.0
    _last_applied = None
