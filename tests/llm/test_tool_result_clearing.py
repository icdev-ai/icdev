"""Old tool results stop being resent on every turn (tokopt-llm-07)."""

import ast
import importlib
import json
from pathlib import Path

clearing = importlib.import_module("tools.llm.tool_result_clearing")

ROOT = Path(__file__).resolve().parents[2]


def _turn(i, size=8000):
    return [
        {"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": "read", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}",
                                      "content": [{"type": "text", "text": str(i) * size}]}]},
    ]


def _history(n):
    return [{"role": "user", "content": "task"}] + [m for i in range(n) for m in _turn(i)]


def _cleared_ids(messages):
    return [
        b["tool_use_id"] for m in messages if isinstance(m["content"], list) for b in m["content"]
        if b.get("type") == "tool_result" and "cleared" in json.dumps(b["content"])
    ]


def test_short_history_is_sent_as_is():
    history = _history(2)
    assert clearing.ToolResultClearer().view(history) is history


def test_old_results_are_stubbed_and_the_transcript_is_untouched():
    history = _history(8)
    before = json.dumps(history)
    sent = clearing.ToolResultClearer(trigger_tokens=5000, keep=3, min_clear_tokens=1000).view(history)
    assert _cleared_ids(sent) == ["t0", "t1", "t2", "t3", "t4"]
    assert len(sent) == len(history) and json.dumps(history) == before


def test_clearing_happens_in_batches_so_the_prefix_stays_cacheable():
    clearer = clearing.ToolResultClearer(trigger_tokens=5000, keep=3, min_clear_tokens=8000)
    history = _history(8)
    first = clearer.view(history)
    later = clearer.view(history + _turn(8))
    assert later[: len(first)] == first, "one new turn must not rewrite what was already sent"


def test_zero_trigger_disables():
    history = _history(8)
    assert clearing.ToolResultClearer(trigger_tokens=0).view(history) is history


def test_agent_loop_sends_the_cleared_view_and_keeps_the_transcript(monkeypatch):
    loop = importlib.import_module("icdev.tools.llm.agent_loop")
    router_mod = importlib.import_module("icdev.tools.llm.router")
    monkeypatch.setattr(loop, "_check_tool_support", lambda *a, **k: None)
    monkeypatch.setattr(loop, "_load_budget_defaults", lambda: {
        "tool_clear_trigger_tokens": 3000, "tool_clear_keep": 1, "tool_clear_min_tokens": 1000,
    })
    sent = []

    class _Router:
        def invoke(self, function, request):
            sent.append(json.dumps(request.messages))
            n = len(sent)
            calls = [{"id": f"t{n}", "name": "read", "input": {"n": n}}] if n < 6 else []
            return router_mod.LLMResponse(content="done" if not calls else "", tool_calls=calls)

    tool = {"type": "function", "function": {"name": "read", "parameters": {"type": "object"}}}
    result = loop.run_agent_loop(
        router=_Router(), llm_function="code_generation", system_prompt="s", user_prompt="go",
        tools=[tool], tool_handlers={"read": lambda args, stop: "x" * 8000}, max_iterations=10,
        memory_enabled=False, approval_gate=False,  # the gate's mode is environment-wide
    )
    assert "old tool result cleared" in sent[-1]
    assert "old tool result cleared" not in json.dumps(result.messages)


def test_every_loop_that_builds_tool_results_clears_old_ones():
    """A tool loop that sends a growing history must go through the clearer."""
    for rel in ("icdev/tools/llm/agent_loop.py", "tools/agent/bedrock_client.py"):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        assert any(
            isinstance(n, ast.Call) and getattr(n.func, "id", "") == "ToolResultClearer"
            for n in ast.walk(tree)
        ), rel
