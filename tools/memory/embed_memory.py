#!/usr/bin/env python3
# CUI // SP-CTI
"""Generate embeddings for memory entries that don't have them yet.

Uses vendor-agnostic LLM provider abstraction (D72) with OpenAI fallback.
"""

import argparse
import json
import struct
import sys
from pathlib import Path

# kax-conflict-05: run by path, sys.path[0] is this file's own directory — never
# the import root. Bootstrap it before the first first-party import below.
# parents[N] is whatever holds this file's `tools` package: the repo root in
# tools/, and <repo>/icdev in the icdev/ mirror (which is what a wheel ships).
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.db.storage import get_connection
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def get_embedding_client():
    """Get embedding client (D72: LLM provider first, OpenAI fallback)."""
    # Try LLM provider abstraction first
    try:
        sys.path.insert(0, str(BASE_DIR))
        from tools.llm import get_embedding_provider

        return get_embedding_provider(), "llm_provider"
    except Exception:
        pass

    # Fallback to direct OpenAI (backward compat)
    try:
        from dotenv import load_dotenv

        load_dotenv(BASE_DIR / ".env")
    except ImportError:
        pass

    import os

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("Error: No embedding provider available. Set OPENAI_API_KEY or configure LLM provider.")
        return None, None

    from tools.llm.proxy_resolver import EgressRefused, direct_llm_client_kwargs

    try:
        import openai

        # rpx-egr-05: the fallback client leaves through the egress proxy too
        return openai.OpenAI(api_key=api_key, **direct_llm_client_kwargs()), "openai_direct"
    except EgressRefused as exc:
        print(f"Error: {exc}")
        return None, None
    except ImportError:
        print("Error: openai package not installed. Run: pip install openai")
        return None, None


def embedding_to_blob(embedding):
    return struct.pack(f"{len(embedding)}f", *embedding)


def embed_all(user_id=None, json_output=False):
    client, provider_name = get_embedding_client()
    if not client:
        if json_output:
            print(json.dumps({"error": "no_provider", "embedded": 0}))
        return

    conn = get_connection()
    c = conn.cursor()

    sql = "SELECT id, content FROM memory_entries WHERE embedding IS NULL"
    params = []
    if user_id:
        sql += " AND user_id = ?"
        params.append(user_id)

    c.execute(sql, params)
    rows = c.fetchall()

    if not rows:
        if json_output:
            print(
                json.dumps(
                    {
                        "classification": "CUI // SP-CTI",
                        "embedded": 0,
                        "status": "all_embedded",
                        "provider": provider_name,
                    }
                )
            )
        else:
            print("All entries already have embeddings.")
        conn.close()
        return

    if not json_output:
        print(f"Generating embeddings for {len(rows)} entries (provider: {provider_name})...")

    # Batch in groups of 20
    batch_size = 20
    total = 0
    errors = 0
    # omx-vllm-03: refuse a vector whose dimension differs from the store's.
    from tools.llm.embedding_dimension import DimensionGuard, EmbeddingDimensionMismatch, recorded_dimension

    guard = DimensionGuard("memory_entries", recorded_dimension(conn, "memory_entries"))
    refused = ""

    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        texts = [row[1] for row in batch]
        ids = [row[0] for row in batch]
        committed = total

        try:
            if hasattr(client, "embed"):
                # LLM provider interface (D72)
                for j, text in enumerate(texts):
                    emb = client.embed(text)
                    guard.check(emb)
                    blob = embedding_to_blob(emb)
                    c.execute(
                        "UPDATE memory_entries SET embedding = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
                        (blob, ids[j]),
                    )
                    total += 1
            else:
                # Direct OpenAI client (fallback)
                response = client.embeddings.create(input=texts, model="text-embedding-3-small")
                for j, emb_data in enumerate(response.data):
                    guard.check(emb_data.embedding)
                    blob = embedding_to_blob(emb_data.embedding)
                    c.execute(
                        "UPDATE memory_entries SET embedding = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
                        (blob, ids[j]),
                    )
                    total += 1

            conn.commit()
            if not json_output:
                print(f"  Embedded {total}/{len(rows)} entries...")

        except Exception as e:
            errors += 1
            if isinstance(e, EmbeddingDimensionMismatch):
                conn.rollback()  # nothing from the refused batch persists
                total = committed
                refused = str(e)
            if not json_output:
                print(f"Error embedding batch starting at index {i}: {e}")
            break

    conn.close()

    if json_output:
        print(
            json.dumps(
                {
                    "classification": "CUI // SP-CTI",
                    "embedded": total,
                    "errors": errors,
                    "total_unembedded": len(rows),
                    "provider": provider_name,
                    **({"refused": refused} if refused else {}),
                },
                indent=2,
            )
        )
    else:
        print(f"Done. {total} entries embedded via {provider_name}.")


def main():
    parser = argparse.ArgumentParser(description="Generate embeddings for memory entries")
    parser.add_argument("--all", action="store_true", help="Embed all entries missing embeddings")
    parser.add_argument("--user-id", help="Only embed entries for this user (D180)")
    parser.add_argument("--json", action="store_true", help="JSON output")
    args = parser.parse_args()

    if args.all:
        embed_all(user_id=args.user_id, json_output=args.json)
    else:
        print("Use --all to embed all entries missing embeddings.")


if __name__ == "__main__":
    main()
