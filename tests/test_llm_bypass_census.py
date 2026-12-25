# CUI // SP-CTI
"""Every LLM call goes through the egress proxy -- and the set that does not can only shrink (rpx-egr-05)."""
from __future__ import annotations

import pytest

from tools.ci import llm_bypass_census as census
from tools.llm import proxy_resolver


def test_the_live_tree_has_no_unregistered_bypass():
    sites, known = census.scan(), census.registered()
    new = sorted(set(sites) - known)
    assert not new, f"new direct LLM client(s) around the egress proxy: {new}"


def test_a_new_direct_client_is_a_site_and_a_pinned_one_is_not():
    src = (
        "import openai\n"
        "a = openai.OpenAI(api_key=k)\n"
        "b = openai.OpenAI(api_key=k, **direct_llm_client_kwargs())\n"
        "c = openai.OpenAI(\n    api_key=k,\n    **direct_llm_client_kwargs(),\n)\n"
        "requests.post(f'{base}/api/chat', json=p)\n"
    )
    assert census.scan_file("tools/x.py", src) == ["tools/x.py::openai_client#1", "tools/x.py::ollama_http#1"]


def test_icdevs_own_routes_are_not_llm_egress():
    src = (
        '@bp.route("/api/chat", methods=["POST"])\n'
        '_http("POST", f"/api/chat/{cid}/send", {})\n'
        '"""POST /document-intelligence/api/generate/faq"""\n'
        "# requests.post('http://localhost:11434/api/generate')\n"
    )
    assert census.scan_file("tools/x.py", src) == []


@pytest.fixture()
def _clean_proxy_env(monkeypatch):
    for var in ("ICDEV_LLM_PROXY", "ICDEV_LLM_PROXY_CMD", "ICDEV_LLM_EGRESS_REQUIRE_PROXY"):
        monkeypatch.delenv(var, raising=False)
    proxy_resolver._reset_for_tests()
    yield
    proxy_resolver._reset_for_tests()


def test_a_direct_client_is_pinned_to_the_proxy(monkeypatch, _clean_proxy_env):
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setattr(proxy_resolver, "httpx_client", lambda p: f"pinned:{p}")
    assert proxy_resolver.direct_llm_client_kwargs() == {"http_client": "pinned:http://127.0.0.1:3128"}


def test_without_a_proxy_nothing_changes(_clean_proxy_env):
    assert proxy_resolver.direct_llm_client_kwargs() == {}


def test_required_and_absent_refuses_the_direct_client(monkeypatch, _clean_proxy_env):
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    with pytest.raises(proxy_resolver.EgressRefused):
        proxy_resolver.direct_llm_client_kwargs()


def test_the_memory_fallback_never_becomes_the_direct_path(monkeypatch, _clean_proxy_env):
    """The router refused (no proxy, egress required): the OpenAI fallback must refuse too."""
    import tools.llm
    from tools.memory import embed_memory

    def router_refuses():
        raise proxy_resolver.EgressRefused("no proxy")

    monkeypatch.setattr(tools.llm, "get_embedding_provider", router_refuses)
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    assert embed_memory.get_embedding_client() == (None, None)


@pytest.fixture()
def router_refuses_and_proxy_required(monkeypatch, _clean_proxy_env):
    """No proxy, egress required: the router refuses, and an OpenAI client must never be built."""
    import openai

    import tools.llm

    def refuse():
        raise proxy_resolver.EgressRefused("no proxy")

    built = []  # recorded, not raised: some callers swallow every exception

    def never(*a, **k):
        built.append(k)
        raise RuntimeError("a direct OpenAI client was built around the egress proxy")

    monkeypatch.setattr(tools.llm, "get_embedding_provider", refuse)
    monkeypatch.setattr(openai, "OpenAI", never)
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    return built


def test_semantic_search_fallback_refuses(router_refuses_and_proxy_required):
    import tools.memory.semantic_search as semantic_search

    assert semantic_search.get_openai_client() is None
    assert router_refuses_and_proxy_required == []


def test_hybrid_search_fallback_refuses(router_refuses_and_proxy_required, monkeypatch):
    import tools.memory.hybrid_search as hybrid_search

    assert hybrid_search.semantic_search("query", []) is None
    assert router_refuses_and_proxy_required == []


def test_maintenance_cron_fallback_refuses(router_refuses_and_proxy_required, monkeypatch):
    import tools.memory.maintenance_cron as maintenance_cron

    class _Cur:
        def execute(self, *a):
            pass

        def fetchall(self):
            return [("m-1", "remember this")]

    class _Conn:
        def cursor(self):
            return _Cur()

        def close(self):
            pass

    monkeypatch.setattr(maintenance_cron, "get_connection", lambda *a, **k: _Conn())
    out = maintenance_cron.embed_unembedded(limit=1)
    assert out.get("status") == "no_provider"
    assert router_refuses_and_proxy_required == []


def test_the_census_is_ratcheted_by_census_growth():
    import tools.ci.census_growth as census_growth

    assert any(c.path == census.CENSUS for c in census_growth.CENSUSES)
