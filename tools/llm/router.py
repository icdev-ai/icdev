# [TEMPLATE: CUI // SP-CTI]
"""Config-driven LLM router.

Reads args/llm_config.yaml and resolves each ICDEV™ function to a
provider + model via fallback chain. Probes provider availability
and caches results.
"""

from __future__ import annotations
from tools.logging.icdev_logger import get_logger

import copy
import json
import os
import re
import time
from datetime import datetime, timezone
from tools.db.storage import get_connection
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tools.config.core_profile import profile_default

try:
    import yaml
except ImportError:
    yaml = None

from tools.llm.provider import (
    LLMProvider,
    LLMRequest,
    LLMResponse,
    EmbeddingProvider,
    PrefixCacheCapability,
    UNDECLARED_PREFIX_CACHE,
    apply_prefix_cache,
    resolve_prefix_cache_capability,
    wants_prefix_cache,
)
from tools.llm import cost_budget
from icdev.core.paths import repo_root

try:
    from tools.llm.response_cache import LLMResponseCache, canonical_key
except ImportError:
    LLMResponseCache = None
    canonical_key = None

logger = get_logger("icdev.llm.router")

BASE_DIR = repo_root(__file__)

# Resolved centrally rather than as BASE_DIR/"args"/... — this module exists twice
# (tools/llm and icdev/tools/llm) and the naive expression made each copy read a
# different config file. See tools/llm/config_path.py.
try:
    from tools.llm.config_path import resolve_llm_config_path
except ImportError:  # packaged-only install
    from icdev.tools.llm.config_path import resolve_llm_config_path

# Constrained-network mode: single-flight + inter-call pause, and a rotating
# egress proxy. Both are OFF/no-op unless configured. See the modules' docs.
try:
    from tools.llm.rate_gate import rate_gate, resolve_lease_config, resolve_rate_limit
    from tools.llm.proxy_resolver import (
        EgressRefused,
        apply_llm_proxy,
        proxy_required,
        resolve_llm_proxy,
        resolve_proxy_scope,
    )
except ImportError:  # packaged-only install
    from icdev.tools.llm.rate_gate import rate_gate, resolve_lease_config, resolve_rate_limit
    from icdev.tools.llm.proxy_resolver import (
        EgressRefused,
        apply_llm_proxy,
        proxy_required,
        resolve_llm_proxy,
        resolve_proxy_scope,
    )

DEFAULT_CONFIG_PATH = resolve_llm_config_path()


class CrossGraderViolation(RuntimeError):
    """Raised when no provider is available that isn't excluded by cross-grader constraint.

    The cross-grader constraint prevents the same LLM that ran an agent session
    from grading its own output.  Pass ``exclude_model_ids`` to
    :meth:`LLMRouter.invoke` to enforce it; this exception fires when every
    chain entry is in the exclusion list.
    """


class LLMUnavailableError(RuntimeError):
    """Raised when no LLM provider in the routing chain can serve a request.

    Subclasses ``RuntimeError`` so existing ``except RuntimeError`` blocks
    keep working. Callers that want to react specifically to "no LLM at
    all" environments should catch this class and degrade to deterministic
    behavior (templates, rules, cached results, or skip the step).

    Attributes:
        function: ICDEV™ function name that was requested.
        chain: List of model names that were tried (may be empty in
            no-LLM mode where probing is short-circuited).
        no_llm_mode: True when this was raised by an explicit no-LLM
            configuration (env var or config flag) rather than runtime
            probe failure.
    """

    def __init__(self, message: str, *, function: str = "", chain=None, no_llm_mode: bool = False):
        super().__init__(message)
        self.function = function
        self.chain = list(chain or [])
        self.no_llm_mode = no_llm_mode


class AISystemSuspendedError(LLMUnavailableError):
    """The function serves an AI use case a named person has SUSPENDED (aia-act-01).

    A policy refusal raised before any provider is touched: no model in the chain
    may serve it, so it is an ``LLMUnavailableError`` -- callers that already degrade
    to deterministic behaviour when no LLM can serve them do so here too, which is
    what a suspension asks for. It is deliberately NOT a ``ForceLocalViolation``:
    that one means "try a local model further down the chain", and a suspended
    system may not be served by any model at all.

    Attributes (beyond LLMUnavailableError's): project_id, use_case, actor_role,
    actor_user_id, reason -- from the ``ai_system_suspensions`` row in force.
    """

    def __init__(self, message: str, *, function: str = "", project_id: str = "", use_case: str = "",
                 actor_role: str = "", actor_user_id: str = "", reason: str = ""):
        super().__init__(message, function=function)
        self.project_id = project_id
        self.use_case = use_case
        self.actor_role = actor_role
        self.actor_user_id = actor_user_id
        self.reason = reason


def _resolve_redaction_fail_closed(llm_redaction_cfg: dict) -> bool:
    """Resolve ``redaction.fail_closed`` from the file that actually documents it.

    THE BUG THIS FIXES (prem-p0-03): the router read this flag from
    ``self._config`` — i.e. ``args/llm_config.yaml`` — whose ``redaction:`` block
    has no ``fail_closed`` key at all. The flag is documented, commented, and set
    in ``args/redaction_config.yaml``, right next to ``mask_at_ingestion``, which
    IS read from there (by the RAG ingestion manager).

    So ``fail_closed`` resolved to False unconditionally, ``RedactionUnavailableError``
    could never fire, and an operator who set ``fail_closed: true`` in the file that
    documents it got NO protection and no warning. A security control that silently
    does nothing is worse than one that is absent: it is believed in.

    Precedence: an explicit key in llm_config.yaml wins (so a deployment can pin it
    next to the routing it belongs to), otherwise the canonical redaction_config.yaml.
    """
    if "fail_closed" in (llm_redaction_cfg or {}):
        return bool(llm_redaction_cfg["fail_closed"])
    try:
        import yaml  # noqa: PLC0415

        path = repo_root(__file__) / "args" / "redaction_config.yaml"
        with open(path, encoding="utf-8") as fh:
            return bool((yaml.safe_load(fh) or {}).get("fail_closed", False))
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("could not read redaction_config.yaml fail_closed: %s", exc)
        return False


def _chain_is_local_only(chain, models: dict, providers: dict) -> bool:
    """Fail-closed wrapper around the ONE locality definition.

    If the locality check cannot even be imported we cannot PROVE the chain stays
    on this machine, so we answer False (not local). Answering True would skip
    redaction on a guarantee we never verified.

    Takes config model NAMES (``qwen3-local``), not provider-side model ids
    (``qwen3:latest``) — see _provider_is_local_only for the reason that matters.
    """
    try:
        from tools.llm.cli_bridge.activate import is_local_only_chain
    except Exception:  # pragma: no cover - defensive
        return False
    return is_local_only_chain(chain, models or {}, providers or {})


def _provider_is_local_only(provider_name: str, providers: dict) -> bool:
    """Fail-closed: does *provider_name* never leave the machine?

    Used at the provider call, where we hold a ``model_cfg`` (which names its
    provider) but only the provider-side ``model_id``. Deciding locality from the
    id would silently always be False — the models map is keyed by config name.
    """
    try:
        from tools.llm.cli_bridge.activate import _is_local_only_provider
    except Exception:  # pragma: no cover - defensive
        return False
    return _is_local_only_provider(provider_name or "", providers or {})


class ForceLocalViolation(RuntimeError):
    """Raised when CUI would egress to a non-local provider.

    The fail-closed rung of the CUI egress guarantee. Raised when the routing
    policy resolved to LOCAL — because the install is air-gapped, because the
    content is classified (declared or derived), or because the function is
    declared ``force_local`` — and the model about to be invoked does not run on
    a local-only provider.

    Refusing is the correct behavior. Falling through to cloud is the bug this
    exception exists to prevent.

    Attributes:
        function: ICDEV™ function whose egress was blocked (may be "" for
            content-only paths such as ChainOrchestrator's ``_invoke_model_direct``).
        chain: the chain under consideration, when known.
        model: the specific model that would have egressed.
        rule: which policy rung fired (see tools/llm/routing_policy.py).
    """

    def __init__(self, message: str, *, function: str = "", chain=None, model: str = "", rule: str = ""):
        super().__init__(message)
        self.function = function
        self.chain = list(chain or [])
        self.model = model
        self.rule = rule


class EgressProxyRequired(ForceLocalViolation):
    """LLM egress must go through a proxy and this call cannot (rpx-egr-02).

    Raised when ``proxy.require`` / ``ICDEV_LLM_EGRESS_REQUIRE_PROXY`` is on and
    either no proxy resolves or the provider cannot be pinned to one explicitly.
    A policy refusal, like its parent: the chain walks on, the model is not
    penalised, and an exhausted chain reports the refusal, not "all failed".
    """


class RedactionUnavailableError(RuntimeError):
    """Raised (only when ``redaction.fail_closed`` is enabled) when the PII/CUI
    sanitizer that MUST run before an LLM call is missing or errors — so raw
    sensitive text is never sent unredacted (trust-mask-01).

    Fail-open (the default) logs and proceeds; fail-closed raises this to abort
    the LLM call. Legitimate skips (redaction disabled, excluded function,
    local-only routing) never raise — they are not failures.

    Attributes:
        function: ICDEV™ function whose egress was blocked.
    """

    def __init__(self, message: str, *, function: str = ""):
        super().__init__(message)
        self.function = function


def _expand_env(value):
    """Expand ${VAR:-default} patterns in string values.

    A default may itself be a reference -- ``${VLLM_EMBED_BASE_URL:-${VLLM_BASE_URL:-}}``
    (omx-vllm-03) -- so the INNERMOST reference is resolved first, repeatedly.
    An unset reference with no default is left as written, as before.
    """
    if not isinstance(value, str):
        return value
    pattern = r"\$\{([^${}]+)\}"

    def replacer(match):
        expr = match.group(1)
        if ":-" in expr:
            var, default = expr.split(":-", 1)
            return os.environ.get(var, default)
        return os.environ.get(expr, match.group(0))

    for _ in range(8):
        expanded = re.sub(pattern, replacer, value)
        if expanded == value:
            break
        value = expanded
    return value


# ---------------------------------------------------------------------------
# Retry / graceful-degradation helpers (module-level so tests can import them)
# ---------------------------------------------------------------------------

_RETRY_DELAYS: list = [5, 15]
"""Default sleep seconds between retry attempts (attempt 1→2, 2→3)."""


def _is_transient(exc: Exception) -> bool:
    """Return True when *exc* looks like a temporary infrastructure fault worth retrying.

    Non-retryable types (CrossGraderViolation, ValueError, PermissionError) are
    excluded unconditionally; everything else is classified by message keywords so
    the router backs off on timeouts, rate limits, and 5xx responses.
    """
    if isinstance(exc, (CrossGraderViolation, ValueError, PermissionError)):
        return False
    msg = str(exc).lower()
    return any(
        s in msg
        for s in ("timeout", "rate limit", "503", "502", "temporarily", "overloaded", "connection")
    )


def _safe_release_point(text: str, surrogates: List[str]) -> int:
    """Length of the prefix of ``text`` that can be de-anonymized and released now.

    The earliest index whose suffix is a PROPER prefix of some surrogate
    (case-insensitive) is where an incomplete surrogate may begin; everything
    before it is safe -- a surrogate starting earlier and running past the end
    would make an even earlier suffix a prefix, contradicting minimality.
    """
    low = text.lower()
    for i in range(len(low)):
        tail = low[i:]
        if any(len(s) > len(tail) and s.startswith(tail) for s in surrogates):
            return i
    return len(text)


class LLMRouter:
    """Config-driven router that maps ICDEV™ functions to LLM providers.

    Walks fallback chains, probes availability, and returns the first
    responsive provider + model pair.
    """

    # Runtime dual-model toggle (None = use config/env, True/False = explicit)
    _dual_model_runtime: Optional[bool] = None

    # RL router singleton (shared across all LLMRouter instances in process)
    _rl_router_instance = None

    # Response cache singleton (D-CACHE-1)
    _response_cache_instance: Optional["LLMResponseCache"] = None

    # Degraded tier2 models — circuit-breaker for rate-limited models (D-AUTO-DEGRADE)
    _degraded_tier2_models: set = set()
    _degraded_tier2_probed_at: Dict[str, float] = {}
    _DEGRADATION_PROBE_INTERVAL_SECONDS: float = 300.0  # 5 minutes

    # Embedding providers that failed their availability probe — the same
    # circuit-breaker idea applied to `embeddings.default_chain`.
    #
    # Without this, a chain like [openai-embed, gemini-embed, nomic-embed-local]
    # re-probes BOTH cloud providers on every cold process before reaching the
    # local one. Measured on this machine with an invalid OpenAI key: ~12s of
    # failing round-trips ahead of a 0.06s local embed, paid again by every
    # dashboard restart, CLI invocation and worker process.
    #
    # Persisted like _degraded_tier2_* so the knowledge survives process exit;
    # a short TTL means a repaired credential recovers on its own.
    _embedding_unavailable_at: Dict[str, float] = {}
    _EMBEDDING_UNAVAILABLE_TTL_SECONDS: float = 900.0  # 15 minutes

    def __init__(self, config_path=None):
        self._config_path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
        self._config: Dict = {}
        self._providers: Dict[str, LLMProvider] = {}
        self._embedding_providers: Dict[str, EmbeddingProvider] = {}
        self._availability_cache: Dict[str, bool] = {}
        self._availability_cache_time: float = 0.0
        self._cache_ttl: float = 1800.0

        self._load_config()
        self._maybe_activate_cli_bridge()
        self._load_degraded_tier2_state()
        self._load_embedding_unavailable()

    # -------------------------------------------------------------------
    # Dual-model mode (RTX 4060 Ti 8GB VRAM — 2 models resident)
    # -------------------------------------------------------------------
    @classmethod
    def set_dual_model(cls, enabled: bool) -> None:
        """Toggle dual-model mode at runtime (e.g. from dashboard)."""
        cls._dual_model_runtime = enabled
        logger.info("Dual-model mode %s (runtime toggle)", "ENABLED" if enabled else "DISABLED")

    @classmethod
    def get_dual_model(cls) -> bool:
        """Check if dual-model mode is active."""
        if cls._dual_model_runtime is not None:
            return cls._dual_model_runtime
        env = os.environ.get("ICDEV_DUAL_MODEL", "").lower()
        return env in ("true", "1", "yes")

    @staticmethod
    def is_dual_model_active(cfg: dict) -> bool:
        """Check dual-model from config + env + runtime toggle."""
        # Runtime toggle takes priority
        if LLMRouter._dual_model_runtime is not None:
            return LLMRouter._dual_model_runtime
        # Env var next
        env = os.environ.get("ICDEV_DUAL_MODEL", "").lower()
        if env in ("true", "1", "yes"):
            return True
        if env in ("false", "0", "no"):
            return False
        # Config value (supports ${ICDEV_DUAL_MODEL:-false} expansion)
        dm = cfg.get("dual_model", {})
        val = str(dm.get("enabled", "false")).lower()
        return val in ("true", "1", "yes")

    # -------------------------------------------------------------------
    # RL router (lazy singleton)
    # -------------------------------------------------------------------
    def _get_rl_router(self):
        """Return the process-wide RLRouter singleton (lazy-init).

        Reads `rl_routing.enabled` from llm_config.yaml (default True).
        Falls back to a disabled stub on import errors so existing routing
        is never disrupted.
        """
        if LLMRouter._rl_router_instance is not None:
            return LLMRouter._rl_router_instance

        enabled = self._config.get("rl_routing", {}).get("enabled", True)
        try:
            from tools.llm.rl_router import RLRouter

            LLMRouter._rl_router_instance = RLRouter(enabled=enabled)
        except Exception as exc:
            logger.debug("RL router unavailable, using passthrough: %s", exc)

            class _NoopRL:
                def rank_models(self, fn, models):
                    return models

                def record_outcome(self, *a, **kw):
                    pass

            LLMRouter._rl_router_instance = _NoopRL()

        return LLMRouter._rl_router_instance

    # -------------------------------------------------------------------
    # Config loading
    # -------------------------------------------------------------------
    def _load_config(self):
        """Load and parse llm_config.yaml."""
        if yaml is None:
            logger.warning("PyYAML not available — using empty LLM config")
            self._config = {}
            return
        if not self._config_path.exists():
            logger.warning("LLM config not found at %s — using empty config", self._config_path)
            self._config = {}
            return
        try:
            with open(self._config_path, "r", encoding="utf-8") as f:
                self._config = yaml.safe_load(f) or {}
            self._cache_ttl = float(self._config.get("settings", {}).get("availability_cache_ttl_seconds", 1800))
            logger.info(
                "LLM config loaded: %d providers, %d models, %d routes",
                len(self._config.get("providers", {})),
                len(self._config.get("models", {})),
                len(self._config.get("routing", {})),
            )
            self._register_discovered_models()
            self._resolve_templated_model_ids()
            self._register_discovered_vllm_models()
            self._apply_profile_defaults()
        except Exception as exc:
            logger.error("Failed to load LLM config: %s", exc)
            self._config = {}

    def _maybe_activate_cli_bridge(self):
        """Prepend the local Claude CLI provider to routing chains when enabled.

        Auto-on when air-gapped or no cloud API key is configured; gated by the
        ``ICDEV_CLI_BRIDGE`` env var (false = hard-disable, true = force-enable).
        Idempotent and failure-tolerant — never disrupts routing if anything
        goes wrong (e.g. cli_bridge package missing).
        """
        try:
            from tools.llm.cli_bridge.activate import maybe_activate

            self._config = maybe_activate(self._config)
        except Exception as exc:
            logger.debug("CLI bridge hook skipped: %s", exc)

    # -------------------------------------------------------------------
    # Tier2 auto-degradation helpers (D-AUTO-DEGRADE)
    # -------------------------------------------------------------------
    def _degrade_tier2_model(self, model_name: str, resume_at: float = 0.0) -> None:
        """Mark a tier2 model as degraded and persist the state.

        Args:
            model_name: Model to degrade.
            resume_at: Optional Unix timestamp when the model is expected to recover
                (parsed from provider error message). If 0, default probe interval is used.
        """
        LLMRouter._degraded_tier2_models.add(model_name)
        LLMRouter._degraded_tier2_probed_at[model_name] = resume_at if resume_at else time.time()
        logger.warning(
            "Tier2 model degraded: %s (rate limit detected, resume_at=%s)",
            model_name,
            datetime.fromtimestamp(resume_at, tz=timezone.utc).isoformat() if resume_at else "default",
        )
        self._persist_degraded_tier2_state()

    def _recover_tier2_model(self, model_name: str) -> None:
        """Clear degradation for a recovered tier2 model."""
        LLMRouter._degraded_tier2_models.discard(model_name)
        LLMRouter._degraded_tier2_probed_at.pop(model_name, None)
        logger.info("Tier2 model recovered: %s", model_name)
        self._persist_degraded_tier2_state()

    def _is_tier2_degraded(self, model_name: str) -> bool:
        """Check if a tier2 model is currently degraded.

        omx-adapt-06: also True while the model's provider FAMILY is exhausted
        (``provider:<family>`` in the same state), so two-tier stops planning on
        an exhausted Claude subscription exactly as it would on a degraded model.
        """
        return (model_name in LLMRouter._degraded_tier2_models
                or self._model_family_exhausted(model_name))

    def _model_family_exhausted(self, model_name: str) -> bool:
        try:
            from tools.llm import provider_exhaustion as _pe

            policy = _pe.load_policy(self._config)
            provider = self._get_model_config(model_name).get("provider", "")
            fam = _pe.family_for_router_provider(provider, policy)
            return bool(fam) and _pe.exhausted_until(fam) is not None
        except Exception:  # noqa: BLE001 -- exhaustion state is advisory
            return False

    def _should_probe_degraded(self, model_name: str) -> bool:
        """Check if enough time has passed since last probe (or resume_at) to try again."""
        if self._model_family_exhausted(model_name):
            # Probing an exhausted subscription before its resume time only
            # spends a request to learn what the body already said.
            return False
        last_probe = LLMRouter._degraded_tier2_probed_at.get(model_name, 0.0)
        # If resume_at was parsed from error message, use it directly
        if last_probe > time.time():
            return False
        return (time.time() - last_probe) >= self._DEGRADATION_PROBE_INTERVAL_SECONDS

    def _get_degraded_tier2_fallback(self, cfg: dict) -> str:
        """Return the fallback model to use when tier2 is degraded.

        Prefers the configured tier1_model, falling back to qwen3-local or kimi-cloud.
        """
        tier1 = _expand_env(cfg.get("tier1_model", "qwen3-local"))
        return tier1

    def _probe_degraded_tier2(self, model_name: str) -> bool:
        """Attempt a lightweight probe of a degraded tier2 model.

        Returns True if the model responds successfully, False otherwise.
        """
        LLMRouter._degraded_tier2_probed_at[model_name] = time.time()
        model_cfg = self._get_model_config(model_name)
        if not model_cfg:
            return False
        provider_name = model_cfg.get("provider", "")
        provider = self._get_provider(provider_name)
        if provider is None:
            return False
        model_id = model_cfg.get("model_id", "")
        try:
            # Minimal request — hard 8-second timeout
            resp = self._provider_invoke(
                provider,
                LLMRequest(messages=[{"role": "user", "content": "ping"}]),
                model_id,
                model_cfg,
            )
            return bool(resp.content) or bool(resp.stop_reason)
        except Exception:
            return False

    def _persist_degraded_tier2_state(self) -> None:
        """Persist degraded tier2 state to a lightweight JSON file."""
        try:
            from tools.llm import provider_exhaustion as _pe

            state_path = _pe.state_path()
            # omx-adapt-06: the same file carries `provider:<family>` exhaustion
            # entries written by OTHER processes. Rewriting it from this
            # process's model set alone would erase them, so they are kept from
            # disk and never managed here.
            on_disk = {}
            if state_path.exists():
                with open(state_path, "r", encoding="utf-8") as f:
                    on_disk = json.load(f) or {}
            kept = [k for k in on_disk.get("degraded") or [] if str(k).startswith("provider:")]
            kept_at = {k: v for k, v in (on_disk.get("probed_at") or {}).items()
                       if str(k).startswith("provider:")}
            models = [m for m in LLMRouter._degraded_tier2_models
                      if not str(m).startswith("provider:")]
            state = {
                **on_disk,
                "degraded": sorted(set(models) | set(kept)),
                "probed_at": {
                    **{k: v for k, v in LLMRouter._degraded_tier2_probed_at.items()
                       if not str(k).startswith("provider:")},
                    **kept_at,
                },
            }
            with open(state_path, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
        except Exception:
            pass  # Best-effort persistence

    # -------------------------------------------------------------------
    # Embedding availability circuit-breaker
    # -------------------------------------------------------------------
    _EMBEDDING_STATE_FILENAME = "llm_embedding_unavailable.json"

    @classmethod
    def _embedding_state_path(cls):
        return BASE_DIR / "data" / cls._EMBEDDING_STATE_FILENAME

    @classmethod
    def _load_embedding_unavailable(cls) -> None:
        """Load the persisted set of embedding providers that failed probing."""
        try:
            path = cls._embedding_state_path()
            if path.exists():
                with open(path, "r", encoding="utf-8") as f:
                    state = json.load(f)
                loaded = state.get("unavailable_at", {})
                if isinstance(loaded, dict):
                    cls._embedding_unavailable_at = {
                        str(k): float(v) for k, v in loaded.items()
                    }
        except Exception:  # noqa: BLE001 - state is an optimisation, never a gate
            pass

    @classmethod
    def _save_embedding_unavailable(cls) -> None:
        try:
            path = cls._embedding_state_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"unavailable_at": cls._embedding_unavailable_at}, f, indent=2)
        except Exception:  # noqa: BLE001
            pass

    @classmethod
    def _embedding_recently_failed(cls, model_name: str) -> bool:
        """True when ``model_name`` failed a probe inside the TTL.

        Time-boxed rather than permanent: a provider marked dead forever would
        make a fixed API key look like it changed nothing.
        """
        ts = cls._embedding_unavailable_at.get(model_name)
        if ts is None:
            return False
        if (time.time() - ts) >= cls._EMBEDDING_UNAVAILABLE_TTL_SECONDS:
            cls._embedding_unavailable_at.pop(model_name, None)
            return False
        return True

    @classmethod
    def _mark_embedding_unavailable(cls, model_name: str) -> None:
        cls._embedding_unavailable_at[model_name] = time.time()
        cls._save_embedding_unavailable()

    @classmethod
    def reset_embedding_availability(cls) -> None:
        """Forget every recorded embedding failure and re-probe on next use.

        For callers that have just fixed a credential and do not want to wait
        out the TTL (e.g. a settings page that saved a new API key).
        """
        cls._embedding_unavailable_at = {}
        cls._save_embedding_unavailable()

    def _load_degraded_tier2_state(self) -> None:
        """Load degraded tier2 state from persistent JSON file."""
        try:
            from tools.llm import provider_exhaustion as _pe

            state_path = _pe.state_path()
            if state_path.exists():
                with open(state_path, "r", encoding="utf-8") as f:
                    state = json.load(f)
                LLMRouter._degraded_tier2_models = set(state.get("degraded", []))
                LLMRouter._degraded_tier2_probed_at = state.get("probed_at", {})
                if LLMRouter._degraded_tier2_models:
                    logger.info(
                        "Loaded %d degraded tier2 models from state: %s",
                        len(LLMRouter._degraded_tier2_models),
                        sorted(list(LLMRouter._degraded_tier2_models)),
                    )
        except Exception:
            pass

    # -------------------------------------------------------------------
    # No-LLM mode (deterministic-only environments)
    # -------------------------------------------------------------------
    # Some deployments have NO LLM at all — no Ollama, no API keys, no
    # vLLM, nothing. ICDEV™'s deterministic tools (templates, rules,
    # static analysis, compliance generation) still work in those
    # environments; the router just needs to short-circuit instead of
    # spending 30+ seconds probing every chain entry.
    #
    # Activation:
    #   1. ICDEV_NO_LLM=true env var (highest priority)
    #   2. settings.no_llm: true in args/llm_config.yaml
    #   3. Auto-detected at runtime by has_any_llm() returning False
    #
    # Process-wide cache so callers can poll cheaply.
    _no_llm_runtime_cache: Optional[bool] = None
    _no_llm_runtime_cache_time: float = 0.0
    _NO_LLM_CACHE_TTL: float = 300.0  # 5 minutes

    def is_no_llm_mode(self) -> bool:
        """Return True when this environment has no LLM available.

        Cheap check — only consults env var and config. Does NOT probe
        the network. For a probing check, use ``has_any_llm()``.
        """
        env = os.environ.get("ICDEV_NO_LLM", "").lower()
        if env in ("true", "1", "yes"):
            return True
        if env in ("false", "0", "no"):
            return False
        return bool(self._config.get("settings", {}).get("no_llm", False))

    def has_any_llm(self, refresh: bool = False) -> bool:
        """Return True if at least one model in any routing chain works.

        Walks the union of all model chains in the config and asks each
        provider whether it can serve a request. Result is cached for
        ``_NO_LLM_CACHE_TTL`` seconds so callers can poll cheaply (e.g.
        from a dashboard health check or a request preflight).

        Honors ``is_no_llm_mode()`` — when explicit no-LLM mode is set,
        returns False immediately without probing.

        Args:
            refresh: When True, ignore the cached result and re-probe.

        Returns:
            True if at least one provider+model pair is reachable.
        """
        if self.is_no_llm_mode():
            return False

        now = time.time()
        if (
            not refresh
            and LLMRouter._no_llm_runtime_cache is not None
            and (now - LLMRouter._no_llm_runtime_cache_time) < self._NO_LLM_CACHE_TTL
        ):
            return LLMRouter._no_llm_runtime_cache

        # Collect every model name referenced by any routing chain
        seen: set = set()
        for route in self._config.get("routing", {}).values():
            for model_name in route.get("chain", []) or []:
                seen.add(model_name)

        # Probe in chain-priority order: default chain first if present,
        # so common cases short-circuit fast.
        default_chain = self._config.get("routing", {}).get("default", {}).get("chain", []) or []
        ordered = list(default_chain) + [m for m in seen if m not in default_chain]

        result = False
        for model_name in ordered:
            try:
                if self._check_model_available(model_name):
                    result = True
                    break
            except Exception:
                continue

        LLMRouter._no_llm_runtime_cache = result
        LLMRouter._no_llm_runtime_cache_time = now
        if not result:
            logger.warning(
                "has_any_llm: no provider/model pair is reachable across %d configured models — "
                "ICDEV™ will run in no-LLM (deterministic-only) mode",
                len(ordered),
            )
        return result

    @classmethod
    def clear_no_llm_cache(cls) -> None:
        """Clear the cached has_any_llm() result (e.g. after enabling Ollama)."""
        cls._no_llm_runtime_cache = None
        cls._no_llm_runtime_cache_time = 0.0

    # -------------------------------------------------------------------
    # Provider instantiation (lazy)
    # -------------------------------------------------------------------
    def _get_provider(self, provider_name: str) -> Optional[LLMProvider]:
        """Get or create a provider instance by name."""
        if provider_name in self._providers:
            return self._providers[provider_name]

        provider_cfg = self._config.get("providers", {}).get(provider_name, {})
        if not provider_cfg:
            logger.warning("Provider '%s' not found in config", provider_name)
            return None

        # LPX (lpx-proxy-03): when the opt-in LLM proxy gateway is enabled,
        # redirect cloud providers' base_url to the proxy and swap in a virtual
        # key. No-op (default) when ICDEV_LLM_PROXY_ENABLED is unset, and never
        # touches ollama/bedrock. Distinct from proxy_resolver's HTTPS_PROXY.
        try:
            from tools.llm.proxy_gateway import apply_gateway_to_provider_cfg

            provider_cfg = apply_gateway_to_provider_cfg(provider_name, provider_cfg)
        except Exception as exc:  # pragma: no cover - defensive import guard
            logger.debug("LLM proxy gateway resolution skipped: %s", exc)

        # LPX (lpx-keys-04): a per-person LOCAL CANVAS COPY must fail CLOSED with a
        # clear message when it has no virtual key — never silently fall back to a
        # real provider key. This runs OUTSIDE the try/except above on purpose so
        # LocalCopyEgressError is NOT swallowed. apply_gateway_to_provider_cfg has
        # already forced api_key_env to the virtual key, so even a swallowed raise
        # cannot leak a real key. No-op unless ICDEV_LLM_LOCAL_COPY is truthy.
        from tools.llm.proxy_gateway import enforce_local_copy_egress

        enforce_local_copy_egress(provider_cfg)

        ptype = provider_cfg.get("type", "")
        instance = None

        try:
            if ptype == "bedrock":
                from tools.llm.bedrock_provider import BedrockLLMProvider

                region = _expand_env(provider_cfg.get("region", "us-gov-west-1"))
                instance = BedrockLLMProvider(region=region)

            elif ptype == "anthropic":
                from tools.llm.anthropic_provider import AnthropicLLMProvider

                api_key_env = provider_cfg.get("api_key_env", "ANTHROPIC_API_KEY")
                api_key = os.environ.get(api_key_env, "")
                base_url = provider_cfg.get("base_url", "https://api.anthropic.com")
                instance = AnthropicLLMProvider(api_key=api_key, base_url=base_url)

            elif ptype == "ollama":
                from tools.llm.ollama_provider import OllamaProvider

                base_url = _expand_env(provider_cfg.get("base_url", "http://localhost:11434"))
                api_key_env = provider_cfg.get("api_key_env", "")
                api_key = _expand_env(provider_cfg.get("api_key", ""))
                if not api_key and api_key_env:
                    api_key = os.getenv(api_key_env, "")
                instance = OllamaProvider(base_url=base_url, api_key=api_key)

            elif ptype == "gemini":
                from tools.llm.gemini_provider import GeminiProvider

                api_key = provider_cfg.get("api_key", "")
                if not api_key:
                    api_key_env = provider_cfg.get("api_key_env", "GOOGLE_API_KEY")
                    if api_key_env:
                        api_key = os.environ.get(api_key_env, "")
                instance = GeminiProvider(api_key=api_key)

            elif ptype in ("openai", "openai_compatible"):
                from tools.llm.openai_provider import OpenAICompatibleProvider

                api_key = provider_cfg.get("api_key", "")
                if not api_key:
                    api_key_env = provider_cfg.get("api_key_env", "")
                    if api_key_env:
                        api_key = os.environ.get(api_key_env, "")
                base_url = _expand_env(provider_cfg.get("base_url", "https://api.openai.com/v1"))
                instance = OpenAICompatibleProvider(
                    api_key=api_key,
                    base_url=base_url,
                    provider_label=provider_name,
                )

            elif ptype == "azure_openai":
                from tools.llm.azure_openai_provider import AzureOpenAIProvider

                endpoint = _expand_env(provider_cfg.get("endpoint", ""))
                api_key = _expand_env(provider_cfg.get("api_key", ""))
                if not api_key:
                    api_key_env = provider_cfg.get("api_key_env", "AZURE_OPENAI_API_KEY")
                    api_key = os.environ.get(api_key_env, "")
                api_version = provider_cfg.get("api_version", "2024-06-01")
                instance = AzureOpenAIProvider(
                    endpoint=endpoint,
                    api_key=api_key,
                    api_version=api_version,
                )

            elif ptype == "vertex_ai":
                from tools.llm.vertex_ai_provider import VertexAIProvider

                project_id = _expand_env(provider_cfg.get("project_id", ""))
                location = provider_cfg.get("location", "us-east4")
                instance = VertexAIProvider(
                    project_id=project_id,
                    location=location,
                )

            elif ptype == "oci_genai":
                from tools.llm.oci_genai_provider import OCIGenAIProvider

                compartment_id = _expand_env(provider_cfg.get("compartment_id", ""))
                serving_mode = provider_cfg.get("serving_mode", "ON_DEMAND")
                instance = OCIGenAIProvider(
                    compartment_id=compartment_id,
                    serving_mode=serving_mode,
                )

            elif ptype == "ibm_watsonx":
                from tools.llm.ibm_watsonx_provider import IBMWatsonxProvider

                api_key = _expand_env(provider_cfg.get("api_key", ""))
                if not api_key:
                    api_key_env = provider_cfg.get("api_key_env", "IBM_CLOUD_API_KEY")
                    api_key = os.environ.get(api_key_env, "")
                project_id = _expand_env(provider_cfg.get("project_id", ""))
                if not project_id:
                    project_id = os.environ.get("IBM_WATSONX_PROJECT_ID", "")
                url = _expand_env(provider_cfg.get("url", ""))
                if not url:
                    url = os.environ.get("IBM_WATSONX_URL", "https://us-south.ml.cloud.ibm.com")
                instance = IBMWatsonxProvider(
                    api_key=api_key,
                    project_id=project_id,
                    url=url,
                )

            elif ptype == "cli":
                from tools.llm.cli_bridge.cli_provider import CLILLMProvider

                instance = CLILLMProvider(
                    cli_binary=_expand_env(provider_cfg.get("cli_binary", "claude")),
                    backend=provider_cfg.get("backend", "auto"),
                    soft_wait_seconds=int(provider_cfg.get("soft_wait_seconds", 60)),
                )

            else:
                logger.warning("Unknown provider type: %s", ptype)
                return None

        except ImportError as exc:
            logger.warning("Could not import provider '%s': %s", provider_name, exc)
            return None
        except Exception as exc:
            logger.warning("Failed to create provider '%s': %s", provider_name, exc)
            return None

        if instance:
            self._providers[provider_name] = instance
            logger.debug("Created provider instance: %s (%s)", provider_name, ptype)

        return instance

    # -------------------------------------------------------------------
    # Model resolution
    # -------------------------------------------------------------------
    def _get_model_config(self, model_name: str) -> dict:
        """Get model configuration by logical name."""
        return self._config.get("models", {}).get(model_name, {})

    def _check_model_available(self, model_name: str) -> bool:
        """Check if a model is available, using cache."""
        now = time.time()
        if (now - self._availability_cache_time) > self._cache_ttl:
            self._availability_cache = {}
            self._availability_cache_time = now

        if model_name in self._availability_cache:
            return self._availability_cache[model_name]

        model_cfg = self._get_model_config(model_name)
        if not model_cfg or model_cfg.get("_model_id_unset"):
            self._availability_cache[model_name] = False
            return False

        provider_name = model_cfg.get("provider", "")
        provider = self._get_provider(provider_name)
        if provider is None:
            self._availability_cache[model_name] = False
            return False

        prefer_local = self._config.get("settings", {}).get("prefer_local", False)
        if prefer_local:
            # In prefer_local mode, skip every provider that is not local -- by THE
            # egress definition (omx-vllm-01), never an inline type check.
            if not _provider_is_local_only(provider_name, self._config.get("providers", {})):
                self._availability_cache[model_name] = False
                return False

        try:
            # rpx-egr-01: the availability probe is egress too -- same proxy, same refusal.
            self._apply_network_guard(provider)
            available = provider.check_availability(model_cfg.get("model_id", ""))
            self._availability_cache[model_name] = available
            return available
        except Exception:
            self._availability_cache[model_name] = False
            return False

    # -------------------------------------------------------------------
    # Routing
    # -------------------------------------------------------------------
    def get_provider_for_function(self, function: str) -> Tuple[Optional[LLMProvider], str, dict]:
        """Resolve function to (provider, model_id, model_config).

        Walks the fallback chain for the given function.
        Returns (None, "", {}) if no model is available.
        """
        routing = self._config.get("routing", {})
        route = routing.get(function, routing.get("default", {}))
        chain = self._apply_provider_failover(route.get("chain", []), function)
        chain = self._apply_anthropic_billing(chain, function)

        if not chain:
            logger.warning("No routing chain for function '%s'", function)
            return None, "", {}

        for model_name in chain:
            if self._check_model_available(model_name):
                model_cfg = self._get_model_config(model_name)
                provider_name = model_cfg.get("provider", "")
                provider = self._get_provider(provider_name)
                if provider:
                    logger.debug(
                        "Resolved %s -> %s (%s via %s)",
                        function,
                        model_name,
                        model_cfg.get("model_id"),
                        provider_name,
                    )
                    return provider, model_cfg.get("model_id", ""), model_cfg

        # Fallback: try first model in chain without availability check
        if chain:
            model_name = chain[0]
            model_cfg = self._get_model_config(model_name)
            provider_name = model_cfg.get("provider", "")
            provider = self._get_provider(provider_name)
            if provider:
                logger.warning(
                    "No confirmed available model for '%s'; attempting %s anyway",
                    function,
                    model_name,
                )
                return provider, model_cfg.get("model_id", ""), model_cfg

        return None, "", {}

    def get_effort(self, function: str) -> str:
        """Get configured effort level for a function."""
        routing = self._config.get("routing", {})
        route = routing.get(function, routing.get("default", {}))
        return route.get("effort", "medium")

    def is_force_local(self, function: str) -> bool:
        """True if *function* is declared ``force_local`` in args/llm_config.yaml.

        Public so callers can honour the declaration without re-parsing the config.
        """
        from tools.llm.routing_policy import is_force_local as _ifl

        return _ifl(function, self._config)

    def _get_chain_for_function(self, function: str) -> list:
        """Get the model chain for a function.

        Applies the request-scoped CLI bridge override (if set) so a per-page
        toggle takes effect at invoke time even though the base config was
        rewritten once at construction. A ``False`` override strips the
        ``claude-cli`` model from the chain so invocation bypasses the bridge.

        Then filters to local models for a ``force_local`` function. This runs
        AFTER the bridge override deliberately: a ``True`` override PREPENDS
        ``claude-cli`` — a cloud egress path — to whatever chain it is handed, so a
        chain that is local-only in YAML can still be fronted by the bridge at
        invoke time. The old per-function pins never closed that.

        This filtering is DEFENCE IN DEPTH, not the guarantee. The guarantee is
        _enforce_routing_policy at the provider call, which also covers the paths
        that never consult a chain at all (two_tier) or rewrite it afterwards (RL
        re-ranking). Filtering here means a force_local call PREFERS its local
        model rather than refusing each cloud model in turn.
        """
        routing = self._config.get("routing", {})
        route = routing.get(function, routing.get("default", {}))
        chain = route.get("chain", [])
        try:
            from tools.llm.cli_bridge.activate import apply_cli_bridge_override

            chain = apply_cli_bridge_override(chain)
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("CLI bridge override skipped: %s", exc)
            chain = list(chain)

        # omx-adapt-06: AFTER the bridge override (which may prepend claude-cli)
        # and BEFORE force_local (which then drops any cloud failover model).
        chain = self._apply_provider_failover(chain, function)
        # omx-guard-07-d4: a metered Anthropic entry becomes claude-cli.
        chain = self._apply_anthropic_billing(chain, function)

        if not (route or {}).get("force_local", False):
            return chain

        try:
            from tools.llm.cli_bridge.activate import is_local_only_model
        except ImportError as exc:  # pragma: no cover - defensive
            # Cannot prove locality => cannot permit the call. Refuse, don't guess.
            raise ForceLocalViolation(
                f"Function '{function}' is force_local but the locality check is "
                f"unavailable ({exc}); refusing to route CUI without proof it stays local.",
                function=function,
                chain=chain,
                rule="force_local",
            ) from exc

        models = self._config.get("models", {})
        providers = self._config.get("providers", {})
        local_chain = [m for m in chain if is_local_only_model(m, models, providers)]

        dropped = [m for m in chain if m not in local_chain]
        if dropped:
            # Not debug: a cloud model reaching a CUI function is a security event.
            logger.warning(
                "force_local[%s]: dropped non-local model(s) %s — CUI must not egress",
                function, dropped,
            )

        if not local_chain:
            raise ForceLocalViolation(
                f"Function '{function}' is force_local (handles raw CUI) but no local "
                f"provider remains in its chain {list(chain)!r}. Refusing to route to "
                f"cloud. Start Ollama, or fix the chain in args/llm_config.yaml.",
                function=function,
                chain=chain,
                rule="force_local",
            )
        return local_chain

    def _apply_provider_failover(self, chain: list, function: str = "") -> list:
        """Skip an exhausted provider family; use its declared failover models.

        omx-adapt-06. The families, their router providers and the failover
        models are declared in ``provider_failover`` (args/llm_config.yaml);
        the exhaustion state is shared with every other process. Fails open:
        any error returns the chain unchanged.
        """
        try:
            from tools.llm import provider_exhaustion as _pe

            policy = _pe.load_policy(self._config)
            if not policy:
                return list(chain)
            out = _pe.apply_to_chain(list(chain), self._config.get("models", {}), policy)
            if out != list(chain):
                logger.info(
                    "provider failover[%s]: %s -> %s (exhausted: %s)",
                    function or "?", list(chain), out,
                    {f: st["resume_at"] for f, st in _pe.snapshot(policy=policy).items()
                     if st["exhausted"]},
                )
            return out
        except Exception as exc:  # noqa: BLE001
            logger.debug("provider failover skipped: %s", exc)
            return list(chain)

    def _is_metered_anthropic_model(self, model_name: str) -> bool:
        """True when *model_name* is served by a direct (metered) Anthropic API provider."""
        provider_name = self._get_model_config(model_name).get("provider", "")
        provider_cfg = self._config.get("providers", {}).get(provider_name, {}) or {}
        return provider_cfg.get("type", "") == "anthropic"

    def _apply_anthropic_billing(self, chain: list, function: str = "") -> list:
        """Under ``anthropic_billing: subscription_only``, route Claude to claude-cli.

        omx-guard-07-d4. Every chain entry served by a direct Anthropic API
        provider (``type: anthropic`` -- billed per token against an API key) is
        skipped, and the CLI bridge model takes the position of the first one,
        so a Claude request is answered by the subscription-backed ``claude``
        binary instead of falling through to some other vendor. Each skip is
        logged with its reason. ``allow_metered`` returns the chain unchanged.

        Fails CLOSED: the policy reader already resolves a broken policy file
        to subscription_only, and a failure here does not leave the metered
        entries in place.
        """
        from tools.llm import anthropic_billing as _ab

        if not _ab.subscription_only():
            return list(chain)

        from tools.llm.cli_bridge.activate import CLI_MODEL_NAME

        cli_declared = bool(self._get_model_config(CLI_MODEL_NAME))
        out: list = []
        skipped: list = []
        for model_name in chain:
            if not self._is_metered_anthropic_model(model_name):
                if model_name not in out:
                    out.append(model_name)
                continue
            skipped.append(model_name)
            if cli_declared and CLI_MODEL_NAME not in out:
                out.append(CLI_MODEL_NAME)
        # A claude-cli entry later in the YAML chain is already placed; drop the repeat.
        if skipped:
            logger.warning(
                "anthropic billing[%s]: skipped metered Anthropic API model(s) %s "
                "-- anthropic_billing=subscription_only; resolved via %s",
                function or "?", skipped,
                CLI_MODEL_NAME if cli_declared else "nothing (claude-cli not declared)",
            )
        return out

    def resolve_model(self, model_name: str) -> Tuple[Optional[LLMProvider], str, dict]:
        """Resolve one logical model name to (provider, model_id, model_config).

        The billing policy applies: under subscription_only a model on a direct
        Anthropic API provider resolves to the claude-cli bridge.
        """
        resolved = self._apply_anthropic_billing([model_name])
        if not resolved:
            return None, "", {}
        model_cfg = self._get_model_config(resolved[0])
        if not model_cfg:
            return None, "", {}
        provider = self._get_provider(model_cfg.get("provider", ""))
        if provider is None:
            return None, "", {}
        return provider, model_cfg.get("model_id", ""), model_cfg

    def _log_telemetry(
        self,
        function: str,
        request,
        response,
        model_id: str,
        provider_name: str,
        latency_ms: int,
        chain_ctx: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Log AI interaction to ai_telemetry table (D218), then to W3C PROV (aia-rec-03).

        aia-rec-01: also writes the replayable call record -- the model asked for,
        where in the fallback chain it was served (``chain_ctx``, known only to the
        chain walks), the system prompt hash, the generation settings, the
        prompt-registry layers applied and the run's correlation id.
        """
        import hashlib

        # aia-trc-03: a message's content is a LIST of blocks once a tool has run
        # (tool_use / tool_result). Joining those raised TypeError, the caller's
        # bare ``except: pass`` swallowed it, and every agent-loop call after its
        # first tool turn wrote NO ai_telemetry row. A string keeps its historical
        # hash; a block list is hashed as its canonical JSON.
        def _content_text(content) -> str:
            if isinstance(content, str):
                return content
            return json.dumps(content, sort_keys=True, default=str) if content else ""

        prompt_text = " ".join(_content_text(m.get("content", ""))
                               for m in (request.messages or []) if isinstance(m, dict))
        prompt_hash = hashlib.sha256(prompt_text.encode("utf-8", errors="replace")).hexdigest()[:32]
        response_hash = hashlib.sha256(
            (getattr(response, "content", "") or "").encode("utf-8", errors="replace")
        ).hexdigest()[:32]

        call_record = LLMRouter._call_record(request, model_id, chain_ctx)  # reads nothing off self

        # tokopt-llm-04: price the call BEFORE the row is written. No adapter
        # sets cost_usd, and deriving it afterwards left every row at $0.00.
        if not getattr(response, "cost_usd", 0.0):
            try:
                from tools.llm.cost_intelligence import compute_cost_usd

                response.cost_usd, response.cost_basis = compute_cost_usd(
                    getattr(response, "model_id", model_id) or model_id,
                    getattr(response, "input_tokens", 0) or 0,
                    getattr(response, "output_tokens", 0) or 0,
                    config=self._config,
                )
            except Exception as exc:  # noqa: BLE001 -- bookkeeping only
                logger.debug("cost derivation skipped: %s", exc)

        try:
            from tools.security.ai_telemetry_logger import AITelemetryLogger

            logger_inst = AITelemetryLogger()
            served_model = getattr(response, "model_id", model_id) or model_id
            telemetry_id = logger_inst.log_ai_interaction(
                model_id=served_model,
                provider=provider_name,
                prompt_hash=prompt_hash,
                response_hash=response_hash,
                input_tokens=getattr(response, "input_tokens", 0) or 0,
                output_tokens=getattr(response, "output_tokens", 0) or 0,
                thinking_tokens=getattr(response, "thinking_tokens", 0) or 0,
                # cch-tel-01: the prompt-cache counts this call actually
                # returned. `or 0` collapses only None to 0 — a genuine 0 from
                # the provider is written as 0, which is the whole point: an
                # absent row and a zero row must not mean the same thing.
                cache_creation_input_tokens=getattr(
                    response, "cache_creation_input_tokens", 0
                ) or 0,
                cache_read_input_tokens=getattr(
                    response, "cache_read_input_tokens", 0
                ) or 0,
                latency_ms=float(latency_ms),
                cost_usd=getattr(response, "cost_usd", 0.0) or 0.0,
                project_id=getattr(request, "project_id", None),
                function=function,
                api_key_source=getattr(request, "api_key_source", "system") or "system",
                call_record=call_record,
            )
        except Exception as exc:
            # Best-effort — a served LLM call is never failed on bookkeeping.
            # But say so: a silent `pass` here is how a broken ledger looks
            # exactly like an idle one.
            logger.warning("AI telemetry logging failed: %s", exc)
            return

        # aia-rec-03: the same call as W3C PROV -- an llm_call activity referencing
        # the telemetry row, associated with the model, using the prompt, generating
        # the response. Same database as the row; record_llm_call never raises.
        if telemetry_id:
            try:
                from tools.observability.provenance.prov_recorder import record_llm_call

                record_llm_call(
                    telemetry_id,
                    provider=provider_name,
                    model_id=served_model,
                    prompt_hash=prompt_hash,
                    response_hash=response_hash,
                    call_record=call_record,
                    function=function,
                    latency_ms=float(latency_ms),
                    project_id=getattr(request, "project_id", None),
                    db_path=getattr(logger_inst, "_db_path", None),
                )
            except Exception as exc:  # ImportError in a child app without observability
                logger.warning("PROV llm_call recording failed: %s", exc)

    @staticmethod
    def _chain_ctx(model_name: str, index: int, model_cfg: Dict[str, Any]) -> Dict[str, Any]:
        """Where in the fallback chain a call was served, and under which config entry."""
        import hashlib

        blob = json.dumps(model_cfg, sort_keys=True, default=str).encode("utf-8")
        return {
            "logical_model": model_name,
            "fallback_index": index,
            "config_hash": hashlib.sha256(blob).hexdigest()[:16],
        }

    @staticmethod
    def _call_record(request, model_id: str, chain_ctx: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """The fields that make an ai_telemetry row replayable (aia-rec-01).

        Content stays out: the system prompt, tools and output schema are recorded as
        digests, like the prompt itself. A value this path does not know is None, and
        the logger then leaves its column NULL rather than writing a guess.
        """
        import hashlib

        def digest(value) -> Optional[str]:
            if not value:
                return None
            text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
            return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:32]

        params = {
            "temperature": getattr(request, "temperature", None),
            "max_tokens": getattr(request, "max_tokens", None),
            "effort": getattr(request, "effort", None),
            "stop_sequences": getattr(request, "stop_sequences", None),
            "chain_mode": getattr(request, "chain_mode", None) or None,
            "tools_digest": digest(getattr(request, "tools", None)),
            "output_schema_digest": digest(getattr(request, "output_schema", None)),
        }
        layers = getattr(request, "_applied_prompt_layers", None)
        ctx = chain_ctx or {}
        return {
            "requested_model": model_id or None,
            "logical_model": ctx.get("logical_model"),
            "fallback_index": ctx.get("fallback_index"),
            "config_hash": ctx.get("config_hash"),
            "system_prompt_hash": digest(getattr(request, "system_prompt", "")),
            "params_json": json.dumps(params, sort_keys=True),
            "prompt_versions_json": json.dumps(list(layers)) if layers else None,
            "correlation_id": getattr(request, "correlation_id", "") or LLMRouter._ambient_correlation_id() or None,
        }

    @staticmethod
    def _ambient_correlation_id() -> str:
        """The enclosing agent run's correlation id (aia-rec-03), or "".

        A tool running inside ``run_agent_loop`` that builds its own LLMRequest
        carries no correlation id; the run's id is still bound in
        ``agent_trace.correlation_scope``. Recording it is what lets an artifact
        that tool registers be traced back to the calls that drafted it.
        """
        try:
            from tools.observability.agent_trace import current_correlation_id

            return current_correlation_id() or ""
        except Exception:  # noqa: BLE001 -- absent in a stripped child app
            return ""

    def _scan_for_injection(self, request: LLMRequest) -> Optional[str]:
        """Scan request messages for prompt injection patterns.

        Returns action string ('block', 'flag', 'warn', 'allow') or None
        if scanner is unavailable. Graceful import — does not fail if
        prompt_injection_detector is not importable.
        """
        try:
            from tools.security.prompt_injection_detector import PromptInjectionDetector
        except ImportError:
            return None

        detector = PromptInjectionDetector()
        # Scan all user messages in the request
        texts = []
        for msg in request.messages or []:
            if isinstance(msg, dict):
                content = msg.get("content", "")
                if isinstance(content, str):
                    texts.append(content)

        if not texts:
            return "allow"

        combined = "\n".join(texts)
        result = detector.scan_text(combined, source="llm_router")

        if result["detected"]:
            logger.warning(
                "Prompt injection detected in LLM request: confidence=%.2f action=%s findings=%d",
                result["confidence"],
                result["action"],
                result["finding_count"],
            )
            # Log to DB (best-effort)
            detector.log_detection(
                result,
                project_id=request.project_id,
                user_id=None,
            )

        return result["action"]

    # -------------------------------------------------------------------
    # D-RDT-1: Pre-invoke redaction hook (all modules, all LLM calls)
    # -------------------------------------------------------------------

    # Singleton sanitizer — avoid re-creating on every invoke() call (D-RDT-9)
    _redaction_sanitizer = None
    _redaction_sanitizer_ts = 0.0
    _REDACTION_CACHE_TTL = 1800  # 30 minutes

    def _get_sanitizer(self):
        """Get or create cached GovConSanitizer singleton."""
        import time as _t

        now = _t.time()
        if (
            LLMRouter._redaction_sanitizer is not None
            and (now - LLMRouter._redaction_sanitizer_ts) < self._REDACTION_CACHE_TTL
        ):
            return LLMRouter._redaction_sanitizer
        try:
            from tools.redaction.govcon_sanitizer import GovConSanitizer

            LLMRouter._redaction_sanitizer = GovConSanitizer()
            LLMRouter._redaction_sanitizer_ts = now
            return LLMRouter._redaction_sanitizer
        except ImportError:
            return None

    # -------------------------------------------------------------------
    # exa-refine-01: supplemental prompt layers (prompt_registry read path)
    # -------------------------------------------------------------------
    def _apply_prompt_layers(self, function: str, request: LLMRequest) -> LLMRequest:
        """Append governed supplemental prompt layers from the prompt registry.

        The base system prompt — whatever the call site put in
        ``request.system_prompt`` — is IMMUTABLE. The registry can only APPEND
        after it. That is structural, not conventional:

          * there is no code path here, or anywhere, that reads a BASE prompt
            out of the registry — this method starts from the caller's base and
            only ever concatenates;
          * ``get_active_layers`` selects the reserved ``layer/`` namespace
            only, and ``register/activate/rollback`` refuse the reserved base
            namespace outright;
          * the composed prompt is re-checked below and the call fails closed
            if the base is no longer its exact prefix.

        No-op when the registry is empty, unreadable or disabled: an empty
        registry must leave behaviour byte-identical to before this hook
        existed, so every failure mode here degrades to "return the request".
        The one exception is a violated immutability invariant, which raises —
        a tampered base prompt must never reach a provider.
        """
        cfg = self._config.get("prompt_registry", {}) or {}
        if not cfg.get("enabled", True):
            return request

        try:
            from tools.llm.prompt_registry import (
                BasePromptImmutableError,
                compose_system_prompt,
                get_active_layers,
            )
        except ImportError:
            return request

        try:
            layers = get_active_layers(function)
        except Exception as exc:
            logger.debug("prompt_registry: layer lookup failed for %s: %s", function, exc)
            return request
        if not layers:
            return request

        max_chars = int(cfg.get("max_layer_chars", 8000))
        separator = cfg.get("layer_separator", "\n\n")

        texts: list[str] = []
        applied: list[str] = []
        for layer in layers:
            text = (layer.get("template_text") or "").strip()
            if not text:
                continue
            if 0 < max_chars < len(text):
                logger.warning(
                    "prompt_registry: skipping layer %s v%s for %s — %d chars exceeds "
                    "prompt_registry.max_layer_chars=%d",
                    layer.get("prompt_name"),
                    layer.get("version"),
                    function,
                    len(text),
                    max_chars,
                )
                continue
            texts.append(text)
            applied.append(f"{layer.get('prompt_name')}@v{layer.get('version')}")

        if not texts:
            return request

        base = request.system_prompt or ""
        composed = compose_system_prompt(base, texts, separator=separator)
        if not composed.startswith(base):
            raise BasePromptImmutableError(
                f"Supplemental layers for '{function}' displaced the base system prompt "
                f"— refusing to invoke. Layers: {', '.join(applied)}"
            )

        req = copy.copy(request)
        req.system_prompt = composed
        req._applied_prompt_layers = list(applied)
        logger.info(
            "prompt_registry: applied %d supplemental layer(s) for %s: %s",
            len(texts),
            function,
            ", ".join(applied),
        )
        return req

    def _compress_request_context(self, function: str, request: LLMRequest) -> LLMRequest:
        """Apply Headroom-style context compression before the fallback chain (adapt-hd-03).

        Only compresses when compression.enabled=true in llm_config.yaml and
        function is not in compression.exempt_functions. No-op by default.
        """
        try:
            from tools.llm.compression.context_compressor import compress, load_config_from_yaml
            cfg = load_config_from_yaml()
            if not cfg.enabled:
                return request
            if function in cfg.exempt_functions:
                return request
            return compress(request, cfg)
        except Exception:
            return request  # Never block the LLM call on compressor failure

    def _pre_invoke_redaction(
        self,
        function: str,
        request: LLMRequest,
        *,
        chain_key: Optional[str] = None,
        egress_chain: Optional[List[str]] = None,
    ) -> Optional[str]:
        """Sanitize PII in request messages before sending to any LLM.

        Applies to ALL modules. Checks if the function is in the enforced
        scope and whether routing is local-only (skips if configured).

        ``chain_key`` names the routing chain that will actually EGRESS the
        request when it is not the function's own: ``invoke_for_role`` routes
        on a ROLE key (``cod_judge``, ``cot_critic``) while the originating
        ``function`` still decides enforced scope and ``excluded_functions``.
        The local-only skip must be judged on the chain the bytes leave
        through, or a cloud role under a local function skips redaction for
        a call that is not local at all.

        Returns session_id for de-anonymization, or None if skipped.

        trust-mask-01: when ``redaction.fail_closed`` is enabled, a sanitizer
        that MUST run but is missing/errors raises RedactionUnavailableError
        (aborting the LLM call) instead of proceeding unredacted. Default is
        fail-open (log + proceed). Legitimate skips below never raise.
        """
        # D-RDT-4: Config toggle — skip redaction if explicitly disabled
        rdcfg = self._config.get("redaction", {})
        fail_closed = _resolve_redaction_fail_closed(rdcfg)
        if not rdcfg.get("enabled", True):
            return None

        # D-RDT-5: Skip redaction for excluded functions (e.g. Pulse articles
        # are public blog posts — redacting org names produces [ORGANIZATION]
        # tokens that leak into published content).
        excluded = rdcfg.get("excluded_functions", [])
        if function in excluded:
            return None

        sanitizer = self._get_sanitizer()
        if sanitizer is None:
            # Sanitizer module unavailable. Fail-open: skip (legacy). Fail-closed:
            # block egress — raw PII/CUI must never leave unredacted.
            if fail_closed:
                raise RedactionUnavailableError(
                    f"Redaction sanitizer unavailable for '{function}' and "
                    f"redaction.fail_closed is enabled — LLM call blocked.",
                    function=function,
                )
            return None

        try:
            # Check if routing is local-only for this function.
            #
            # This used to be an inline `provider == "ollama"` check with an
            # `if self._get_model_config(m)` filter — a SECOND definition of
            # "local", and a fail-OPEN one: a model with no config was silently
            # dropped from the generator rather than counted as non-local, so a
            # chain of only-unresolvable models produced an EMPTY generator,
            # `all([])` returned True, and the sanitizer skipped redaction
            # entirely — sending raw CUI to a model we cannot even resolve.
            #
            # Use the one definition (cli_bridge.activate), which fails closed on
            # an unknown model and on an empty chain.
            chain = (
                list(egress_chain)
                if egress_chain is not None
                else self._get_chain_for_function(chain_key or function)
            )
            is_local = _chain_is_local_only(
                chain, self._config.get("models", {}), self._config.get("providers", {})
            )

            # Extract text from messages
            for msg in request.messages or []:
                if isinstance(msg, dict):
                    content = msg.get("content", "")
                    if isinstance(content, str) and content.strip():
                        sanitized, meta = sanitizer.sanitize_for_llm(
                            content,
                            function_name=function,
                            impact_level=request.classification or "IL4",
                            is_local_only=is_local,
                        )
                        if not meta.get("skipped", True):
                            msg["content"] = sanitized

            # Also sanitize system_prompt if present
            if request.system_prompt and request.system_prompt.strip():
                sanitized, meta = sanitizer.sanitize_for_llm(
                    request.system_prompt,
                    function_name=function,
                    impact_level=request.classification or "IL4",
                    is_local_only=is_local,
                )
                if not meta.get("skipped", True):
                    request.system_prompt = sanitized

            try:
                # The door that redacted this request. `invoke` hands an already
                # redacted request to two-tier / _invoke_model_direct; that door
                # reads the mark and does not redact (or audit) a second time.
                request._redaction_session = sanitizer.session_id
            except Exception:  # noqa: BLE001 -- a frozen request type; the gate still ran
                pass
            return sanitizer.session_id

        except RedactionUnavailableError:
            raise
        except Exception as exc:
            # Sanitization errored mid-flight. Fail-closed blocks egress;
            # fail-open logs and proceeds (legacy default).
            if fail_closed:
                raise RedactionUnavailableError(
                    f"Redaction failed for '{function}' ({exc}) and "
                    f"redaction.fail_closed is enabled — LLM call blocked.",
                    function=function,
                ) from exc
            logger.debug("Pre-invoke redaction failed (non-blocking): %s", exc)
            return None

    def _post_invoke_deanonymize(self, response, redaction_session: Optional[str]):
        """Restore original values in LLM response using redaction registry.

        Round-trip de-anonymization: surrogates inserted by _pre_invoke_redaction
        are replaced with original values so the caller sees real data.
        Only operates when redaction_session is not None (redaction was applied).
        """
        if not redaction_session:
            return response
        # Check config toggle
        rdcfg = self._config.get("redaction", {})
        if not rdcfg.get("deanonymize_response", True):
            return response
        try:
            sanitizer = self._get_sanitizer()
            if sanitizer is None:
                return response
            # De-anonymize text content in response
            if hasattr(response, "text") and response.text:
                response.text = sanitizer.de_anonymize_response(response.text)
            elif hasattr(response, "content") and isinstance(response.content, str):
                response.content = sanitizer.de_anonymize_response(response.content)
            elif isinstance(response, dict):
                for key in ("text", "content"):
                    if key in response and isinstance(response[key], str):
                        response[key] = sanitizer.de_anonymize_response(response[key])
        except Exception as exc:
            logger.debug("Post-invoke de-anonymization failed (non-blocking): %s", exc)
        return response

    def _audit_redaction(
        self,
        function: str,
        redaction_session: Optional[str],
        detection_count: int = 0,
        entity_types: Optional[list] = None,
        impact_level: str = "IL4",
        text_length: int = 0,
    ):
        """Log redaction event to append-only redaction_audit table."""
        if not redaction_session or detection_count == 0:
            return
        rdcfg = self._config.get("redaction", {})
        if not rdcfg.get("audit_enabled", True):
            return
        try:
            conn = get_connection()
            conn.execute(
                # swp-scan-01: the live columns are `module`, `entity_types` and
                # `timestamp` — not function/entity_types_json/created_at. The
                # statement also omitted `text_length`, which is NOT NULL with no
                # default, so it would have failed even with the names corrected.
                """
                INSERT INTO redaction_audit
                    (id, session_id, module, detection_count, text_length,
                     entity_types, impact_level, action, timestamp)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
                (
                    f"raud-{redaction_session[:8]}-{function[:20]}",
                    redaction_session,
                    function,
                    detection_count,
                    text_length,
                    json.dumps(entity_types or []),
                    impact_level,
                    "redacted",
                    datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                ),
            )
            conn.commit()
            conn.close()
        except Exception as exc:
            logger.debug("Redaction audit log failed (non-blocking): %s", exc)

    # -------------------------------------------------------------------
    # Two-tier routing helpers (D-TT1: qwen3 worker → Claude planner)
    # -------------------------------------------------------------------

    def _invoke_model_direct(
        self,
        model_name: str,
        request: LLMRequest,
        function: str = "",
        telemetry_function: str = "",
    ) -> Optional[LLMResponse]:
        """Invoke a specific named model without chain fallback.

        Returns None on any error so callers can fall through to chain.

        ``function`` is threaded through so the routing policy can apply the
        ``force_local`` rung here too. This is the two-tier AND ChainOrchestrator
        (CoT/CoD) path: it carries real content, and before this it carried no
        function name at all, so a force_local function's content could arrive
        here anonymous.

        ``telemetry_function`` is the LABEL written to ai_telemetry and NOTHING
        else. It is deliberately separate from ``function``: passing a name in
        ``function`` also arms the routing policy's force_local rung, which the
        two-tier call sites below do not currently do. Relabelling a ledger row
        must not silently change which provider a request is allowed to reach —
        that is a routing decision, not a telemetry one. (That two-tier does not
        arm force_local is a real and separate gap; it is reported, not changed
        here.) Falls back to ``function`` when not given.

        cch-tel-01: this method is where two-tier makes its REAL provider calls
        — the qwen3 draft and the tier2 review, one each — and it recorded
        nothing. Measured on this deployment 2026-08-16: two_tier.enabled is
        true and code_generation is a worker function, so a plain
        ``router.invoke("code_generation", ...)`` returned from
        ``_maybe_invoke_two_tier`` before ever reaching ``_log_telemetry`` and
        wrote ZERO rows to ai_telemetry. Per-call, at the call, is the only
        granularity that gives honest token counts here: the aggregate the
        two-tier path returns is the REVIEW response alone, so a single row at
        the return would undercount the draft's tokens entirely.
        """
        # The same gate every other door runs (invoke, invoke_streaming,
        # invoke_for_role). This is ChainOrchestrator's LEGACY door -- a direct
        # model name instead of a routing key -- and the two-tier draft/review
        # door. A request `invoke` already redacted arrives MARKED and is left
        # alone; an unmarked one is entering the router HERE and is redacted
        # now, with locality judged on the one model that egresses.
        _direct_session = None
        if getattr(request, "_redaction_session", None) is None:
            _direct_session = self._pre_invoke_redaction(
                function or telemetry_function, request, egress_chain=[model_name]
            )
        _billed = self._apply_anthropic_billing([model_name], function or telemetry_function)
        if not _billed:
            return None
        model_name = _billed[0]
        model_cfg = self._get_model_config(model_name)
        if not model_cfg:
            logger.warning("Two-tier: model '%s' not found in config", model_name)
            return None
        provider_name = model_cfg.get("provider", "")
        provider = self._get_provider(provider_name)
        if provider is None:
            logger.warning("Two-tier: provider '%s' unavailable for model '%s'", provider_name, model_name)
            return None
        model_id = model_cfg.get("model_id", "")
        _span = self._genai_span(telemetry_function or function, provider_name, model_id, request)
        try:
            _start = time.time()
            response = self._provider_invoke(
                provider, request, model_id, model_cfg, function=function
            )
            _latency = int((time.time() - _start) * 1000)
            self._end_genai_span(_span, response, model_id, _latency)
            _span = None
            try:
                self._log_telemetry(
                    function=telemetry_function or function,
                    request=request,
                    response=response,
                    model_id=model_id,
                    provider_name=provider_name,
                    latency_ms=_latency,
                )
            except Exception as _tel_exc:  # noqa: BLE001
                logger.warning("AI telemetry logging failed: %s", _tel_exc)
            if _direct_session:
                response = self._post_invoke_deanonymize(response, _direct_session)
            return response
        except (ForceLocalViolation, RedactionUnavailableError) as exc:
            self._end_genai_span(_span, error=exc)
            # NEVER swallow an egress refusal into a None. The `return None` below
            # means "this model failed, try the next one" — turning a policy
            # refusal into a fallback would walk the chain looking for a model
            # that IS allowed to leak, which is the exact opposite of the intent.
            raise
        except Exception as exc:
            self._end_genai_span(_span, error=exc)
            logger.warning("Two-tier: direct invoke failed for %s/%s: %s", model_name, model_id, exc)
            return None

    @staticmethod
    def _sanitize_rag_chunk(text: str) -> str:
        """Remove known prompt injection patterns from RAG chunk content.

        SEC: Mitigates indirect prompt injection — attackers could embed
        instructions in documents that get retrieved and injected into
        the LLM system prompt. This strips common injection patterns.
        """
        import re as _re

        # Patterns that attempt to override system behavior
        _injection_patterns = [
            _re.compile(r"(?i)ignore\s+(all\s+)?previous\s+instructions?"),
            _re.compile(r"(?i)you\s+are\s+now\s+(?:a|an|in)\s+"),
            _re.compile(r"(?i)system\s*:\s*"),
            _re.compile(r"(?i)<<\s*SYS\s*>>"),
            _re.compile(r"(?i)\[INST\]"),
            _re.compile(r"(?i)forget\s+(?:all|everything|your)\s+"),
            _re.compile(r"(?i)new\s+instructions?\s*:"),
            _re.compile(r"(?i)override\s+(?:previous|all|system)"),
        ]
        sanitized = text
        for pattern in _injection_patterns:
            sanitized = pattern.sub("[FILTERED]", sanitized)
        return sanitized

    def _rag_augment(self, request: LLMRequest, function: str) -> LLMRequest:
        """Append RAG context to request system prompt (D-RAG-2, D-RAG-21).

        Graceful import: does nothing if RAG subsystem unavailable.
        RAG context goes into the system prompt of _draft_request() so
        qwen3 produces a better draft; Claude reviews the draft without
        seeing raw chunks.  Maximum token savings.

        D-RAG-21: When citation_enabled=true, chunks are tagged as [SOURCE-N]
        and a citation instruction is appended from hardprompts/rag_citation.md.

        Args:
            request: Original LLM request.
            function: ICDEV™ function name (checked against denylist).

        Returns:
            Augmented LLMRequest (or original if RAG unavailable/disabled).
        """
        try:
            from tools.rag.retriever import RAGRetriever
        except ImportError:
            return request  # RAG subsystem not installed

        # Check if RAG injection is enabled
        rag_cfg = self._config.get("rag", {})
        injection_cfg = rag_cfg.get("injection", {})
        if not rag_cfg.get("enabled", False) or not injection_cfg.get("enabled", True):
            return request

        # Check function denylist
        denylist = injection_cfg.get("function_denylist", [])
        if function in denylist:
            return request

        # Extract user query from messages
        query = ""
        for msg in request.messages or []:
            if isinstance(msg, dict) and msg.get("role") == "user":
                c = msg.get("content", "")
                query = c if isinstance(c, str) else str(c)
                break
        if not query:
            return request

        try:
            retriever = RAGRetriever(tenant_id=getattr(request, "tenant_id", "") or "")
            top_k = injection_cfg.get("injection_top_k", 5)
            max_chars = injection_cfg.get("max_injection_chars", 4000)
            citation_enabled = injection_cfg.get("citation_enabled", True)
            citation_instruction = injection_cfg.get("citation_instruction", True)

            results = retriever.search(
                query=query, top_k=top_k,
                project_id=getattr(request, "project_id", "") or "")
            # Floor on vector similarity: final_score is a rank-fusion score
            # and is about 0.03 for relevant and irrelevant chunks alike.
            floor = injection_cfg.get("min_similarity", 0.5)
            results = [r for r in results or []
                       if not (isinstance(r.score, float) and r.score < floor)]
            if not results:
                return request

            # Build context block with optional [SOURCE-N] tags (D-RAG-21)
            # SEC: Sanitize chunk content to mitigate indirect prompt injection
            context_parts = []
            total_chars = 0
            for i, r in enumerate(results):
                # Whole passages only: half a passage is tokens without the
                # answer. A single passage larger than the budget is trimmed.
                if total_chars + len(r.content) > max_chars and context_parts:
                    continue
                snippet = r.content[:max_chars]
                # SEC: Strip known prompt injection patterns from retrieved chunks
                snippet = self._sanitize_rag_chunk(snippet)
                source_label = f"{r.source_type}"
                if r.source_id:
                    source_label += f":{r.source_id}"
                if citation_enabled:
                    tag = f"[SOURCE-{i + 1}]"
                    context_parts.append(f"{tag} ({source_label} | score={r.final_score:.2f})\n{snippet}")
                else:
                    context_parts.append(f"[{source_label} | score={r.final_score:.2f}]\n{snippet}")
                total_chars += len(snippet)
                if total_chars >= max_chars:
                    break

            if not context_parts:
                return request

            context_block = (
                "\n[RELEVANT CONTEXT — retrieved from ICDEV™ knowledge base]\n"
                + "\n---\n".join(context_parts)
                + "\n[END CONTEXT]\n"
            )

            # Append citation instruction if enabled (D-RAG-21)
            citation_block = ""
            if citation_enabled and citation_instruction:
                citation_path = repo_root(__file__) / "hardprompts" / "rag_citation.md"
                if citation_path.exists():
                    try:
                        citation_block = "\n" + citation_path.read_text(encoding="utf-8") + "\n"
                    except Exception:
                        pass

            # Stable text first (tokopt-llm-03). Prompt caching is a prefix
            # match, so the caller's prompt and the citation rules lead and the
            # per-query chunks follow. The marker tells the Anthropic provider
            # where the shared part ends.
            stable = (request.system_prompt or "") + citation_block
            separator = ""
            if wants_prefix_cache(request) and stable.strip():
                separator = "\n<!-- cache_breakpoint -->\n"
            req = copy.copy(request)
            req.system_prompt = stable + separator + context_block
            logger.debug(
                "RAG augment: injected %d chunks (%d chars, citations=%s) for %s",
                len(context_parts),
                total_chars,
                citation_enabled,
                function,
            )
            return req

        except Exception as exc:
            logger.debug("RAG augment skipped for %s: %s", function, exc)
            return request  # Never fail the main pipeline

    def _draft_request(self, request: LLMRequest) -> LLMRequest:
        """Return a copy of request with a compact-output instruction appended.

        Instructs qwen3 to produce a short, structured draft — the key to
        keeping Claude's review input token count LOW vs Claude doing the
        full task alone.
        """
        req = copy.copy(request)
        compact = (
            "\n\n[DRAFT MODE] Produce a COMPACT, structured response: bullet points, "
            "short sentences, no step-by-step reasoning chains. Max ~400 words. "
            "This draft will be reviewed and finalized by another model."
        )
        req.system_prompt = (request.system_prompt or "") + compact
        return req

    def _review_request(self, original: LLMRequest, draft: LLMResponse, function: str) -> LLMRequest:
        """Build a Claude review request from the original task + qwen3 draft.

        Claude receives: compact review system prompt + original task + draft.
        This is intentionally smaller than Claude handling the full task alone.
        """
        req = copy.copy(original)
        req.system_prompt = (
            f"You are reviewing a draft from a local AI assistant (function: {function}). "
            "Verify correctness, fix errors, fill gaps, and return the final polished response. "
            "Be direct — do not explain what you changed."
        )
        # Extract original user message for context
        original_task = ""
        for msg in original.messages or []:
            if isinstance(msg, dict) and msg.get("role") == "user":
                c = msg.get("content", "")
                original_task = c if isinstance(c, str) else str(c)
                break
        req.messages = [
            {
                "role": "user",
                "content": (
                    f"ORIGINAL TASK:\n{original_task}\n\n"
                    f"DRAFT TO REVIEW:\n{draft.content}\n\n"
                    "Return the corrected, final response only."
                ),
            }
        ]
        return req

    # -------------------------------------------------------------------
    # Fine-tuned model override (D-FT-6)
    # -------------------------------------------------------------------
    def _check_finetuned_override(
        self,
        function: str,
        tenant_id: str = "",
        project_id: str = "",
    ) -> Optional[str]:
        """Check if a fine-tuned model is active for this function (D-FT-6).

        Queries ft_active_models for a promoted model version. Returns
        the Ollama model name if found, else None.

        This is an additive lookup — if no fine-tuned model is active,
        returns None and caller falls through to default routing.
        """
        db_path = BASE_DIR / "data" / "icdev.db"
        if not db_path.exists():
            return None

        try:
            conn = get_connection(db_path=str(db_path))
            row = conn.execute(
                """SELECT ollama_model_name FROM ft_active_models
                   WHERE function_name = %s AND deactivated_at IS NULL
                   AND (tenant_id = %s OR tenant_id = '')
                   AND (project_id = %s OR project_id = '')
                   ORDER BY id DESC LIMIT 1""",
                (function, tenant_id, project_id),
            ).fetchone()
            conn.close()
            if row and row["ollama_model_name"]:
                logger.info(
                    "Fine-tuned override: %s → %s",
                    function,
                    row["ollama_model_name"],
                )
                return row["ollama_model_name"]
        except Exception as exc:
            logger.debug("Fine-tuned override check failed: %s", exc)

        return None

    def _invoke_finetuned_model(
        self,
        ollama_model_name: str,
        request: LLMRequest,
    ) -> Optional[LLMResponse]:
        """Invoke a fine-tuned model via the Ollama provider.

        Returns None on failure so caller can fall through to default.
        """
        # Find the Ollama provider instance
        provider = self._get_provider("ollama")
        if provider is None:
            # Try to find any ollama-type provider
            for pname, pcfg in self._config.get("providers", {}).items():
                if pcfg.get("type") == "ollama":
                    provider = self._get_provider(pname)
                    if provider:
                        break
        if provider is None:
            logger.warning("Fine-tuned invoke: no Ollama provider available")
            return None

        try:
            # Use the fine-tuned model name directly as model_id
            model_cfg = {"model_id": ollama_model_name, "provider": "ollama"}
            return self._provider_invoke(provider, request, ollama_model_name, model_cfg)
        except Exception as exc:
            logger.warning(
                "Fine-tuned invoke failed for %s: %s",
                ollama_model_name,
                exc,
            )
            return None

    # -------------------------------------------------------------------
    # Response cache helpers (D-CACHE-1)
    # -------------------------------------------------------------------

    def _get_response_cache(self) -> Optional["LLMResponseCache"]:
        """Return the singleton LLMResponseCache (lazy-init)."""
        if LLMResponseCache is None:
            return None
        if self._response_cache_instance is None:
            try:
                self._response_cache_instance = LLMResponseCache()
            except Exception as exc:
                logger.warning("Response cache unavailable: %s", exc)
                return None
        return self._response_cache_instance

    def _cache_lookup(self, function: str, request: LLMRequest, model_id: str) -> Optional[LLMResponse]:
        """Check response cache before invoking a provider.

        Returns cached LLMResponse on hit, None on miss.
        Skips cache for excluded functions or when cache is disabled.
        """
        cache = self._get_response_cache()
        if cache is None:
            return None

        rcfg = self._config.get("response_cache", {})
        if not rcfg.get("enabled", False):
            return None

        excluded = rcfg.get("excluded_functions", [])
        if function in excluded:
            return None

        try:
            key = canonical_key(function, model_id, request)
        except Exception as exc:
            logger.debug("Cache key computation failed: %s", exc)
            return None

        try:
            hit = cache.get(key)
            if hit is not None:
                logger.debug("Cache hit for %s/%s (key=%s...)", function, model_id, key[:16])
            return hit
        except Exception as exc:
            logger.debug("Cache lookup failed (non-blocking): %s", exc)
            return None

    def _cache_model_id(self, function: str, default: str) -> str:
        """The model id the cache is keyed on: the head of the function's chain.

        Lookup and store must agree on it. Keying the store on whichever model
        served made every fallback response unfindable (tokopt-llm-02).
        """
        chain = self._get_chain_for_function(function)
        if not chain:
            return default
        return (self._get_model_config(chain[0]) or {}).get("model_id", chain[0])

    def _cache_store(
        self,
        function: str,
        request: LLMRequest,
        response: LLMResponse,
        model_id: str,
    ) -> None:
        """Store a successful response in the cache.

        Skips if function is excluded, cache disabled, or response indicates error.
        Respects per-function and per-canvas TTL overrides.
        """
        # A budget downgrade's cheaper answer must not be served from cache
        # once the budget recovers.
        if getattr(request, "_cache_skip", False):
            return

        cache = self._get_response_cache()
        if cache is None:
            return

        rcfg = self._config.get("response_cache", {})
        if not rcfg.get("enabled", False):
            return

        excluded = rcfg.get("excluded_functions", [])
        if function in excluded:
            return

        if response.stop_reason and response.stop_reason.lower() in ("error", "tool_use"):
            return

        ttl = rcfg.get("ttl_seconds", 3600)
        per_fn = rcfg.get("per_function", {}).get(function, {})
        if per_fn:
            ttl = per_fn.get("ttl_seconds", ttl)

        canvas_prefix = function.split("_")[0] if "_" in function else ""
        per_canvas = rcfg.get("per_canvas", {}).get(canvas_prefix, {})
        if per_canvas:
            ttl = per_canvas.get("ttl_seconds", ttl)

        try:
            key = canonical_key(
                function, self._cache_model_id(function, model_id), request)
            cache.set(key, response, ttl_seconds=ttl, function=function)
            logger.debug("Cache store for %s/%s (ttl=%ds)", function, model_id, ttl)
        except Exception as exc:
            logger.debug("Cache store failed (non-blocking): %s", exc)

    def _apply_context_cache(self, function: str, request: LLMRequest) -> None:
        """Mark the request's prefix as worth caching, for configured functions/canvases.

        Context caching (provider-level KV prefix reuse) is additive to response caching.

        cch-cap-01: this sets the provider-NEUTRAL ``cache_prefix`` intent and
        nothing else. It runs before the chain is routed, so the provider — and
        therefore what "cache this" means — is not yet known; stamping
        Anthropic's ``cache_control`` here made every other vendor deal with a
        foreign vocabulary. The translation happens in :func:`apply_prefix_cache`
        at the invoke seam, against the provider's declared capability.

        Enablement semantics (which canvases, which functions) are unchanged.
        """
        rcfg = self._config.get("response_cache", {})
        if not rcfg.get("enabled", False):
            return

        canvas_prefix = function.split("_")[0] if "_" in function else ""
        per_canvas = rcfg.get("per_canvas", {}).get(canvas_prefix, {})
        if per_canvas.get("context_cache", False):
            request.cache_prefix = True
            return

        per_fn = rcfg.get("per_function", {}).get(function, {})
        if per_fn.get("context_cache", False):
            request.cache_prefix = True

    def _maybe_invoke_two_tier(self, function: str, request: LLMRequest) -> Optional[LLMResponse]:
        """Apply two-tier routing if function is configured for it.

        Returns LLMResponse if two-tier handled the call, else None
        (caller falls through to normal chain-based routing).

        Three paths:
          planner_functions  → Claude directly (no qwen3 pre-step)
          worker_functions   → qwen3 compact draft → Claude review
          scanner_functions  → qwen3 only (no review)

        D-AUTO-DEGRADE: When tier2 (Claude) hits rate limits, it is degraded
        and the fallback tier1 model is used instead. Recovery probes run
        every 5 minutes to detect when Anthropic is available again.
        """
        cfg = self._config.get("two_tier", {})
        # Allow env var override: LLM_TWO_TIER_ENABLED=false disables two-tier
        env_enabled = os.environ.get("LLM_TWO_TIER_ENABLED", "").lower()
        if env_enabled in ("false", "0", "no"):
            return None
        if not cfg.get("enabled", False) and env_enabled not in ("true", "1", "yes"):
            return None

        # Tool-use / agentic turns bypass two-tier. Two-tier (draft→review) is a
        # text-generation pattern: the review step would strip the model's
        # tool_calls and return refined prose, which breaks any agent loop that
        # drives on `LLMResponse.tool_calls`. When the request carries tools,
        # fall through to the normal chain so a tool-capable model is invoked
        # directly and its tool_calls are preserved.
        if getattr(request, "tools", None):
            return None

        tier1 = _expand_env(cfg.get("tier1_model", "qwen3-local"))
        tier2 = _expand_env(cfg.get("tier2_model", "claude-sonnet"))
        planners = cfg.get("planner_functions", [])
        workers = cfg.get("worker_functions", [])
        scanners = cfg.get("scanner_functions", [])

        # D-AUTO-DEGRADE: If tier2 is degraded, use tier1 as fallback
        effective_tier2 = tier2
        if self._is_tier2_degraded(tier2):
            if self._should_probe_degraded(tier2):
                if self._probe_degraded_tier2(tier2):
                    self._recover_tier2_model(tier2)
                else:
                    effective_tier2 = self._get_degraded_tier2_fallback(cfg)
                    logger.warning(
                        "Two-tier: tier2 %s is degraded, falling back to %s for %s",
                        tier2,
                        effective_tier2,
                        function,
                    )
            else:
                effective_tier2 = self._get_degraded_tier2_fallback(cfg)
                logger.debug(
                    "Two-tier: tier2 %s still degraded, using %s for %s",
                    tier2,
                    effective_tier2,
                    function,
                )

        # Dual-model mode: swap tier1 for smaller model to fit 2 models in VRAM
        if self.is_dual_model_active(cfg):
            dm = cfg.get("dual_model", {})
            override_tier1 = dm.get("tier1_override")
            if override_tier1:
                tier1 = override_tier1
                logger.debug("Dual-model active: tier1 swapped to %s", tier1)

        if function in planners:
            # Claude plans directly (or degraded fallback)
            logger.debug("Two-tier: %s → planner (%s direct)", function, effective_tier2)
            try:
                result = self._invoke_model_direct(
                    effective_tier2, request, telemetry_function=function
                )
            except Exception as exc:
                # D-AUTO-DEGRADE: Detect rate limit during invocation
                if self._is_rate_limit_error(exc):
                    resume_at = self._parse_reset_time_from_error(exc)
                    self._degrade_tier2_model(effective_tier2, resume_at=resume_at)
                    fallback = self._get_degraded_tier2_fallback(cfg)
                    logger.warning(
                        "Two-tier: planner %s rate-limited for %s, falling back to %s (resume_at=%s)",
                        effective_tier2,
                        function,
                        fallback,
                        datetime.fromtimestamp(resume_at, tz=timezone.utc).isoformat() if resume_at else "default",
                    )
                    result = self._invoke_model_direct(
                        fallback, request, telemetry_function=function
                    )
                else:
                    raise
            if result is not None:
                return result
            # Fall through to chain on failure

        elif function in workers:
            # D-FT-6: Check if a fine-tuned model overrides tier1 for this function
            ft_override = self._check_finetuned_override(
                function,
                tenant_id=getattr(request, "tenant_id", "") or "",
                project_id=getattr(request, "project_id", "") or "",
            )

            # RAG augment: inject relevant context before drafting (D-RAG-2)
            augmented = self._rag_augment(request, function)

            if ft_override:
                # Fine-tuned model replaces qwen3 as drafter
                logger.debug(
                    "Two-tier: %s → worker (fine-tuned %s draft → %s review)",
                    function,
                    ft_override,
                    effective_tier2,
                )
                draft = self._invoke_finetuned_model(
                    ft_override,
                    self._draft_request(augmented),
                )
            else:
                # Default: qwen3 drafts
                logger.debug("Two-tier: %s → worker (qwen3 draft → %s review)", function, effective_tier2)
                draft = self._invoke_model_direct(
                    tier1, self._draft_request(augmented), telemetry_function=function
                )

            if draft is not None:
                review_req = self._review_request(request, draft, function)
                try:
                    reviewed = self._invoke_model_direct(
                        effective_tier2, review_req, telemetry_function=function
                    )
                except Exception as exc:
                    # D-AUTO-DEGRADE: Detect rate limit during review
                    if self._is_rate_limit_error(exc):
                        resume_at = self._parse_reset_time_from_error(exc)
                        self._degrade_tier2_model(effective_tier2, resume_at=resume_at)
                        logger.warning(
                            "Two-tier: review %s rate-limited for %s, returning draft (resume_at=%s)",
                            effective_tier2,
                            function,
                            datetime.fromtimestamp(resume_at, tz=timezone.utc).isoformat() if resume_at else "default",
                        )
                        return draft
                    else:
                        raise
                if reviewed is not None:
                    # Store draft on response for audit/observability
                    reviewed.draft_content = draft.content  # type: ignore[attr-defined]
                    if ft_override:
                        reviewed.ft_model_used = ft_override  # type: ignore[attr-defined]
                    return reviewed
                # Claude unavailable — return draft as fallback
                logger.warning("Two-tier: Claude review unavailable for %s, returning draft", function)
                return draft
            # Drafter unavailable — fall through to chain

        elif function in scanners:
            # Check for per-function model override
            overrides = cfg.get("function_model_overrides", {})
            # Dual-model mode: merge dual overrides on top of base overrides
            if self.is_dual_model_active(cfg):
                dm_overrides = cfg.get("dual_model", {}).get("function_overrides", {})
                overrides = {**overrides, **dm_overrides}
            scanner_model = overrides.get(function, tier1)
            logger.debug("Two-tier: %s → scanner (%s only)", function, scanner_model)
            result = self._invoke_model_direct(
                scanner_model, request, telemetry_function=function
            )
            if result is not None:
                return result
            # Fall through to chain on failure

        return None  # Not in two_tier config or model unavailable → use chain

    @staticmethod
    def _is_rate_limit_error(exc: Exception) -> bool:
        """Check if an exception is a rate-limit error."""
        exc_str = str(exc).lower()
        if "llmratelimit" in type(exc).__name__.lower() or "rate limit" in exc_str:
            return True
        if any(pattern in exc_str for pattern in (
            "429", "too many requests", "token limit", "quota exceeded",
            "usage limit", "capacity", "please try again", "exceeded",
        )):
            return True
        return False

    @staticmethod
    def _parse_reset_time_from_error(exc: Exception) -> float:
        """Parse a reset/resume time from an Anthropic rate-limit error message.

        Returns Unix timestamp (float) if a reset time is found, otherwise 0.0.
        """
        import re
        from datetime import datetime, timezone

        text = str(exc)
        now = datetime.now(timezone.utc)

        # Pattern 1: "resets 7am (America/New_York)" or "resets at 7am"
        m = re.search(r'resets\s+(?:at\s+)?(\d{1,2}:\d{2}\s*(?:am|pm))', text, re.IGNORECASE)
        if m:
            time_str = m.group(1).strip()
            # Try to parse with timezone context — assume today, use UTC if no tz
            try:
                # Use dateparser if available; otherwise simple parse
                try:
                    import dateparser
                    dt = dateparser.parse(time_str, settings={'RELATIVE_BASE': now.replace(tzinfo=None)})
                    if dt:
                        return dt.replace(tzinfo=timezone.utc).timestamp()
                except ImportError:
                    pass
                # Simple fallback: parse "7:00am" as today's time in UTC
                fmt = "%I:%M%p" if ":" in time_str else "%I%p"
                parsed = datetime.strptime(time_str.replace(":", "").replace(" ", ""), fmt)
                resume = now.replace(hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0)
                if resume <= now:
                    resume = resume.replace(day=resume.day + 1)  # Next day if already passed
                return resume.timestamp()
            except Exception:
                pass

        # Pattern 2: "try again in 5 minutes" or "retry after 5 minutes"
        m = re.search(r'(?:try again|retry after|wait)\s+(?:in\s+)?(\d+)\s*minute', text, re.IGNORECASE)
        if m:
            minutes = int(m.group(1))
            return (now.replace(minute=now.minute + minutes)).timestamp()

        # Pattern 3: ISO timestamp in error body (some APIs embed JSON)
        m = re.search(r'"retry_after"\s*:\s*"([^"]+)"', text)
        if m:
            try:
                from datetime import datetime as _dt
                dt = _dt.fromisoformat(m.group(1).replace("Z", "+00:00"))
                return dt.timestamp()
            except Exception:
                pass

        return 0.0

    @staticmethod
    def _active_tracer():
        """The global tracer, ACTIVATED on first use (svc-fu-25). None if unimportable.

        Tracing used to be switched on only by three process entry points
        (dashboard, MCP server, kanban scheduler); every other process that
        makes an LLM call -- the OWUI gateway, a reflex run from the CLI, a
        one-shot tool -- kept the proxy on its NullTracer and every
        ``gen_ai.invoke`` span it opened was a silent no-op. Measured on the
        live board 2026-12-27: otel_spans' newest row was 2026-10-19 while
        ai_telemetry kept recording calls. The emission site is the one place
        every LLM-calling process passes through, so activation happens here.
        ``enable_tracing_if_enabled`` is idempotent (svc-fu-16) and still
        honours ``ICDEV_TRACING_ENABLED=false``.
        """
        try:
            from icdev.tools.observability import enable_tracing_if_enabled, get_tracer
        except ImportError:
            return None
        try:
            enable_tracing_if_enabled()
        except Exception as exc:  # noqa: BLE001 -- telemetry never blocks a call
            logger.debug("tracing activation skipped: %s", exc)
        return get_tracer()

    def _genai_span(self, function: str, provider_name: str, model_id: str, request: LLMRequest):
        """Open a ``gen_ai.invoke`` span for one provider call, or None (D286).

        Shared by every door that calls a provider -- the chain walk, the direct
        (two-tier / CoT) door, ``invoke_for_role`` and the streaming door -- so a
        call that writes an ai_telemetry row also writes a span (svc-fu-25).
        """
        tracer = self._active_tracer()
        if tracer is None:
            return None
        try:
            attrs = {
                "gen_ai.operation.name": "chat",
                "gen_ai.system": provider_name,
                "gen_ai.request.model": model_id,
                "gen_ai.effort": getattr(request, "effort", None) or "medium",
                "icdev.llm_function": function,
            }
            # hgx-obs-01: the caller's run id joins the span to its agent turns.
            # aia-trc-03: falling back to the ambient run id, exactly as the
            # ai_telemetry row does, so the span and the row carry one id.
            _correlation_id = (getattr(request, "correlation_id", "") or ""
                               or self._ambient_correlation_id())
            if _correlation_id:
                attrs["icdev.correlation_id"] = _correlation_id
            return tracer.start_span("gen_ai.invoke", kind="CLIENT", attributes=attrs)
        except Exception as exc:  # noqa: BLE001
            logger.debug("gen_ai span not started: %s", exc)
            return None

    @staticmethod
    def _end_genai_span(span, response=None, model_id: str = "", latency_ms: int = 0,
                        error: Optional[BaseException] = None) -> None:
        """Close a span from :meth:`_genai_span`. Never raises."""
        if span is None:
            return
        try:
            if error is not None:
                span.set_status("ERROR", str(error))
            else:
                span.set_attribute("gen_ai.response.model", getattr(response, "model_id", "") or model_id)
                span.set_attribute("gen_ai.usage.input_tokens", getattr(response, "input_tokens", 0) or 0)
                span.set_attribute("gen_ai.usage.output_tokens", getattr(response, "output_tokens", 0) or 0)
                span.set_attribute("gen_ai.latency_ms", latency_ms)
                span.set_status("OK")
            span.end()
        except Exception as exc:  # noqa: BLE001
            logger.debug("gen_ai span not ended: %s", exc)

    def _invoke_chain(
        self,
        function: str,
        request: LLMRequest,
        chain: list,
        exclude_model_ids=None,
        _redaction_session=None,
    ) -> LLMResponse:
        """Walk *chain* once, trying each provider in order.

        Returns the first successful LLMResponse.
        Raises CrossGraderViolation when all entries are excluded, or
        LLMUnavailableError when all entries fail.  Callers that want
        exponential-backoff retry should catch LLMUnavailableError and call
        again after checking _is_transient().
        """
        last_error = None

        # D286: Create trace span for LLM invocation. svc-fu-25: _active_tracer()
        # also ACTIVATES tracing in a process no entry point ever enabled it in.
        tracer = self._active_tracer()

        # Cross-grader: track how many entries are excluded so we can raise correctly.
        _excluded_count = 0
        _chain_total = len(chain)
        # First routing-policy refusal seen while walking the chain. Kept so an
        # exhausted chain reports "content cannot egress" rather than a bogus
        # "all providers failed".
        _policy_refusal = None

        for _chain_index, model_name in enumerate(chain):
            model_cfg = self._get_model_config(model_name)
            if not model_cfg or model_cfg.get("_model_id_unset"):
                # An alias whose ${VAR:-} model_id expanded to nothing (vllm-local
                # with VLLM_MODEL unset) is skipped, not invoked with model="".
                continue
            provider_name = model_cfg.get("provider", "")
            provider = self._get_provider(provider_name)
            if provider is None:
                continue
            model_id = model_cfg.get("model_id", "")

            # Cross-grader enforcement: skip models in the exclusion list.
            if exclude_model_ids and model_id in exclude_model_ids:
                logger.debug(
                    "router: skipping model %r (function=%r) — excluded by cross-grader constraint",
                    model_id, function,
                )
                _excluded_count += 1
                continue

            # D286: Span with GenAI semantic conventions
            span = None
            if tracer:
                _span_attrs = {
                    "gen_ai.operation.name": "chat",
                    "gen_ai.system": provider_name,
                    "gen_ai.request.model": model_id,
                    "gen_ai.effort": request.effort or "medium",
                    "icdev.llm_function": function,
                }
                # hgx-obs-01: stamp the caller's run id onto the span so an agent
                # run's LLM calls join to its turns. Absent for direct router
                # callers, and the attribute is then simply not set.
                _correlation_id = (getattr(request, "correlation_id", "") or ""
                                   or self._ambient_correlation_id())  # aia-trc-03
                if _correlation_id:
                    _span_attrs["icdev.correlation_id"] = _correlation_id
                span = tracer.start_span(
                    "gen_ai.invoke", kind="CLIENT", attributes=_span_attrs,
                )

            try:
                _start = time.time()
                # Stamp route-level config onto request so providers can read flags like disable_thinking
                route_cfg = self._config.get("routing", {}).get(function, {})
                request._route_config = route_cfg
                response = self._provider_invoke(provider, request, model_id, model_cfg, function=function)
                _latency = int((time.time() - _start) * 1000)

                if span:
                    span.set_attribute("gen_ai.response.model", getattr(response, "model_id", model_id))
                    span.set_attribute("gen_ai.usage.input_tokens", getattr(response, "input_tokens", 0))
                    span.set_attribute("gen_ai.usage.output_tokens", getattr(response, "output_tokens", 0))
                    span.set_attribute("gen_ai.latency_ms", _latency)
                    if hasattr(response, "cost_usd"):
                        span.set_attribute("gen_ai.usage.cost_usd", response.cost_usd)
                    span.set_status("OK")
                    span.end()

                # D218: Log AI telemetry for usage dashboard
                try:
                    self._log_telemetry(
                        function=function,
                        request=request,
                        response=response,
                        model_id=model_id,
                        provider_name=provider_name,
                        latency_ms=_latency,
                        chain_ctx=self._chain_ctx(model_name, _chain_index, model_cfg),
                    )
                except Exception:
                    pass  # Best-effort — never block on telemetry

                # Record module-level budget usage for generative_intelligence
                try:
                    from tools.budget.module_budget_tracker import (
                        module_for_function,
                        record_module_usage,
                    )

                    _resp_tokens = (getattr(response, "input_tokens", 0) or 0) + (
                        getattr(response, "output_tokens", 0) or 0
                    )
                    # Derive the cost. No provider adapter sets cost_usd, so
                    # reading it straight off the response recorded $0.00 for
                    # every call ever made - 1,391 usage rows summing to zero,
                    # including 557 cloud calls - which left the USD budget cap
                    # permanently at 0% and unable to fire.
                    _resp_cost = getattr(response, "cost_usd", 0.0) or 0.0
                    _cost_basis = getattr(response, "cost_basis", "") or ""
                    if not _resp_cost:
                        try:
                            from tools.llm.cost_intelligence import compute_cost_usd

                            _resp_cost, _cost_basis = compute_cost_usd(
                                model_id,
                                getattr(response, "input_tokens", 0) or 0,
                                getattr(response, "output_tokens", 0) or 0,
                                config=self._config,
                            )
                            response.cost_usd = _resp_cost
                            response.cost_basis = _cost_basis
                        except Exception as _cost_exc:  # noqa: BLE001
                            logger.debug("cost derivation skipped: %s", _cost_exc)

                    record_module_usage(
                        module_for_function(function),
                        cost_usd=_resp_cost,
                        tokens=_resp_tokens,
                        function=function,
                        project_id=getattr(request, "project_id", None),
                        model_id=getattr(response, "model_id", model_id),
                        cost_basis=_cost_basis,
                    )

                    # No second record: the call was already charged to the module
                    # `module_for_function` resolved, which IS `predictive_analysis` for a
                    # simulation function. One call, one pool.
                except Exception as exc:
                    # Best-effort — never block a completed LLM call on budget
                    # bookkeeping. But log it: a bare `pass` here hid a schema
                    # mismatch that made every insert fail, so
                    # module_budget_usage stayed empty and budget enforcement
                    # silently read a table that could never fill.
                    logger.warning("Module budget recording failed: %s", exc)

                # D-CACHE-5: Store successful response in cache
                self._cache_store(function, request, response, model_id)

                # D-RDT-2: Post-invoke de-anonymization — restore originals
                response = self._post_invoke_deanonymize(response, _redaction_session)

                # RL: record success so this model's Q-value improves
                self._get_rl_router().record_outcome(function, model_name, success=True, latency_ms=_latency)

                return response
            except ForceLocalViolation as exc:
                # A policy refusal is NOT a provider failure. Keep walking the chain
                # so a LOCAL model further down can serve the call — that is the
                # graceful path, and it is why chain filtering alone is not the
                # guarantee. But remember the refusal: if the chain runs out, the
                # operator must be told "content cannot egress", not the misleading
                # "all providers failed".
                logger.warning(
                    "routing_policy: skipping %s (%s) for %s — %s",
                    provider_name, model_id, function, exc,
                )
                _policy_refusal = _policy_refusal or exc
                # Deliberately NOT marked unavailable and NOT penalised in RL: the
                # model is fine, it is simply not allowed to see THIS content.
                continue
            except Exception as exc:
                logger.warning(
                    "Provider %s (%s) failed for %s: %s — trying next in chain",
                    provider_name,
                    model_id,
                    function,
                    exc,
                )
                if span:
                    span.set_status("ERROR", str(exc))
                    span.add_event(
                        "provider_fallback",
                        {
                            "failed_provider": provider_name,
                            "failed_model": model_id,
                            "error": str(exc),
                        },
                    )
                    span.end()
                last_error = exc
                # Mark model as unavailable in cache so next call skips it
                self._availability_cache[model_name] = False
                # RL: record failure so this model's Q-value decreases
                self._get_rl_router().record_outcome(function, model_name, success=False)
                continue

        # The chain is exhausted. If ANY entry was refused by the routing policy,
        # that is the real story — the content was not allowed to leave and no local
        # model was available to serve it. Report THAT, not "all providers failed",
        # which would send an operator hunting for a network fault that isn't there.
        if _policy_refusal is not None:
            raise _policy_refusal

        # If every chain entry was excluded, raise CrossGraderViolation instead of
        # LLMUnavailableError so callers can distinguish the two failure modes.
        if exclude_model_ids and _excluded_count > 0 and last_error is None:
            raise CrossGraderViolation(
                "Cross-grader violation: all {} model(s) in the '{}' chain are "
                "excluded by cross-grader constraint (exclude_model_ids={!r}). "
                "Add a different-tier model to the '{}' routing chain in "
                "args/llm_config.yaml.".format(_chain_total, function, exclude_model_ids, function)
            )

        raise LLMUnavailableError(
            "All providers in chain {} failed for function '{}'. Last error: {}".format(chain, function, last_error),
            function=function,
            chain=chain,
            no_llm_mode=False,
        )

    def _apply_network_guard(self, provider) -> None:
        """Apply the current egress proxy before a provider call.

        Resolves the (possibly rotating) proxy fresh each call. Scope ``llm``
        (default, rpx-egr-01) hands it to the provider, which pins its own client
        to it and rebuilds when it changes; the process environment is untouched,
        so ICDEV's non-LLM HTTP never follows it. A provider that cannot take an
        explicit proxy, or scope ``process``, gets the legacy env-wide push.

        When egress REQUIRES a proxy (rpx-egr-02) the refusals propagate as
        :class:`EgressProxyRequired` -- a gate that fails open is not a gate.
        Otherwise plumbing errors are logged and the call proceeds as before.
        """
        required = proxy_required(self._config)
        try:
            proxy = resolve_llm_proxy(self._config)
            scope = resolve_proxy_scope(self._config)
        except Exception as exc:  # never let proxy plumbing crash an optional proxy
            if required:
                raise EgressProxyRequired(f"egress proxy unresolvable: {exc}", rule="egress_proxy_required") from exc
            logger.debug("network guard (proxy) skipped: %s", exc)
            return
        if proxy is None:
            if required:
                raise EgressProxyRequired(
                    "LLM egress requires a proxy and none resolved (ICDEV_LLM_PROXY_CMD / "
                    "ICDEV_LLM_PROXY / proxy.url)", rule="egress_proxy_required")
            return
        if scope == "llm" and getattr(provider, "supports_explicit_proxy", False):
            provider.set_proxy(proxy)
            return
        if required:
            raise EgressProxyRequired(
                f"{type(provider).__name__} cannot be pinned to the egress proxy explicitly"
                if scope == "llm" else "proxy.scope=process cannot guarantee egress through the proxy",
                rule="egress_proxy_required")
        try:
            if apply_llm_proxy(proxy) and hasattr(provider, "reset_client"):
                provider.reset_client()
        except Exception as exc:  # never let proxy plumbing crash an LLM call
            logger.debug("network guard (proxy) skipped: %s", exc)

    def _enforce_routing_policy(self, function, request, model_id, model_cfg=None) -> None:
        """Refuse the call if policy says LOCAL and this model is not local.

        THE egress guarantee (prem-p0-01). It lives here, at the provider call,
        rather than in chain selection, because chain selection is not the last
        word: ``two_tier`` routing is applied BEFORE the chain is resolved, RL
        re-ranking rewrites the chain afterwards, and the CLI-bridge invoke-time
        override PREPENDS a cloud model to it. Every one of those paths still
        funnels through here.

        Filtering the chain (``_get_chain_for_function``) is defence in depth — it
        makes us *prefer* a local model. This is what makes cloud egress
        impossible.

        Locality is decided from ``model_cfg``'s PROVIDER, not from ``model_id``.
        They are different namespaces and conflating them is a live bug: ``model_id``
        is the provider-side id (``qwen3:latest``) while the models map is keyed by
        the config NAME (``qwen3-local``). Looking up the id finds nothing, and
        "unknown model" fails closed — so a perfectly good LOCAL model gets refused
        and the call dies. Fails safe, but still broken.
        """
        # CUI egress gate (lpx-egress-02): the shared LLM proxy is a NEW cloud
        # egress path. Independently of the general routing-policy threshold,
        # classified/controlled content must never SILENTLY traverse the proxy to
        # a cloud provider. This check is invoke-time (it reads the live request's
        # classification, unavailable at cached-provider construction) and only
        # fires when the proxy WOULD carry this provider — otherwise a no-op. A
        # refusal is raised as ForceLocalViolation so the chain falls back to a
        # local model exactly like any other egress refusal.
        # proxy_gateway is stdlib-only and already imported at provider
        # construction; calling it here cannot introduce a new failure mode. It is
        # deliberately NOT wrapped in a swallow-all except — a gate that fails open
        # is not a gate. Any error propagates as a call failure (fail closed).
        from tools.llm.proxy_gateway import proxy_egress_classification_block

        providers = self._config.get("providers", {})
        provider_name = (model_cfg or {}).get("provider", "")
        provider_cfg = providers.get(provider_name, {}) if provider_name else {}
        _proxy_block = proxy_egress_classification_block(
            provider_cfg, getattr(request, "classification", None)
        )
        if _proxy_block:
            logger.warning(
                "proxy_egress[%s]: REFUSED model '%s' — %s",
                function or "<no function>", model_id, _proxy_block,
            )
            raise ForceLocalViolation(
                f"Refusing to send content to '{model_id}' via the LLM proxy: {_proxy_block}",
                function=function or "",
                model=model_id,
                rule="proxy_cui_egress",
            )

        from tools.llm.routing_policy import resolve as _resolve_policy

        decision = _resolve_policy(function, request, self._config)
        if not decision.local_only:
            return

        if _provider_is_local_only(provider_name, self._config.get("providers", {})):
            return

        # Not debug. A cloud model reaching classified content is a security event.
        logger.warning(
            "routing_policy[%s]: REFUSED model '%s' — %s",
            function or "<no function>", model_id, decision.reason,
        )
        raise ForceLocalViolation(
            f"Refusing to send content to non-local model '{model_id}': {decision.reason} "
            f"(rule: {decision.rule}). Start a local provider (Ollama), or correct the "
            f"chain in args/llm_config.yaml.",
            function=function or "",
            model=model_id,
            rule=decision.rule,
        )

    def _provider_invoke(self, provider, request, model_id, model_cfg, function: str = ""):
        """Single choke point for every non-streaming provider call.

        ALL text and vision generation funnels through here (vision requests
        carry image content in the same ``request``). Honors constrained-network
        mode: rotating-proxy application + the rate-limit gate (serialize to
        ``max_parallel`` + randomized inter-call pause). Both are no-ops unless
        configured, so default behavior is unchanged.

        Enforces the routing policy before anything leaves the process.
        """
        self._enforce_routing_policy(function, request, model_id, model_cfg)
        self._apply_network_guard(provider)
        request = apply_prefix_cache(provider, request)
        mp, pmin, pmax = resolve_rate_limit(self._config)
        lease_backend, lease_name, lease_timeout = resolve_lease_config(self._config)
        with rate_gate(
            mp, pmin, pmax,
            lease_backend=lease_backend, lease_name=lease_name, lease_timeout=lease_timeout,
        ):
            try:
                return provider.invoke(request, model_id, model_cfg)
            except Exception as exc:
                # omx-adapt-06: classify the error BODY; an exhausted provider is
                # recorded for every process, and the next chain walk skips it.
                self._observe_provider_error(model_cfg, exc)
                raise

    def _observe_provider_error(self, model_cfg, exc) -> None:
        try:
            from tools.llm import provider_exhaustion as _pe

            policy = _pe.load_policy(self._config)
            exh = _pe.observe_router_error((model_cfg or {}).get("provider", ""), exc, policy)
            if exh is not None:
                logger.warning(
                    "provider exhaustion: %s %s (resume_at=%s) -- failing over to %s",
                    exh.provider, exh.kind, _pe.exhausted_until(exh.provider),
                    _pe.failover_target(exh.provider, policy),
                )
        except Exception:  # noqa: BLE001 -- observation must never mask the real error
            pass

    def _provider_invoke_streaming(self, provider, request, model_id, model_cfg, function: str = ""):
        """Streaming counterpart of :meth:`_provider_invoke`.

        Holds the rate-limit slot across the whole stream (releasing, with the
        inter-call pause, once the generator is exhausted) so a streamed call
        still counts as one in-flight LLM call.

        Enforces the routing policy too. Streaming is a SEPARATE chokepoint from
        _provider_invoke — guarding only the non-streaming one would leave a
        fully-open cloud egress path for exactly the same content.
        """
        self._enforce_routing_policy(function, request, model_id, model_cfg)
        self._apply_network_guard(provider)
        request = apply_prefix_cache(provider, request)
        mp, pmin, pmax = resolve_rate_limit(self._config)
        if mp <= 0:
            return provider.invoke_streaming(request, model_id, model_cfg)
        lease_backend, lease_name, lease_timeout = resolve_lease_config(self._config)

        def _gated_stream():
            with rate_gate(
                mp, pmin, pmax,
                lease_backend=lease_backend, lease_name=lease_name, lease_timeout=lease_timeout,
            ):
                yield from provider.invoke_streaming(request, model_id, model_cfg)

        return _gated_stream()

    def _enforce_ai_suspension(self, function: str) -> None:
        """Refuse *function* when it serves a suspended AI use case (aia-act-01).

        The lookup is cached in-process for ``ai_suspension.CACHE_TTL_SECONDS`` and
        invalidated by every suspend/resume in this process. Its fail mode is the
        lookup's own (see ``ai_suspension.suspended_function_map``): open only when
        the ledger table is absent, closed for the last-known suspended functions on
        any other read error. The module failing to IMPORT is a broken checkout, not
        a missing migration, so it is not caught here.
        """
        if not function:
            return
        from tools.compliance.ai_suspension import suspended_function_map

        hit = suspended_function_map().get(function)
        if hit is None:
            return
        raise AISystemSuspendedError(
            "LLM function '{}' serves AI use case '{}' (project '{}'), which is SUSPENDED "
            "by {} '{}' since {}: {}. Resume it with "
            "`python -m tools.compliance.ai_suspension --resume`.".format(
                function, hit.get("use_case"), hit.get("project_id"), hit.get("actor_role"),
                hit.get("actor_user_id"), hit.get("created_at"), hit.get("reason")),
            function=function,
            project_id=hit.get("project_id") or "",
            use_case=hit.get("use_case") or "",
            actor_role=hit.get("actor_role") or "",
            actor_user_id=hit.get("actor_user_id") or "",
            reason=hit.get("reason") or "",
        )

    def invoke(
        self,
        function: str,
        request: LLMRequest,
        *,
        exclude_model_ids: list[str] | None = None,
        max_retries: int = 2,
    ) -> LLMResponse:
        """Resolve provider for function and invoke with fallback.

        Walks the full fallback chain: if the first provider fails at
        invocation time (e.g. missing credentials, network error), tries
        the next model in the chain rather than raising immediately.

        Args:
            function: ICDEV™ function name (e.g. 'code_generation', 'nlq_sql').
            request: Vendor-agnostic LLM request.
            exclude_model_ids: Optional list of ``model_id`` strings to skip.
                Used by the cross-grader constraint to prevent the same LLM
                that ran an agent session from grading its own output.
                Raises :class:`CrossGraderViolation` if all chain entries
                are excluded.

        Returns:
            LLMResponse.

        Raises:
            LLMUnavailableError: If no provider in the chain can serve the
                request. Subclass of ``RuntimeError`` so existing
                ``except RuntimeError`` blocks remain compatible. Callers
                that need to degrade to deterministic behavior should
                catch ``LLMUnavailableError`` specifically.
            CrossGraderViolation: If ``exclude_model_ids`` is set and every
                chain entry is excluded.
        """
        # Explicit no-LLM mode: short-circuit before any probing or budget
        # checks so deterministic-only environments don't pay the network
        # round-trip cost on every call.
        if self.is_no_llm_mode():
            raise LLMUnavailableError(
                "ICDEV_NO_LLM is set — LLM invocation is disabled. "
                "Tool '{}' must use its deterministic fallback path.".format(function),
                function=function,
                chain=self._get_chain_for_function(function),
                no_llm_mode=True,
            )

        # aia-act-01: a suspended AI system's functions are refused before anything else.
        self._enforce_ai_suspension(function)

        # exa-refine-01: append governed supplemental prompt layers. Applied here,
        # before everything else, so redaction, the response-cache key and context
        # compression all see the prompt that will actually be sent — a cache keyed
        # on the pre-layer prompt would serve v1 output after a rollback to v2.
        request = self._apply_prompt_layers(function, request)

        # Token budget enforcement (D-BUD-1: Paperclip-inspired per-agent hard-stops)
        if request.agent_id:
            try:
                from tools.agent.token_tracker import check_budget, BudgetExceededError

                budget = check_budget(request.agent_id)
                if budget["action"] == "block":
                    raise BudgetExceededError(request.agent_id, budget)
                if budget["action"] == "warn":
                    logger.warning("Budget warning for %s: %s", request.agent_id, budget["message"])
            except ImportError:
                pass  # token_tracker not available — skip budget check
            except BudgetExceededError:
                raise  # re-raise budget errors
            except Exception as exc:
                logger.debug("Budget check failed (non-blocking): %s", exc)

        # Module-level budget enforcement for generative_intelligence and predictive_analysis
        try:
            from tools.budget.module_budget_tracker import (
                check_module_budget,
                module_for_function,
                ModuleBudgetExceededError,
            )

            _estimated_tokens = sum(
                len(m.get("content", "")) for m in (request.messages or []) if isinstance(m, dict)
            ) // 4  # rough token estimate for pre-check

            # WHICH module, from the declared mapping -- not one hardcoded name for the
            # whole platform (cch-bud-01).
            _budget_module = module_for_function(function)
            mod_budget = check_module_budget(
                _budget_module,
                function=function,
                estimated_cost_usd=0.0,  # actual cost recorded post-invoke
                estimated_tokens=_estimated_tokens,
            )
            if mod_budget["action"] == "block":
                raise ModuleBudgetExceededError(_budget_module, mod_budget)
            if mod_budget["action"] == "warn":
                logger.warning("Module budget warning: %s", mod_budget["message"])

            # No second check: `module_for_function` already routes a simulation function
            # to `predictive_analysis`. This branch used to charge such a call to BOTH
            # pools, which is why neither number could be read as a budget.
        except ImportError:
            pass
        except ModuleBudgetExceededError:
            raise
        except Exception as exc:
            logger.debug("Module budget check failed (non-blocking): %s", exc)

        # Scan for prompt injection before invoking (D217)
        # Skip for trusted internal pipeline calls (e.g. Pulse draft with topic seeds)
        if not request.skip_injection_scan:
            injection_action = self._scan_for_injection(request)
            if injection_action == "block":
                raise RuntimeError(
                    "Prompt injection detected with high confidence — request blocked. "
                    "Review the input content for injection patterns."
                )

        # D-RDT-1: Pre-invoke redaction — sanitize PII before sending to LLM
        # Applies to ALL modules. Skips for local-only routing if configured.
        _redaction_session = self._pre_invoke_redaction(function, request)

        # D-CACHE-2: Apply context cache hints before routing
        self._apply_context_cache(function, request)

        # Apply configured effort if not set on request
        if not request.effort or request.effort == "medium":
            request.effort = self.get_effort(function)

        # D-CACHE-3: Response cache lookup (before provider selection)
        chain = self._get_chain_for_function(function)
        if chain:
            cached = self._cache_lookup(
                function, request, self._cache_model_id(function, chain[0]))
            if cached is not None:
                # Cached content holds redaction surrogates, like a live reply.
                return self._post_invoke_deanonymize(cached, _redaction_session)

        # adapt-hd-03: Context compression — apply before fallback chain
        request = self._compress_request_context(function, request)

        # exa-policy-04: cost budget as a DOWNGRADE gate. Evaluated here, before
        # two-tier and before the chain is routed, because a hard limit must be
        # able to suppress the tier-2 escalation as well — two_tier bypasses the
        # chain entirely to reach the expensive planner, so a downgrade that only
        # reordered the chain would leave the costliest path in the router wide
        # open. Returns the chain unchanged on every failure path.
        _budget_chain, _budget_verdict = cost_budget.apply_to_chain(function, chain)
        if _budget_verdict.action == cost_budget.ACTION_BLOCK:
            raise cost_budget.CostBudgetExceededError(_budget_verdict)

        # Two-tier routing: qwen3 worker → Claude planner/reviewer
        two_tier_result = (
            None
            if _budget_verdict.downgraded
            else self._maybe_invoke_two_tier(function, request)
        )
        if two_tier_result is not None:
            # D-CACHE-4: Store two-tier results too
            self._cache_store(function, request, two_tier_result, two_tier_result.model_id)
            return self._post_invoke_deanonymize(two_tier_result, _redaction_session)

        # Chain of Thought / Chain of Debate mode switch
        if request.chain_mode == "cot":
            return self.invoke_chain_of_thought(function, request)
        if request.chain_mode == "cod":
            return self.invoke_chain_of_debate(function, request)

        request._cache_skip = bool(_budget_verdict.downgraded)
        chain = _budget_chain
        # RL routing: reorder chain by learned Q-values (epsilon-greedy)
        chain = self._get_rl_router().rank_models(function, chain)

        # exa-policy-04: the budget order is re-applied AFTER RL re-ranking and
        # is the last word. RL reorders by learned Q-value with no notion of
        # price, so it would happily promote the model the budget just demoted
        # straight back to the head — the same way it can undo force_local. The
        # config is already in memory, so this costs no file or DB read.
        if _budget_verdict.action == cost_budget.ACTION_DOWNGRADE:
            chain = cost_budget.downgrade_chain(
                chain,
                self._config.get("models", {}),
                self._config.get("providers", {}),
                settings=cost_budget.settings_for(function, self._config),
            )

        # Graceful degradation: retry the full chain on transient infrastructure failures
        # (timeouts, 503s, rate limits). Non-transient errors (auth, config) raise immediately.
        _router_cfg = self._config.get("router", {})
        _retry_delays = _router_cfg.get("retry_delays_seconds", _RETRY_DELAYS)
        _eff_retries = min(max_retries, _router_cfg.get("max_retries", max_retries))

        for _attempt in range(_eff_retries + 1):
            try:
                return self._invoke_chain(
                    function, request, chain, exclude_model_ids, _redaction_session
                )
            except CrossGraderViolation:
                raise  # non-retryable: cross-grader config issue
            except LLMUnavailableError as _exc:
                if _attempt < _eff_retries and _is_transient(_exc):
                    _delay = (
                        _retry_delays[_attempt]
                        if _attempt < len(_retry_delays)
                        else (_retry_delays[-1] if _retry_delays else 5)
                    )
                    logger.warning(
                        "router: all providers failed (attempt %d/%d), retrying in %ds — %s",
                        _attempt + 1,
                        _eff_retries + 1,
                        _delay,
                        _exc,
                    )
                    time.sleep(_delay)
                    continue
                raise

    def invoke_chain_of_thought(self, function: str, request: LLMRequest) -> LLMResponse:
        """Invoke Chain of Thought via ChainOrchestrator.

        Reads chain_orchestration.cot config and delegates to the orchestrator.
        Returns an LLMResponse with aggregated metadata.
        """
        self._enforce_ai_suspension(function)  # aia-act-01
        try:
            from tools.llm.chain_orchestrator import ChainOrchestrator
        except ImportError as exc:
            raise LLMUnavailableError(
                f"ChainOrchestrator not available: {exc}",
                function=function,
                no_llm_mode=False,
            ) from exc

        orchestrator = ChainOrchestrator(router=self)
        result = orchestrator.invoke_chain_of_thought(function, request)

        # Aggregate into LLMResponse
        response = LLMResponse(
            content=result.content,
            model_id=",".join(result.models_used),
            provider="chain_orchestrator",
            input_tokens=result.total_input_tokens,
            output_tokens=result.total_output_tokens,
            duration_ms=result.total_duration_ms,
            stop_reason=result.stop_reason,
            classification=request.classification,
        )
        # Attach chain metadata for downstream consumers
        response.chain_trace_id = result.trace_id  # type: ignore[attr-defined]
        response.chain_mode = result.chain_mode  # type: ignore[attr-defined]
        response.chain_rounds = result.rounds  # type: ignore[attr-defined]
        response.chain_confidence = result.confidence  # type: ignore[attr-defined]

        # Log aggregated telemetry
        try:
            self._log_telemetry(
                function=function,
                request=request,
                response=response,
                model_id=",".join(result.models_used),
                provider_name="chain_orchestrator",
                latency_ms=result.total_duration_ms,
            )
        except Exception:
            pass

        return response

    def invoke_chain_of_debate(self, function: str, request: LLMRequest) -> LLMResponse:
        """Invoke Chain of Debate via ChainOrchestrator.

        Reads chain_orchestration.cod config and delegates to the orchestrator.
        Returns an LLMResponse with aggregated metadata.
        """
        self._enforce_ai_suspension(function)  # aia-act-01
        try:
            from tools.llm.chain_orchestrator import ChainOrchestrator
        except ImportError as exc:
            raise LLMUnavailableError(
                f"ChainOrchestrator not available: {exc}",
                function=function,
                no_llm_mode=False,
            ) from exc

        orchestrator = ChainOrchestrator(router=self)
        result = orchestrator.invoke_chain_of_debate(function, request)

        response = LLMResponse(
            content=result.content,
            model_id=",".join(result.models_used),
            provider="chain_orchestrator",
            input_tokens=result.total_input_tokens,
            output_tokens=result.total_output_tokens,
            duration_ms=result.total_duration_ms,
            stop_reason=result.stop_reason,
            classification=request.classification,
        )
        response.chain_trace_id = result.trace_id  # type: ignore[attr-defined]
        response.chain_mode = result.chain_mode  # type: ignore[attr-defined]
        response.chain_rounds = result.rounds  # type: ignore[attr-defined]
        response.chain_confidence = result.confidence  # type: ignore[attr-defined]

        try:
            self._log_telemetry(
                function=function,
                request=request,
                response=response,
                model_id=",".join(result.models_used),
                provider_name="chain_orchestrator",
                latency_ms=result.total_duration_ms,
            )
        except Exception:
            pass

        return response

    def invoke_council(self, function: str, request: LLMRequest) -> LLMResponse:
        """Invoke an LLM Council via ChainOrchestrator.

        Fixed-perspective advisors (Contrarian, First Principles Thinker,
        Expansionist, Outsider, Executor) each respond independently, peer-
        review each other anonymously, and a chairman synthesizes a
        structured verdict (agreement / clashes / blind spots / recommendation
        / next step) as `response.content`. See
        `tools.llm.chain_orchestrator.ChainOrchestrator.invoke_council` for
        the full mechanism. Reads `chain_orchestration.council` config.
        """
        self._enforce_ai_suspension(function)  # aia-act-01
        try:
            from tools.llm.chain_orchestrator import ChainOrchestrator
        except ImportError as exc:
            raise LLMUnavailableError(
                f"ChainOrchestrator not available: {exc}",
                function=function,
                no_llm_mode=False,
            ) from exc

        orchestrator = ChainOrchestrator(router=self)
        result = orchestrator.invoke_council(function, request)

        response = LLMResponse(
            content=result.content,
            model_id=",".join(result.models_used),
            provider="chain_orchestrator",
            input_tokens=result.total_input_tokens,
            output_tokens=result.total_output_tokens,
            duration_ms=result.total_duration_ms,
            stop_reason=result.stop_reason,
            classification=request.classification,
        )
        response.chain_trace_id = result.trace_id  # type: ignore[attr-defined]
        response.chain_mode = result.chain_mode  # type: ignore[attr-defined]
        response.chain_rounds = result.rounds  # type: ignore[attr-defined]
        response.chain_confidence = result.confidence  # type: ignore[attr-defined]

        try:
            self._log_telemetry(
                function=function,
                request=request,
                response=response,
                model_id=",".join(result.models_used),
                provider_name="chain_orchestrator",
                latency_ms=result.total_duration_ms,
            )
        except Exception:
            pass

        return response

    def _governed_stream(self, stream, function, request, model_id, provider_name, redaction_session):
        """Wrap a provider stream so it leaves the router at parity with :meth:`invoke`.

        owui-api-02. The streaming door redacted the prompt on the way in but
        handed the provider's chunks straight back: surrogates reached the caller
        un-restored, and no ``ai_telemetry`` row was written, so every streamed
        call was invisible to the ledger.

        With a redaction session active a surrogate can be split across two
        chunks, and restoring chunk by chunk would leak the half that did not
        match. So text is released INCREMENTALLY up to the earliest position whose
        tail could still begin a known surrogate (owui-api-06); only that tail is
        held back. When the session's surrogate set is unknowable the whole
        response is buffered and restored at the end -- slower, never leaky.
        Without a session, text passes through as it arrives. Either way exactly one telemetry
        row is written when the stream ends -- including a stream the caller
        abandons early (``finally``), which is a call the provider still served.
        """
        start = time.time()
        # svc-fu-25: a streamed call is a provider call too -- the OWUI gateway's
        # stream=true traffic wrote telemetry rows and no span at all.
        span = self._genai_span(function, provider_name, model_id, request)
        parts: List[str] = []  # what the caller has been given (restored)
        pending = ""           # held back: may still be the start of a surrogate
        stop: dict = {}
        redact = bool(redaction_session)
        surrogates = self._session_surrogates() if redact else []

        def restore(text: str) -> str:
            return self._post_invoke_deanonymize(LLMResponse(content=text), redaction_session).content

        def flush() -> Optional[dict]:
            nonlocal pending
            if not pending:
                return None
            out, pending = restore(pending), ""
            parts.append(out)
            return {"type": "text", "text": out} if out else None

        try:
            for event in stream:
                etype = event.get("type") if isinstance(event, dict) else None
                if etype == "text":
                    if not redact:
                        parts.append(event.get("text", ""))
                        yield event
                        continue
                    pending += event.get("text", "")
                    if surrogates is None:
                        continue  # surrogate set unknowable: buffer to the end
                    cut = _safe_release_point(pending, surrogates)
                    if cut:
                        out = restore(pending[:cut])
                        pending = pending[cut:]
                        parts.append(out)
                        if out:
                            yield {"type": "text", "text": out}
                    continue
                if etype == "message_stop":
                    stop = event
                    tail = flush()
                    if tail:
                        yield tail
                yield event
            # Ended without message_stop (an error event, a provider that never
            # sends one): flush what was held back rather than swallow it.
            tail = flush()
            if tail:
                yield tail
        finally:
            response = LLMResponse(
                content="".join(parts),
                model_id=stop.get("model_id") or model_id,
                provider=provider_name,
                input_tokens=int(stop.get("input_tokens") or 0),
                output_tokens=int(stop.get("output_tokens") or 0),
                duration_ms=int(stop.get("duration_ms") or (time.time() - start) * 1000),
            )
            self._end_genai_span(span, response, model_id, response.duration_ms)
            try:
                self._log_telemetry(
                    function=function,
                    request=request,
                    response=response,
                    model_id=response.model_id,
                    provider_name=provider_name,
                    latency_ms=response.duration_ms,
                )
            except Exception as exc:  # noqa: BLE001
                # Best-effort, as in invoke(): a served stream is never failed on bookkeeping.
                logger.warning("AI telemetry logging failed for stream: %s", exc)

    def _session_surrogates(self) -> Optional[List[str]]:
        """Lower-cased surrogates the sanitizer has issued, or None if unknowable."""
        try:
            sanitizer = self._get_sanitizer()
            return list(sanitizer.active_surrogates()) if sanitizer is not None else None
        except Exception:  # noqa: BLE001 -- unknown means "buffer", never "release"
            return None

    def invoke_streaming(self, function: str, request: LLMRequest):
        """Resolve provider and invoke with streaming + fallback."""
        # Explicit no-LLM mode: short-circuit so streaming UIs can render
        # a "no LLM available" placeholder instead of hanging on probes.
        if self.is_no_llm_mode():
            raise LLMUnavailableError(
                "ICDEV_NO_LLM is set — streaming LLM invocation is disabled. "
                "Tool '{}' must use its deterministic fallback path.".format(function),
                function=function,
                chain=self._get_chain_for_function(function),
                no_llm_mode=True,
            )

        # aia-act-01: suspension refusal, at parity with invoke().
        self._enforce_ai_suspension(function)

        # exa-refine-01: supplemental prompt layers, at parity with invoke().
        request = self._apply_prompt_layers(function, request)

        # D-RDT-3: Pre-invoke redaction for streaming path (parity with invoke)
        _redaction_session = self._pre_invoke_redaction(function, request)

        if not request.effort or request.effort == "medium":
            request.effort = self.get_effort(function)

        chain = self._get_chain_for_function(function)
        last_error = None
        # See the non-streaming chain walk: a routing-policy refusal is remembered
        # so an exhausted chain reports "content cannot egress" rather than a
        # misleading "all streaming providers failed".
        _policy_refusal = None

        for model_name in chain:
            model_cfg = self._get_model_config(model_name)
            if not model_cfg or model_cfg.get("_model_id_unset"):
                # An alias whose ${VAR:-} model_id expanded to nothing (vllm-local
                # with VLLM_MODEL unset) is skipped, not invoked with model="".
                continue
            provider_name = model_cfg.get("provider", "")
            provider = self._get_provider(provider_name)
            if provider is None:
                continue
            model_id = model_cfg.get("model_id", "")
            try:
                stream = self._provider_invoke_streaming(provider, request, model_id, model_cfg, function=function)
                return self._governed_stream(
                    stream, function, request, model_id, provider_name, _redaction_session
                )
            except ForceLocalViolation as exc:
                # Same contract as the non-streaming chain walk: a policy refusal is
                # not a provider failure. Skip this model so a LOCAL one further down
                # can serve the stream, but remember it — an exhausted chain must
                # report "content cannot egress", not "all streaming providers failed".
                logger.warning(
                    "routing_policy: skipping streaming %s (%s) for %s — %s",
                    provider_name, model_id, function, exc,
                )
                _policy_refusal = _policy_refusal or exc
                continue
            except Exception as exc:
                logger.warning(
                    "Streaming provider %s (%s) failed for %s: %s — trying next",
                    provider_name,
                    model_id,
                    function,
                    exc,
                )
                last_error = exc
                self._availability_cache[model_name] = False
                continue

        # A policy refusal is the real story — report it, not "all providers failed",
        # which would send an operator hunting for a network fault that isn't there.
        if _policy_refusal is not None:
            raise _policy_refusal

        raise LLMUnavailableError(
            "All streaming providers in chain {} failed for function '{}'. Last error: {}".format(
                chain, function, last_error
            ),
            function=function,
            chain=chain,
            no_llm_mode=False,
        )

    # -------------------------------------------------------------------
    # Embedding providers
    # -------------------------------------------------------------------
    def get_embedding_provider(self) -> EmbeddingProvider:
        """Get the first available embedding provider.

        Walks the embeddings.default_chain from config.

        Raises:
            LLMUnavailableError if no embedding provider is available
            (subclass of RuntimeError for backward compatibility). In
            no-LLM environments, callers should fall back to BM25-only
            keyword search instead of hybrid semantic+keyword.
        """
        # Explicit no-LLM mode: short-circuit before probing.
        if self.is_no_llm_mode():
            raise LLMUnavailableError(
                "ICDEV_NO_LLM is set — embedding provider is disabled. "
                "Use BM25/keyword-only search as the fallback.",
                function="embeddings",
                chain=self._config.get("embeddings", {}).get("default_chain", []),
                no_llm_mode=True,
            )

        emb_cfg = self._config.get("embeddings", {})
        chain = emb_cfg.get("default_chain", [])
        models = emb_cfg.get("models", {})

        for model_name in chain:
            if model_name in self._embedding_providers:
                return self._embedding_providers[model_name]

            # Skip providers that failed a probe recently. This is what makes
            # the local fallback FAST rather than merely correct: without it,
            # every cold process re-pays the full cost of failing past each
            # cloud provider before reaching the local one.
            if self._embedding_recently_failed(model_name):
                logger.debug(
                    "embeddings: skipping %s (probe failed within the last %ds)",
                    model_name, int(self._EMBEDDING_UNAVAILABLE_TTL_SECONDS),
                )
                continue

            mcfg = models.get(model_name, {})
            if not mcfg:
                continue

            provider_name = mcfg.get("provider", "")
            ptype = self._config.get("providers", {}).get(provider_name, {}).get("type", "")

            # LPX (lpx-proxy-03) applies to EMBEDDINGS too.
            #
            # `_get_provider` routes chat traffic through the proxy and swaps in a
            # virtual key, but the embedding chain built its providers straight
            # from raw config — so with ICDEV_LLM_PROXY_ENABLED=true, chat went
            # through the proxy while embeddings still called the real endpoint
            # with the REAL provider key. That defeats the whole point of the
            # gateway ("the real provider key never leaves the proxy") on a path
            # that sends document text off the machine.
            #
            # No-op by default, and `apply_gateway_to_provider_cfg` never touches
            # ollama/bedrock, so the local and CUI paths are unaffected.
            provider_cfg = self._config.get("providers", {}).get(provider_name, {})
            try:
                from tools.llm.proxy_gateway import apply_gateway_to_provider_cfg

                provider_cfg = apply_gateway_to_provider_cfg(provider_name, provider_cfg)
            except Exception as exc:  # pragma: no cover - defensive import guard
                logger.debug("LLM proxy gateway skipped for embeddings: %s", exc)

            try:
                emb = None
                if ptype in ("openai", "openai_compatible"):
                    from tools.llm.embedding_provider import OpenAIEmbeddingProvider

                    pcfg = provider_cfg
                    api_key = pcfg.get("api_key", "")
                    if not api_key:
                        api_key_env = pcfg.get("api_key_env", "")
                        if api_key_env:
                            api_key = os.environ.get(api_key_env, "")
                    # A model may name its OWN endpoint and model id (omx-vllm-03):
                    # vLLM serves embeddings from a separate pooling instance, so
                    # `vllm-embed` overrides the provider's chat base_url. Either
                    # resolving empty means "not configured" -- skip it, and do not
                    # record a probe failure for an embedder nobody switched on.
                    base_url = _expand_env(mcfg.get("base_url") or pcfg.get("base_url", "https://api.openai.com/v1"))
                    model_id = _expand_env(str(mcfg.get("model_id", "text-embedding-3-small")))
                    if not base_url.strip() or not model_id.strip() or "${" in base_url + model_id:
                        logger.debug("embeddings: skipping %s (endpoint or model id unset)", model_name)
                        continue
                    # Locality from THE one definition (omx-vllm-01), judged on the
                    # URL this embedder will actually call, not the provider's.
                    local = _provider_is_local_only(
                        provider_name, {provider_name: {**pcfg, "base_url": base_url}}
                    )
                    emb = OpenAIEmbeddingProvider(
                        api_key=api_key,
                        base_url=base_url,
                        model_id=model_id,
                        # `dimensions: 0` = not known in advance: probed on first use.
                        dims=int(mcfg.get("dimensions", 1536) or 0),
                        local=local,
                    )
                elif ptype == "bedrock":
                    from tools.llm.embedding_provider import BedrockEmbeddingProvider

                    pcfg = provider_cfg
                    region = _expand_env(pcfg.get("region", "us-gov-west-1"))
                    emb = BedrockEmbeddingProvider(
                        region=region,
                        model_id=mcfg.get("model_id", "amazon.titan-embed-text-v2:0"),
                        dims=mcfg.get("dimensions", 1024),
                    )
                elif ptype == "gemini":
                    from tools.llm.embedding_provider import GeminiEmbeddingProvider

                    pcfg = provider_cfg
                    api_key = pcfg.get("api_key", "")
                    if not api_key:
                        api_key_env = pcfg.get("api_key_env", "GOOGLE_API_KEY")
                        api_key = os.environ.get(api_key_env, "")
                    emb = GeminiEmbeddingProvider(
                        api_key=api_key,
                        model_id=mcfg.get("model_id", "text-embedding-004"),
                        dims=mcfg.get("dimensions", 768),
                    )

                elif ptype == "azure_openai":
                    from tools.llm.embedding_provider import AzureEmbeddingProvider

                    pcfg = provider_cfg
                    api_key = _expand_env(pcfg.get("api_key", ""))
                    if not api_key:
                        api_key_env = pcfg.get("api_key_env", "AZURE_OPENAI_API_KEY")
                        api_key = os.environ.get(api_key_env, "")
                    endpoint = _expand_env(pcfg.get("endpoint", ""))
                    if not endpoint:
                        endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT", "")
                    api_version = pcfg.get("api_version", "2024-02-01")
                    emb = AzureEmbeddingProvider(
                        api_key=api_key,
                        endpoint=endpoint,
                        api_version=api_version,
                        deployment=mcfg.get("model_id", "text-embedding-ada-002"),
                    )

                elif ptype == "oci_genai":
                    from tools.llm.embedding_provider import OCIEmbeddingProvider

                    pcfg = provider_cfg
                    compartment_id = _expand_env(pcfg.get("compartment_id", ""))
                    if not compartment_id:
                        compartment_id = os.environ.get("OCI_COMPARTMENT_OCID", "")
                    service_endpoint = _expand_env(pcfg.get("service_endpoint", ""))
                    if not service_endpoint:
                        service_endpoint = os.environ.get(
                            "OCI_GENAI_ENDPOINT",
                            "https://inference.generativeai.us-chicago-1.oci.oraclecloud.com",
                        )
                    emb = OCIEmbeddingProvider(
                        compartment_id=compartment_id,
                        model_id=mcfg.get("model_id", "cohere.embed-english-v3.0"),
                        service_endpoint=service_endpoint,
                    )

                elif ptype == "ibm_watsonx":
                    from tools.llm.embedding_provider import IBMWatsonxEmbeddingProvider

                    pcfg = provider_cfg
                    api_key = _expand_env(pcfg.get("api_key", ""))
                    if not api_key:
                        api_key = os.environ.get(pcfg.get("api_key_env", "IBM_CLOUD_API_KEY"), "")
                    project_id = _expand_env(pcfg.get("project_id", ""))
                    if not project_id:
                        project_id = os.environ.get("IBM_WATSONX_PROJECT_ID", "")
                    url = _expand_env(pcfg.get("url", ""))
                    if not url:
                        url = os.environ.get("IBM_WATSONX_URL", "https://us-south.ml.cloud.ibm.com")
                    emb = IBMWatsonxEmbeddingProvider(
                        api_key=api_key,
                        project_id=project_id,
                        url=url,
                    )

                elif ptype == "ollama":
                    from tools.llm.embedding_provider import OllamaEmbeddingProvider

                    pcfg = provider_cfg
                    base_url = _expand_env(pcfg.get("base_url", "http://localhost:11434"))
                    emb = OllamaEmbeddingProvider(
                        base_url=base_url,
                        model_id=mcfg.get("model_id", "nomic-embed-text"),
                        dims=mcfg.get("dimensions", 768),
                    )

                if emb is not None:
                    # rpx-egr-01/02: embeddings leave through the same egress proxy,
                    # resolved per call. A refusal is policy, not unavailability --
                    # skip without recording the provider as down.
                    emb._proxy_config = self._config
                    try:
                        emb._egress_proxy()
                    except EgressRefused as exc:
                        logger.warning("Embedding provider %s refused: %s", model_name, exc)
                        continue
                if emb and emb.check_availability():
                    self._embedding_providers[model_name] = emb
                    logger.info("Embedding provider ready: %s", model_name)
                    return emb
                # Probed and did not answer — remember it, so the next process
                # falls straight through to the local provider.
                self._mark_embedding_unavailable(model_name)
                logger.info(
                    "Embedding provider %s unavailable — falling through to the "
                    "next entry in embeddings.default_chain", model_name,
                )
            except ImportError as exc:
                self._mark_embedding_unavailable(model_name)
                logger.debug("Embedding provider '%s' not importable: %s", model_name, exc)
            except Exception as exc:
                self._mark_embedding_unavailable(model_name)
                logger.debug("Embedding provider '%s' failed: %s", model_name, exc)

        raise LLMUnavailableError(
            "No embedding provider available. Check llm_config.yaml embeddings section. "
            "For deterministic-only environments, set ICDEV_NO_LLM=true and use BM25/keyword search.",
            function="embeddings",
            chain=chain,
            no_llm_mode=False,
        )

    # -------------------------------------------------------------------
    # Model pricing lookup
    # -------------------------------------------------------------------
    def get_model_pricing(self, model_id: str) -> dict:
        """Look up pricing for a model_id (searches all models)."""
        for _name, cfg in self._config.get("models", {}).items():
            if cfg.get("model_id") == model_id:
                return cfg.get("pricing", {})
        # Also check embedding models
        emb_models = self._config.get("embeddings", {}).get("models", {})
        for _name, cfg in emb_models.items():
            if cfg.get("model_id") == model_id:
                return cfg.get("pricing", {})
        return {}

    def get_all_model_pricing(self) -> Dict[str, dict]:
        """Get pricing for all configured models. Returns {model_id: pricing}."""
        result = {}
        for _name, cfg in self._config.get("models", {}).items():
            mid = cfg.get("model_id", "")
            if mid:
                result[mid] = cfg.get("pricing", {})
        emb_models = self._config.get("embeddings", {}).get("models", {})
        for _name, cfg in emb_models.items():
            mid = cfg.get("model_id", "")
            if mid:
                result[mid] = cfg.get("pricing", {})
        return result

    # -------------------------------------------------------------------
    # Task-category capability catalog (task_categories: in llm_config.yaml)
    # -------------------------------------------------------------------

    def get_models_for_category(self, category: str) -> List[str]:
        """Return ordered list of logical model names for a task category.

        Reads task_categories.<category>.preferred from llm_config.yaml and
        filters to models that exist in the models: registry (including any
        auto-discovered ones). Returns [] if category is unknown.

        Args:
            category: One of 'coding', 'reasoning', 'writing', 'vision',
                      'summarization', 'long_context', 'structured_output', 'agentic'.
        """
        cats = self._config.get("task_categories", {})
        preferred = cats.get(category, {}).get("preferred", [])
        known = set(self._config.get("models", {}).keys())
        return [m for m in preferred if m in known]

    # -------------------------------------------------------------------
    # CoT/CoD role routing — public, chain-aware, with fallback + RL
    # -------------------------------------------------------------------

    def invoke_for_role(
        self,
        role_key: str,
        function: str,
        request: "LLMRequest",
    ) -> "LLMResponse":
        """Invoke an LLM for a CoT/CoD role via the full fallback chain.

        Unlike _invoke_model_direct(), this method:
        - Checks availability cache per model before attempting
        - Applies RL reranking to the chain
        - Walks the entire fallback chain before giving up
        - Records outcomes for RL learning
        - Logs telemetry under the originating function name
        - Raises LLMUnavailableError (not returns None) on total failure

        Args:
            role_key: Routing chain key from llm_config.yaml routing: section,
                      e.g. 'cot_reasoner', 'cot_critic', 'cod_judge'.
            function: ICDEV™ function name, used for telemetry grouping.
            request:  LLMRequest to invoke.
        """
        self._enforce_ai_suspension(function)  # aia-act-01
        chain = self._get_chain_for_function(role_key)
        if not chain:
            raise LLMUnavailableError(
                f"No routing chain defined for role '{role_key}'. "
                f"Add '{role_key}:' under routing: in llm_config.yaml.",
                function=role_key,
                chain=[],
            )

        try:
            chain = self._get_rl_router().rank_models(role_key, chain)
        except Exception:
            pass  # RL ranking is best-effort

        # The same egress gate `invoke` runs (D-RDT-4/5, trust-mask-01). This
        # door had none: every Chain-of-Debate / -Thought / council role call
        # went to _provider_invoke with the caller's raw text, so the judgment
        # sections of an RFI draft (rfi_workbench._generate_draft, CoD) reached
        # the provider unredacted while the single-shot sections did not. Scope
        # and exclusions are keyed on the originating FUNCTION; the local-only
        # skip is judged on the ROLE chain, which is what actually egresses.
        _redaction_session = self._pre_invoke_redaction(function, request, chain_key=role_key)
        last_error: Optional[Exception] = None

        for _chain_index, model_name in enumerate(chain):
            model_cfg = self._get_model_config(model_name)
            if not model_cfg:
                continue
            if not self._check_model_available(model_name):
                continue
            provider_name = model_cfg.get("provider", "")
            provider = self._get_provider(provider_name)
            if provider is None:
                continue
            model_id = model_cfg.get("model_id", "")
            _span = self._genai_span(function, provider_name, model_id, request)
            try:
                _start = time.time()
                response = self._provider_invoke(provider, request, model_id, model_cfg, function=function)
                _latency = int((time.time() - _start) * 1000)
                self._end_genai_span(_span, response, model_id, _latency)
                _span = None
                try:
                    self._get_rl_router().record_outcome(role_key, model_name, success=True, latency_ms=_latency)
                except Exception:
                    pass
                try:
                    self._log_telemetry(
                        function, request, response, model_id, provider_name, _latency,
                        chain_ctx=self._chain_ctx(model_name, _chain_index, model_cfg),
                    )
                except Exception:
                    pass
                return self._post_invoke_deanonymize(response, _redaction_session)
            except Exception as exc:
                self._end_genai_span(_span, error=exc)
                logger.warning(
                    "invoke_for_role: %s via %s/%s failed for %s: %s — trying next",
                    role_key, provider_name, model_id, function, exc,
                )
                self._availability_cache[model_name] = False
                try:
                    self._get_rl_router().record_outcome(role_key, model_name, success=False)
                except Exception:
                    pass
                last_error = exc
                continue

        raise LLMUnavailableError(
            f"All models in role chain '{role_key}' failed for function '{function}'. "
            f"Last error: {last_error}",
            function=function,
            chain=chain,
        )

    def get_diverse_models(self, role_key: str, count: int) -> List[str]:
        """Return up to `count` distinct available models, maximizing provider diversity.

        Used by ChainOrchestrator to assign one unique model per CoD debater slot
        so debates involve genuinely different model perspectives.

        First pass: picks models from distinct provider families (ollama, anthropic,
        openai, google, etc.). Second pass: fills remaining slots with any remaining
        available model not already selected. Falls back gracefully when fewer models
        are available than requested.

        Args:
            role_key: Routing chain key (e.g. 'cod_debater_pool').
            count:    Number of distinct models to return (one per debater slot).

        Returns:
            List of logical model names, len <= count. Empty if chain is undefined.
        """
        chain = self._get_chain_for_function(role_key)
        if not chain:
            return []
        try:
            chain = self._get_rl_router().rank_models(role_key, chain)
        except Exception:
            pass

        selected: List[str] = []
        used_providers: set = set()

        # First pass: one model per provider family
        for model_name in chain:
            if len(selected) >= count:
                break
            model_cfg = self._get_model_config(model_name)
            if not model_cfg:
                continue
            if not self._check_model_available(model_name):
                continue
            provider = model_cfg.get("provider", "unknown")
            if provider not in used_providers:
                selected.append(model_name)
                used_providers.add(provider)

        # Second pass: fill remaining slots with any available model not yet chosen
        if len(selected) < count:
            for model_name in chain:
                if len(selected) >= count:
                    break
                if model_name not in selected:
                    model_cfg = self._get_model_config(model_name)
                    if model_cfg and self._check_model_available(model_name):
                        selected.append(model_name)

        return selected

    # -------------------------------------------------------------------
    # Ollama model auto-discovery (startup + periodic refresh)
    # -------------------------------------------------------------------

    def discover_ollama_models(self, force_refresh: bool = False) -> List[str]:
        """Query Ollama /api/tags and return model names not in models: registry.

        Probes each provider in settings.ollama_discovery.probe_providers.
        Results are cached for refresh_interval_seconds. Returns raw Ollama
        model names (e.g. 'phi4-mini:latest') so the caller can register them.

        This is read-only — it does NOT modify llm_config.yaml.

        Args:
            force_refresh: If True, bypass the process-level cache.

        Returns:
            List of raw model names found in Ollama but absent from models: registry.
        """
        disc_cfg = self._config.get("settings", {}).get("ollama_discovery", {})
        if not disc_cfg.get("enabled", True):
            return []

        now = time.time()
        refresh_interval = float(disc_cfg.get("refresh_interval_seconds", 3600))
        cached = getattr(self, "_ollama_discovery_cache", None)
        cached_time = getattr(self, "_ollama_discovery_cache_time", 0.0)
        if not force_refresh and cached is not None and (now - cached_time) < refresh_interval:
            return cached

        known_base_names: set = {
            cfg.get("model_id", "").lower().split(":")[0]
            for cfg in self._config.get("models", {}).values()
            if cfg.get("provider", "").startswith("ollama") or cfg.get("provider", "") == "ollama"
        }

        probe_providers = disc_cfg.get("probe_providers", ["ollama"])
        new_models: List[str] = []

        for pname in probe_providers:
            pcfg = self._config.get("providers", {}).get(pname, {})
            raw_url = pcfg.get("base_url", "http://localhost:11434")
            base_url = _expand_env(raw_url).rstrip("/")
            try:
                import urllib.request as _urllib_req
                import json as _json
                req = _urllib_req.Request(f"{base_url}/api/tags", method="GET")
                api_key_env = pcfg.get("api_key_env", "")
                if api_key_env:
                    ak = os.getenv(api_key_env, "")
                    if ak:
                        req.add_header("Authorization", f"Bearer {ak}")
                with _urllib_req.urlopen(req, timeout=5) as resp:
                    data = _json.loads(resp.read())
                for model in data.get("models", []):
                    raw_name = model.get("name", "").lower().strip()
                    base_name = raw_name.split(":")[0]
                    if base_name not in known_base_names and raw_name not in new_models:
                        new_models.append(raw_name)
            except Exception as exc:
                logger.debug("Ollama discovery probe failed for %s at %s: %s", pname, base_url, exc)

        setattr(self, "_ollama_discovery_cache", new_models)
        setattr(self, "_ollama_discovery_cache_time", now)

        if new_models:
            logger.info("Ollama discovery: %d new model(s) found: %s", len(new_models), new_models)
        return new_models

    def _register_discovered_models(self) -> None:
        """Register newly discovered Ollama models in the in-memory config.

        Called once at the end of _load_config(). Queries /api/tags, finds
        models not in the models: registry, and adds synthetic entries with
        default capabilities. In-memory only — does not write llm_config.yaml.
        """
        disc_cfg = self._config.get("settings", {}).get("ollama_discovery", {})
        if not disc_cfg.get("enabled", True):
            return

        default_caps = disc_cfg.get("default_capabilities", ["summarization", "writing"])
        try:
            new_names = self.discover_ollama_models(force_refresh=True)
        except Exception as exc:
            logger.debug("Ollama model registration skipped: %s", exc)
            return

        for raw_name in new_names:
            # Derive a safe logical name from the raw model name
            logical = raw_name.replace(":", "-").replace("/", "-").replace(".", "-")
            if logical in self._config.get("models", {}):
                continue
            self._config.setdefault("models", {})[logical] = {
                "provider": "ollama",
                "model_id": raw_name,
                "max_output_tokens": 4096,
                "supports_thinking": False,
                "supports_tools": False,
                "supports_structured_output": False,
                "_auto_discovered": True,
                "_default_capabilities": default_caps,
                "pricing": {"input_per_1k": 0.0, "output_per_1k": 0.0},
            }
            logger.info(
                "Auto-registered Ollama model: %s → logical '%s' (caps: %s)",
                raw_name, logical, default_caps,
            )

    def _resolve_templated_model_ids(self) -> None:
        """Expand ``${VAR:-default}`` in every model_id, once, at load.

        Nothing expanded these before, so ``model_id: "${OPENAI_MODEL:-gpt-4o}"``
        reached the provider as that literal string. An id that expands to EMPTY
        (``vllm-local`` with ``VLLM_MODEL`` unset) is flagged ``_model_id_unset``:
        the model is unavailable and every chain falls through it.
        """
        for cfg in (self._config.get("models", {}) or {}).values():
            raw = cfg.get("model_id") if isinstance(cfg, dict) else None
            if not isinstance(raw, str) or "${" not in raw:
                continue
            expanded = _expand_env(raw).strip()
            cfg["model_id"] = expanded
            if not expanded:
                cfg["_model_id_unset"] = True

    # -------------------------------------------------------------------
    # vLLM discovery (omx-vllm-02) -- /v1/models + a probed tool-call flag
    # -------------------------------------------------------------------
    def _register_discovered_vllm_models(self) -> None:
        """Register every model a vLLM server serves as ``<provider>:<served-name>``.

        ``context_window`` comes from the server's ``max_model_len`` and
        ``supports_tools`` from a cached one-shot tools probe -- never assumed.
        A static alias pointing at a served model (``vllm-local``) is enriched
        with the same two facts. In-memory only; an unreachable server is a
        debug line, never an error, because vLLM is optional.
        """
        disc_cfg = self._config.get("settings", {}).get("vllm_discovery", {}) or {}
        if not disc_cfg.get("enabled", False):
            return
        gate_env = disc_cfg.get("probe_only_if_env", "")
        if gate_env and not os.environ.get(gate_env, "").strip():
            return

        from tools.llm import vllm_discovery

        default_caps = list(disc_cfg.get("default_capabilities", ["summarization", "writing"]))
        timeout = float(disc_cfg.get("timeout_seconds", 3))
        max_age = float(disc_cfg.get("refresh_interval_seconds", 3600))
        models = self._config.setdefault("models", {})
        providers = self._config.get("providers", {}) or {}

        for pname in disc_cfg.get("probe_providers", ["vllm"]) or []:
            pcfg = providers.get(pname) or {}
            base_url = _expand_env(pcfg.get("base_url", "")).rstrip("/")
            if not base_url:
                continue
            api_key_env = pcfg.get("api_key_env", "")
            api_key = os.environ.get(api_key_env, "") if api_key_env else ""
            try:
                served = vllm_discovery.discover(
                    base_url, api_key, timeout=timeout,
                    probe_tools=bool(disc_cfg.get("probe_tools", True)), max_age=max_age,
                )
            except Exception as exc:  # noqa: BLE001 - optional provider
                logger.debug("vLLM discovery probe failed for %s at %s: %s", pname, base_url, exc)
                continue

            for m in served:
                supports_tools = m["tool_call"] == vllm_discovery.TOOL_SUPPORTED
                facts = {"supports_tools": supports_tools, "tool_call_probe": m["tool_call"]}
                if m["max_model_len"]:
                    facts["context_window"] = m["max_model_len"]
                logical = f"{pname}:{m['id']}"
                if logical not in models:
                    out_cap = min(4096, m["max_model_len"] or 4096)
                    models[logical] = {
                        "provider": pname,
                        "model_id": m["id"],
                        "max_output_tokens": out_cap,
                        "supports_thinking": False,
                        "supports_structured_output": False,
                        "_auto_discovered": True,
                        "_default_capabilities": default_caps + (["tool_use"] if supports_tools else []),
                        "pricing": {"input_per_1k": 0.0, "output_per_1k": 0.0},
                        **facts,
                    }
                    logger.info("Auto-registered vLLM model: %s (context=%s, tools=%s)",
                                logical, m["max_model_len"], m["tool_call"])
                # A static alias pointing at this served model (vllm-local) takes
                # the served facts too -- its YAML values are placeholders.
                for cfg in models.values():
                    if (isinstance(cfg, dict) and not cfg.get("_auto_discovered")
                            and cfg.get("provider") == pname and cfg.get("model_id") == m["id"]):
                        cfg.update(facts)
                        if m["max_model_len"]:
                            cfg["max_output_tokens"] = min(int(cfg.get("max_output_tokens", 4096)),
                                                           m["max_model_len"])

    def _apply_profile_defaults(self) -> None:
        """Adjust the default routing chain from active core profile.

        If ``ICDEV_LLM_DEFAULT_MODEL`` (or the active profile's default_model)
        matches a configured model, prepend it to the default chain so the
        profile's preferred model is tried first. If only a provider is given,
        find the first model for that provider and prepend it.

        This is intentionally limited to the default chain; function-specific
        routes keep their explicit ordering unless no env var overrides them.
        """
        routing = self._config.setdefault("routing", {})
        default_route = routing.setdefault("default", {})
        chain: List[str] = list(default_route.get("chain", []))

        preferred_model = profile_default("ICDEV_LLM_DEFAULT_MODEL", "")
        models = self._config.get("models", {})

        if preferred_model and preferred_model in models:
            target = preferred_model
        else:
            preferred_provider = profile_default("ICDEV_LLM_PROVIDER", "")
            if preferred_provider:
                target = next(
                    (name for name, cfg in models.items() if cfg.get("provider") == preferred_provider),
                    "",
                )
            else:
                target = ""

        if not target or target not in models:
            return

        if chain:
            if target in chain:
                chain.remove(target)
            chain.insert(0, target)
        else:
            chain = [target]
        default_route["chain"] = chain
        logger.info("Core profile promoted '%s' to first model in default chain", target)


# ---------------------------------------------------------------------------
# Name -> declared prefix-cache capability (cch-prov-03)
# ---------------------------------------------------------------------------
def prefix_cache_capability_for_provider(provider_name: str) -> PrefixCacheCapability:
    """Resolve a provider NAME to the capability that provider DECLARES.

    Analytics surfaces (the cache-savings card) hold provider *strings* from the
    database, while :func:`resolve_prefix_cache_capability` needs an *instance* —
    because the answer is instance-dependent. ``ollama`` and ``ollama_cloud`` are
    the same class pointed at different base_urls and give opposite answers: one
    is ``local`` (latency only, nothing to bill), the other is a billed endpoint.
    So this goes through the router's own construction rather than a second
    hand-maintained name->capability table that would drift from the adapters.

    Construction only — no network call, no credential check, and no invocation.
    Fails SAFE: an unknown name, a missing SDK, or any construction error yields
    UNDECLARED (reported as ``none``, ``verified=False``), never an exception on
    a page render, and never a guess.

    The CLI bridge is held OFF for this construction. Left to auto-detect it runs
    ``is_airgap()``, which TCP-probes nine local-LLM endpoints and the cloud APIs
    -- measured 10.2s of socket connects on the first call in a process, which put
    the first ``GET /cache-savings`` past the E2E suite's 10s request timeout. The
    bridge only rewrites ``routing`` chains and ``_get_provider`` reads only
    ``providers``, so the answer is the same either way.
    """
    from tools.llm.cli_bridge.activate import cli_bridge_override, reset_cli_bridge_override

    token = cli_bridge_override(False)
    try:
        provider = LLMRouter()._get_provider(provider_name)
    except Exception as exc:  # noqa: BLE001 - a dashboard must not 500 on this
        logger.debug("prefix-cache capability lookup failed for %r: %s", provider_name, exc)
        return UNDECLARED_PREFIX_CACHE
    finally:
        reset_cli_bridge_override(token)
    if provider is None:
        return UNDECLARED_PREFIX_CACHE
    return resolve_prefix_cache_capability(provider)
