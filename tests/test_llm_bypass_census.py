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


# --- rpx-egr-06: requests-style calls are pinned the same way -----------------


def test_a_requests_style_call_is_pinned_and_icdevs_own_prefixes_are_not_sites():
    src = (
        'r = _http_request(\n'
        '    "POST",\n'
        '    "http://localhost:11434/api/chat",\n'
        '    **direct_llm_request_kwargs(),\n'
        '    json={},\n'
        ')\n'
        'chat_api = Blueprint("chat_api", __name__, url_prefix="/api/chat")\n'
        'c.post(f"{P}/api/chat",  # not-llm-egress: the blueprint\'s own route\n'
        '       json={})\n'
        'requests.post("http://localhost:11434/api/generate", json={})\n'
    )
    assert census.scan_file("tools/x.py", src) == ["tools/x.py::ollama_http#1"]


def test_a_not_llm_marker_needs_a_reason():
    src = 'c.post(f"{P}/api/chat",  # not-llm-egress:\n       json={})\n'
    assert census.scan_file("tools/x.py", src) == ["tools/x.py::ollama_http#1"]


def test_request_kwargs_pin_the_proxy_and_refuse_when_required(monkeypatch, _clean_proxy_env):
    assert proxy_resolver.direct_llm_request_kwargs() == {}
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    assert proxy_resolver.direct_llm_request_kwargs() == {
        "proxies": {"http": "http://127.0.0.1:3128", "https": "http://127.0.0.1:3128"}}
    monkeypatch.delenv("ICDEV_LLM_PROXY")
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    with pytest.raises(proxy_resolver.EgressRefused):
        proxy_resolver.direct_llm_request_kwargs()


def test_a_converted_site_sends_through_the_proxy_or_not_at_all(monkeypatch, _clean_proxy_env):
    """llm_judge called Ollama directly; it now leaves through the egress proxy (rpx-egr-06)."""
    import tools.http.client as http_client
    from tools.writing import llm_judge

    sent = []

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": "ok"}}

    def fake_request(method, url, **kwargs):
        sent.append(kwargs.get("proxies"))
        return _Resp()

    monkeypatch.setattr(http_client, "request", fake_request)
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    assert llm_judge._invoke_prometheus("p")["content"] == "ok"
    assert sent == [{"http": "http://127.0.0.1:3128", "https": "http://127.0.0.1:3128"}]

    monkeypatch.delenv("ICDEV_LLM_PROXY")
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    out = llm_judge._invoke_prometheus("p")
    assert "error" in out and len(sent) == 1  # refused before anything was sent direct


#: The modules batch 1 pinned (rpx-egr-06), by full import name.
CONVERTED = (
    "tools.ai_game_engine.agent", "tools.gameday.scenario_enhancer", "tools.iqe.nl_to_iqe",
    "tools.network.nl_query", "tools.network.routes.ai", "tools.network.routes.analysis",
    "tools.network.routes.topology", "tools.rag.pdf_provider", "tools.rag.reranker_provider",
    "tools.redaction.ner_recognizer", "tools.writing.llm_judge", "tools.document_intelligence.e2e_full",
    # batch 2 (rpx-egr-07): urllib and URL-variable sites
    "tools.airgap.pdf_fallback", "tools.document_intelligence.extractors",
    "tools.marketplace.search_engine", "tools.pulse.engine.researcher",
    # batch 3 (rpx-egr-08): SDK clients; cam_refactor_engine's clients are generated-code templates
    "tools.agent.bedrock_client", "tools.saas.bedrock.bedrock_proxy", "tools.finetune.azure_provider",
    "tools.finetune.openai_provider", "tools.viz.asset_generator", "tools.migration_canvas.cam_refactor_engine",
    # rpx-egr-09: the probes that find or list models (/api/tags, /v1/models)
    "tools.airgap.health_check", "tools.airgap.ste_validator", "tools.document_intelligence.output_generators",
    "tools.genesis.launcher", "tools.genesis.launch", "tools.scout.preflight", "tools.strategos.tier_resolver",
    "tools.studio.sim.aadc_topology", "tools.testing.platform_check",
)


@pytest.mark.parametrize("module", CONVERTED)
def test_a_converted_module_imports_and_holds_no_unpinned_llm_call(module):
    import importlib
    from pathlib import Path

    mod = importlib.import_module(module)
    path = Path(mod.__file__)
    rel = f"tools/{path.relative_to(census.ROOT / 'tools').as_posix()}"
    assert census.scan_file(rel, path.read_text(encoding="utf-8")) == []


# --- rpx-egr-07: a URL held in a variable is followed to the call that sends it ---


_FLOW = (
    "def vision(base):\n"
    "    if ollama:\n"
    "        url = f\"{base}/api/chat\"\n"
    "        payload = {\"url\": image}\n"   # a dict key that spells the variable is not a use
    "    req = urllib.request.Request(\n"
    "        url,\n"
    "        data=payload,\n"
    "    )\n"
    "    return {SEND}(req, timeout=120)\n"
)


def test_a_url_variable_that_reaches_a_pinned_call_is_not_a_site():
    assert census.scan_file("tools/x.py", _FLOW.replace("{SEND}", "direct_llm_urlopen")) == []


def test_a_url_variable_sent_by_an_unpinned_call_is_still_a_site():
    src = _FLOW.replace("{SEND}", "urllib.request.urlopen")
    assert census.scan_file("tools/x.py", src) == ["tools/x.py::ollama_http#1"]


def test_a_pinned_call_in_another_function_does_not_vouch_for_the_url():
    src = (
        "def a(base):\n"
        "    url = f\"{base}/api/chat\"\n"
        "    return urllib.request.urlopen(url)\n"
        "def b(url):\n"
        "    return direct_llm_urlopen(url, 3)\n"
    )
    assert census.scan_file("tools/x.py", src) == ["tools/x.py::ollama_http#1"]


def test_urlopen_through_the_proxy(monkeypatch, _clean_proxy_env):
    seen = []
    monkeypatch.setattr(proxy_resolver, "urlopen", lambda req, timeout, proxy: seen.append((req, timeout, proxy)))
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    proxy_resolver.direct_llm_urlopen("http://localhost:11434/api/tags", 3)
    assert seen == [("http://localhost:11434/api/tags", 3, "http://127.0.0.1:3128")]


def test_a_refused_probe_reads_as_unavailable_not_a_crash(monkeypatch, _clean_proxy_env):
    """pulse's Ollama probe caught only network errors; a refusal must not escape it."""
    from tools.pulse.engine import researcher

    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    monkeypatch.setattr(researcher, "_http_request", lambda *a, **k: pytest.fail("sent direct"))
    assert researcher._ollama_available() is False


# --- rpx-egr-08: SDK clients, multi-line boto3 clients, generated-code templates ---


def test_a_multi_line_bedrock_client_is_a_site_until_pinned():
    src = 'c = boto3.client(\n    "bedrock-runtime",\n    region_name=r,\n)\n'
    assert census.scan_file("tools/x.py", src) == ["tools/x.py::bedrock_client#1"]
    pinned = src.replace("    region_name=r,\n", "    region_name=r,\n    **direct_llm_boto_kwargs(),\n")
    assert census.scan_file("tools/x.py", pinned) == []


def test_code_inside_a_triple_quoted_template_is_text_not_a_call():
    src = (
        '_tpl = """\\\n'
        'BEDROCK = boto3.client("bedrock-runtime", region_name="us-east-1")\n'
        'requests.post("http://localhost:11434/api/chat", json={})\n'
        '"""\n'
        'requests.post("http://localhost:11434/api/generate", json={})\n'
    )
    assert census.scan_file("tools/x.py", src) == ["tools/x.py::ollama_http#1"]


@pytest.fixture()
def _fake_botocore(monkeypatch):
    import sys
    import types

    class Config:
        def __init__(self, **kw):
            self.kw = kw

    mod = types.ModuleType("botocore.config")
    mod.Config = Config
    monkeypatch.setitem(sys.modules, "botocore", types.ModuleType("botocore"))
    monkeypatch.setitem(sys.modules, "botocore.config", mod)


def test_boto_kwargs_pin_the_proxy_and_refuse_when_required(monkeypatch, _clean_proxy_env, _fake_botocore):
    assert proxy_resolver.direct_llm_boto_kwargs() == {}
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    cfg = proxy_resolver.direct_llm_boto_kwargs()["config"]
    assert cfg.kw == {"proxies": {"http": "http://127.0.0.1:3128", "https": "http://127.0.0.1:3128"}}
    monkeypatch.delenv("ICDEV_LLM_PROXY")
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    with pytest.raises(proxy_resolver.EgressRefused):
        proxy_resolver.direct_llm_boto_kwargs()


def test_the_saas_bedrock_proxy_builds_its_client_through_the_proxy(monkeypatch, _clean_proxy_env, _fake_botocore):
    """All three of its client builders went direct; the shared one stands for them here."""
    import types

    from tools.saas.bedrock import bedrock_proxy

    built = []
    monkeypatch.setattr(bedrock_proxy, "boto3", types.SimpleNamespace(
        client=lambda service, **kw: built.append((service, kw)) or "client"), raising=False)
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    assert bedrock_proxy._build_shared_client("us-gov-west-1") == "client"
    service, kw = built[0]
    assert service == "bedrock-runtime" and kw["region_name"] == "us-gov-west-1"
    assert kw["config"].kw["proxies"]["https"] == "http://127.0.0.1:3128"


def test_the_finetune_client_is_refused_rather_than_sent_direct(monkeypatch, _clean_proxy_env):
    import sys
    import types

    from tools.finetune import openai_provider

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(
        OpenAI=lambda **kw: pytest.fail("a direct client was built")))
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    prov = openai_provider.OpenAIFineTuneProvider.__new__(openai_provider.OpenAIFineTuneProvider)
    prov.__dict__.update(_client=None, _api_key="k", _organization="", _base_url="")
    with pytest.raises(proxy_resolver.EgressRefused):
        prov._get_client()


# --- rpx-egr-09: the probes that find an LLM's models are LLM egress too ---------


def test_model_probes_are_sites_until_pinned():
    src = (
        'urllib.request.urlopen(f"{base}/api/tags", timeout=3)\n'
        'requests.get(f"{base}/v1/models", timeout=3)\n'
        'direct_llm_urlopen(f"{base}/api/tags", 3)\n'           # the helper called WITH the URL
        'request("GET", f"{b}/api/tags", **direct_llm_request_kwargs())\n'
    )
    assert census.scan_file("tools/x.py", src) == ["tools/x.py::ollama_probe#1", "tools/x.py::openai_probe#1"]


def test_a_request_object_built_on_an_assignment_line_follows_to_its_send():
    pinned = 'req = urllib.request.Request("http://localhost:11434/api/tags", method="GET")\n' \
             'with direct_llm_urlopen(req, 3):\n    pass\n'
    assert census.scan_file("tools/x.py", pinned) == []
    direct = pinned.replace("direct_llm_urlopen(req, 3)", "urllib.request.urlopen(req, timeout=3)")
    assert census.scan_file("tools/x.py", direct) == ["tools/x.py::ollama_probe#1"]


def test_a_url_on_its_own_line_inside_a_multi_line_call_is_judged_by_that_call():
    src = (
        "req = urllib.request.Request(\n"
        '    f"{base}/v1/models",\n'
        "    headers={},\n"
        ")\n"
        "resp = direct_llm_urlopen(req, 3)\n"
    )
    assert census.scan_file("tools/x.py", src) == []


def test_the_supervisors_ollama_wait_goes_through_the_proxy(monkeypatch, _clean_proxy_env):
    """tools/genesis/launcher.py waits for Ollama at boot; that probe leaves through the egress proxy."""
    from tools.genesis import launcher

    seen = []

    class _Ctx:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(proxy_resolver, "urlopen", lambda req, timeout, proxy: seen.append(proxy) or _Ctx())
    monkeypatch.setenv("ICDEV_LLM_PROXY", "http://127.0.0.1:3128")
    assert launcher._check_ollama(1.0) is True and seen == ["http://127.0.0.1:3128"]
    monkeypatch.delenv("ICDEV_LLM_PROXY")
    monkeypatch.setenv("ICDEV_LLM_EGRESS_REQUIRE_PROXY", "1")
    assert launcher._check_ollama(1.0) is False and len(seen) == 1  # refused, reported unreachable
