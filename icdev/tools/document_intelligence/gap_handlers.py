#!/usr/bin/env python3
# CUI // SP-CTI
"""DIC MCP gap handlers — thin wrappers for Document Intelligence Canvas MCP dispatch."""

from pathlib import Path
import sys
import tempfile

BASE_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BASE_DIR))


def handle_dic_ingest(params: dict) -> dict:
    """Ingest ``url`` or ``text`` into a DIC collection via ``ingest_file``."""
    url = (params.get("url") or "").strip()
    text = (params.get("text") or "").strip()
    if not url and not text:
        return {"error": "url or text is required", "status": "failed"}
    if url and not url.startswith(("http://", "https://")):
        return {"error": "url must start with http:// or https://", "status": "failed"}
    tmp_path = None
    try:
        from tools.document_intelligence.ingest_orchestrator import ingest_file

        title = (params.get("title") or "").strip()
        warnings: list = []
        if url:
            from tools.document_intelligence.extractors import extract_url

            extraction = extract_url(url)
            text, warnings = extraction.text, list(extraction.warnings)
            title = title or extraction.title
            if not text:
                return {"error": "no text extracted from url", "warnings": warnings, "status": "failed"}
        with tempfile.NamedTemporaryFile(delete=False, suffix=".txt", mode="w", encoding="utf-8") as fh:
            fh.write(text)
            tmp_path = fh.name
        outcome = ingest_file(
            tmp_path,
            (params.get("collection_id") or "default").strip(),
            tenant_id=(params.get("tenant_id") or "").strip() or None,
            created_by="dic_mcp_ingest",
            original_filename=f"{title or 'MCP Ingested Document'}.txt",
        )
        result = outcome.to_dict()
        result.update(status="completed", errors=warnings + outcome.errors)
        return result
    except Exception as exc:
        return {"error": str(exc), "status": "failed"}
    finally:
        if tmp_path:
            Path(tmp_path).unlink(missing_ok=True)


def _engine(params: dict):
    from tools.document_intelligence.search_engine import DICSearchEngine

    return DICSearchEngine(tenant_id=(params.get("tenant_id") or "default").strip())


def handle_dic_search(params: dict) -> dict:
    query = (params.get("query") or "").strip()
    if not query:
        return {"error": "query is required", "results": []}
    try:
        collection_id = (params.get("collection_id") or "default").strip()
        results = _engine(params).search(
            query, collection_id=collection_id, top_k=int(params.get("limit") or 10),
            clearance=params.get("clearance"),
        )
        return {"results": [r.to_dict() for r in results], "collection_id": collection_id, "query": query}
    except Exception as exc:
        return {"error": str(exc), "results": []}


def handle_dic_generate(params: dict) -> dict:
    """Generate a study_guide / faq / timeline / audio output from a collection."""
    output_type = (params.get("output_type") or "").strip()
    valid = {
        "study_guide": "generate_study_guide",
        "faq": "generate_faq",
        "timeline": "generate_timeline",
        "audio": "generate_audio_overview",
    }
    if output_type not in valid:
        return {"error": f"output_type must be one of {sorted(valid)}", "content": ""}
    try:
        from tools.document_intelligence import output_generators

        return getattr(output_generators, valid[output_type])(
            (params.get("collection_id") or "default").strip(),
            (params.get("tenant_id") or "default").strip(),
            doc_id=(params.get("doc_id") or "").strip() or None,
        )
    except Exception as exc:
        return {"error": str(exc), "content": ""}


def handle_dic_chat(params: dict) -> dict:
    question = (params.get("question") or params.get("query") or params.get("message") or "").strip()
    if not question:
        return {"error": "question is required", "answer": ""}
    try:
        collection_id = (params.get("collection_id") or "default").strip()
        result = _engine(params).answer(
            question, collection_id=collection_id, clearance=params.get("clearance"),
        ).to_dict()
        result.update(collection_id=collection_id, question=question)
        return result
    except Exception as exc:
        return {"error": str(exc), "answer": ""}
