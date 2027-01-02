"""Calls that were guarded imports of names that do not exist (tokopt-llm-09, group B).

Each test drives the real call site against throwaway SQLite databases; only the
LLM, the network and the mail server are replaced.
"""

import importlib
import json
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask


def _mod(name):
    return importlib.import_module(name)


@pytest.fixture(scope="module")
def _full_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("imports_b") / "template.db"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
        mp.setenv("ICDEV_DB_PATH", str(path))
        _mod("tools.db.init_icdev_db").init_db(str(path))
    return path


@pytest.fixture
def db(_full_db, tmp_path, monkeypatch):
    icdev_db = tmp_path / "icdev.db"
    shutil.copy(_full_db, icdev_db)
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(icdev_db))

    def run(sql, params=()):
        conn = sqlite3.connect(str(icdev_db))
        conn.row_factory = sqlite3.Row
        try:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            conn.commit()
            return rows
        finally:
            conn.close()

    run.path = Path(icdev_db)
    return run


def test_canvas_kg_query_route_reads_nodes_and_edges(db):
    _mod("tools.canvas.kg_builder").upsert_from_dic(
        "doc1",
        [{"id": "a", "label": "Router", "type": "component"}, {"id": "b", "label": "Policy", "type": "rule"}],
        [{"source": "a", "target": "b", "type": "governs"}],
    )
    app = Flask(__name__)
    app.register_blueprint(_mod("tools.canvas.blueprint").create_canvas_kg_blueprint())
    resp = app.test_client().post("/api/canvas-kg/query", json={"entity_type": "component"})
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert [n["label"] for n in body["nodes"]] == ["Router"]
    assert body["edges"][0]["edge_type"] == "governs"


def test_ai_advisor_routes_call_the_pmo_advisor(monkeypatch):
    advisor = _mod("tools.govcon.pmo_ai_advisor")
    ctx = {
        "contract": {"contract_number": "C-1"}, "evm": {"cpi": 0.8, "spi": 1.0},
        "overdue_deliverables": 2, "noncompliant_subs": 0, "open_risks": 0, "due_in_30_days": 0,
    }
    monkeypatch.setattr(advisor, "_gather_contract_context", lambda cid: ctx)
    monkeypatch.setattr(advisor, "_try_llm", lambda *a, **k: None)
    monkeypatch.setattr(
        _mod("tools.govcon.cpars_predictor"), "predict_cpars",
        lambda cid: {"predicted_rating": "very_good", "predicted_score": 0.8, "dimension_scores": {}},
    )
    app = Flask(__name__)
    app.register_blueprint(_mod("tools.dashboard.api.cpmp").cpmp_api, url_prefix="/api/cpmp")
    client = app.test_client()
    base = next(
        r.rule for r in app.url_map.iter_rules() if r.rule.endswith("ai-advisor/recommendations")
    ).rsplit("/", 1)[0].replace("<contract_id>", "k1")
    recs = client.get(f"{base}/recommendations")
    assert recs.status_code == 200 and recs.get_json()["recommendations"], recs.get_json()
    fee = client.get(f"{base}/award-fee")
    assert fee.status_code == 200 and fee.get_json()["predicted_rating"] == "very_good", fee.get_json()


def test_mosa_summary_reads_the_latest_stored_metrics(db):
    assessor = _mod("tools.compliance.mosa_assessor")
    empty = assessor.get_latest_assessment()
    assert empty["status"] == "no_data" and empty["summary"]["avg_coupling"] is None
    for rid, when, coupling in (("m1", "2026-01-01", 0.9), ("m2", "2026-02-01", 0.2)):
        db(
            "INSERT INTO mosa_modularity_metrics (id, project_id, assessment_date, module_count,"
            " coupling_score, cohesion_score, circular_deps) VALUES (?, 'p1', ?, 7, ?, 0.5, 1)",
            (rid, when, coupling),
        )
    got = assessor.get_latest_assessment("p1")
    assert got["summary"] == {"total_modules": 7, "avg_coupling": 0.2, "avg_cohesion": 0.5, "circular_deps": 1}
    assert got["modules"][0]["name"] == "p1"


def test_data_design_assessment_scans_columns_for_pii(monkeypatch):
    engine = _mod("tools.data_canvas.data_engine")
    monkeypatch.setitem(engine._DDC_CONFIG, "classification", {"auto_detect_pii": True})
    graph = {
        "nodes": [
            {"id": "t", "type": "ent-table", "label": "users"},
            {"id": "c", "type": "col-data", "label": "Email Address"},
        ],
        "edges": [{"source": "t", "target": "c"}],
        "boundaries": [],
    }
    result = engine.assess_data_design("d1", graph)
    assert result["pii_scan"]["pii_detected"] == 1
    assert any(f["rule_id"] == "DDC-PII-AUTO" for f in result["findings"])
    assert graph["nodes"][1]["type"] == "col-data"  # input untouched


@pytest.fixture
def dic(db, monkeypatch):
    """DIC handlers over the real ingest/search, with embeddings and LLM passes off."""
    orchestrator = _mod("tools.document_intelligence.ingest_orchestrator")
    real = orchestrator.ingest_file

    def offline(path, collection_id, **kw):
        kw.update(embed=False, bridge_kg=False, summarize=False, clean_ocr=False, extract_metadata=False,
                  extract_identifiers=False, extract_correspondence=False, detect_anomalies=False)
        return real(path, collection_id, **kw)

    monkeypatch.setattr(orchestrator, "ingest_file", offline)
    return db


def test_dic_ingest_handlers_store_a_document(dic):
    handlers = _mod("tools.document_intelligence.gap_handlers")
    out = handlers.handle_dic_ingest({"text": "Zero trust requires continuous verification.", "title": "ZT",
                                      "collection_id": "c1"})
    assert out["status"] == "completed" and out["chunks"] >= 1, out
    assert dic("SELECT title FROM dic_documents WHERE doc_id = ?", (out["doc_id"],))
    via_mcp = _mod("tools.mcp.gap_handlers").handle_dic_ingest({"text": "Second document.", "collection_id": "c1"})
    assert via_mcp["status"] == "completed", via_mcp


def test_dic_search_chat_generate_reach_their_engines(monkeypatch):
    handlers = _mod("tools.document_intelligence.gap_handlers")
    search_engine = _mod("tools.document_intelligence.search_engine")
    generators = _mod("tools.document_intelligence.output_generators")
    seen = {}

    def fake_search(self, query, **kw):
        seen["search"] = (self._tenant_id, query, kw)
        return []

    monkeypatch.setattr(search_engine.DICSearchEngine, "search", fake_search)
    monkeypatch.setattr(generators, "generate_faq", lambda c, t, doc_id=None: {"args": (c, t, doc_id)})

    found = handlers.handle_dic_search({"query": "trust", "collection_id": "c1", "tenant_id": "t1", "limit": 3})
    assert found["results"] == [] and "error" not in found
    assert seen["search"][:2] == ("t1", "trust") and seen["search"][2]["top_k"] == 3
    chat = handlers.handle_dic_chat({"question": "what is trust?", "collection_id": "c1"})
    assert "error" not in chat and chat["refusal_reason"] == "no_evidence", chat
    assert handlers.handle_dic_generate({"output_type": "faq", "collection_id": "c1"})["args"] == ("c1", "default", None)


def test_noc_alarm_ingest_stores_and_is_registered(nocc_db):
    handlers = _mod("tools.mcp.gap_handlers")
    out = handlers.noc_alarm_ingest({"alarm_source": "nagios", "severity": "major", "description": "link down",
                                     "device_name": "r1"})
    assert out["status"] == "ok" and out["id"], out
    # a tool-overflow entry in RESOURCE_REGISTRY, which unified_server serves as a tool
    entry = _mod("tools.mcp.tool_registry").RESOURCE_REGISTRY["noc_alarm_ingest"]
    assert getattr(_mod(entry["module"]), entry["handler"]) is handlers.noc_alarm_ingest


def test_bayesian_chat_advisory_ranks_pending_controls(db, monkeypatch):
    teacher = _mod("tools.intelligence.bayesian_teacher")
    monkeypatch.setattr(teacher, "DB_PATH", db.path)
    monkeypatch.setattr(teacher, "_audit", lambda *a, **k: None)
    for control in ("AC-2", "AU-2"):
        db("INSERT INTO project_controls (project_id, control_id, implementation_status) VALUES ('p1', ?, 'planned')",
           (control,))
    ext = importlib.import_module("tools.extensions.builtins.040_bayesian_learning_chat")
    advisory = ext._get_optimal_next_controls("p1")
    assert advisory["gap_id"] == "bayesian_next_control" and "AC-2" in advisory["message"], advisory


def test_rag_kg_search_uses_scoped_graph_retrieval(monkeypatch):
    blueprint = _mod("tools.knowledge_graph.blueprint")
    seen = {}

    def retrieve(**kw):
        seen.update(kw)
        return {"nodes": [{"id": "n1"}]}

    monkeypatch.setattr(_mod("tools.knowledge_graph.graph_rag"), "retrieve", retrieve)
    monkeypatch.setattr(_mod("tools.rag.retriever"), "RAGRetriever", lambda **kw: SimpleNamespace(search=lambda **k: []))
    result = blueprint._search_handler(
        {"q": "ac-2", "top_k": 4, "tenant_id": "t", "classification": "il4", "include_kg": True, "project_id": "p1"}
    )
    assert result["kg_nodes"] == [{"id": "n1"}]
    assert seen["own_or_shared"] is True and seen["project_id"] == "p1"


def test_auto_indexer_chunks_and_stores_a_file(tmp_path, monkeypatch):
    stored = []
    monkeypatch.setattr(_mod("tools.rag.ingestion_manager"), "_get_embedding_provider", lambda: None)
    monkeypatch.setattr(
        _mod("tools.rag.vector_store_factory").VectorStoreFactory, "create",
        staticmethod(lambda **kw: SimpleNamespace(upsert=lambda chunks: stored.extend(chunks) or len(chunks))),
    )
    (tmp_path / "a.md").write_text("Some indexed guidance.", encoding="utf-8")
    indexer = _mod("tools.rag.auto_indexer").AutoIndexer(str(tmp_path), project_id="p1", tenant_id="t1")
    out = indexer.index_file(str(tmp_path / "a.md"))
    assert out["indexed"] and out["chunks_stored"] == 1, out
    assert (stored[0].project_id, stored[0].tenant_id) == ("p1", "t1")


def test_quality_feedback_creates_the_dataset_and_checks_retrain(db, monkeypatch):
    loop = _mod("tools.rag.quality_feedback_loop")
    manager = _mod("tools.finetune.dataset_manager")
    monkeypatch.setattr(manager, "DB_PATH", db.path)
    seen = {}

    def generate(**kw):
        seen.update(kw)
        return {"pairs_added": 3}

    monkeypatch.setattr(_mod("tools.finetune.pair_generator"), "generate_from_rag_source", generate)
    assert loop._generate_with_pair_generator("ds-name", "general", 5) == 3
    assert loop._generate_with_pair_generator("ds-name", "general", 5) == 3
    assert [r["name"] for r in db("SELECT name FROM ft_datasets")] == ["ds-name"]

    trigger = _mod("tools.finetune.retrain_trigger")
    started = []
    monkeypatch.setattr(trigger, "check_retrain_needed", lambda *a, **k: {
        "success": True,
        "datasets_needing_retrain": [{"dataset_id": seen["dataset_id"], "dataset_name": "ds-name",
                                      "new_examples": 60, "threshold": 50}],
    })
    training = _mod("tools.finetune.training_engine")
    monkeypatch.setattr(training, "create_training_job",
                        lambda dataset_id, provider_name=None, **kw: started.append(dataset_id) or {"success": True})
    assert loop._try_trigger_retrain("ds-name") is True and started == [seen["dataset_id"]]
    assert loop._try_trigger_retrain("other") is False


def test_setup_wizard_sweep_runs_the_disambiguator(monkeypatch):
    monkeypatch.setattr(_mod("tools.knowledge_graph.disambiguator"), "find_duplicates", lambda: {"status": "ok"})
    assert _mod("tools.rag.setup_wizard")._run_disambiguation_sweep() == {"status": "ok"}
    source = Path(_mod("tools.rag.setup_wizard").__file__).read_text(encoding="utf-8")
    assert "run_disambiguation_sweep\n" not in source and "import run_disambiguation_sweep" not in source


def test_workflow_email_is_sent_or_marked_undelivered(monkeypatch):
    adapter = _mod("tools.workflow_hitl.adapters.email").EmailAdapter()
    step = {"id": "s1", "stage_name": "Legal", "payload_json": json.dumps({"recipients": ["a@example.com"]})}
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert adapter.send(step) == "wf-email-s1-undelivered"

    sent = []

    class SMTP:
        def __init__(self, *a, **k): ...
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): ...
        def login(self, *a): ...
        def sendmail(self, sender, to, message): sent.append((sender, to, message))

    monkeypatch.setenv("SMTP_HOST", "smtp.invalid")
    monkeypatch.setenv("NOTIFICATION_FROM", "icdev@example.com")
    monkeypatch.setattr("smtplib.SMTP", SMTP)
    assert adapter.send(step) == "wf-email-s1"
    assert sent[0][1] == ["a@example.com"] and "text/html" in sent[0][2]


def test_section_router_searches_wf_documents(monkeypatch):
    router_mod = _mod("tools.workflow_hitl.section_router")
    seen = {}

    class Retriever:
        def __init__(self, **kw): ...

        def search(self, **kw):
            seen.update(kw)
            return [SimpleNamespace(chunk_id="c1", content="body", final_score=0.7,
                                    metadata={"wf_document_template_id": "tpl"})]

    monkeypatch.setattr(_mod("tools.rag.retriever"), "RAGRetriever", Retriever)
    router = router_mod.SectionRouter(project_id="p1")
    chunks = router._search_for_section(SimpleNamespace(key="k", name="Scope", description="d"), ["tpl"])
    assert [c.chunk_id for c in chunks] == ["c1"] and seen["source_types"] == ["wf_doc"]


def test_writeguard_bias_and_runbook_dimensions_run():
    analyze = _mod("tools.writing.analysis_engine").analyze
    bias = analyze("He is a crazy and aggressive digital native.", mode="job_description", skip_llm=True)
    assert 0 <= bias["checks"]["bias"]["score"] < 1
    assert any(f["check"] == "bias" and "crazy" in f["issue"] for f in bias["findings"])
    runbook = analyze("1. Maybe we should restart it.", mode="runbook", skip_llm=True)
    assert 0 <= runbook["checks"]["runbook"]["score"] < 1
    assert 0 <= runbook["quality_score"] <= 1


def test_chat_upload_reads_a_pdf(db, monkeypatch):
    import io

    from tests._dashboard_auth_patch import dashboard_test_app_env

    pdf = _mod("tools.rag.pdf_provider")
    monkeypatch.setattr(pdf, "extract_pdf", lambda path, **kw: pdf.PDFExtraction(
        file_name="a.pdf", file_path=str(path), file_hash="h", page_count=0, pages=[],
        provider_used="none", status="failed", error="provider-says-no"))
    # a set key skips auth auto-provisioning, which needs tables a fresh database may lack
    monkeypatch.setenv("ICDEV_DASHBOARD_API_KEY", "test-only-not-a-key")
    with dashboard_test_app_env():
        app = _mod("tools.dashboard.app").create_app(testing=True)
        client = app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = "test-admin"
        resp = client.post("/api/chat/upload", data={"file": (io.BytesIO(b"%PDF-1.4"), "a.pdf")},
                           content_type="multipart/form-data")
    assert resp.status_code == 422 and "provider-says-no" in resp.get_json()["error"], resp.get_json()
