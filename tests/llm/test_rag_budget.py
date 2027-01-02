# CUI // SP-CTI
"""tokopt-llm-05: inject whole, relevant passages from the caller's own scope."""

from unittest.mock import patch

from tools.llm.provider import LLMRequest
from tools.llm.router import LLMRouter
from tools.rag.pg_vector_store import scope_condition
from tools.rag.vector_store_provider import SearchResult


def _run(results, max_chars=100):
    router = LLMRouter.__new__(LLMRouter)
    router._config = {"rag": {"enabled": True, "injection": {
        "enabled": True, "max_injection_chars": max_chars, "citation_enabled": False}}}
    seen = {}

    class _Retriever:
        def __init__(self, tenant_id=""):
            seen["tenant"] = tenant_id

        def search(self, query, top_k=None, project_id=""):
            seen["project"] = project_id
            return results

    request = LLMRequest(messages=[{"role": "user", "content": "q"}],
                         tenant_id="t1", project_id="p1")
    with patch("tools.rag.retriever.RAGRetriever", _Retriever):
        return router._rag_augment(request, "code_generation").system_prompt, seen


def _hit(text, score=0.9):
    return SearchResult(content=text, score=score, final_score=0.03, source_type="kb")


def test_search_is_scoped_to_the_caller():
    _, seen = _run([_hit("alpha")])
    assert seen == {"tenant": "t1", "project": "p1"}


def test_irrelevant_chunks_are_not_injected():
    assert _run([_hit("banana", score=0.41)])[0] == ""


def test_a_passage_that_does_not_fit_is_left_out_whole():
    prompt, _ = _run([_hit("a" * 60), _hit("b" * 60), _hit("c" * 30)])
    assert "a" * 60 in prompt and "c" * 30 in prompt
    assert "bb" not in prompt


def test_one_oversized_passage_is_trimmed_rather_than_dropped():
    prompt, _ = _run([_hit("z" * 500)])
    assert "z" * 100 in prompt and "z" * 101 not in prompt


def test_scope_filter_keeps_shared_chunks():
    sql = scope_condition("project_id")
    assert "project_id = %s" in sql and "project_id = ''" in sql
