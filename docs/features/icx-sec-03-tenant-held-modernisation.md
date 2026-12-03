# CUI // SP-CTI

# Modernisation, the vulnerability twin and decision steps held to their tenant everywhere (icx-sec-03)

icx-sec-02 (`docs/features/icx-sec-02-item-rules.md`) gave projects a tenant and held the twin's threads to it. An
independent review of that PR (#2656) found surfaces that still crossed tenants. This card closes them with the same
mechanism: a reader `{id, role, clearance, org}` read fresh from the person's own row (`governance.thread_reader()`),
the item rules in `tools/modernization/visibility.py`, and, for a hidden item, exactly the answer an unknown one gets.

## Modernisation records on every surface

A legacy application, an assessment, a plan (and its tasks, progress and IaC artifacts) and a CAM project with its
refactor jobs are their project's tenant's, within the reader's clearance for the project's and the row's marking.

* **Lists, counts and statistics are filtered before anything is counted, paged or summed** with
  `visibility.visible_ids(kind, ids, reader)`: one connection, each project and application looked up once, fail
  closed. This covers the Modernisation page's application list, `GET /api/migration/{stats,assessments,plans}`
  (and the may-plan refusals the assessments page shows), `/api/executive/*`, `/api/migration-cost/*`,
  `/api/iac/{stats,artifacts}`, the CAM project lists and the migration chat advisor's project choice.
* **A route that names an item runs on an id that does not exist when the reader may not see it**
  (`visibility.held`, the `vulnresearch._held` pattern), and puts the caller's id back in the answer. The answer is
  then the unknown id's byte for byte, and nothing is written: every
  `/migration-canvas/api/modernisation/apps/<app_id>/...` route (including the capacity, process and IV&V
  decisions), `/refactor-jobs/<job_id>/approve`, `/api/migration/plans/<id>[/progress]`,
  `/api/migration/assessments/<id>/strategy`, `/api/migration/assess` (the assessor never runs on a hidden
  application), `/api/iac/artifacts/<id>`, `/api/migration-cost/comparison`, and the CAM `/projects/<project_id>`
  routes. Signed out, every item reads as unknown (the strategy route used to answer 401 for an existing assessment
  and 404 for an unknown one).
* **MCP:** the modernisation read tools (`modernisation_seven_r`, `_waves_jobs`, `_wave_schedule`, `_survivor_ivv`,
  `_cloud_native`, `_bundle`, `_features`) and `aiify_promotions` read as an agent in no org
  (`gap_handlers._mdz_agent`), so an agent sees no tenant's application and a hidden one answers as an unknown one.

## The vulnerability discovery twin

`tools/vulnresearch/twin.twin_evidence(reader)`: with a reader, that reader's targets only; without one (the recorded
platform observation the observatory and MCP read) the synthetic benchmark only, every other target counted in
`held_back` with no id, name or finding. A chain problem or a measurement is its target's. `GET /vulnresearch/api/twin`
is judged per reader (`VulnResearchTwin.judge_for`, never recorded) and refuses no reader with 401, as the factory
builds, store and evidence twins do.

A recorded envelope served to a reader -- the observatory's `/twin-observatory/governance` and `/api/governance`, and
MCP `twin_governance` (its replay too) -- keeps a finding on a held thread kind only when that reader may follow the
thread (`governance.held_envelope`); the rest are counted in `extra.held_back`. The verdict and coverage stay the
platform's.

## Decision steps

* `declared.list_steps` reads the ledger a page of whole steps at a time (every row of each step), filters by the
  reader and the status, and only then applies the limit, paging on until it has `limit` steps or the ledger runs out.
  Another tenant's busy ledger can no longer push the reader's own steps off `/decisions/api/steps`, and a different
  `limit` says nothing about hidden steps.
* `declared.spend(..., reader=)` treats a step whose item the reader may not see exactly as one that does not exist,
  before saying anything about its state, surface or payload. The Cortex REST gate passes the caller: a person as
  their row says, a service key in its key's tenant (or, with none, the org a tenant-less item is of).

## A project's tenant

`create_project` takes, in order: the tenant given; the signed-in org inside a request; `ICDEV_CLI_TENANT` (the tenant
the CLI is configured for; `--tenant` on `project_create.py`). With none, a single-tenant install records none (read as
its one tenant's) and a **shared install refuses** before anything is written. `created_by` is now the signed-in person
inside a request, so a later backfill can find their tenant; from the CLI it stays `icdev-cli`.

### Assigning a project's tenant (runbook)

Migration 20261203000000 gave an existing project its creator's tenant, but CLI projects record `created_by =
icdev-cli`, so on a shared install most of them belong to no one. Their tenant is never guessed:

```bash
# 1. see which projects record no tenant
python tools/project/project_tenant.py --list-unassigned --json
# 2. an admin assigns one, with a reason (refused: not an active admin, a tenant no person belongs to,
#    an unknown project, no reason, or a project that already has a tenant without --reassign)
python tools/project/project_tenant.py --assign <project id> --tenant <tenant> \
    --by <admin user id or email> --reason "<why this project is this tenant's>" --json
```

The change and its `audit_trail` row (`project_updated`, action `project_tenant_assigned: <project> -> <tenant>`,
details with the tenant before and after, the admin and the reason) are written in one transaction. The `--by` admin is
named, not authenticated: the tool runs with database access, as every operator CLI does, and the audit row records who
was named.

## Still open

* The migration canvas's own records beyond CAM projects and refactor jobs (app inventory, sessions, phases, SOPs)
  carry no tenant; the CAM chat's `/components` with no project still lists inventory unfiltered.
* `tools/mcp/modernization_server.py` (the operator's stdio tools that register, analyse, assess and plan by explicit
  id) runs as an in-process caller, like the CLI.
* The recorded modernisation twin's summary counts are platform totals (no item named), as the other platform twins'
  `held_back` counts are.

Tests: `tests/test_icx_sec_03_tenant_held.py` (each clause fails on the code before this card),
`tests/test_icx_sec_03_ambient.py` (SQLite and the PG tier).
