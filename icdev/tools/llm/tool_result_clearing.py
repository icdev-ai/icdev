#!/usr/bin/env python3
"""Stop resending old tool results on every turn of a tool loop (tokopt-llm-07).

The caller keeps its full transcript; :meth:`ToolResultClearer.view` returns the
copy to SEND, with old ``tool_result`` bodies replaced by a short stub. Clearing
changes the prompt prefix and so costs a cache rewrite, which is why it happens
in batches: only past ``trigger_tokens``, only when at least ``min_clear_tokens``
would go, and a result once cleared stays cleared.
"""

from __future__ import annotations

import json
from typing import Any

#: Bodies at or under this many characters are not worth a stub.
_MIN_RESULT_CHARS = 500


def _tokens(value: Any) -> int:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return len(text) // 4


def _is_result(block: Any) -> bool:
    return isinstance(block, dict) and block.get("type") == "tool_result" and bool(block.get("tool_use_id"))


class ToolResultClearer:
    """One per loop run. ``trigger_tokens`` of 0 disables clearing."""

    def __init__(self, trigger_tokens: int = 32000, keep: int = 5, min_clear_tokens: int = 8000):
        self.trigger_tokens = trigger_tokens
        self.keep = keep
        self.min_clear_tokens = min_clear_tokens
        self.cleared: set[str] = set()

    def _apply(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not self.cleared:
            return messages
        out = []
        for msg in messages:
            content = msg.get("content")
            if isinstance(content, list) and any(
                _is_result(b) and b["tool_use_id"] in self.cleared for b in content
            ):
                msg = {**msg, "content": [self._stub(b) for b in content]}
            out.append(msg)
        return out

    def _stub(self, block: Any) -> Any:
        if not (_is_result(block) and block["tool_use_id"] in self.cleared):
            return block
        note = "[old tool result cleared to save context; run the tool again if you need it]"
        return {**block, "content": [{"type": "text", "text": note}]}

    def view(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """``messages`` as they should be sent; the input is never modified."""
        sent = self._apply(messages)
        if not self.trigger_tokens or sum(_tokens(m.get("content", "")) for m in sent) <= self.trigger_tokens:
            return sent
        results = [
            b
            for m in messages
            if isinstance(m.get("content"), list)
            for b in m["content"]
            if _is_result(b)
        ]
        old = [
            b for b in results[: max(0, len(results) - self.keep)]
            if b["tool_use_id"] not in self.cleared
            and _tokens(b.get("content", "")) * 4 > _MIN_RESULT_CHARS
        ]
        if not old or sum(_tokens(b.get("content", "")) for b in old) < self.min_clear_tokens:
            return sent
        self.cleared.update(b["tool_use_id"] for b in old)
        return self._apply(messages)
