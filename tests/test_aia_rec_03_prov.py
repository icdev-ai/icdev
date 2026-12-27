# CUI // SP-CTI
"""aia-rec-03: the PROV recorder's auto-population claim is true, and artifacts
resolve to the LLM calls that produced them.

Before this, prov_recorder's docstring said it "auto-populates from span completion
callbacks"; no such callback existed and the live database held 0 ``llm_call``
activities (530 activities, all ``integrity_assessment``). Citations registered by a
drafting surface could not be traced to the calls that drafted them.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PROV_TABLES = ("prov_entities", "prov_activities", "prov_relations")


def _block(source: str, table: str) -> str:
    return re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)


def _db(tmp_path, monkeypatch, *, with_prov: bool = True) -> Path:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    tables = ("ai_telemetry",) + (PROV_TABLES if with_prov else ())
    db_path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript("\n".join(_block(source, t) for t in tables))
    from tools.provenance.registry import ensure_schema
    conn.close()
    sconn = importlib.import_module("tools.db.storage").get_connection(db_path=str(db_path))
    ensure_schema(sconn)
    sconn.commit()
    sconn.close()
    for dotted in ("tools.security.ai_telemetry_logger", "icdev.tools.security.ai_telemetry_logger"):
        monkeypatch.setattr(importlib.import_module(dotted), "DB_PATH", db_path, raising=False)
    monkeypatch.setenv("ICDEV_DB_PATH", str(db_path))
    return db_path


@pytest.fixture
def prov_db(tmp_path, monkeypatch):
    return _db(tmp_path, monkeypatch)


def _rows(db_path, sql, params=()):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


class _Request:
    def __init__(self, **kw):
        self.messages = [{"role": "user", "content": "draft the SSP control narrative"}]
        self.system_prompt = "You are an ISSO assistant."
        self.temperature = 0.2
        self.max_tokens = 512
        self.effort = "low"
        self.stop_sequences = None
        self.chain_mode = ""
        self.tools = None
        self.output_schema = None
        self.correlation_id = "run-7"
        self.project_id = "proj-1"
        self.api_key_source = "system"
        self.__dict__.update(kw)


class _Response:
    content = "AC-2 is implemented by ..."
    model_id = "served-model-2026-12-01"
    input_tokens = 10
    output_tokens = 5
    thinking_tokens = 0
    cost_usd = 0.0
    cache_creation_input_tokens = 0
    cache_read_input_tokens = 0


def _log(request=None):
    router = importlib.import_module("tools.llm.router").LLMRouter
    router._log_telemetry(
        None, function="ssp_drafting", request=request or _Request(_applied_prompt_layers=["isso_tone@v3"]),
        response=_Response(), model_id="configured-model", provider_name="ollama", latency_ms=40,
        chain_ctx=router._chain_ctx("qwen3-local", 0, {"provider": "ollama", "model_id": "configured-model"}),
    )


def test_a_served_call_becomes_an_llm_call_activity_with_its_entities_and_relations(prov_db):
    _log()
    (tel,) = _rows(prov_db, "SELECT * FROM ai_telemetry")
    (act,) = _rows(prov_db, "SELECT * FROM prov_activities WHERE activity_type = 'llm_call'")
    assert act["id"] == f"llm_call:{tel['id']}"
    assert act["trace_id"] == "run-7"
    attrs = json.loads(act["attributes"])
    assert attrs["telemetry_id"] == tel["id"]
    assert attrs["config_hash"] == tel["config_hash"] and attrs["config_hash"]

    ents = {e["entity_type"]: e for e in _rows(prov_db, "SELECT * FROM prov_entities")}
    assert set(ents) == {"model", "prompt", "response"}
    model_attrs = json.loads(ents["model"]["attributes"])
    assert model_attrs == {"provider": "ollama", "model_id": "served-model-2026-12-01",
                           "config_hash": tel["config_hash"], "logical_model": "qwen3-local"}
    prompt_attrs = json.loads(ents["prompt"]["attributes"])
    assert prompt_attrs["prompt_hash"] == tel["prompt_hash"]
    assert prompt_attrs["system_prompt_hash"] == tel["system_prompt_hash"]
    assert prompt_attrs["prompt_versions"] == ["isso_tone@v3"]
    assert ents["response"]["content_hash"] == tel["response_hash"]

    rels = {(r["relation_type"], r["subject_id"], r["object_id"])
            for r in _rows(prov_db, "SELECT * FROM prov_relations")}
    assert rels == {
        ("wasAssociatedWith", act["id"], ents["model"]["id"]),
        ("used", act["id"], ents["prompt"]["id"]),
        ("wasGeneratedBy", ents["response"]["id"], act["id"]),
    }


def test_the_same_model_and_prompt_are_one_entity_across_calls(prov_db):
    _log()
    _log()
    assert len(_rows(prov_db, "SELECT id FROM prov_activities")) == 2
    counts = {r["entity_type"]: r["n"] for r in _rows(
        prov_db, "SELECT entity_type, COUNT(*) AS n FROM prov_entities GROUP BY entity_type")}
    assert counts == {"model": 1, "prompt": 1, "response": 2}


def test_absent_prov_tables_do_not_fail_the_call_or_the_telemetry_row(tmp_path, monkeypatch):
    db = _db(tmp_path, monkeypatch, with_prov=False)
    _log()  # must not raise
    assert len(_rows(db, "SELECT id FROM ai_telemetry")) == 1


def test_an_artifact_registered_under_a_correlation_scope_resolves_to_its_calls(prov_db):
    from tools.observability.agent_trace import correlation_scope
    from tools.observability.provenance.prov_recorder import artifact_ref, calls_for_artifact
    from tools.provenance.registry import register_citation

    _log(_Request(correlation_id="other-run"))
    with correlation_scope("run-9"):
        _log(_Request(correlation_id=""))  # a tool's own request: the ambient run id is recorded
        _log(_Request(correlation_id=""))
        reg = register_citation("canvas_ai", "dic_documents", "doc-1", "h" * 64, db_path=prov_db)
    assert reg
    calls = calls_for_artifact(artifact_ref("dic_documents", "doc-1"), db_path=prov_db)
    assert len(calls) == 2
    assert {c["correlation_id"] for c in calls} == {"run-9"}
    derived = _rows(prov_db, "SELECT object_id FROM prov_relations WHERE relation_type = 'wasDerivedFrom'")
    assert {d["object_id"] for d in derived} == {f"response:{c['id']}" for c in calls}


def test_a_citation_outside_any_run_links_nothing_and_still_lands(prov_db):
    from tools.observability.provenance.prov_recorder import artifact_ref, calls_for_artifact
    from tools.provenance.registry import register_citation

    _log()
    assert register_citation("canvas_ai", "dic_documents", "doc-2", "h" * 64, db_path=prov_db)
    assert calls_for_artifact(artifact_ref("dic_documents", "doc-2"), db_path=prov_db) == []
    assert len(_rows(prov_db, "SELECT id FROM source_citation_registry")) == 1


def test_a_link_failure_never_spoils_the_callers_transaction(tmp_path, monkeypatch):
    db = _db(tmp_path, monkeypatch, with_prov=False)
    from tools.observability.agent_trace import correlation_scope
    from tools.provenance.registry import register_citation

    conn = importlib.import_module("tools.db.storage").get_connection(db_path=str(db))
    with correlation_scope("run-3"):
        reg = register_citation("canvas_ai", "dic_documents", "doc-3", "h" * 64, conn=conn)
    conn.commit()
    conn.close()
    assert reg and len(_rows(db, "SELECT id FROM source_citation_registry")) == 1


def test_the_docstring_claim_is_true_and_names_the_writer_that_exists():
    from tools.observability.provenance import prov_recorder

    doc = prov_recorder.__doc__
    assert "span completion callbacks when tracing is active" not in doc
    assert "LLMRouter._log_telemetry" in doc and "record_llm_call" in doc
    source = (REPO_ROOT / "tools/llm/router.py").read_text(encoding="utf-8")
    assert "record_llm_call(" in source
