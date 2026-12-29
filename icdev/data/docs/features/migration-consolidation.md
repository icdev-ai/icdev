# CUI // SP-CTI
# Migration consolidation -- one home: the Migration Canvas

**Decision (operator, 2026-11-30):** ICDEV[IT]'s cloud migration was split over four overlapping subsystems --
`tools/migration_canvas/` (the most complete: inventory, network, cutover, validation, waves, the
`icdev.migration_bom/1` export and the ICDEV[TBM] estimate import), `tools/govlift/`, `tools/migration/` and
`tools/mdc/` -- with three wave planners. They are CONSOLIDATED into the Migration Canvas. This page is the map:
every capability, CLI, route, page, table and test of the other three, and where it lives now.

Rules the move keeps:

* **One wave planner** -- `tools/migration_canvas/wave_planner.py` (`auto_assign_waves`, pure `plan_waves`): readiness
  bands, then a server never lands in a wave earlier than one it depends on; cycles move together and are reported
  (fixed in PR #2628). Nothing else decides wave membership.
* **Never drop data.** No table is dropped or renamed. A table whose writer is retired keeps its rows; nothing writes
  it any more (said per table below).
* **Readiness never reports "met" without evidence** (PR #2628): `workflow/readiness.py` keeps that behaviour and
  `tests/test_migration_money.py` still holds it.
* **The TBM contracts are unchanged**: `migration_bom.py` (the `icdev.migration_bom/1` export) and the estimate import
  via `ICDEV_TBM_MIGRATION_ESTIMATES` (`tools/modernization/tbm_estimate.py`) are not touched by any step here.
* **Shims only for an external caller.** A dashboard URL, a REST route or a file path in a workflow template another
  system stores is external; an in-repo import is not, so in-repo callers move and no import shim is left behind.

Order of work (each step merged green before the next):

| Step | What | Status |
|------|------|--------|
| 1 | this map; `tools/mdc/` and `tools/migration/` folded into `tools/migration_canvas/workflow/`; both packages retired | PR #2653 |
| 2 | `tools/govlift/` folded into `tools/migration_canvas/govlift/`; its wave generator retired in favour of the canvas planner | this PR |

## 1. `tools/migration/` -- retired

Four Studio workflow steps behind the `mdc` (Migration Canvas) entry of `tools/studio/canvas_bridge.py`. They read
only canvas tables (`mc_*`, `migration_designs`); no table of their own. No MCP tool, no route, no page.

| Was | Does | Canvas home | Verdict |
|-----|------|-------------|---------|
| `tools/migration/discovery_scanner.py` | Markdown discovery report from canvas tables; snapshot to `mc_assessments` (`discovery`) | `tools/migration_canvas/workflow/discovery.py` | **moved** |
| `tools/migration/wave_planner.py` | Exports `WAVE_PLAN.yaml` + `terraform.tfvars` from `mc_wave_plans` / `mc_migration_waves`. Plans nothing -- it only formats the waves already decided | `tools/migration_canvas/workflow/wave_export.py` | **moved, renamed** (it is an export, not a planner) |
| `tools/migration/migration_executor.py` | Ansible playbook + inventory + runbook; runbook to `mc_runbooks` | `tools/migration_canvas/workflow/runbook_export.py` | **moved, renamed** (it executes nothing) |
| `tools/migration/validator.py` | Validation checklist + `validate.py`; findings to `mc_assessments` (`validation`) | `tools/migration_canvas/workflow/validation.py` | **moved** |

Fixed on the way: the Studio runner (`tools/studio/workflow_runner.py`) passes `--run-id` to every step, and these
four rejected it (argparse exit 2), so the `mdc` bridge workflow could not run a step. They now accept `--run-id`
and `--canvas`.

Callers moved: `tools/studio/canvas_bridge.py` (`mdc` steps), `tools/canvas_compliance/posture.py` (comment naming
the `validation` writer), `tools/dashboard/assistant_config.py` (`/migration-intel` pointed at `tools/migration/`; it
belongs to `tools/migration_intelligence/`), `args/self_root_census.txt` (the sites now use
`icdev.core.paths.repo_root`, so they left the census), `tools/lint/pg_portability_baseline.json`, the manifest.

Tests: `tests/test_script_bootstrap_import_order.py` (list entry), `tests/test_compliance_posture_rail_03.py`
(docstring), `tests/test_migration_consolidation.py` (new).

## 2. `tools/mdc/` -- retired

The tool steps of `args/workflow_templates/mdc_workflow.yaml` (the 12-step MDC pipeline). No MCP tool, no route, no
page. Tables `mdc_inventory` (migration 132) and `mdc_readiness` (migration 133).

| Was | Does | Canvas home | Verdict |
|-----|------|-------------|---------|
| `tools/mdc/readiness_checker.py` | Landing-zone / IAM / SCT / compliance-gate readiness from `mdc_readiness` evidence; NOT ASSESSED without it (PR #2628) | `tools/migration_canvas/workflow/readiness.py` | **moved**, behaviour unchanged |
| `tools/mdc/iac_generator.py` | Terraform / Ansible / validation-script templates for the landing zone | `tools/migration_canvas/workflow/iac.py` | **moved** |
| `tools/mdc/inventory_scanner.py` | "Inventory": read `mdc_inventory` metrics, and with none recorded reported invented defaults (12 apps, 48 servers, 8 DBs, a 7R split) and a fourth wave estimate (`ceil(apps / 5)`) | `workflow/discovery.py` (reads what the canvas actually holds) | **dropped as duplicate** -- a step that reports fabricated counts is worse than none |
| `args/workflow_templates/mdc_workflow.yaml` step 1 | Inventory Scan -> `tools/mdc/inventory_scanner.py` | Discovery -> `tools/migration_canvas/workflow/discovery.py` | repointed |
| step 2, step 3 | `tools/mdc/readiness_checker.py`, `tools/mdc/iac_generator.py` | `workflow/readiness.py`, `workflow/iac.py` | repointed |

Tables: `mdc_readiness` is still READ (it is the readiness evidence) and is still the place a person records it.
`mdc_inventory` is no longer read or written by anything; it and its rows stay (no migration drops it).

Tests: `tests/test_migration_money.py` (readiness: NOT ASSESSED without evidence, newest evidence wins) now imports
`tools.migration_canvas.workflow.readiness`.

## 3. `tools/govlift/` -- folded in (step 2)

GovLift is a full DoD IL4 migration tool: its own blueprint, 10 pages (6 + 4 detail), 19 REST handlers, an IQE adapter, a registry
entry (`args/component_registry.yaml`, key `govlift`, flag `ICDEV_GOVLIFT_ENABLED`), RBAC roles and 15 tables.
Step 2 moved the code to `tools/migration_canvas/govlift/`, every module and the blueprint, with no shim left at `tools/govlift/` (every importer was in-repo); the URLs `/govlift/*` and `/api/govlift/*`, the IQE
collections `govlift.*` and the `govlift_*` tables are external contracts (bookmarks, e2e suites, operator scripts,
the audit trail) and keep their names.

| Was | Does | Canvas home | Verdict |
|-----|------|-------------|---------|
| `map_assessor.py` | AWS MAP readiness scoring over 7 dimensions (business, operational, platform, security, people, process, data) + strategy recommendation | `migration_canvas/govlift/map_assessor.py` | **move** (unique: the canvas has 7R/CAM, not MAP) |
| `runbook_engine.py` | Runbook templates, runbooks, step execution, rollback trigger (`govlift_runbook_*`) | `migration_canvas/govlift/runbook_engine.py` | **move** (unique: executable runbooks; the canvas's `mc_runbooks` are documents) |
| `marketplace.py` | Publish / approve / reject / download runbook templates (`govlift_marketplace_items`) | `migration_canvas/govlift/marketplace.py` | **move** |
| `stig_checker.py` | DISA STIG checks per workload, CAT I/II/III, quick scan, checklist validation (`govlift_stig_checks`) | `migration_canvas/govlift/stig_checker.py` | **move** (unique; read by `canvas_compliance/posture.py` and `notification_service/alert_service.py` by TABLE) |
| `audit_engine.py` | NIST AU append-only log (`govlift_audit_log`, in `APPEND_ONLY_TABLES`) | `migration_canvas/govlift/audit_engine.py` | **move** |
| `rbac.py` | GovLift roles (AC-2/3/6), referenced by `dashboard/auth.py` and migration 247 | `migration_canvas/govlift/rbac.py` | **move** |
| `integrations.py` | ServiceNow / Splunk / ... interface registry + health (`govlift_integrations`, `args/govlift_config.yaml`) | `migration_canvas/govlift/integrations.py` | **move** |
| `rollback_engine.py` | Rollback events (`govlift_rollback_events`) | `migration_canvas/govlift/rollback_engine.py` | **move** (the canvas's wave backout section is a plan, this is the record of a rollback) |
| `performance_benchmark.py` | CLI load benchmark of the GovLift routes | `migration_canvas/govlift/performance_benchmark.py` | **move** |
| `workload_scanner.py` | Workload CRUD (`govlift_workloads`) | `migration_canvas/govlift/workload_scanner.py` | **move** -- GovLift's workload register; same idea as canvas inventory, different data, so not merged by this card |
| `wave_planner.py` | Wave CRUD and summary (`govlift_waves`); decides no membership | `migration_canvas/govlift/waves.py` | **move, renamed** (a register, not a planner) |
| `auto_wave_planner.py` | The third wave planner: groups by business unit, sorts by MAP score / risk / size; ignores dependencies. No caller (no route, CLI, MCP tool or test) | `migration_canvas/wave_planner.py` | **dropped as duplicate** -- the canvas planner is the one planner |
| `migration_executor.py` | Migration job tracking start / complete / rollback (`govlift_migrations`) | `migration_canvas/govlift/migration_executor.py` | **move** |
| `constants.py`, `db/init_db.py`, `db/seed_demo.py`, `blueprint.py` | enums + CHECK constraints, 15-table init, synthetic demo seed, Flask blueprint | `migration_canvas/govlift/` | **move**; `tools/dashboard/app.py` registers the blueprint from there |

Pages (blueprint, kept at their URLs): `/govlift`, `/govlift/workloads`, `/govlift/waves`, `/govlift/executor`,
`/govlift/stig`, `/govlift/audit`, and detail pages `/govlift/{workloads,waves,migrations,stig}/<id>`. Templates
`tools/dashboard/templates/govlift/*.html` stay where Flask finds them. Eight templates
(`assess`, `compliance`, `marketplace`, `recovery`, `runbooks`, `runbook_detail`, `runbook_execute`, `simulate`) have
no route today; they are left as they are -- wiring them is a product decision, not part of this move.

REST (kept): `/api/govlift/overview`, `/api/govlift/workloads[/<id>/status|/assign-wave]`,
`/api/govlift/waves[/<id>/status]`, `/api/govlift/migrations[/<id>/start|complete|rollback]`,
`/api/govlift/stig[/scan/<workload_id>|/<id>/status]`, `/api/govlift/audit`, `/api/govlift/integrations`,
`/govlift/api/iqe-query`.

Tables (all kept, all still written by the moved code): `govlift_workloads`, `govlift_waves`, `govlift_migrations`,
`govlift_stig_checks`, `govlift_audit_log`, `govlift_integrations`, `govlift_rollback_events`,
`govlift_compliance_artifacts`, `govlift_ato_boundaries`, `govlift_supply_chain_risks`, `govlift_runbook_templates`,
`govlift_runbooks`, `govlift_runbook_executions`, `govlift_runbook_step_results`, `govlift_marketplace_items`.

Other callers that move with it: `tools/iqe/adapters/govlift.py` (reads tables; unchanged), `tools/canvas/ontology_bridge.py`
and `tools/ontology/ontology_catalog.py` (constants), `tools/dashboard/auth.py` (roles comment), the manifest.

Tests: `tests/test_govlift_marketplace.py`, `tests/test_govlift_runbook_engine.py`, `tests/test_stig_minimal.py`,
`tests/test_stig_workload_validation.py`, `tests/test_cvx_sql_03_canvas_init_rls.py`; e2e `tests/e2e/e2e_govlift_lifecycle.py`,
`tests/e2e/canvases_extended.spec.ts`, `tests/e2e_ui_full_coverage.py` (URLs, unchanged).

## 4. What stays where it was

* `tools/migration_canvas/wave_planner.py` -- the one wave planner.
* `tools/migration_canvas/migration_bom.py`, `tools/modernization/tbm_estimate.py`, `seven_r_assessor.py` -- the
  ICDEV[TBM] contract surface (PR #2628, #2629), unchanged.
* `tools/migration_intelligence/` (`/migration-intel`) -- portfolio migration intelligence, a different job; not part of
  this consolidation.

## 5. Known red outside this move

`tests/test_govlift_runbook_engine.py` (17 errors: `govlift_runbooks` has no `steps_count` column in a fresh init) and
`tests/test_stig_minimal.py::test_validate_workload_checklist` fail identically before and after the move; both files are
ungated (`args/ci_test_backlog.txt`). The move does not change them -- fixing them is its own card.
