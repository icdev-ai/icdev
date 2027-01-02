# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## Quick Reference

### Essential Commands
```bash
# Initialize framework (first run)
/initialize

# Session start
python tools/memory/memory_read.py --format markdown
python tools/project/session_context_builder.py --format markdown

# ICDEV™ CLI entry points
icdev init [target]               # Scaffold new project (CLAUDE.md + FORGE data + .claude/ + .env)
icdev enable <name> [...]         # Turn on canvas / subsystem toggles in .env
icdev disable <name> [...]        # Turn off toggles
icdev status [--json]              # Show active toggles
icdev list [--json]               # List supported toggles
icdev scaffold canvas <key> --display-name "Name" [--flavor <flavor>]   # Generate a new canvas from a Jinja2 template
icdev scaffold child-app <key> --display-name "Name" --flavor <flavor> [--canvases k1,k2]  # Generate a new child app from a Jinja2 template
icdev scaffold service <key> --display-name "Name" [--path service|model-service]  # A new service on a golden path, conformant by construction (args/golden_paths.yaml; CI: tools/idp/golden_paths.py --check / --drift)
icdev profile list                 # List enterprise core profiles
icdev profile show [<name>]        # Show active/core profile details
icdev profile apply <name>         # Apply a profile's env overrides to .env

# Testing
pytest tests/ -v --tb=short      # Run all platform tests (~330+ tests; SQLite forced by conftest)
pytest tests/test_<name>.py -v   # Run a single test file
behave features/                  # BDD / Gherkin scenario tests
python tools/testing/health_check.py --json
python tools/testing/test_orchestrator.py --project-dir /path/to/project
python tools/testing/e2e_runner.py --run-all

# Lint / quality
ruff check .                      # Ultra-fast Python linter (replaces flake8+isort+black)
ruff check <file>
python -m bandit -r tools/ --severity-level medium

# Frontend (OpenAPI codegen)
cd frontend && npm run codegen    # Regenerate lib/api-types.ts from localhost:5050

# Memory
python tools/memory/memory_write.py --content "text" --type event
python tools/memory/hybrid_search.py --query "query"

# LLM Provider
python -c "from tools.llm.router import LLMRouter; r = LLMRouter(); print(r.get_provider_for_function('code_generation'))"
# Config: args/llm_config.yaml — providers, models, routing, embeddings

# Database
python tools/db/init_icdev_db.py
python tools/db/storage.py --health --json

# Companion sync (ALWAYS after code changes)
python tools/dx/companion.py --sync --write --json

# Coherence check — tiered (fast = per-task gate, full = nightly sweep)
python tools/workflow/coherence_checker.py --all --fix --gate                       # full tier + autofix
python tools/workflow/coherence_checker.py --tier fast --gate --changed-files "tools/foo.py"
python tools/workflow/coherence_checker.py --tier fast --list-tier                  # which checks the tier runs
python tools/genesis/reflexes/coherence_sweep.py                                    # full-tier sweep + baseline refresh
python tools/workflow/coherence_checker.py --check capability_liveness --gate       # declared-but-never-consumed capabilities

# Showcase / Demo Runner
python tools/showcase/ai_canvas_demo_runner.py --scenario 1 --audience exec --json
# synthetic_data_engine.py is a library (SyntheticDataEngine, DOMAINS) — import it, no CLI

# Internal Awareness Engine (Phase 1-6, D-AWARE)
python tools/awareness/component_indexer.py --scan --json        # Refresh kg-icdev-self-awareness nodes + edges
python tools/awareness/edge_deriver.py --derive --json           # Derive dependency edges (imports, DDL, routes, registry)
python tools/awareness/edge_deriver.py --dependents tools/db/storage.py --json   # Blast radius: what breaks if this changes
python tools/awareness/edge_deriver.py --dependencies tools/awareness/health_prober.py --depth 2
python tools/awareness/edge_deriver.py --stats --json            # Edge counts by derivation method
python tools/awareness/health_prober.py --run-all --json         # Probe routes, imports, coherence
python tools/awareness/drift_detector.py --detect --json         # Detect regressions vs baseline
python tools/awareness/gap_detector.py --detect --json           # Surface structural gaps
python tools/awareness/suggested_card_writer.py --write --json   # Promote predictions to kanban
python -c "from tools.genesis.reflexes.awareness import run; run({}, None)"  # Full 5-phase cycle
# UI: http://localhost:5050/components-map (visual map) + /ask-icdev (Q&A chat)
# Config: args/awareness_config.yaml — 3h cadence, 7 gap rules, 0.7 threshold


```

#### Card records — one line each; the essay is `docs/reference/cards/<id>.md`

Each card below is a hard-won incident record: what was MEASURED, what changed, and
what deliberately did not. The essays used to sit inline in this block — 297,635 of
this file's 367,462 bytes — and every session paid for all 82 whether or not it
touched one (xrv-docs-02). They moved VERBATIM to `docs/reference/cards/`, one file
per card, named for the id below. Read the one your task names; the command here is
the single entry point, and the essay carries the rest.

Budget: `args/claude_md_budget.yaml`, warned by `coherence_checker.py --check
claude_md_budget`. It may only go DOWN.

Carried up from `flx-twin-01` because it is a RULE and not a record: NEVER source a
performance, cost or capacity claim from the floci twin — an emulator reproduces the
AWS API contract, not its performance characteristics.

- `xit-decl-01` — Which parent IS this checkout, and may it touch THIS database? — `python -m icdev.core.context --check`
- `rmf-inert-03` — A reflex that is GREEN while it can reach 3 of 11 subjects — `python -m tools.genesis.reflexes.canvas_reassess --coverage`
- `exa-live-01` — Capability consumption — is a DECLARED capability actually being used? — `python tools/awareness/capability_consumption.py --json`
- `cef-ci-01` — The Cortex federation layer is UNDER that gate — `python tools/awareness/capability_consumption.py --class cortex_backend --json`
- `rem-hyg-17` — Does the surface's CLAIM survive an INDEPENDENT re-derivation? — `python tools/awareness/claim_verifier.py --json`
- `claim-verif-33c9f4cd11` — A service's session id is INHERITED by everything it spawns — `python tools/awareness/claim_verifier.py --claim scheduler_heartbeat_is_fresh`
- `autonomy-id-06` — A daemon's reload watch set is what it EXECUTES, not what it had imported at start — `python -m pytest tests/genesis/test_code_reload.py -q`
- `autonomy-lrn-02` — Is intervention actually FALLING? The AUTONOMY card held to its own standard — `python -m tools.awareness.autonomy_loop`
- `autonomy-act-03, autonomy-dep-04` — The restore tier, ENUMERATED — four mechanical acts, and no fifth — `python tools/awareness/restore_acts.py --list`
- `autonomy-lrn-01` — An INCIDENT becomes a STANDING CLAIM, and the claim cites it — `python tools/awareness/claim_verifier.py --incidents`
- `trust-disc-04` — Substrate probe — does the thing you are about to design against HAVE ROWS? — `python tools/awareness/capability_consumption.py --probe-plan <plan.md> --substrate-gate`
- `exa-audit-04` — Audit hash-chain integrity — is the audit_trail chain actually intact? — `python tools/audit/chain_sweep.py --json`
- `cch-obs-01` — Per-provider prompt-cache effectiveness — not one aggregate number — `python tools/cache_savings/by_provider.py --json`
- `dwr-fid-01` — The UPLOADED original is KEPT, content-addressed, before its temp file goes — `python -m tools.document_intelligence.originals --survey [--json] [--verify]`
- `dwr-anchor-06` — A suggestion drafted against a TOKEN is retired, never back-filled — `python -m tools.document_intelligence.suggestion_redraft --census`
- `dwr-fid-02` — Where on the page did each word SIT? The layer a left pane renders from — `python -m tools.document_intelligence.page_geometry --survey [--json]`
- `dwr-fid-03` — A DEGRADED render SAYS it is degraded, and the ingest posture is REAL — `python -m tools.document_intelligence.reading_pane --survey [--json]`
- `cef-di-01` — DocMod asks ONE governed seam instead of hand-querying tables — `from tools.doc_modernization.evidence import (`
- `cef-di-03` — DocDrift's SSP evidence comes from ONE governed seam — `from icdev.tools.document_intelligence.ssp_evidence import resolve_evidence`
- `cef-di-05` — DIC document generation asks ONE governed seam, and screens what it wrote — `from icdev.tools.document_intelligence.docgen_evidence import (`
- `cef-di-04` — DIC grounded search asks ONE governed seam for its candidates — `from icdev.tools.document_intelligence.search_evidence import resolve_evidence`
- `cef-ui-01` — DocDrift SHOWS the verdict — and shows an unknown as a finding — `from icdev.tools.document_intelligence.docdrift_evidence import (`
- `cef-ui-03` — HITL approve/reject for a resolve-produced proposal — EXISTING routes — `POST /document-intelligence/api/modernization/findings/<id>/resolve`
- `cef-ui-02` — A conflict/gap the request DIDN'T take with it, browsable on Explorer — `from tools.cortex.finding_store import list_findings, finding_stats`
- `cef-fnd-04` — Is this entity still current? ONE store, any source, any domain — `python -m tools.currency.entity_currency --backfill --json`
- `dwr-ev-01` — An AUTHOR's upload is a declared source, ranked top, and the catalog it contradicts survives — `python -m tools.currency.entity_currency --resolve "catalyst 6500" --entity-type hardware_model`
- `dwr-ev-02` — A COMMENT is an instruction until a human promotes it; then it is CITED, and marked — `python -m tools.currency.entity_currency --resolve "tls 1.1" --entity-type crypto_protocol`
- `dwr-ev-03` — Redraft with my comments — a button a human presses — `from tools.document_intelligence.redraft import redraft_change, run_stats`
- `dwr-word-02` — A reviewer's Word revisions, read back in and RECONCILED — `python -m tools.document_intelligence.docx_review_import --file review.docx --version <version_id>`
- `exa-bench-03` — Agent adapter capability matrix — DECLARED vs ACTUAL per adapter — `python tools/agents/capability_matrix.py --json`
- `exa-bench-05` — PreToolUse hook enforcement — the hook's exit 2 now reaches the caller — `python tools/hooks/fire_rate_survey.py --json`
- `kpr-rvfy-05` — A raw `gh pr merge` on a KANBAN-LINKED PR is refused — `python tools/hooks/fire_rate_survey.py --check gh_pr_merge_bypass --samples 10`
- `mfx-mrg-04` — A protected-path PR lands through the DOOR, with an audited reason — `python tools/kanban/cli.py --set-status <id> done --merge --protected-ok --reason '<why>'`
- `mfx-mrg-07` — The Actions auto-merge workflow is a FOURTH door, and it now honours protected_paths — `python tools/ci/protected_paths.py --config-file args/pr_watcher_config.yaml --files tools/ci/pr_watcher.py docs/x.md`
- `mfx-mrg-08` — The union resolver DISCARDED a deletion: an empty side is not "nothing to say" — `python -m tools.kanban.union_deletion_survey`
- `mfx-own-02` — A claim from a PLAIN SHELL now HOLDS -- `--claim` hands its lease to a keeper — `python tools/kanban/cli.py --claim <task-id> --intent "repairing its PR by hand" [--ttl 7200]`
- `mfx-own-05` — A REPARK id extends a task id at the FRONT -- the matcher no longer binds it — `python -m tools.kanban.branch_match_survey --env-file C:/AI/ICDev/.env`
- `kph-repark-kph-repark-mfx-ci-04` — The worktree-add budget is REAL, and the checkout is parallel — `python -m pytest tests/kanban/test_worktree_add_budget_is_real.py -q`
- `mfx-own-04` — A worktree HUSK with no .git marker is provably dead -- swept on a clock of HOURS — `python -m tools.kanban.worktree_husks --survey [--json]`
- `kpr-watch-15` — A `merge -s ours` supersede made the branch UNREBASABLE — `python -m tools.ci.rebase_merge_survey --classify`
- `kpr-watch-13` — Did that resume REACH anything, or was a line just written? — `python -m tools.ci.resume_delivery --survey`
- `kpr-watch-14` — CLAUDE.md is DECLARED for the union rung, and its generated copy is DERIVED — `python -m tools.kanban.claude_md_union_survey`
- `kpr-watch-11` — Is a task's status OSCILLATING — two writers taking turns? — `python -m tools.kanban.status_churn --json`
- `autonomy-act-05` — ONE statement of which pr_watcher actions are recovery evidence — `python -m tools.kanban.recovery_action_survey`
- `autonomy-act-02` — Consume the detectors nobody runs — and file each finding ONCE, with its evidence — `python -m tools.kanban.detector_findings --json`
- `kpr-fix-03` — Would that check have been RIGHT to refuse? Surveyed; answer is NO — `python -m tools.kanban.landed_dispatch_survey --json`
- `kpr-rvfy-04` — A `done` task with NO artifact, and a comment mention read as a landing — `python -m tools.kanban.artifact_evidence --survey`
- `trust-disc-05` — Is this task id ALREADY on main? task -> main, not task -> PR — `python -m tools.kanban.landed_check --task <task-id> --json`
- `rem-hyg-03/04` — Does an epic CLAIM this task id? Surveyed, then armed to `report` — `python -m tools.kanban.identity_survey --json`
- `tsg-iso-03` — An undeclared third-party import that fails SILENTLY — `python tools/ci/undeclared_import_census.py --check`
- `xrv-route-03` — A CI reference that does NOT NAME THE BYTES it resolves to — `python tools/ci/pin_census.py --check`
- `xit-leak-01` — This repo is PUBLIC: nothing from the trading domain comes back — `python tools/ci/domain_leak_gate.py --check`
- `xit-decl-04` — Every table has ONE owner: core | it | ft — `python tools/db/schema_ownership.py --check`
- `xit-decl-03` — A module that computes the REPO ROOT from its own location — `python tools/ci/self_root_census.py --check`
- `rem-hyg-13` — A PERFECT SCORE returned when the denominator is empty — `python tools/ci/perfect_score_census.py --check`
- `rem-tst-06` — Promote an ungated test module — but only if it is green BOTH WAYS — `python -m tools.ci.gate_promoter --plan --limit 10`
- `rem-hyg-14` — An ungated test that is RED FROM BIRTH, not only one that regressed — `python tools/ci/born_red_survey.py`
- `crx-test-05` — The gated pytest run is SHARDED across runners — `python tools/ci/gated_test_list.py --print --list core --shard 2/4`
- `mfx-ci-02` — ONE ICDEV CI run per ref -- a newer push CANCELS the superseded run — `python -m pytest tests/ci/test_ci_concurrency.py -q`
- `crx-test-07` — The shards are BIN-PACKED by measured duration, not file count — `python tools/ci/shard_timings.py --show`
- `trust-disc-01` — Red-first proof — did the changed test actually go RED? — `python tools/ci/red_first_gate.py --gate`
- `cef-ci-02` — A closed census may LOSE names and must never GAIN one — `python tools/ci/census_growth.py --check`
- `mfx-ci-01` — A cheap static check that runs only on CI is a MANUAL FIX 20 minutes later — `python tools/dx/mirror_parity.py --files tools/db/storage.py --json`
- `mfx-ci-04` — Editing CLAUDE.md without regenerating the packaged bootstrap is refused at COMMIT — `python tools/installer/prebuild_bootstrap.py`
- `qa-fail-6a87916931be3793` — The E2E suite writes fixtures — point it at a THROWAWAY database — `python tools/db/bootstrap_pg.py`
- `qa-fail-5cacee65f1d03c8c` — A sweep whose timeouts fell inside a HOST STALL can now say so — `python tools/testing/qa_agent_runner.py --run --json`
- `kpr-watch-01` — Which open PRs are awaiting merge, and WHY is each one not merging? — `python -m tools.ci.merge_readiness --json`
- `kpr-watch-02` — A PR that IS eligible and STILL open — the merger has stalled — `python -m tools.ci.merge_stall`
- `rem-hyg-05` — Raw board writers — does this INSERT bypass the canonical seeder? — `python tools/kanban/raw_insert_census.py --check`
- `cef-fnd-03` — DataBridge external rung — 33 connectors, now ONE authorized — `python -m tools.databridge.seed_connections --seed --json`
- `crx-test-06` — Is `E2E (Playwright)` reliable enough to be REQUIRED? Surveyed; answer is NOT YET — `python tools/ci/e2e_flake_survey.py --json`
- `rmf-disc-02` — The page was live, the five endpoints it called were DEFINED NOWHERE — `python -m tools.network.discovery_store`
- `rmf-zt-01` — A ZT check with NO PROBE behind it says `unknown`, never `passed` — `SC_STORAGE_BACKEND=sqlite python -m tools.security_canvas.zt_verdict_survey`
- `rmf-rail-01` — No rate in the RMF surfaces returns 0.0 or 100.0 over an empty denominator — `python -m pytest tests/test_rmf_honesty_rails.py -q`
- `rmf-rail-02` — The Compliance Posture widget's TWO remaining perfect scores, refused — `python -m pytest tests/test_compliance_posture_rail_02.py -q`
- `rmf-wp-02` — A DIC version leaves the canvas through ONE gated door, and CoT/CoD prose is redacted — `from tools.document_intelligence.exporter import export_version, export_gate, EXPORT_FORMATS`
- `mfx-boot-02` — A crash-looping self-hosted CI runner is re-registered with a fresh token — `python tools/genesis/daemon.py --reflex ci_runner_health --json`
- `gepa-optimizer` — GEPA Optimizer — Genome Evolution Pressure Analyzer — `python tools/skills/gepa_optimizer.py --json`
- `rmf-cyc-01` — RMF cycle time: TWO clocks that are never merged — `python -m tools.compliance.rmf_cycle_time`
- `rmf-wp-01` — WHITEPAPER document type, and template_id made LOAD-BEARING — `python -m tools.quality.outline_contract --artifact-type WHITEPAPER`
- `rmf-rfp-01` — The RFP shredder is WIRED, and there is ONE compliance matrix — `python tools/govcon/compliance_matrix_builder.py --opportunity-id "opp-xxx" --ingest solicitation.pdf --json`
- `flx-twin-01` — A twin over the EMULATOR, read through the broker, marked `emulated` — `from tools.twin_core.registry import TwinRegistry`
- `xrv` — Nine external repos reviewed; eight gaps were OUR OWN unconsumed capabilities — `python -m tools.cost.session_cost --survey --by-verdict --json`


- `mfx-own-09` — `git worktree add` is OFF the dispatch critical path -- a warm pool — `python -m tools.kanban.worktree_pool --status [--json]      # depth, each entry's health, refill verdict` — `docs/reference/cards/mfx-own-09.md`

- `mfx-own-10` — The warm pool is WARM when a loaded host needs it — `python -m tools.kanban.worktree_pool --measure --window-hours 24 [--json]` — `docs/reference/cards/mfx-own-10.md`

- `kpr-watch-19` — The resume queue now has a consumer on the executor that RUNS, and is ONE directory from every checkout — `python -m tools.ci.resume_delivery --survey` — `docs/reference/cards/kpr-watch-19.md`

- `xrv-cost-05` — Every `tools/call` Claude Code makes leaves ONE audit row — `python -m tools.awareness.capability_consumption --class mcp_dispatch_tool --json  # extra.by_caller_source` — `docs/reference/cards/xrv-cost-05.md`

- `kpr-watch-20` — The artifact-pin pair is DECLARED, and the survey that armed it counts HUNKS — `python -m tools.kanban.artifact_pin_union_survey` — `docs/reference/cards/kpr-watch-20.md`


- `kpr-watch-21` — A refusal that names no remedy — `python tools/kanban/cli.py --reverify <task-id>`

- `kpr-watch-22` — Nothing consumed `union_refused`: the rung had resolved 2 conflicts in its lifetime — `python -m tools.kanban.union_candidates` — `docs/reference/cards/kpr-watch-22.md`

### Python Dependencies
See `requirements.txt`. Key: sqlite3, pathlib, json (stdlib); openai, anthropic, python-dotenv (optional); pyyaml, jinja2, flask, pytest (ICDEV™).

> **Full command reference:** See [docs/reference/commands.md](docs/reference/commands.md) for all CLI commands across every ICDEV™ module.

---

## Architecture

### FORGE Framework (6 layers)

AI orchestrates; deterministic tools execute.

| Layer | Directory | Role |
|-------|-----------|------|
| **Goals** | `goals/` | Process definitions — what to achieve, which tools, expected outputs |
| **Orchestration** | *(Claude Code / multi-agent)* | Read goal, decide tool order, apply args, handle errors |
| **Tools** | `icdev/tools/` (canonical) | Python scripts, one job each. Deterministic execution. |
| **Args** | `args/` | YAML/JSON behavior settings. Change behavior without editing goals/tools |
| **Context** | `context/` | Static reference material (tone rules, writing samples, case studies) |
| **Hard Prompts** | `hardprompts/` | Reusable LLM instruction templates |

**Why the separation:** LLMs are probabilistic. At 90% accuracy per step, a 5-step workflow degrades to ~59% end-to-end (0.9⁵). FORGE confines LLM reasoning to orchestration; all execution is delegated to deterministic Python tools.

**Key indexes:**
- `goals/manifest.md` — master index of goal workflows. Check before starting any task.
- `tools/manifest.md` — thin index; per-domain detail lives in `tools/manifest/<topic>.md`. Grep the shards when searching for an existing tool.
- `memory/MEMORY.md` — curated long-term facts/preferences.
- `.env` — API keys, LLM model names. **Admins configure LLM here, not in code.**
- `.tmp/` — disposable scratch work. Never store important data here.

### ANVIL Build Workflow
5-phase TDD cycle invoked automatically on build requests:
1. **Architect** — design and acceptance criteria
2. **Navigate** — map to existing tools and patterns
3. **Verify** — write failing tests (RED)
4. **Integrate** — generate implementation (GREEN)
5. **Launch** — refactor, security scan, compliance map, merge

### Multi-Agent System
16 agents across 4 tiers communicate via A2A protocol (JSON-RPC 2.0 over mutual TLS).

| Tier | Agents | Port Range |
|------|--------|------------|
| Core | Orchestrator, Architect | 8443–8444 |
| Domain | Builder, Compliance, Security, Infrastructure, MBSE, Modernization, Requirements, Supply Chain, Simulation, DevSecOps & ZTA, Gateway | 8445–8458 |
| Support | Knowledge, Monitor | 8449–8450 |
| Application | ACE Co-Worker Engine | 8460 |

Claude Code interacts with agents through MCP servers using stdio transport.

### Import Conventions
**Canonical namespace:** `icdev.tools.*`

```python
# CORRECT for all new code
from icdev.tools.llm.router import LLMRouter
from icdev.tools.db.storage import get_connection

# WRONG for new code (backward-compat shim only)
from tools.llm.router import LLMRouter
```

The root `tools/` package is a backward-compatibility shim (`tools/__init__.py`) that redirects `tools.xxx` to `icdev.tools.xxx`. Existing scripts continue to work, but all new code must use `icdev.tools.*`.

**In a source checkout the two spellings are ONE module object (xit-decl-02).** `tools/__init__.py` installs `icdev/_shim.py`, a meta-path finder that answers `icdev.tools.X` with the object already bound to `tools.X` — so a monkeypatch on either spelling lands on the code under test, and a module-level singleton exists once. The physical file is the one under `tools/` (aliasing the other way would re-root 2,054 `Path(__file__)` sites onto the packaged copies under `icdev/`). Five `tools/` files are tiny shims over a real implementation that lives only in `icdev/tools/` (`llm/agent_loop`, `showcase/synthetic_data_engine`, `testing/qa_agent_runner`, `testing/selector_healer`, `billing/tier`) and resolve to that file under both names. The finder never installs in the wheel or beside a project's own `tools/` package. Pinned by `tests/test_namespace_identity.py`.

**`icdev.core` comes from the `icdev-core` DISTRIBUTION, not from this repo (xcore-cut-02).** This parent stopped shipping `icdev/core/*.py`; `icdev` is a shared namespace, with `icdev-core` contributing `icdev/core/` and this parent contributing `icdev/__init__.py` (which calls `pkgutil.extend_path`), `icdev/tools/` and `icdev/data/`. `icdev-core` deliberately ships NO `icdev/__init__.py`: with one in both, only ONE executes and the loser's work is silently skipped -- and if core's won, `_alias_tools_namespace()` would never run and the wheel's ~1,900 `tools.X` imports would break. `icdev/core/schema/tables.yaml` STAYS here: it is a DATA file that `schema_ownership.py --regenerate` writes and `sensitivity._manifest_exempt` reads from the repo root by path, and a leftover directory holding only data does not shadow the installed package (PEP 420 uses a namespace portion only when no regular package is found anywhere on the path). The pinned version lives in `args/core_api.yaml` and is enforced by `coherence_checker --check core_api`; install it with `pip install -r requirements.txt`.

**Test environments:** `tests/conftest.py` automatically injects the repo root into `sys.path` and forces `ICDEV_STORAGE_BACKEND=sqlite`. If you see `ModuleNotFoundError: No module named 'icdev'`, the repo root is not on `PYTHONPATH` and the package is not installed in editable mode.

### Databases & Storage
- Default backend: **SQLite** (`data/icdev.db`, 391+ tables).
- Override via `.env`: `ICDEV_STORAGE_BACKEND=postgresql` (requires `psycopg2-binary`).
- SaaS platform DB: `data/platform.db`
- Per-tenant: `data/tenants/{slug}.db`
- Audit trail is **append-only/immutable** (NIST AU). Never UPDATE or DELETE audit rows.

### Unified Component Registry
Canvases, child apps, features, and core extensions are declared in `args/component_registry.yaml` and loaded by `tools/config/component_registry.py`. Runtime registration (blueprints, routes, CLI toggles, nav links, IQE dispatch, RBAC metadata) is derived from the registry.

- Add a canvas by editing `args/component_registry.yaml` and providing the module/templates; no changes to `tools/dashboard/app.py`, `tools/cli/enable.py`, or `tools/dashboard/templates/base.html` are required.
- Core profiles live in `args/core_profiles.yaml`; activate with `icdev profile apply <name>`.
- Tenant-level enablement overrides live in `tenant_component_overrides` (migration 207); fallback is the env/default setting.
- Component configuration changes are logged to the append-only `component_audit_log` (migration 208).
- Full feature doc: [docs/features/enterprise-configurable-platform.md](docs/features/enterprise-configurable-platform.md)

---

## How to Operate

1. **Check goals first** — Read `goals/manifest.md` before starting a task. If a goal exists, follow it.
2. **Check tools first** — Before writing new code, grep `tools/manifest/` shards for existing tools. If you create a new tool, add its entry to the appropriate topic shard (e.g. `tools/manifest/memory-system.md`), not the thin index.
3. **When tools fail** — Read the error, fix the tool, update the goal with what you learned.
4. **Goals are living docs** — Update when better approaches emerge. Never modify/create without permission.
5. **When stuck** — Explain what's missing. Don't guess or invent capabilities.

### Session Start Protocol
1. Read `memory/MEMORY.md` for long-term context
2. Read today's daily log (`memory/logs/YYYY-MM-DD.md`)
3. Read yesterday's log for continuity
4. Or run: `python tools/memory/memory_read.py --format markdown`
5. Load project context: `python tools/project/session_context_builder.py --format markdown`

### First Run
If `memory/MEMORY.md` doesn't exist, this is a fresh environment. Run `/initialize`.

---

## Running ICDEV Outside Claude Code

ICDEV™ is fully operable without the Claude Code CLI. `tools/airgap/` is the runtime
shim — it replicates hooks, session management and safety gates as plain Python; the
headless ANVIL wrappers (`python tools/anvil/<name>.py`), headless skill invocation
(`python tools/skills/invoke.py --list --json`), cron/CI recipes, Ollama-only LLM
routing and air-gap validation all live in one place:

> **[docs/ops/airgap-runbook.md](docs/ops/airgap-runbook.md)** — §14 is the headless
> operation section this heading used to hold inline (moved verbatim, xrv-docs-02).

---

## Guardrails

Rules are stated in short here. The incident behind each long one, with its measurements and
edge cases, is in [docs/reference/guardrails.md](docs/reference/guardrails.md) — read it before changing or arguing with a rule.

### Development Rules
- **Runtime SQL is authored for PostgreSQL; `translate_sql` is a thin SQLite init-fallback ONLY, never load-bearing.** PostgreSQL is the primary backend. Do NOT write SQLite-dialect JSON SQL (`json_extract`, `json_array_length`, `json_each`) in runtime call sites and rely on `tools/db/storage.py::translate_sql` to rewrite it for PG. Instead either (a) **compute in Python** — read the raw JSON column and parse with `json.loads()` (preferred for filters, grouping, existence checks, NOT-IN subqueries; see `tools/cloud/csp_monitor.py::get_status`, `tools/creative/creative_engine.py`, `tools/research/trend_detector.py`, `tools/dashboard/app.py::api_chat_sources`), or (b) **author PG-native `jsonb`** behind an explicit `is_pg` branch with a SQLite fallback alongside (see `tools/network/network_ingester.py` node-id lookup and `tools/dashboard/app.py::components_map_page`). `translate_sql` JSON rules exist solely so init/seed/migrate paths still work when PG is unreachable at startup. The `pg_portability_linter` (pgp-tx-03) gates this — runtime modules (excluding init/seed/migrate/tests) must report zero high-severity JSON findings.
- **Canvas DB connections MUST use `get_canvas_connection()`** — Canvas-specific tables (e.g. `aac_*`, `dsoc_*`, `ccc_*`) have no `classification`/`tenant_id` columns. Using `get_connection()` directly in a canvas `db/init_db.py` attaches the global RLS predicate and raises `UndefinedColumn` on every query. Always use `from tools.db.storage import get_canvas_connection` in canvas init files. See `tools/ai_augmentation/db/init_db.py` for the canonical pattern.
- **Every column in an INSERT must exist in the LIVE schema, not just in the source DDL.** `CREATE TABLE IF NOT EXISTS` never alters an existing table, so a table created by an older migration keeps its old columns while the DDL in `init_icdev_db.py` moves on. The INSERT then raises at runtime, is swallowed by the surrounding `except Exception: pass`, and the feature reports success while persisting nothing — that is how `module_budget_usage` held 0 rows and `tools/govcon` never wrote an audit row. Adding a column means writing a migration, not editing the `CREATE TABLE`. Enforced by `coherence_checker.py:check_insert_schema_parity`, which reads `information_schema.columns` (PG) / `PRAGMA table_info` (SQLite); the pre-existing backlog is grandfathered in `args/insert_schema_gate.yaml` — do not add new entries to get a commit through.
- **Never hand-number a migration. Scaffold it: `python tools/db/migrate.py --create "<name>"`.** Migration ids are 14-digit UTC timestamps (`YYYYMMDDHHMMSS_slug`); the legacy `001`–`341` sequence is CLOSED. Picking "highest on main + 1" is a read-modify-write across every concurrent session with no lock between them, so two branches routinely choose the same number — one branch collided three times in a single session on 2026-08-02 (329, 330, 333) and one of those collisions broke `main` for every other PR. A collision is expensive rather than cosmetic because `MigrationRunner` keeps only the FIRST entry per version and the listing is alphabetical: the loser never runs and its tables simply never exist (60 migrations on main are shadowed this way). Also give every migration an `up.sql` or `up.py` — a directory with neither, or a bare `NNN_name.py` file, is skipped silently by `discover_migrations` and never runs at all (17 exist). Enforced by `tests/test_migration_version_uniqueness.py`.
- **Never wrap a security hook in a shell neutraliser (`|| true`), and never arm a check without a fire-rate survey first** (`python tools/hooks/fire_rate_survey.py --json`, driven from transcripts). To stand one check down use `ICDEV_<CHECK>_GUARD=0` with `ICDEV_GUARD_OVERRIDE_REASON` and `ICDEV_GUARD_OVERRIDE_EXPIRES`.
- **A declared capability that is never consumed is a defect, and it is the one this platform ships most.** Registered, importable, catalogued, `enabled: true` — and nothing ever calls it, while nothing goes red. The reflex flavour shipped three times (xbm-wake-01/02, hgx-obs-02); the audit hash chain, `MCPToolAuthorizer`, the prompt registry and GEPA are the same defect in different clothes. `coherence_checker.py:check_capability_liveness` fails when a capability class declares more units with ZERO lifetime consumption than `args/liveness_gate.yaml` allows, measuring through `tools/awareness/capability_consumption.py` (existing telemetry only — no new tables). Two things it deliberately does NOT fail on: a unit consumed at some point but idle inside the recent window (a quarterly reflex is not a dead one — it is reported as `idle_this_window`), and a database with no operating history (a fresh worktree or ephemeral CI database makes everything look inert, so the check warns instead of fabricating findings). Wire the capability to a consumer or stop declaring it; **never raise a count** to get a commit through.
- **Probe a substrate for ROWS before designing against it** — `python tools/awareness/capability_consumption.py --probe-plan <plan.md> --substrate-gate`. `empty`, `absent` and `column_unpopulated` are different fixes. Curate `substrates:` in `args/capability_consumption.yaml`.
- Always grep `tools/manifest/` shards before writing a new script
- **Register a new tool by APPENDING a row to its topic shard** (`tools/manifest/<topic>.md`, `merge=union`) — never rewrite neighbouring rows, and check a deletion actually stuck. Never extend union merge to YAML/JSON/Python.
- **`merge=union` does not apply on GitHub, so a union collision turns the PR DIRTY.** Rebase the branch; an LLM resume cannot fix it. Do NOT delete the rule from `.gitattributes`.
- **A new test file is gated in the PR that adds it, or CI fails.** Write ONE fragment named for your task, `args/ci_test_files/core.d/<task-id>.txt`, plus its packaged twin `icdev/data/args/ci_test_files/core.d/<task-id>.txt` (`python tools/dx/mirror_parity.py --files args/ci_test_files/core.d/<task-id>.txt --fix`); do not append to `core.txt`. Never bulk-widen, never append to `args/ci_test_backlog.txt` or raise `backlog_max`. Check: `python tools/ci/gated_test_list.py --check-coverage`. Policy: [docs/ci/test-gating-policy.md](docs/ci/test-gating-policy.md).
- **A changed test file must pass BOTH alone and in-suite** (`python tools/ci/isolation_run.py --run`). Fix order-dependence in the test, never by reordering the allowlist.
- **A changed test must FAIL against the merge base** (`python tools/ci/red_first_gate.py --gate`; exit 2 means the gate could not run and stays red). Exemptions need a written reason in `args/red_first_gate.yaml`; never `mode: advisory` or `|| true`.
- **A gated test that SKIPS is unmeasured, not passing.** Make it run. A skip needs an entry in `args/ci_skip_census.txt` with a real reason, and `skip_max` only goes down (`python tools/ci/skip_census.py --check`).
- **Never `INSERT INTO kanban_tasks` directly** — use `task_factory.create_tasks`; a raw write skips every guard. `coherence_checker.py:check_board_writer_census` fails a new site; `raw_insert_max` only goes down.
- **Never document a command whose file does not exist.** A documented command that does not exist is worse than an undocumented one: an agent reading CLAUDE.md will confidently run it and burn a cycle deciding whether the tree is broken or the doc is. Before adding a `python tools/...` line to CLAUDE.md or `docs/reference/commands.md`, verify the file is committed. If a tool is a library with no `argparse`/`__main__`, document the import, not a CLI. Enforced by `coherence_checker.py:check_doc_command_paths` (grandfather list: `args/doc_command_gate.yaml`).
- Verify tool output format before chaining into another tool
- Don't assume APIs support batch operations — check first
- When a workflow fails mid-execution, preserve intermediate outputs before retrying
- Read the full goal before starting a task — don't skim
- **NEVER DELETE YOUTUBE VIDEOS** — Irreversible.
- **Worktree-first, branch-first — NEVER commit to `main`, NEVER change branches in the shared checkout** (concurrent sessions share it). Path from `python -m tools.git.worktree_paths --path cli <slug>` or your scratchpad, never an invented directory; `git worktree add -b feat/<slug> <path> origin/main`; `cd <path>` in every command; push, `gh pr create`, wait for the required checks (Lint, Test, Security Scan, Helm Lint), `gh pr merge --merge`, remove the worktree. Write only inside the worktree, the main checkout or sanctioned scratch roots. Exception: a one-line hotfix the user approves.
- When adding an append-only/immutable DB table, ALWAYS add it to `APPEND_ONLY_TABLES` in `.claude/hooks/pre_tool_use.py`
- **Never hand-edit the `Pages:` line or the Compliance dropdown's active-path list (mfx-sib-02).** Add the route, menu link and 301, then run `python tools/dashboard/nav_paths.py --write`. Declare an unlinked legacy path in `args/nav_paths.yaml` with a reason; never to quieten `--check`.
- **TRUST invariants (anti-hallucination / provenance / masking) — enforced by `coherence_checker.py:check_trust_coverage`:**
  - Every LLM-generated artifact (proposals, RFI, DIC, Tech Writer, and any new drafting surface) MUST carry inline `[source: …]` citations validated against its evidence and a persisted provenance/source record. Gate promote/export on citation defects (`citation_guard`, mirroring `placeholder_guard`) with a HITL `force_*` override + audit. Build on the shared `tools/quality/citation_grounding.py` — do not re-implement citation parsing/validation.
  - Both grounding modules (`content_grounding.py`, `citation_grounding.py`) MUST exist in **both** `tools/quality/` and `icdev/tools/quality/`, and `tools/quality` MUST stay in `child_app_generator.py` `DIRECTORY_TREE` so generated child apps inherit them.
  - Redaction is **fail-closed-capable** (`redaction.fail_closed`) at LLM egress and **mask-at-ingestion-capable** (`redaction.mask_at_ingestion`) — both default off; never remove the toggles. Run the `redaction_scan_reflex` sweep for at-rest PII.
- **New dashboard page completeness gate (8 required components — ALL must ship together):**
  1. `tools/dashboard/templates/<canvas>/page.html` — template exists
  2. `icdev/tools/dashboard/templates/<canvas>/page.html` — mirrored to icdev/ package (copy or companion sync)
  3. `@bp.route(...)` in `tools/<canvas>/blueprint.py` — route renders the template
  4. `tools/<canvas>/<module>.py` — backing module with functions the route imports; no ImportError at startup
  5. `tools/<canvas>/constants.py` — any new constants (INTENT_RULES, OBJECT_TYPES, etc.) added
  6. DB migration — created if new tables needed; table existence handled gracefully if migration hasn't run yet
  7. Nav/parent link — page reachable from navigation or a parent page link
  8. **IQE integration** — `tools/iqe/adapters/<canvas>.py` (registers collections), `POST /api/iqe-query` route in blueprint, `{% include "includes/iqe_query_widget.html" %}` in template, canvas entry in `iqe_dispatch()` `_CANVAS_MAP` in `app.py`, path entry in mini-bar `PATH_CANVAS` in `base.html`, ≥3 seed queries in `context/iqe/queries/<canvas>/`
  **Never ship a template without all 7 other components. This has caused repeated failures.**
- **Project cards are MANDATORY for every multi-task build, whatever its origin.** Register it in `args/projects.yaml` (`key`, `name`, `task_prefix`, `briefs[]`, `epics[]`) and seed one task per shippable unit with `tools.kanban.task_factory.create_tasks` (never raw INSERT), described well enough to build from cold. Building it yourself: `create_tasks(specs, claim=True)` or `cli.py --claim <id>`, then `--release <id>`; never `--pause-runner`. Manual-only work sits behind a `<prefix>-gate-00` task held `in_progress`. `done` is merge-verified: land with `--set-status <id> done --merge` (`--dry-run` to preflight); `--force-done --reason` only when there is nothing to land.
- **Task ids are `<task_prefix><epic_key>-<N>`, and every epic is declared in `args/projects.yaml`** — a task no epic claims is counted by nothing and its card can vanish. `gate` is a reserved epic key: never key work with it.
- Screenshots: ALWAYS use `playwright/screenshots/<name>.png` as the filename
- In Jinja2 templates, NEVER use `'%%.0f'|format(value)` — use `value|round(0)|int`
- In Behave step definitions, match step text to tool return signatures
- SQL CHECK constraints: derive from Python constants, never hardcode
- Entity types: add to BOTH the Python constant AND the SQL CHECK constraint
- Child apps: ALWAYS use `child_app_generator.py` + `forge_validator.py --gate`
- Before writing tests: ALWAYS run `api_surface_extractor.py --file <module> --json`
- **Cross-platform:** pathlib.Path, `encoding='utf-8'`, `tempfile.gettempdir()`, `datetime.now(timezone.utc)`, `hashlib.sha256` not md5
- **NEVER hand a `/tmp/...` path between Bash and Python on Windows.** In Git Bash, `> /tmp/report.json` writes to the MSYS temp dir (`C:\Users\<you>\AppData\Local\Temp\`). Python's `open('/tmp/report.json')` resolves the path literally, i.e. `C:\tmp\report.json`. **They are different files, and neither call errors.** A redirect that succeeds followed by a read that succeeds can silently serve you a stale file written weeks ago by another session — indistinguishable from fresh output. Write scratch files to the session scratchpad using an absolute Windows path, and pass that path explicitly to both sides. Corollary: when a generated report names a file, `ls` the file before acting on the report — if it does not exist in the checkout, the report is stale, not the tree wrong.
- **A completion sent through `claude -p` MUST carry `completion_flags()`** (`tools/llm/cli_bridge/subprocess_backend.py`). Without it every call loads CLAUDE.md, all MCP tool schemas and skills: 84,596 context tokens for a one-word reply against 1,394. A real agent session is declared by name, with a reason, in `tests/llm/test_cli_bridge_isolation.py`, which fails otherwise. Order every prompt stable-first: docs/features/token-optimization-cache-rag-kg.md.
- **Knowledge-graph text that goes into a prompt comes from `graph_rag.prompt_context()` (or `retrieve(..., own_or_shared=True)`).** An empty `project_id` otherwise searches every project's graphs.
- **LLM config via `.env`**, never hardcode model IDs in Python. A literal like `model="claude-haiku-4-5-20251001"` on an `LLMRequest` pins one vendor into code, and because these call sites are wrapped in `except Exception: pass` an air-gapped or non-Anthropic deployment degrades **silently** rather than erroring. Route by `llm_function` through `LLMRouter` and declare that function's chain in `args/llm_config.yaml` — an undeclared function silently falls back to `routing.default`, so declaring it is part of the fix, not optional. Enforced by `tests/test_no_hardcoded_model_ids.py`, which parses the AST (prose mentioning a model is fine; a value bound to `model=`/`model_id=` is not) across `tools/` **and** the `icdev/tools/` mirror. Pre-existing pins are grandfathered per-file with a count in `args/model_id_gate.yaml` — lower a count when you fix one; do not raise one to get a commit through.
- **New tool/module registration checklist (8 points):**
  1. `tools/manifest/<topic>.md` — add tool entry to the appropriate shard (index at `tools/manifest.md`)
  2. `CLAUDE.md` — add CLI commands to [docs/reference/commands.md](docs/reference/commands.md)
  3. `args/security_gates.yaml` — add gate if blocking/warning conditions
  4. `tools/mcp/tool_registry.py` + `gap_handlers.py` — register in MCP gateway
  5. `.claude/hooks/pre_tool_use.py` — add append-only tables
  6. `tests/conftest.py` — add new table schemas to MINIMAL_ICDEV_SCHEMA
  7. `python tools/dx/companion.py --sync --write --json` — sync to all AI platforms
  8. `python tools/workflow/coherence_checker.py --all --fix --gate` — coherence validation
- **Adding or changing a canvas / child app / feature:** update `args/component_registry.yaml` first. Do not add new Python lists in `tools/dashboard/app.py`, `tools/cli/enable.py`, or `tools/dashboard/templates/base.html`. Mirror any registry file changes to the root `tools/` copy until the canonical/legacy split is removed.
- **Component configuration audit:** when adding an append-only component-audit event, use `log_component_audit()` from `tools.config.component_registry`. New component-audit tables must be added to `APPEND_ONLY_TABLES` in `.claude/hooks/pre_tool_use.py`.

### RLS Bypass Annotations for cwd-Sensitive Hook Logic

`.claude/hooks/pre_tool_use.py` runs before every tool call and contains path-sensitive checks (e.g. resolving `args/file_access_tiers.yaml` and repo-root-relative exemption lists). When Claude Code is invoked from a git worktree or from a directory other than the canonical repo root, `os.getcwd()` can point at the worktree root, so path-sensitive logic may fail or apply the wrong rules. The hook already resolves the repo root via `__file__` (`_get_repo_root()`), but any future line that intentionally bypasses a path/cwd-dependent safety check must be annotated:

```python
# rls-bypass: <reason> — required for task-3bc9eb0918 because cwd changes in worktrees
```

This annotation documents why the bypass is safe and lets `tools/workflow/coherence_checker.py::check_security_context_wiring` distinguish intentional exceptions from accidental wiring gaps. The file involved is `.claude/hooks/pre_tool_use.py`.

#### Notes for agents working from worktrees or non-root directories

1. **Do not rely on `os.getcwd()` for repo-root-relative paths.** In git worktrees the current working directory is the worktree root, while CI runners and test harnesses may change directory into a subdirectory. Always resolve the repository root from a known file location (`__file__`, `pathlib.Path(__file__).resolve()`, or a `REPO_ROOT` constant) rather than from `os.getcwd()`.

2. **Tests started from the wrong directory break RLS/coherence validation.** Running `pytest` from inside `tests/`, `tools/`, or a worktree subdirectory can cause coherence checks to compute relative paths against a non-canonical root, which in turn makes RLS predicates, changed-file scans, and exemption lists fail. Always run the test command from the canonical repo root with an absolute `PYTHONPATH`:

   ```bash
   # Correct (absolute PYTHONPATH, root working directory)
   $env:PYTHONPATH="C:\AI\ICDev"  # Windows
   export PYTHONPATH=/opt/icdev    # Unix
   pytest tests/ -v --tb=short
   ```

3. **GitHub Actions must set the working directory and PYTHONPATH explicitly.** The CI workflow `.github/workflows/icdev-ci.yml` uses a workflow-level `defaults.run.working-directory` and absolute `PYTHONPATH: ${{ github.workspace }}` so that all steps, including coherence/RLS checks, operate against the canonical checkout root rather than whatever directory the runner happens to start in. If you add a new job or reusable workflow, preserve this path isolation.

4. **When a path/cwd check is intentionally bypassed, annotate it.** If you write a line in `pre_tool_use.py` (or any other security hook) that deliberately ignores `os.getcwd()` or otherwise bypasses path-sensitive logic, add the `# rls-bypass:` comment on the same line or immediately above it. Include:
   - The concrete reason the bypass is safe (e.g. repo root resolved via `__file__`, not cwd).
   - The task ID that introduced the bypass, so future `check_security_context_wiring` runs can correlate it with a known change.

5. **If coherence checker reports a security-context wiring gap, check cwd first.** Many "unexpected bypass" findings are actually false positives caused by running the checker from a non-root directory. Re-run from the repo root with `PYTHONPATH` set before concluding that the hook logic is wrong.

6. **Keep the canonical/legacy import namespace distinction in mind.** Tests that patch `tools.xxx` via string form may hit a different object than imports of `icdev.tools.xxx`. This interacts with cwd because the `tools/` shim resolution also depends on `sys.path` order, which is sensitive to how the process was launched. Patch via `importlib.import_module("tools.x")` and `setattr`, and launch tests from a single canonical root.

### Compliance & Security Rules
- All artifacts MUST include classification markings (CUI for IL4/IL5, SECRET for IL6)
- Use `classification_manager.py` for markings — don't hard-code CUI banners
- Audit trail is append-only — NEVER UPDATE/DELETE audit tables
- Security gates block on: CAT1 STIG, critical/high vulns, failed tests, missing markings
- When implementing NIST 800-53 control, call crosswalk engine for FedRAMP/CMMC auto-populate
- Self-healing limited to confidence ≥ 0.7, max 3/hour **per pattern** and 5/hour **across all patterns**. All four thresholds live in `args/heal_constitution.yaml` under `rate_limits` — never hardcode them in a module
- All A2A uses mutual TLS; never store secrets in code
- **SBOM: one per build; a correction is a successor row, never an UPDATE** (`sbom_revision.apply_correction`). Pass `--build-id` or set `$ICDEV_BUILD_ID` (recorded in `source_revision`); `sbom_max_age_days` is only a backstop. A successor points back through `supersedes_sbom_id`. Containers non-root, read-only rootfs.
- IL6/SECRET: SIPR-only, NSA Type 1 encryption, air-gapped CI/CD
- **V&V before handoff** — if change affects UI, verify with Playwright MCP before reporting
- **Playwright E2E after dashboard changes** — mandatory post-implementation verification
- **Feature docs** — create `docs/features/phase-{N}-{slug}.md` after each phase
- **Sandbox coverage (OPT-58)** — any new `tools/` module that ingests user-provided content MUST land a decision in [docs/security/sandbox-coverage.md](docs/security/sandbox-coverage.md) (sandboxed / trusted-first-party / sandboxed-on-demand / bypass-documented). Canvas templates are first-party; canvas design JSON is data only. `.tmp/*.py` scripts are dev-scratch only — productize under `tools/` before merge. Enforced by `coherence_checker.py:check_sandbox_coverage`.

---

## Security Gates (Summary)

Gates block on critical conditions. Full definitions: [docs/reference/compliance-security.md](docs/reference/compliance-security.md).

Key gates: Code Review, Merge, Deploy, FedRAMP, CMMC, cATO, DES, Migration, RICOAS, Supply Chain, FIPS 199/200, Marketplace, Multi-Regime, DevSecOps, ZTA, MOSA, AI Security, RAG, Fine-Tuning, Coherence, Acceptance Validation.

---

## Karpathy Principles — Pre-Design Engineering Gate

Before writing code, apply these 5 heuristics from `hardprompts/karpathy_principles.md`:

1. **State assumptions** — Name the constraints, inputs, invariants you're relying on. Unstated assumptions are where bugs hide.
2. **Enumerate interpretations** — For any ambiguous requirement, list the 2–4 ways it could be read before picking one. Surface them to the user if the choice is load-bearing.
3. **Prefer simpler** — Three similar lines beats one clever abstraction. Don't design for hypothetical future requirements. YAGNI.
4. **Bound your edit scope** — Only touch what the task requires. No drive-by refactors, no surrounding cleanup, no speculative error handling.
5. **Success criteria** — State how you'll know the change is done before writing it. If you can't write the test / acceptance check, the spec is incomplete.

Applies to: build, bug fix, refactor, TDD, and code review workflows. Enforced across all 10 AI platform configs by `tools/workflow/coherence_checker.py::check_karpathy_sync`.

---

## Reference Documentation

Detailed reference material (read on-demand, not loaded automatically):

| File | Contents |
|------|----------|
| [commands.md](docs/reference/commands.md) | All CLI commands for every ICDEV™ module |
| [architecture.md](docs/reference/architecture.md) | Agents, MCP servers, languages, skills, deployment, scaling, installation |
| [adrs.md](docs/reference/adrs.md) | All architecture decision records (D1–D360+). GENERATED from one record per ADR in `docs/reference/adrs/`: add or change a record, then `python tools/idp/adrs.py --write` (CI fails on drift; icx-coe-02) |
| [compliance-security.md](docs/reference/compliance-security.md) | Compliance frameworks, crosswalk, security gates, args config |
| [subsystems.md](docs/reference/subsystems.md) | Innovation, Creative, Research engines; RICOAS; SaaS; Marketplace; CI/CD |
| [goals.md](docs/reference/goals.md) | All existing goal workflows with descriptions |
| [testing.md](docs/reference/testing.md) | Testing framework, test commands, E2E specs |
| [databases.md](docs/reference/databases.md) | Database tables, schemas, migration commands |
| [ops/airgap-runbook.md](docs/ops/airgap-runbook.md) | Running ICDEV™ outside Claude Code — cron, CI/CD, air-gap LLM, headless ANVIL |

---

## Continuous Improvement

Every failure strengthens the system: identify what broke → fix the tool → test it → update the goal → next run succeeds automatically.

Be direct. Be reliable. Get shit done.
