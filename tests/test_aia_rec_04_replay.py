# CUI // SP-CTI
"""aia-rec-04: replay an ai_telemetry row, and refuse to fake one.

A row holds hashes, not content. ``tools.llm.replay`` may only replay content that
hashes to what the row recorded, must call a row ``unreplayable`` when nothing does,
and must say when the config that served the call has changed since.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

import pytest

from tools.db.storage import get_connection
from tools.llm import replay as rp
from tools.llm.router import LLMRouter

REPO_ROOT = Path(__file__).resolve().parents[1]

MESSAGES = [
    {"role": "user", "content": "summarise the SSP"},
    {"role": "assistant", "content": "The SSP covers AC and AU."},
    {"role": "user", "content": "now list the gaps"},
]
MODEL_CFG = {"provider": "ollama", "model_id": "qwen-test:7b"}
PARAMS = {"temperature": 0.2, "max_tokens": 512, "effort": "low", "stop_sequences": ["END"],
          "chain_mode": None, "tools_digest": None, "output_schema_digest": None}


def _h(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def _ddl(path, pattern):
    source = (REPO_ROOT / path).read_text(encoding="utf-8")
    return re.search(pattern, source, re.DOTALL).group(0)


@pytest.fixture
def conn(tmp_path):
    db = tmp_path / "icdev.db"
    raw = sqlite3.connect(str(db))
    raw.executescript(_ddl("tools/db/init_icdev_db.py", r"CREATE TABLE IF NOT EXISTS ai_telemetry \(.*?\n\);"))
    raw.executescript(_ddl("tools/db/migrations/227_agent_loop_session_store.sql",
                           r"CREATE TABLE IF NOT EXISTS agent_loop_checkpoints \(.*?\n\);"))
    raw.close()
    c = get_connection(db_path=str(db))  # the runtime's own wrapper, %s placeholders and all
    yield c
    c.close()


def _add_row(conn, *, rid="t1", messages=MESSAGES[:1], system_prompt="", params=PARAMS,
             response="The gaps are AU-6.", config_hash=None, requested_model="qwen-test:7b"):
    if config_hash is None:
        config_hash = LLMRouter._chain_ctx("local-small", 0, MODEL_CFG)["config_hash"]
    conn.execute(
        "INSERT INTO ai_telemetry (id, model_id, provider, prompt_hash, response_hash, output_tokens,"
        " function, requested_model, logical_model, fallback_index, config_hash, system_prompt_hash,"
        " params_json, correlation_id, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (rid, "qwen-test:7b", "ollama", _h(" ".join(m["content"] for m in messages)), _h(response), 6,
         "code_generation", requested_model, "local-small", 0, config_hash,
         _h(system_prompt) if system_prompt else None,
         json.dumps(params, sort_keys=True) if params is not None else None, "run-1",
         "2026-12-27 10:00:00"),
    )


def _add_checkpoint(conn, messages, sid="s1", updated="2026-12-27T10:05:00+00:00"):
    conn.execute("INSERT INTO agent_loop_checkpoints (session_id, turn_number, messages_json, updated_at)"
                 " VALUES (%s,%s,%s,%s)", (sid, 2, json.dumps(messages), updated))


class _Resp:
    def __init__(self, content):
        self.content = content
        self.model_id = "qwen-test:7b"
        self.output_tokens = 6


class _Router:
    def __init__(self, content="The gaps are AU-6.", cfg=MODEL_CFG):
        self.content, self.cfg, self.calls = content, cfg, []

    def _get_model_config(self, name):
        return dict(self.cfg) if name == "local-small" and self.cfg else {}

    def _cache_lookup(self, *a, **k):
        raise AssertionError("replay must bypass the response cache")

    def invoke(self, function, request):
        self.calls.append((function, request))
        return _Resp(self.content)


def test_unreplayable_when_no_content_retained(conn):
    _add_row(conn)
    router = _Router()
    report = rp.replay("t1", conn=conn, router=router)
    assert report["verdict"] == rp.UNREPLAYABLE
    assert "content not retained" in report["reason"]
    assert router.calls == []


def test_row_without_call_record_is_unreplayable(conn):
    _add_row(conn, params=None)
    _add_checkpoint(conn, MESSAGES)
    report = rp.replay("t1", conn=conn, router=_Router())
    assert report["verdict"] == rp.UNREPLAYABLE
    assert "predates the call record" in report["reason"]


def test_refuses_content_whose_hash_does_not_match(conn):
    _add_row(conn)
    _add_checkpoint(conn, [{"role": "user", "content": "summarise the SSP, please"}])
    router = _Router()
    report = rp.replay("t1", conn=conn, router=router)
    assert report["verdict"] == rp.UNREPLAYABLE
    assert router.calls == []


def test_refuses_prompt_match_with_wrong_system_prompt(conn):
    _add_row(conn, system_prompt="You are an ISSO assistant.")
    _add_checkpoint(conn, MESSAGES)  # right messages, but a checkpoint holds no system prompt
    wrong = lambda c, row: iter([{"source": "x", "messages": MESSAGES[:1], "system_prompt": "Other."}])
    report = rp.replay("t1", conn=conn, router=_Router(), sources=[rp.checkpoint_candidates, wrong])
    assert report["verdict"] == rp.UNREPLAYABLE
    assert report["refused_candidates"] == 2
    assert "system prompt" in report["reason"]


def test_checkpoint_written_before_the_call_is_not_used(conn):
    _add_row(conn)
    _add_checkpoint(conn, MESSAGES, updated="2026-12-27T09:00:00+00:00")
    assert rp.replay("t1", conn=conn, router=_Router())["verdict"] == rp.UNREPLAYABLE


def test_dry_run_rebuilds_recorded_params_from_a_checkpoint_prefix(conn):
    _add_row(conn, messages=MESSAGES[:3])
    _add_checkpoint(conn, MESSAGES + [{"role": "assistant", "content": "later turn"}])
    router = _Router()
    report = rp.replay("t1", conn=conn, router=router, dry_run=True)
    assert report["verdict"] == rp.DRY_RUN
    assert report["content_source"] == "agent_loop_checkpoints:s1[:3]"
    assert report["params"] == PARAMS
    assert router.calls == []
    req = rp.rebuild_request(rp.load_row(conn, "t1"), {"messages": MESSAGES})
    assert rp.prompt_hash_of(req.messages) == rp.load_row(conn, "t1")["prompt_hash"]
    assert req.correlation_id == "replay:t1"


def test_exact_match(conn):
    _add_row(conn)
    _add_checkpoint(conn, MESSAGES)
    router = _Router(content="The gaps are AU-6.")
    report = rp.replay("t1", conn=conn, router=router)
    assert report["verdict"] == rp.EXACT_MATCH
    function, request = router.calls[0]
    assert function == "code_generation"
    assert request.temperature == 0.2 and request.max_tokens == 512 and request.stop_sequences == ["END"]
    assert report["config_drift"] is False


def test_diff_is_content_free(conn):
    _add_row(conn)
    _add_checkpoint(conn, MESSAGES)
    report = rp.replay("t1", conn=conn, router=_Router(content="Something else entirely."))
    assert report["verdict"] == rp.DIFF
    assert report["diff"]["replay_length"] == len("Something else entirely.")
    assert report["diff"]["replay_hash"] == _h("Something else entirely.")
    assert "Something" not in json.dumps(report)


def test_config_drift_is_reported(conn):
    _add_row(conn)
    _add_checkpoint(conn, MESSAGES)
    changed = _Router(cfg={"provider": "ollama", "model_id": "qwen-test:14b"})
    report = rp.replay("t1", conn=conn, router=changed, dry_run=True)
    assert report["config_drift"] is True
    assert report["config"]["config_hash_matches"] is False
    assert report["config"]["requested_model_matches"] is False
    removed = rp.replay("t1", conn=conn, router=_Router(cfg=None), dry_run=True)
    assert removed["config"]["state"] == "removed" and removed["config_drift"] is True
