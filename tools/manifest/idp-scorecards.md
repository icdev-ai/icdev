# IDP — Scorecard-as-Code

> Shard of `tools/manifest.md`. See index at `tools/manifest.md`.

## Scorecard-as-code (Phase: idp-score)

Grades ICDEV's own component registry against a **ladder** of ranked levels
using rules written as **IQE queries**. The rule language is not new — it is
`tools/iqe`, the same DSL the dashboard query widget and `python -m tools.iqe.run`
speak, so every rule in a scorecard can be pasted into either one and run by hand.

Scorecards live in `args/scorecards/*.yaml`. **Adding a rule, a level, or a whole
new scorecard is a YAML edit — no Python change.** That is the contract, and
`tests/test_idp_scorecard.py::test_adding_a_rule_requires_no_python_change`
pins it.

> **Companion surface:** `tools/quality/component_scorer.py` (idp-score-01) scores
> the same components from the *other* direction — reading ICDEV's existing
> measurement subsystems (probes, canvas posture, coherence, the 8-point gate)
> rather than declared rules. Documented in `tools/manifest/quality.md`.

| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| Scorecard evaluator | tools/idp/scorecard.py | Loads `args/scorecards/*.yaml`, runs one IQE query per rule (plus one per `filter`) over the declared collection, and assigns every entity a weighted score, a per-dimension breakdown, an A–F letter grade and a ladder level. An entity with no applicable rule scores `None` (unassessed), never `0`. Public API: `load_scorecards(dir)`, `load_scorecard(key, dir)`, `parse_scorecard(mapping)`, `evaluate(scorecard, conn) -> report dict`, `evaluate_all(dir, conn)`, `Scorecard.letter_grade(score)`, `Scorecard.dimension_order()`. Raises `ScorecardError` on a malformed file, an unknown level, a duplicate rule identifier, an unparseable expression, or a rule that reads a collection the scorecard does not declare. `evaluate(card, tenant_id=…)` binds the tenant scope for the WHOLE evaluation — universe, every rule query, every filter and the evidence fact rows all read the same reduced collection, so a rule can never pass an entity the universe excluded — and echoes it back as `report["tenant_id"]` so a caller persisting the result knows whose row it is writing. | `--list \| --scorecard <key> \| --component <key> \| --dir <path> \| --tenant <id> \| --json` | JSON report or human table |
| Score history | tools/idp/score_history.py | Persists one `idp_scorecard_history` row per component per evaluation, carrying the attained ladder level so level CHANGES are detectable and not just score drift, and reads the series back. A component the scorecard did not assess is **skipped** rather than stored as a `0.0` measurement, and the count is returned as `skipped_unassessed`. Public API: `persist_evaluation(report, conn)`, `record_scorecard(card, conn, if_due=)`, `record_all(conn, if_due=)`, `get_score_trend(component, scorecard_key, conn)`, `get_level_changes(scorecard_key, conn)`, `is_due(card, conn)`, `parse_window(str)`, `window_start(dt, seconds)`. `window_start` is `evaluated_at` floored to the scorecard's `evaluation.window`, anchored on the epoch, so two processes agree on the bucket without coordinating; `if_due=True` skips a bucket already recorded. Raises `ScoreHistoryError` on an unparseable window. **Tenancy (idp-mt-01):** every row carries `tenant_id` (NULL = the platform's own series) and **every read filters on it** — `tenant_id=None` reads `tenant_id IS NULL`, not "everything", so the default read can never blend a customer's scores into ICDEV's trend line. `is_due`/`last_recorded_window` are scoped for the same reason: unscoped, the first tenant to record a window would suppress every other tenant's write for it. Cross-tenant reporting is opt-in via `all_tenants=True` / `--all-tenants` (read modes only). | `--record [--if-due] \| --trend <component> \| --level-changes [--since] \| --scorecard <key> \| --dir <path> \| --limit N \| --tenant <id> \| --all-tenants \| --json` | JSON or human table |
| Tenant scoping | tools/idp/tenancy.py | Answers "which components does this scorecard cover?" for one tenant, and reads the recorded isolation posture. Scope comes from `tenant_component_overrides` (migration 207) resolved exactly as `ComponentRegistry.is_enabled_for_tenant` resolves it, batched into ONE query rather than one per key. Filtering is applied in the `idp.components` adapter — the single fact source behind every IDP read path — so `POST /idp/api/iqe-query` is scoped too, not just the evaluator. Public API: `active_tenant_id()`, `tenant_scope(tenant_id)` (contextvar, safe under concurrent requests), `enabled_component_keys(tenant_id, conn, registry)`, `scope_component_rows(rows, tenant_id, conn)`, `posture()`, `tenant_context(tenant_id, conn)`. Resolution order: explicit binding → Flask request tenant → `ICDEV_TENANT_ID` → `None` (the platform's own full-estate view). **Fails closed**: once a tenant is known, a scope lookup failure yields the EMPTY set, never the full estate. `posture()` reads `args/idp_tenancy.yaml` and treats approval without a named approver as unapproved; the prose decision record is `docs/security/idp-tenant-isolation-posture.md`. | (library) | dict / frozenset |
| Score recorder reflex | tools/genesis/reflexes/idp_score_recorder.py | GREEN-tier Genesis reflex on the awareness 3h cadence (`args/genesis_config.yaml: reflexes.idp_score_recorder`) that calls `record_all(if_due=True)`. Awareness refreshes `awareness_component_health`, the source of the `probes-healthy` facts, so a point lands against fresh probe data. `metric_value` is rows written; a cycle that correctly skips an already-recorded window reports 0 and still succeeds (`gte 0`). | reflex config (`if_due`, `scorecard_dir`) | `{success, metric_value, details}` |
| Rule exemptions | tools/idp/exemptions.py | Rule-level exemptions with an approval step and an append-only audit log (`idp_rule_exemptions`, migration `20260803030514`, registered in `APPEND_ONLY_TABLES`). Every state change appends an event; the current state is the highest `event_index` row, so an approver can never be edited out and revoking is an event rather than a deletion. Each event is additionally mirrored best-effort to `component_audit_log` via `log_component_audit()`. Public API: `request_exemption()`, `approve_exemption()`, `deny_exemption()`, `revoke_exemption()`, `history()`, `current_states()`, `active_grants()`, `attribution_defect()`, `notify_targets()`, `exemption_key()`, `parse_target()`, `table_ready()`, `ExemptionPolicy`, `INSERT_COLUMNS`. Raises `ExemptionError` on a missing reason/requester/approver, an invalid transition, a duplicate live request, or a scorecard with `exemptions.enabled: false`. Readers degrade to "no exemptions" when the table is absent. | `--list \| --history [RULE:COMPONENT] \| --request \| --approve \| --deny \| --revoke \| --scorecard <key> \| --reason \| --requested-by \| --by \| --decision-reason \| --expires \| --tenant \| --json` | JSON or human table |
| Gap seeder | tools/idp/gap_seeder.py | Turns every `status == "fail"` outcome into one gated kanban task — one per (scorecard, component, rule). Description is the rule's `failureMessage`; acceptance criteria is the IQE query that measured the failure plus an instruction not to satisfy it by editing the rule. Public API: `load_config(path)`, `collect_gaps(conn, directory=, scorecard_key=) -> (gaps, keys)`, `gaps_from_report(scorecard, report)`, `filter_gaps(gaps, config)`, `prioritize(gaps)`, `apply_caps(gaps, per_component, per_run) -> (kept, truncation)`, `build_task_spec(gap, config)`, `gate_spec(id)`, `existing_idempotency_keys(conn, keys)`, `gate_state(conn, id)`, `seed(conn, dry_run=True, ...)`. Seeds through `task_factory.create_tasks`, never a raw INSERT. Raises `GapSeederError` on an unknown scorecard key or a `gate_task_id` that does not end in `-gate-00`. | `[--seed \| --dry-run] \| --scorecard <key> \| --dir <path> \| --config <path> \| --max-per-run N \| --max-per-component N \| --force \| --json` | JSON report or human table |
| IDP component facts | tools/iqe/adapters/idp.py | Registers the IQE collection `idp.components` — one row per entry in `args/component_registry.yaml` (all kinds), carrying the facts a rule can assert on: ownership (`has_owner`, `owner`, `owner_contact`, `on_call`, `has_owner_contact`), wiring (`has_blueprint`, `has_e2e_spec`, `has_iqe_adapter`, `has_seed_queries`, `has_nav`, `iqe_collections`), the 8-point gate (`completeness_declared`, `completeness_passed`, `completeness_points`), and live signals (`rls_clean`, `failing_probes`, `probed_routes`, `health_probed` — the last two are **per component**, so a component whose own routes have no probe row reads as unmeasured rather than healthy). Also exposes `probe_evidence(route, conn)`, the raw probe rows behind `failing_probes`. Memoized per process; call `reset_cache()` after changing registry or tree state — but the **tenant filter is re-resolved on every call**, never cached with the rows, so enabling a component takes effect on the next request rather than the next cache eviction. This is where tenant scoping is applied for the whole IDP (see `tools/idp/tenancy.py`). Mirrored to `icdev/tools/iqe/adapters/idp.py` (mirror-parity root). | (auto-registered) | list[dict] |

## Portal surface (Phase: idp-ui)

The dashboard page that renders the catalog and the scorecards, at `/idp`.
Registered entirely from `args/component_registry.yaml` — blueprint mount, nav
entry, CLI toggle, `/api/iqe/dispatch` mapping and the client-side
`PATH_CANVAS` regex are all derived, with no Python list edited in `app.py`,
`cli/enable.py` or `base.html`.

| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| Portal view models | tools/idp/portal.py | Joins `idp.components` facts with a scorecard evaluation into template-ready shapes. Public API: `component_facts(conn, refresh)`, `scorecard_report(key, conn)`, `build_catalog(facts, report)`, `group_by_kind(rows)`, `portal_overview(scorecard_key, conn, refresh)`, `component_detail(key)`, `completeness_points(key)`, `rule_evidence(component, identifier, scorecard_key, conn)`, `self_check()`, `schema_status()`. Every entry point degrades instead of raising — a malformed scorecard or an unreachable DB costs the page its grades, not its catalog. An ungraded component keeps `score=None` and `letter_grade=None`, never `0`/`F`; `assessed` is the flag templates branch on. | (library) | dict / list[dict] |
| Portal blueprint | tools/idp/blueprint.py | `bp` — `/idp/`, `/idp/catalog`, `/idp/scorecards`, `/idp/component/<key>`, `/idp/evidence?component=<key>&rule=<id>`, plus JSON `/idp/api/catalog`, `/idp/api/scorecard`, `/idp/api/component/<key>`, `/idp/api/evidence` and `POST /idp/api/iqe-query`. Declares no `url_prefix` of its own; the registry supplies it. Every read payload (and the page) carries a `tenancy` block from `tools.idp.tenancy.tenant_context()` — scope size, isolation posture and the decision record — because a response silent about its scope invites a tenant's 12 components to be read as the platform's 66. | HTTP | HTML / JSON |
| Portal constants | tools/idp/constants.py | Default scorecard key, IQE wiring for the query widget, catalog columns, status→badge map, letter-grade→badge map, the `Not assessed` label. Deliberately holds no ladder or rule data — that lives in YAML. | (library) | constants |
| Schema dependency probe | tools/idp/db/init_db.py | The portal creates **no** tables. Reports which optional backing tables exist (`developer_scorecards`, `awareness_component_health`, `kg_edges`) in one catalog query, so an absent signal renders as "not measured" rather than as a passing zero. Uses `get_canvas_connection()` per the CLAUDE.md canvas-RLS rule. Public API: `schema_status(conn)`, `init_db()`, `OPTIONAL_TABLES`. | (library) | list[dict] |

Seed queries: `context/iqe/queries/idp/` (catalog overview, canvases failing the
8-point gate, unowned components, components with no E2E spec).
E2E: `tests/e2e/idp_portal.spec.ts`. Unit: `tests/test_idp_portal.py`,
`tests/test_idp_catalog_scorecards.py` (catalog/grade/evidence contract).

### Scorecard schema (`args/scorecards/<key>.yaml`)

| Key | Meaning |
|-----|---------|
| `key`, `name`, `description` | Identity. `key` is required and is what `--scorecard` matches. |
| `collection` | The IQE collection every rule must read. A rule naming a different one is rejected. |
| `entity_key` | Field identifying an entity (default `key`). The evaluator rewrites each rule's SELECT to this, so a rule may project whatever reads best by hand. |
| `evaluation.window` | How long an evaluation stays fresh. Recorded on the report; score history consumes it. |
| `ladder.levels[]` | `name`, `rank` (higher is better, must be distinct), `description`, `color`. |
| `dimensions[]` | `key`, `label`, `description`, `column` (the `developer_scorecards` column a persisted score lands in). Defaults to the five columns that table already has. `unassigned` is reserved. |
| `grading.bands[]` | `letter` + `min`, highest first. Bands the overall and per-dimension scores into an A–F grade. An unassessed score gets **no** letter. |
| `rules[]` | `identifier` (unique), `expression` (an IQE query — the entities it returns are the entities that pass), `weight`, optional `level`, `dimension`, `title`, `failureMessage`, `evidence` (prose naming the source), and optional `filter` (also an IQE query) naming the entities the rule applies to at all. |
| `exemptions` | Mapping of `enabled` / `autoApprove` / `userSpecificNotifications` plus `grants[]`. A bare list is still accepted as the grant list (pre-idp-score-04 shape). Each grant is `identifier` + `entity` + `reason` + `approvedBy` + optional `approvedAt`, `expires`. A grant missing an approver or a reason is **inert** — reported, but waiving nothing. See "Exemptions" below. |

### Scoring vs. the ladder

Every **applicable** rule contributes its `weight` to the entity's score. Only
rules that declare a `level` gate ladder progression: an entity attains a level
when it passes every applicable leveled rule at that rank *and* every rank
below. A rule with no `level` still scores but can never hold an entity back —
that distinction is what makes this a ladder rather than one big pass/fail, and
it is what lets an aspirational check ship immediately instead of stalling every
component behind it. Entities outside a rule's `filter` are `not_applicable` and
drop out of both the score denominator and the ladder.

### Shipped scorecard

`args/scorecards/component-readiness.yaml` — Bronze (registered, routable,
RLS-clean) < Silver (queryable: IQE adapter + seed queries) < Gold (proven: E2E
spec + 8-point gate) < Platinum (owned + probes healthy), plus three scored-only
rules. Every fact it asserts on is measurable today.

### Dimensions, grades and evidence (idp-ui-01)

Each rule declares a `dimension`; each dimension is scored the same way the
overall score is (earned weight over applicable weight) and banded to its own
letter. This is what lets the catalog show *why* a component scores what it
does instead of one opaque number. A rule that declares no dimension lands in a
synthetic `unassigned` bucket rather than being dropped, so an unclassified
rule is visible instead of silently uncounted.

**Unassessed is not zero.** An entity — or a dimension — with no applicable
rule has `score=None`, `letter_grade=None` and `assessed=False`. It renders as
"Not assessed" in a neutral badge, never as `0%` or `F`. `0%` means measured
and failing; `None` means nothing measured it, and collapsing the two asserts a
finding the platform does not have.

**Every verdict is traceable.** Each `RuleOutcome` carries an `Evidence` block:
the IQE expression, its filter, the collection and adapter module, the fact
fields the predicate reads, and this entity's observed value for each. The
`/idp/evidence` page resolves that per rule and **re-runs the query live**
rather than replaying a stored verdict, attaching the raw
`awareness_component_health` rows for probe-derived facts and the per-point
breakdown for the 8-point gate. An empty source set reports `measured: false` —
absent evidence is reported absent, not summarised as a pass.

### Exemptions (Phase: idp-score-04)

A scorecard carrying one unfair rule does not get that rule fixed — it gets the
whole scorecard ignored, and an ignored scorecard is worse than none because it
still reads as governance. An exemption is the pressure valve: it takes ONE
component out of ONE rule.

**An exemption is not a pass.** The component is neither passing nor failing —
the rule stops applying, exactly like a `filter` that does not select it, so the
rule leaves the score's **denominator** instead of paying out its weight.
Crediting a waiver would make waiving a rule the cheapest way to raise a score,
which is the incentive a scorecard exists to remove. (This changed in
idp-score-04; exemptions previously credited their weight.)

**An exempt rule does not hold the ladder.** `RuleOutcome.gating` excludes
`exempt` alongside `not_applicable`, so progression continues past the rung the
waiver was granted on. The vacuous-truth guard still applies: a component with
*nothing* gating left is unranked, not crowned.

**Every exemption names who approved it and why.** Enforced at evaluation time,
not just at write time — a grant missing an approver or a reason is reported as
`INERT` and waives nothing, so the failure mode is "the rule still fails" rather
than "the rule was quietly skipped by nobody in particular". `TBD`-style
placeholders are scrubbed with the registry's `UNOWNED_SENTINELS`.

Grants come from two stores, merged: the scorecard's `exemptions.grants` block
(approved by merging the edit) and the append-only approval log. **The log wins**
for the same (rule, entity) — otherwise revoking a waiver would need a code
change to take effect. `autoApprove` ships **off**; a request sits at `pending`
and waives nothing until approved. With it on, the request and the approval are
still two separate events, so "nobody reviewed this" stays visible, and
`self_approved` is recorded rather than blocked.

The report carries `exemptions.{policy, active, inert, active_count,
inert_count}`, each rule carries an `exempt` count, and each exempt outcome
carries its approver — an exemption is reported, never implicit.

## Delivery intelligence (Phase: idp-intel)

Feeds `/api/sre/dora`. The query is correct and stays untouched — it was simply
starved: measured 2026-08-02 it returned `metrics_assessed: 0` because every
input table was empty.

| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| Delivery events | tools/idp/delivery_events.py | Projects the kanban merge ledger into the three tables the DORA query reads. One `status='done'` task with a `completed_at` (a merge-verified transition) = one `deployment_initiated` audit event, stamped when the change **landed**, not when it was backfilled. A change whose *most recent* `kanban_verifications` row is `failed`/`phantom` also gets `deployment_failed`; `bypassed` does **not** count (an unverified change is not a failed one) and neither does `failure_count > 0` (pre-landing rework). Work-start → landed becomes a `ci_pipeline_runs` row; work-start is `scheduled_at`, falling back to the earliest verification, never `created_at` (that would measure backlog wait). Public API: `collect_changes(conn, days, task_ids)`, `sync_delivery_events(days, dry_run, conn)`, `emit_landing(task_id, days, conn)`, `landing_latency(days, conn)`, `dora_input_status(days, conn)`, `emitted_task_ids(conn)`. `emit_landing` is the at-MERGE-TIME writer (autonomy-act-08) the kanban `--merge` door calls so a landing is not invisible to `detector_findings.ledger_landing` until the 6-hourly sweep (measured p50 4.0h / p95 9.2h / max 96.8h); it dedupes against the sweep through the same `emitted_task_ids` set. `landing_latency` brackets each row's real insertion time by the first non-ledger `audit_trail` id above it, because the row itself is stamped at the landing. Idempotent — emitted task ids are read back out of `audit_trail` and parsed in Python (PG portability rule). Raises `DeliveryEventError`; the batch is rolled back, never half-committed and swallowed. | `--sync \| --status \| --landing <task-id> \| --landing-latency \| --dry-run \| --days N \| --json` | JSON summary |
| Delivery events reflex | tools/genesis/reflexes/idp_delivery_events.py | GREEN-tier Genesis reflex, 6h (`args/genesis_config.yaml: reflexes.idp_delivery_events`), calling `sync_delivery_events(days=7)`. Exists because the endpoint reads a **rolling** 30-day window: a one-off backfill ages out and DORA silently returns to `metrics_assessed: 0`. `metric_value` is deploy events emitted; a cycle with no new merges reports 0 and still succeeds (`gte 0`). | reflex config (`days`, `dry_run`) | `{success, metric_value, details}` |

**`mttr` stays `Not Assessed` after a full sync, by design.** It reads
`sre_incidents`, and this platform has no production incident ledger — nothing
records a service degradation and its restoration. Bug-type tasks and failed
verifications are not production incidents; projecting them would put a rating
on the dashboard that no measurement supports. `tests/test_idp_delivery_events.py::test_mttr_stays_not_assessed`
fails if anyone relaxes the sentinel to make the page look populated.

## Closing the loop (Phase: idp-gap)

`gap_seeder.py` is the half a catalog product cannot ship: a failing rule
becomes a kanban task instead of a red cell someone has to notice. Config is
`args/idp_gap_seeder.yaml`.

| Knob | Effect |
|------|--------|
| `enabled` | Ships **false**. `--seed` is refused until it is flipped (or `--force` is passed), so the caps get proven by a dry run first. |
| `max_tasks_per_component` | Applied **first**, so one badly scoring component cannot consume the run budget and starve the estate. |
| `max_tasks_per_run` | Hard ceiling per run. Measured on the live board: 311 failing rules → 10 tasks. |
| `only_gating_rules`, `include_rules`, `exclude_rules` | Rule selection. Prefer an approved exemption when the intent is "this rule does not apply here" — that is attributed and audited, whereas an exclude is an anonymous config edit. |
| `gate_task_id` | Must end in `-gate-00` or `gate_state()` raises; otherwise the kanban sweeps treat the sentinel as work and complete it. |
| `status`, `priority_by_level`, `default_priority` | `critical` is clamped to `high` in code — a critical card is auto-promoted out of `suggested` by the deadlock-breaker. |

Three invariants, each pinned by `tests/test_idp_gap_seeder.py`:

* **One task per failing rule per component.** `pass`, `exempt` and
  `not_applicable` never seed — an exemption is a decision someone already made.
* **Re-running seeds nothing.** Idempotency key
  `idp-gap:<scorecard>:<component>:<rule>`, stable across runs. Already-seeded
  gaps are filtered out *before* the cap so the first N are not re-offered
  forever while N+1 never lands. The trade: a closed gap that regresses does not
  reseed under its old key — `idp_scorecard_history` is where that shows up.
* **Nothing dispatches without confirmation.** `suggested` **and**
  `depends_on_task_id` → a held `*-gate-00`. Only the dependency edge is enforced
  in code (`_deps_satisfied`); `suggested` alone can be promoted out by the
  deadlock-breaker. Seeding is refused if the gate has already been released.

There is deliberately **no scheduled reflex**. The seeder is CLI-only until an
operator has run a dry run and flipped `enabled` — an autonomous writer behind a
disabled config would be dead weight, and one behind an enabled config is a
decision to make on purpose.
| Engineering standards register | tools/idp/standards.py | The engineering standards register with a lifecycle (icx-coe-01). One entry per standard (id, version, owner role, sources by reference, scope, check-as-code); seeds in `args/engineering_standards.yaml`; status is the replay of the append-only, hash-chained ledger `coe_standard_events` (migration `20261117231010`, in `APPEND_ONLY_TABLES`). Propose is a draft by anyone or an agent; review, adopt and deprecate are a steward's declared steps (`decl-wft-coe-standard-review/-adopt/-deprecate`), never the author's, bound to the entry digest. A standard without a check is a wish: `adopt` refuses an entry whose check resolves to no existing scorecard rule and no named manual evidence step. Seeds are recorded by the labelled bootstrap identity, never a person. Does NOT replace `args/standards_registry.yaml` (the WG 22 citation catalog), which an entry may cite. Public API: `load_register()`, `validate_register()`, `resolve_check()`, `pin_sources()`, `propose()`, `review()`, `adopt()`, `deprecate()`, `seed()`, `register_view()`, `standard_view()`, `chain()`, `replay()`, `builders()`. Raises `StandardRefused(status, code)`. Console `/idp/standards`; MCP `coe_standards` (read), `coe_standard_propose` (draft only); twin `tools/twin_core/adapters/coe_standards.py` (canvas idp). | `--list \| --show <id> \| --validate \| --seed \| --json` | JSON or human table |
| Exemptions that expire | tools/idp/exemptions.py | Scorecard exemptions with a scope and a MANDATORY expiry (icx-coe-02). Scope `rule` / `service` / `standard` / `repo` (`args/coe_records.yaml`); each links to the engineering standards it waives (icx-coe-01 register). A request with no expiry, one not after today, or beyond `max_expiry_days` is refused. An exemption past its expiry FAILS the scorecard (`evaluate` reports `exemptions.gate: fail`) and the CI check (`--check --gate`) until a person renews or revokes it. Granting and renewing are a person's declared steps (`decl-wft-coe-exemption-grant` / `-renew`), never the requester's, bound to `exemption_digest`; revoking is a stop with a reason; `autoApprove` and grants in scorecard YAML are refused. `idp_rule_exemptions` is append-only (triggers, migration `20261118010237`) and hash-chained; `migrate_legacy()` gives approved exemptions with no expiry one, by a labelled bootstrap identity. Public API: `request_exemption()`, `decide_exemption()`, `request_renewal()`, `renew_exemption()`, `revoke_by_key()`, `migrate_legacy()`, `check()`, `exemptions_view()`, `exemption_view()`, `verify_chain()`. Console `/idp/exemptions`; MCP `coe_exemptions` (read), `coe_exemption_request` (draft only); twin canvas idp. | `--list \| --history [rule:component] \| --request rule:component --expires YYYY-MM-DD [--scope] \| --revoke \| --check [--gate] \| --migrate-legacy \| --json` | JSON or human table |
| ADR records | tools/idp/adrs.py | Architecture decision records as signed, versioned records (icx-coe-02). One record per ADR under `docs/reference/adrs/` (front matter: id, title, version, status, section, supersedes, superseded_by, links to platform-model requirements and engineering standards, context, consequences, recorded; the decision as the body) plus `_layout.md`; `docs/reference/adrs.md` is GENERATED (`--write`) and `--check` fails on drift (CI). Migrated losslessly from the flat log (`tests/fixtures/adrs_flat_20261117.md`). Status is the replay of the append-only, hash-chained `coe_adr_events`; propose is a draft by anyone or an agent; accept and supersede are a person's declared steps (`decl-wft-coe-adr-accept` / `-supersede`), never the author's. `--seed` records the records by the labelled bootstrap identity; `--export <ID>` writes a ledger decision back to its record. Public API: `parse_flat()`, `render()`, `check_doc()`, `write_doc()`, `validate_records()`, `propose()`, `accept()`, `supersede()`, `seed()`, `export()`, `adrs_view()`, `adr_view()`, `chain()`, `replay()`. Raises `AdrRefused(status, code)`. Console `/idp/adrs`; MCP `coe_adrs` (read), `coe_adr_propose` (draft only); twin canvas idp. | `--write \| --check \| --validate \| --list \| --show <id> \| --seed \| --export <id> \| --json` | JSON or human table |
| Standards scorecards and conformance bundles | tools/idp/conformance.py | Scorecards per repo against the ADOPTED engineering standards (icx-coe-03), and one `icos-conformance/v1` bundle per repo for ICDEV[OS]. Repos, the standards that apply to each, sources and delivery definitions in `args/coe_conformance.yaml` (ICDEV[IT], ICDEV[OS], ICDEV[FT]). A scorecard-rule standard is scored by machine with the live exemptions applied (an expired one FAILS it); a manual evidence step is `needs_evidence`, never pass; a standard not in force is `not_scored`; nothing measured is `unverified`. Bundle validated against ICDEV[OS]'s contract schema (1.193.0, vendored and pinned) `context/icos/conformance.schema.json`; `content_digest` excludes `produced_at` and `publication`. Prepare (anyone or an agent, decides nothing) then publish (a person's declared step `decl-wft-coe-conformance-publish`, never the preparer's) in the append-only, hash-chained `coe_conformance_events`. Page `/idp/conformance`; MCP `coe_conformance` (read), `coe_conformance_prepare` (draft). Library; CLI is the exporter below |
| Delivery evidence (DORA from declared sources) | tools/idp/dora.py | DORA four keys (deployment frequency, lead time for changes, change failure rate, time to restore) plus the rework rate of AI-assisted deployments, computed PURELY from declared sources: the git history of main (`icdev-it/git-history/v1`, read live or a snapshot; no commit text kept), a CI-run snapshot passed in (`icdev-it/ci-runs/v1`, or `gh run list --json` output) and a board export (`icdev-it/board-export/v1`). Each metric carries window, sample size and source digests; a metric with no data is UNVERIFIED (value null, why), never zero. `python tools/idp/dora.py --repo-path . --ref origin/main --at <date> [--ci f] [--board f] --json` |
| Conformance bundle export | tools/idp/conformance_export.py | `python tools/idp/conformance_export.py --repo it\|os\|ft --out <dir> [--as-of D] [--at T] [--git f] [--ci f] [--board f]` writes `conformance-<repo>.json`, deterministic given its inputs; carries its `publication` only when a person published that exact content. `--published` writes the newest published bundle; `--snapshot` writes the git history read live to the sources dir. Never publishes (icx-coe-03) |
| Golden paths | tools/idp/golden_paths.py | A new service conformant by construction (icx-coe-04). Each path in `args/golden_paths.yaml` declares the engineering standards it satisfies by id and version; the standards that apply are DERIVED (in force in the register, matching the path's repo in `args/coe_conformance.yaml`). `--check` fails CI when a path is behind; `--drift` scaffolds each path into a temporary tree laid over the checkout and judges it with the IDP scorecard (`tools/iqe/adapters/idp.rooted`) and feature_audit, and proves the generated tests red-first. Versions in the append-only, hash-chained `coe_golden_path_events`: proposed and drift-checked by anyone or an agent, published or retired by a person who did not author them (`decl-wft-coe-golden-path-publish` / `-retire`). Page `/idp/golden-paths`; MCP `coe_golden_paths` (read), `coe_golden_path_propose` (draft). |
| Golden path scaffold | tools/cli/scaffold.py | `icdev scaffold service <key> --display-name N [--path service\|model-service] [--out DIR] [--no-register]`: renders `data/templates/services/golden` through the shared template engine, generates the SBOM (and AI-BOM) and a PROPOSED ADR record with the existing generators, and splices the registry, feature_conformance and MCP entries as text (`scaffold_service`). |
| FOCUS cost bundles (FinOps) | tools/finops/focus_bundle.py | FOCUS cost bundles for ICDEV[OS]'s Cloud CoP (osx-cop-05). Reads a FOCUS 1.4 Cost and Usage export (CSV, JSON, JSON lines; config `args/finops_focus.yaml`), validates every row against ICDEV[OS]'s pinned `context/icos/focus-cost.schema.json` `$defs/FocusRow` (one failing row refuses the export), and builds one `icos-focus-cost/v1` bundle exactly as ICDEV[OS] checks it: per declared workload totals (Decimal, six places, half-even), unattributed rows, the schema-digest pin, `content_digest`. Prepare records it in the append-only hash-chained `finops_focus_events`; a person who did not prepare it publishes it (`decl-wft-finops-focus-publish`). `--export F [--at T] [--out F]`, `--published <event\|latest> --out F`, `--verify F`, `--list`. Page `/idp/finops/focus`; MCP `finops_focus` (read), `finops_focus_prepare` (draft). |
| CoP learning paths (FORGE Academy) | tools/idp/cop_tracks.py | FORGE Academy tracks per Community of Practice (icx-cop-01): one per CoP (engineering/AIDLC, AI and data, application, cloud) in `args/academy_cop_tracks.yaml`, each mission on this platform's own patterns, citing files that exist; no cloud-vendor training or certification content. Answers graded on the server against the declared key (never returned); every attempt (`attempted`/`completed`) on the learner's own chain in the append-only, hash-chained `cop_academy_events`; a random pseudonym per learner in `cop_academy_learners`. xAPI statements derived from the ledger alone: pseudonymous `account` actor, ADL `completed` or `progressed` (completion false), object `urn:icdev:academy:path:<id>`, deterministic UUIDv5 ids. One `icos-cop-academy/v1` batch, claiming `INTERNAL` from `xapi.classification` (icx-cop-02; missing or unknown refused), validated against ICDEV[OS]'s schema (draft 1.194.0, vendored and pinned) `context/icos/cop-academy-statements.schema.json`; prepare (anyone or an agent, decides nothing) then publish (a person's declared step `decl-wft-cop-academy-xapi-publish`, never the preparer's); the publication (`icdev-cop-academy-publication/v1`, PROPOSED) beside it. Page `/idp/cop-tracks`; twin `cop.academy` on the idp twin; MCP `cop_academy` (read), `cop_academy_xapi_prepare` (draft). Library; CLI is the exporter below |
| CoP xAPI batch export | tools/idp/cop_xapi_export.py | `python tools/idp/cop_xapi_export.py --published --out <dir>` writes the newest published batch (`icos-cop-academy.json`) and its publication (`icos-cop-academy.publication.json`); `--verify <dir> [--ledger]` checks both against the pinned schemas, the digest, the separation and the ledger (exit 1: does not verify); `--preview [--at T]` the unpublished batch, deterministic. Never publishes (icx-cop-01) |
