# Observability Hooks (Phase 39)

> Shard of `tools/manifest.md`. See index at `tools/manifest.md`.

## Observability Hooks (Phase 39)
| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| Send Event | .claude/hooks/send_event.py | Shared utility: HMAC-signed event storage + SSE forwarding | session_id, hook_type, payload | Event ID |
| Post-Tool-Use Hook | .claude/hooks/post_tool_use.py | Log tool results to hook_events table (always exits 0) | tool_name, tool_input, tool_output | — |
| Notification Hook | .claude/hooks/notification.py | Log user notifications (always exits 0) | message | — |
| Stop Hook | .claude/hooks/stop.py | Capture session completion event (always exits 0) | session_id, reason | — |
| Subagent Stop Hook | .claude/hooks/subagent_stop.py | Log subagent task completion (always exits 0) | subagent_id, result | — |

## ODC Closed-Loop Hook (SDC Replay → ODC Verify)
| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| SDC Replay Verifier | tools/observability_canvas/replay_verify.py | Verify TTP detection coverage for an SDC attack path; writes od_ttp_coverage + od_audit rows | ttp_ids: list[str], design_id: str | {path, results[{ttp_id, state, coverage_row_id}], summary{full,partial,none,total}} |

States: `full` = Sigma snippet + covered baseline; `partial` = one signal only; `none` = no coverage.
CLI: `python tools/observability_canvas/replay_verify.py T1059 T1078 --json`

## ODC MITRE Coverage Digital Twin
| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| Sigma Rule Generator (standalone) | tools/observability/sigma_generator.py | Deterministic single-technique Sigma YAML generator (no LLM). Produces well-formed Sigma YAML from a MITRE ATT&CK technique ID. Used by `/api/sigma/generate` endpoint and for seeding `sigma_template` in `odc_mitre_techniques`. Complements the graph-centric ODC generator. 17 built-in technique templates (T1055, T1059, T1078, T1003, T1110, T1566, T1083, T1082, T1021, T1053, T1071, T1190, T1486, T1562, T1218, T1027, T1059.001); falls back to keyword-match detection for unknown techniques. | `generate_sigma(technique_id: str)` → Sigma YAML string | Sigma YAML string (title:, id:, status:, logsource:, detection:, tags: keys) |
| Sigma Rule Generator (graph) | tools/observability_canvas/sigma_generator.py | Deterministic Sigma YAML + Splunk SPL + Elastic KQL + Sentinel KQL from ODC graph | graph_data, design_name | {rules, rule_count, exports, volume_estimate} |
| MITRE Coverage Gap Engine | tools/observability_canvas/mitre_coverage_twin.py | Per-technique coverage scoring (covered/partial/gap), gap score, remediation steps | design_id, graph_data | {gap_score, coverage_by_technique, by_tactic, quick_wins} |
| OTel Event Ingest | tools/observability_canvas/mitre_coverage_twin.py:ingest_otel_batch | OTLP-over-HTTP JSON event ingest mapped to MITRE techniques | design_id, events[] | {ingested, technique_counts} |
| SDC Closed-Loop Verify | tools/observability_canvas/mitre_coverage_twin.py:verify_sdc_attack_path | Verify ODC detection coverage for SDC attack path TTP list | design_id, ttp_list | {per_ttp_result, covered_ttps, gap_ttps, coverage_pct} |
| MITRE Coverage DB | tools/observability_canvas/mitre_coverage_db.py | Append-only CRUD for ODC MITRE ATT&CK coverage state — `record_coverage(technique_id, signal_source, state, last_observed_at, project_id)`; current state = latest row per (technique_id, signal_source, project_id) | Function calls (library) | Rows in observability_canvas.db |

### API Routes (blueprint: /observability)
| Route | Method | Description |
|-------|--------|-------------|
| /api/designs/\<id\>/mitre-coverage | GET | Per-technique coverage map |
| /api/designs/\<id\>/gap-report | POST | Full gap analysis + remediation steps |
| /api/designs/\<id\>/otel-ingest | POST | Ingest OTel detection events |
| /api/designs/\<id\>/sdc-verify | POST | Closed-loop SDC attack path verification |
| /api/replay-verify/\<design_id\> | POST | Replay SDC attack path → verify_path; persists od_ttp_coverage + od_audit. Body: {ttp_ids:[...]} |
| /api/mitre/ingest | POST | Ingest MITRE techniques into odc_mitre_techniques. Body: {source:'local'\|'stix'}; local seeds from mitre_catalog |
| /api/export/\<id\>/sigma | POST | Export Sigma YAML/SPL/KQL rules |
| /api/designs/\<id\>/volume-estimate | GET | Log volume + SIEM cost estimate |

### DB Tables Added (observability_canvas.db)
| Table | Purpose |
|-------|---------|
| odc_technique_coverage | Per-design × per-technique coverage state |
| odc_gap_scores | Aggregate gap score per assessment run |
| odc_otel_events | OTel-format detection events (append-only) |
| odc_sdc_verifications | SDC closed-loop attack path verification results |

## Runtime Invocation Telemetry (migration 341)

| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| Invocation Recorder | tools/observability/invocation_recorder.py | `record()` context manager observing MCP tools, agents, personas and roles. Never raises; records argument KEY NAMES only, never values. Disable with `ICDEV_OBS_INVOCATIONS=0`. | surface, name, arg_keys, session_id, project_id, parent_id | Row in `runtime_invocations` |
| Invocation Summary | tools/observability/invocation_recorder.py::summary | Per-name rollup: calls, errors, avg/max duration. Pass `conn=` to read through a connection with no row-security context — `runtime_invocations` has no `tenant_id`, so an injected predicate makes the rollup fail and the swallowed error reads as "no invocations". | surface (optional), limit, conn (optional) | List of rollup dicts |
| Runtime Top CLI | tools/cli/runtime.py | `icdev runtime top` — terminal view of the rollup above. Authors no SQL; renders `summary()` so the CLI and the coverage check cannot disagree. `--limit` bounds NAMES shown, not invocations scanned. | --limit, --surface, --json, --no-color | Aligned table (errors in red) or JSON |
| Runtime Trace CLI | tools/cli/runtime.py::_trace | `icdev runtime trace <correlation-id>` — every span of ONE agent run, oldest first: the `agent.turn` spans the loop emits and the `gen_ai.invoke` spans the router emits beneath them. Reads through `agent_trace.spans_for_correlation`; authors no SQL of its own. | correlation_id, --limit, --json | Aligned span table or JSON |
| Agent Trace | tools/observability/agent_trace.py | The SAG run seam (hgx-obs-01): `correlation_scope`/`current_correlation_id` (contextvar the recorder reads), `submit_with_context` (carries it into pool workers, which start with an EMPTY context), `TurnTracer` (a span per turn with an explicit begin/finish lifecycle), and `spans_for_correlation` (the join). Never raises. | correlation_id, turn, executor | Spans in `otel_spans`; span dicts on read |
| Run Attribution | tools/observability/attribution.py | `attribute(correlation_id)` (aia-trc-01): merges one run's `otel_spans`, `runtime_invocations` and `ai_telemetry` rows into one ordered timeline and names the FIRST failing or anomalous step and its kind (agent / tool / llm_call / retrieval): error status or exception event, schema/validation failure, empty retrieval, LLM fallback past index 0 or exhausted chain, low grounding. `no_trace` when nothing was recorded. CLI `python -m tools.observability.attribution --correlation-id X [--json]`; HTTP `GET /api/traces/attribution/<id>`. Read-only. | correlation_id, db_path, conn | `{correlation_id, steps, first_failure, verdict, sources}` |
| Step Scores | tools/observability/step_scores.py | Per-step scores on spans (aia-trc-02) — the WRITER side of the two attributes `attribution` reads. `retrieval_step()` wraps `RAGRetriever.search` in a `rag.retrieve` span carrying `icdev.retrieval.result_count` (a recorded zero for an empty retrieval) and the run's correlation id; `record_grounding_score(score, llm_function=, surface=)` puts `icdev.grounding_score` on the active `gen_ai.*` span, else on a `gen_ai.grounding` child span (the router's span has already ended). Called from `cortex/analyst._label_llm_result` and `doc_modernization/redline_drafter.draft_redline`. Per-turn agent metrics land on `agent.turn` spans as `icdev.step.*` via `ace/evaluator.turn_span_attributes`. Writes nothing when tracing is off; never raises. Library (no CLI); read back via `attribute()` steps' `scores` / `GET /api/traces/attribution/<id>`. | score, llm_function, surface; surface, project_id, top_k | span attributes in `otel_spans` |
| Runtime Performance API | tools/dashboard/api/runtime_invocations.py | `GET /api/runtime-invocations/summary` (also `/api/v1/…`) — the same rollup over HTTP, shaped by `tools.cli.runtime.normalise` so JSON and the terminal round identically. Reports `available` (probed with `table_exists`) and `backend` so an un-migrated DB is distinguishable from an idle one. | surface (optional), limit (≤1000) | `{rows, totals, by_surface, available, backend, truncated}` |
| Runtime Performance panel | tools/dashboard/templates/monitoring/_runtime_performance.html | The "Runtime Performance" table on `/monitoring`. Sortable by any column, filterable by surface, loaded async so a slow telemetry read cannot delay the alerts above it. | — | Rendered panel |

Instrumented choke points — one per surface, chosen so a single wrap covers everything on it:

| Surface | Choke point | Covers |
|---------|-------------|--------|
| mcp | `tools/mcp/unified_server.py::_register_lazy_tool.lazy_handler` | all 512 registered tools |
| agent | `tools/agent/agent_executor.py::execute_agent` | every Claude CLI agent execution |
| agent | `tools/agent_runtime/dispatch.py::make_handler` | every SAG tool call — built-in, decorated and MCP-registry alike. `execute_agent` covers a whole agent run; this covers the individual tool calls inside a standalone-agent-runtime loop, which never touch the MCP server. Blocked and failed calls are recorded too, with status `error`. |
| persona | `tools/ace/controller.py::_run` | every ACE co-worker run (wraps `_run`, not `launch` — launch only submits) |
| role | `tools/ace/coworker_thread.py::_run_step_mode` | every role step |

| Table | Purpose |
|-------|---------|
| runtime_invocations | What actually ran: surface, name, duration, status, error class, arg keys, and `correlation_id` (migration 20260808161052) joining a row to the run that issued it. Telemetry, NOT append-only audit evidence — deliberately absent from APPEND_ONLY_TABLES. Its `arg_values`/`result_preview` columns stay NULL unless `ICDEV_OBS_REPLAY` is explicitly enabled; the default stores KEY NAMES only. |
