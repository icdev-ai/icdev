# CUI // SP-CTI
"""LLM egress goes through the proxy, ONLY LLM egress does, and it can fail closed.

rpx-egr-01: ``proxy_resolver.apply_llm_proxy`` pushed the proxy into
``os.environ``, so every HTTP call the process made followed it. With internal
LLMs required to use the proxy (no ``NO_PROXY``), that dragged ICDEV's own
localhost traffic into it too. Now the router hands the proxy to each provider,
which pins its own client to it; the environment is untouched.

rpx-egr-02: with ``ICDEV_LLM_EGRESS_REQUIRE_PROXY`` a call that cannot go through
the proxy is refused, never sent direct.
"""
from __future__ import annotations

import os

import pytest

from tools.llm import embedding_provider, ollama_provider, openai_provider, proxy_resolver, rate_gate
import tools.llm.cli_bridge.subprocess_backend as subprocess_backend
from tools.llm.provider import LLMProvider
from tools.llm.proxy_resolver import EgressRefused
from tools.llm.router import EgressProxyRequired, ForceLocalViolation, LLMRouter

PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy",
              "NO_PROXY", "no_proxy")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for var in PROXY_VARS + ("ICDEV_LLM_PROXY", "ICDEV_LLM_PROXY_CMD", "ICDEV_LLM_PROXY_SCOPE",
                             "ICDEV_LLM_EGRESS_REQUIRE_PROXY", "ICDEV_LLM_RATE_LIMIT"):
        monkeypatch.delenv(var, raising=False)
    proxy_resolver._reset_for_tests()
    rate_gate._reset_for_tests()
    yield
    proxy_resolver._reset_for_tests()


class _Stub:
    _apply_network_guard = LLMRouter._apply_network_guard
    _enforce_routing_policy = LLMRouter._enforce_routing_policy
    _provider_invoke = LLMRouter._provider_invoke

    def __init__(self, config):
        self._config = config


class _Capable(LLMProvider):
    supports_explicit_proxy = True
    provider_name = "capable"

    def __init__(self):
        self._client = object()
        self.calls = 0

    def invoke(self, request, model_id, model_config):
        self.calls += 1
        return "resp"

    def check_availability(self, model_id):
        return True


class _Incapable(_Capable):
    supports_explicit_proxy = False


def _invoke(provider, config=None):
    stub = _Stub(config or {"rate_limit": {"enabled": False}, "proxy": {}})
    return LLMRouter._provider_invoke(stub, provider, {}, "m", {})


def test_the_proxy_reaches_the_provider_and_not_the_environment(monkeypatch):
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    prov = _Capable()
    assert _invoke(prov) == "resp"
    assert prov._llm_proxy == "http://127.0.0.1:3128"
    assert prov._client is None  # rebuilt against the proxy
    assert not any(os.environ.get(v) for v in PROXY_VARS)


def test_a_rotated_proxy_rebuilds_the_client_with_no_restart(monkeypatch):
    prov = _Capable()
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    _invoke(prov)
    prov._client = object()
    _invoke(prov)
    assert prov._client is not None  # unchanged proxy -> client kept
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3177")
    _invoke(prov)
    assert prov._llm_proxy == "http://127.0.0.1:3177" and prov._client is None


def test_required_with_no_proxy_refuses_before_anything_leaves(monkeypatch):
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    prov = _Capable()
    with pytest.raises(EgressProxyRequired) as exc:
        _invoke(prov)
    assert isinstance(exc.value, ForceLocalViolation)  # the chain walks on, like any policy refusal
    assert prov.calls == 0


def test_required_refuses_a_provider_that_cannot_be_pinned(monkeypatch):
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "true")
    prov = _Incapable()
    with pytest.raises(EgressProxyRequired):
        _invoke(prov)
    assert prov.calls == 0 and not os.environ.get("HTTPS_PROXY")


def test_required_refuses_process_scope(monkeypatch):
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    config = {"rate_limit": {"enabled": False}, "proxy": {"require": True, "scope": "process"}}
    with pytest.raises(EgressProxyRequired):
        _invoke(_Capable(), config)


def test_without_require_an_incapable_provider_keeps_the_legacy_env_proxy(monkeypatch):
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    prov = _Incapable()
    _invoke(prov)
    assert os.environ["HTTPS_PROXY"] == "http://127.0.0.1:3128" and prov.calls == 1


def test_the_openai_client_is_built_on_the_proxy(monkeypatch):
    seen = []
    monkeypatch.setattr(openai_provider, "httpx_client", lambda p: seen.append(p) or "pinned-client")

    class _SDK:
        @staticmethod
        def OpenAI(**kwargs):
            return kwargs

    monkeypatch.setattr(openai_provider, "openai_sdk", _SDK)
    monkeypatch.setattr(openai_provider, "HAS_OPENAI", True)
    prov = openai_provider.OpenAICompatibleProvider(base_url="http://127.0.0.1:11434/v1")
    prov.set_proxy("http://127.0.0.1:3128")
    assert prov._get_client()["http_client"] == "pinned-client" and seen == ["http://127.0.0.1:3128"]


def test_ollama_requests_carry_the_proxy(monkeypatch):
    seen = {}

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"models": [{"name": "qwen2.5:7b"}]}

    def _fake(method, url, **kwargs):
        seen.update(kwargs)
        return _Resp()

    monkeypatch.setattr(ollama_provider, "_http_request", _fake)
    prov = ollama_provider.OllamaProvider(base_url="http://127.0.0.1:11434")
    prov.set_proxy("http://127.0.0.1:3128")
    assert prov.check_availability("qwen2.5:7b")
    assert seen["proxies"] == {"http": "http://127.0.0.1:3128", "https": "http://127.0.0.1:3128"}


def test_ollama_embeddings_follow_the_proxy_per_call(monkeypatch):
    seen = []

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"embeddings": [[0.1, 0.2]]}'

    monkeypatch.setattr(embedding_provider, "proxied_urlopen", lambda req, t, p: seen.append(p) or _Resp())
    emb = embedding_provider.OllamaEmbeddingProvider(base_url="http://127.0.0.1:11434")
    emb._proxy_config = {"proxy": {}}
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    assert emb.embed("x") == [0.1, 0.2]
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3177")
    emb.embed("x")
    assert seen == ["http://127.0.0.1:3128", "http://127.0.0.1:3177"]
    assert not os.environ.get("HTTPS_PROXY")


def test_required_embeddings_refuse_with_no_proxy(monkeypatch):
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    monkeypatch.setattr(embedding_provider, "proxied_urlopen", lambda *a: pytest.fail("egressed"))
    emb = embedding_provider.OllamaEmbeddingProvider(base_url="http://127.0.0.1:11434")
    emb._proxy_config = {"proxy": {}}
    with pytest.raises(EgressRefused):
        emb.embed("x")


def test_the_claude_child_gets_the_proxy_and_loses_no_proxy(monkeypatch):
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    env = subprocess_backend._child_env()
    assert env["HTTPS_PROXY"] == env["HTTP_PROXY"] == "http://127.0.0.1:3128"
    assert "NO_PROXY" not in env
    assert os.environ["NO_PROXY"] == "localhost,127.0.0.1" and not os.environ.get("HTTPS_PROXY")
