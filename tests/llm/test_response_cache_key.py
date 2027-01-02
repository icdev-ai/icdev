# CUI // SP-CTI
"""tokopt-llm-02: the response cache must not answer a different question."""

from tools.llm.provider import LLMRequest, LLMResponse
from tools.llm.response_cache import canonical_key
from tools.llm.router import LLMRouter


def _req(**kw):
    kw.setdefault("messages", [{"role": "user", "content": "hello"}])
    return LLMRequest(**kw)


def _key(**kw):
    return canonical_key("fn", "model", _req(**kw))


def test_message_order_changes_the_key():
    a = {"role": "user", "content": "a"}
    b = {"role": "user", "content": "b"}
    assert _key(messages=[a, b]) != _key(messages=[b, a])


def test_caller_scope_and_effort_change_the_key():
    base = _key()
    assert _key(tenant_id="t2") != base
    assert _key(project_id="p2") != base
    assert _key(classification="SECRET") != base
    assert _key(effort="max") != base
    assert _key() == base


class _Cache:
    def __init__(self):
        self.rows = {}

    def get(self, key):
        return self.rows.get(key)

    def set(self, key, response, **kwargs):
        self.rows[key] = response


def _router(monkeypatch):
    router = LLMRouter.__new__(LLMRouter)
    router._config = {"response_cache": {"enabled": True}}
    cache = _Cache()
    monkeypatch.setattr(router, "_get_response_cache", lambda: cache)
    monkeypatch.setattr(router, "_get_chain_for_function", lambda f: ["primary"])
    monkeypatch.setattr(router, "_get_model_config", lambda m: {"model_id": "primary-id"})
    return router


def test_a_fallback_served_response_is_found_again(monkeypatch):
    router = _router(monkeypatch)
    router._cache_store("fn", _req(), LLMResponse(content="x"), "fallback-id")
    hit = router._cache_lookup("fn", _req(), router._cache_model_id("fn", "?"))
    assert hit is not None and hit.content == "x"


def test_a_budget_downgraded_response_is_not_stored(monkeypatch):
    router = _router(monkeypatch)
    request = _req()
    request._cache_skip = True
    router._cache_store("fn", request, LLMResponse(content="cheap"), "cheap-id")
    assert router._get_response_cache().rows == {}
