# CUI // SP-CTI

# Every decision step and modernisation record held to its item (icx-sec-02)

icx-sec-01 held twin threads to their item and closed the existence oracle (`docs/features/icx-sec-01-thread-oracles.md`).
It left four things open: modernisation records had no owner, `/decisions` listed every step to every signed-in person,
vulnerability-discovery targets had no org, and a service scaffolded on a golden path declared no rule for its steps.
This card closes them with the same mechanism: a reader `{id, role, clearance, org}` (read fresh from the person's row,
`governance.thread_reader()`), a rule per item, and for a hidden item exactly the answer a missing one gets.

## Projects carry a tenant

`projects.tenant_id` and `mc_projects.tenant_id` (migration `20261203000000_projects_tenant`; `init_icdev_db.py`
`PROJECT_TENANT_ALTER_SQL`; the migration canvas's `_GAP_FILL_ALTER`). An existing project gets its creator's tenant
from `dashboard_users`. A new project is stamped with the signed-in person's org (`signed_in_org()`): intake's
simulation project, intake's build pipeline (captured when the build is launched, since the worker has no request),
and `project_create.create_project` (new `tenant_id` argument; from the CLI, none). A CAM project made for a legacy
application (`refactor_jobs.project`) takes that application's project's tenant.

**An item with no tenant** (a CLI project, a seed, a step a machine proposed) is the single tenant's (`default`) on a
single-tenant install and no one's on a shared one (`ICDEV_SAAS_MODE` / `ICDEV_MULTI_TENANT`):
`tools/saas/auth/middleware.py item_org`, the same mapping `effective_org` gives a person with no tenant. On a
single-tenant install there is one org, so nothing crosses a tenant; nothing is written that depends on how the
install is run.

## Modernisation records (`tools/modernization/visibility.py`)

| Record / thread kind | Held to |
|---|---|
| `legacy_app` | its project: the reader's org is the project's, cleared for the project's and the row's marking |
| `mdz_assessment`, `migration_plan` | their legacy application's project, and their own marking |
| `mc_refactor_job` | its CAM project's tenant and marking; a CAM project with none made for a legacy application (`mcp-<app id>`) is that application's |
| `aiify_decision` | its DECIDER's org (the decision names a person and their reason), for a reader cleared for its source's marking. The sources (innovation, creative, research feeds; roadmaps) have no owner of their own |
| `vulnresearch` | its target's org (below) |

## Decision steps: each template declares its item rule

Every template under `args/workflow_hitl_templates/` names `item:` (`tools/workflow_hitl/item_rules.py`), and
`declared.validate_template` refuses one with none or an unknown one. The one rule serves:

* `GET /decisions/api/steps`: only the steps whose item the reader may see, filtered before anything is counted;
* `POST /decisions/api/steps/<id>/decide`: a step the reader may not see is refused `404 unknown_step` with the same
  body as a step that does not exist, before anything about its state is said;
* MCP `workflow_decision_steps`: an agent, in no org, sees only platform registers' steps;
* the twin's `wf_step:<id>` threads.

| Rule | Templates |
|---|---|
| `platform` | CoE standards, ADRs, golden paths, conformance; CoP academy; ICDEV's own AI-BOM |
| `factory_build`, `store_package`, `objective_evidence` | as in icx-sec-01 |
| `idp_exemption`, `studio_workflow` | the row's tenant and marking, as their own threads |
| `mdz_assessment`, `mdz_capacity`, `mdz_process`, `mdz_ivv`, `mc_refactor_job` | the legacy application's project (7R strategy, capacity review, process review, survivor IV&V, CAM refactor) |
| `aiify` | AI-Ify promotion: the proposer's org, cleared for the source |
| `vr_target`, `vr_patch` | vulnerability target authorisation, findings publication, patch review: the target's org |
| `opener_org` | items with no owner of their own: Cortex, ACE, AI-Ify scan deletion, data discovery, FinOps, and every service scaffolded on a golden path. The step is the org of whoever opened it (proposed it, or took it in one action) |

A golden-path service (`data/templates/services/golden/`) now declares `item: opener_org`. Its page and decide route
pass the signed-in reader, and its MCP `items` tool passes an agent reader, so an agent sees no one's proposal.

## Vulnerability-discovery targets have an org

A registration records `org`, the registrant's signed-in org (it is inside the content digest the authoriser reads).
`tools/vulnresearch/targets.visible`: the reader's org is the target's, cleared for CUI. The page, `/api/targets` and
the IQE collections list only the reader's org's targets (an in-process caller sees all). Every route that names a
target or a finding the reader may not see is RUN on an id that does not exist, and the caller's id is put back in
the answer (`blueprint._held`), so the answer is the unknown id's byte for byte, whatever the route checks first.

## Still open

* The ACE engine's own thread kinds (`ace_instance`, `ace_trust`, `ace_event`, `ace_grant`) resolve for anyone
  holding an id: ACE has no tenant of its own. Its decision steps are held (`opener_org`).
* `audit_trail` is held to its marking only, not to a project's tenant.
* Migration `166_tenant_id_not_null.sql` names `projects.tenant_id NOT NULL`. That column did not exist until this
  card, and it stays nullable here: a CLI project has no tenant.

Tests: `tests/test_icx_sec_02_item_rules.py`.
