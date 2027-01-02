# CUI // SP-CTI
"""Chat compared a rank-fusion score (about 0.03) with 0.3, so it got nothing."""

from unittest.mock import patch

from tools.dashboard.chat_manager import _rag_retrieve
from tools.rag.vector_store_provider import SearchResult


def test_chat_keeps_relevant_chunks_and_drops_irrelevant_ones():
    results = [
        SearchResult(content="relevant", score=0.72, final_score=0.032),
        SearchResult(content="banana", score=0.41, final_score=0.030),
    ]
    with patch("tools.rag.retriever.RAGRetriever") as retriever:
        retriever.return_value.search.return_value = results
        assert [r["content"] for r in _rag_retrieve("q")] == ["relevant"]
