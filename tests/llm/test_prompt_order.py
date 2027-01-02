# CUI // SP-CTI
"""tokopt-llm-03: prompt caching is a prefix match, so stable text goes first."""

from unittest.mock import MagicMock, patch

from tools.dashboard.chat_manager import _stable_first
from tools.llm.anthropic_provider import mark_last_user_block
from tools.llm.provider import LLMRequest
from tools.llm.router import LLMRouter

MARKER = "<!-- cache_breakpoint -->"
STATIC = "You are a compliance assistant."


def _augment(query: str, chunk_text: str) -> str:
    router = LLMRouter.__new__(LLMRouter)
    router._config = {"rag": {"enabled": True, "injection": {"enabled": True}}}
    chunk = MagicMock(content=chunk_text, source_type="nist", source_id="ac-3",
                      final_score=0.9)
    retriever = MagicMock()
    retriever.search.return_value = [chunk]
    request = LLMRequest(messages=[{"role": "user", "content": query}],
                         system_prompt=STATIC, cache_prefix=True)
    with patch("tools.rag.retriever.RAGRetriever", return_value=retriever):
        return router._rag_augment(request, "code_generation").system_prompt


def test_static_text_is_an_identical_cached_prefix_across_queries():
    first = _augment("What is AC-3?", "alpha chunk").split(MARKER)
    second = _augment("What is AU-2?", "beta chunk").split(MARKER)
    assert first[0] == second[0]
    assert first[0].startswith(STATIC)
    assert "alpha chunk" in first[1] and "beta chunk" in second[1]


def test_chat_puts_the_session_prompt_before_live_state():
    assert _stable_first(STATIC, "state: 3 open", "correction").startswith(STATIC)
    assert _stable_first("", "state", "") == "state"


def test_tool_results_get_the_breakpoint_without_touching_the_caller():
    block = {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}
    messages = [{"role": "user", "content": [block]}]
    marked = mark_last_user_block(messages)
    assert marked[0]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in block
