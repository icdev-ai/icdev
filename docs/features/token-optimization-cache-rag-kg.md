# Token optimization: harness, cache, RAG and KG

Card `tokopt`. Measured 2027-01-02 on the live database and Claude Code 2.1.358.

## What the telemetry shows

| Finding | Measurement |
|---|---|
| CLI bridge jobs carry the whole Claude Code harness | 2,418 jobs, average 46,229 cache-write + 13,851 cache-read tokens |
| `claude-cli` model rows in `cli_llm_jobs` | 111.6M cache-write vs 33.5M cache-read tokens (writes cost 1.25x, reads 0.1x or less) |
| Same one-word call, before and after isolation (Haiku) | 84,596 to 1,394 context tokens; $0.0136 to $0.0003 |
| Direct API calls are mostly too small to cache | 17,953 of 20,610 `ai_telemetry` rows have under 512 input tokens |
| Response cache already helps | 1.0M input and 1.3M output tokens saved (`llm_cache_savings_ledger`) |

Only 24 telemetry rows fall in the last 30 days, so the mix above is lifetime.

## Order of work

1. **Do not send what is not needed.** Isolate bridge calls (`tokopt-llm-01`).
   This is worth more than every other item here combined.
2. **Make the response cache correct** (`tokopt-llm-02`). The key sorts messages,
   so two conversation orders collide; it omits tenant, project, classification
   and effort; lookup keys on the first model in the chain while store keys on
   the model that served.
3. **Order prompts stable-first** (`tokopt-llm-03`): tools, static system text,
   then RAG, KG, memory and live state. Today RAG is placed before the static
   system prompt (`tools/llm/router.py`, `_rag_augment`). Caching is a prefix
   match, so anything volatile in front makes the rest unreadable. Breakpoint at
   the end of the shared part, and on the last block of agent-loop history.
4. **Make savings measurable** (`tokopt-llm-04`): derive cost before telemetry is
   written, record response-cache hits, and report the write/read ratio.
5. **RAG: spend the budget better** (`tokopt-llm-05`). Chunks are 2000 tokens but
   the router injects at most 4000 characters. Use smaller passages, rerank,
   inject only above a relevance floor, and pass tenant and project to search.
6. **KG: local and on demand** (`tokopt-llm-06`). Scope to the project, cap the
   budget, retrieve neighbourhoods only for questions about relationships.
7. **Agent loops** (`tokopt-llm-07`): clear old tool results and compact earlier
   than 64k tokens.

## What not to build

- **A semantic response cache.** Published false-positive figures are vendor
  estimates that range widely, a wrong hit looks like success, and the exact
  cache is not yet correct. Revisit only with sampled grading of hits.
- **Global GraphRAG summarisation.** Reported query cost is hundreds of times
  vector RAG. Keep local graph lookups.

## Sources

- [Prompt caching, Claude Platform Docs](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- [Safety-conditioned cache routing](https://arxiv.org/pdf/2611.10418)
- [Graph RAG vs vector RAG token cost](https://surrealdb.com/blog/graph-rag-vs-vector-rag-is-the-token-cost-worth-it) (secondary write-up)
- [RAG vs GraphRAG, a systematic evaluation](https://arxiv.org/pdf/2502.11371)

## How a fix stays fixed

Each `tokopt-llm` task ships three things: the change at every existing call
site, a gated test that fails when a new site ignores it, and the rule in
`CLAUDE.md`, which `icdev init` copies into new projects. For isolation the
guard is `tests/llm/test_cli_bridge_isolation.py`.
