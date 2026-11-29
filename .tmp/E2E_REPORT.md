# E2E Smoke Suite — Report

- **Task:** task-e2e-8d4d509e (retry #2)
- **Generated:** 2026-11-29
- **Commit under test:** 7264d059e (origin/main, Merge PR #2613)
- **Target:** http://127.0.0.1:5050 (external live dashboard, PostgreSQL backend)

## 1. Route smoke — PASS

`python tools/testing/route_smoke.py --all` re-run 2026-11-29 15:17 EST: **88/88 OK, exit=0**
(78 nav routes + 10 API endpoints). Output: `.tmp/route_smoke_out.txt`.

## 2. Playwright E2E (chromium) — FAIL

The suite run is from attempt #1 of this task (finished 14:42 EST on the same commit). It was
not re-run in this attempt. Output: `.tmp/pw_out.txt`.

| Metric | Count |
|--------|-------|
| Scheduled | 899 |
| Passed | 808 |
| **Failed** | **44** |
| Skipped | 28 |
| Did not run | 19 |
| Wall time | 26.2m |

Results captured to `.logs/build.ndjson` (`capture_playwright`, rc=1).

### Root-cause clusters

| Cluster | Tests | Cause |
|---------|-------|-------|
| Missing PG tables (environment) | 8 (coe_* x5, evidence_collectors, factory_builds, + coe seed reuse) | Seed fixtures raise `psycopg2.errors.UndefinedTable`: `coe_standard_events` (5), `ec_events`, `fb_events`. Migrations for the CoE / evidence-collector / factory-build features are not applied to the live PG. |
| Windows-only bug | 1 (store_publisher) | `tools/store_publisher/synthetic.py:45 _put` used `os.O_DIRECTORY`, which does not exist on Windows (`AttributeError`). **Fixed on main since this run** by PR #2614 (`qa-fail-store-publisher-o-directory`). |
| Workflow Studio / WEX UI | 10 (wex_e2e_lifecycle x9, workflow_lifecycle x1) | `locator.click` / `page.click` 10s timeouts on tabs/panels; the studio UI elements are not reachable. |
| Credited-write conformance | 14 (feature_conformance_writes x9, modernisation_writes x5) | `page.waitForRequest: Test ended` / click timeouts; the page does not send the expected write. |
| Other | 11 | chat right panels (GOV/INTEL tabs, sidebar switching), ACE (stop-all reason, coworker launch x2 — one `apiRequestContext.post` 120s timeout), DIC workspace x2, SIPA quarantine, kanban 9-stage stepper, network config-map wizard, vuln_discovery. |

### Failing tests (first 20 of 44)

1. ace_event_dispatch.spec.ts:70 — stop all auto needs a reason, then takes effect at once
2. chat_right_panels.spec.ts:62 — GOV tab renders content structure after load
3. chat_right_panels.spec.ts:88 — INTEL tab renders content structure after load
4. chat_use_case_flows.spec.ts:77 — right sidebar tab switching does not throw JS error
5. coe_conformance.spec.ts:89 — score, see evidence and unverified, prepare, ... publish
6. coe_exemptions_adrs.spec.ts:122 — request, refuse the requester, grant, expire, ... supersede an ADR
7. coe_golden_paths.spec.ts:82 — see a path meet its standards, ... publish
8. coe_journey.spec.ts:125 — propose and adopt a standard, bring a golden path up to it, ...
9. coe_standards.spec.ts:100 — propose, review, adopt, ... deprecate
10. coworker_lifecycle.spec.ts:140 — POST /api/ace/launch with valid problem returns instance_id
11. coworker_lifecycle.spec.ts:321 — edge: launch with single-word problem → instance_id returned
12. dic_workspace_decisions.spec.ts:165 — three changes accepted in one session, with no reload
13. dic_workspace_two_reviewers.spec.ts:141 — a second reviewer's page learns, and their stale decision is refused
14. evidence_collectors.spec.ts:73 — see the observations, refuse nothing-determinable ...
15. factory_builds.spec.ts:76 — build and sign on the page, refuse the preparer, publish, ...
16. feature_conformance_writes.spec.ts:60 — ACE: launch from /coworker, approve its checkpoint, abort it
17. feature_conformance_writes.spec.ts:81 — ACE: stop all, resume, turn auto on and off
18. feature_conformance_writes.spec.ts:108 — ACE: suggest a name, preview, create, then delete the profile
19. feature_conformance_writes.spec.ts:128 — ACE: chat, run an eval and re-run a session, ask IQE
20. feature_conformance_writes.spec.ts:145 — ACE: a suggested team is confirmed and declined from its chat card

The remaining 24 are at the end of `.tmp/pw_out.txt`: feature_conformance_writes x4, integrity_backdoor_quarantine,
kanban_pipeline, migration_network_config_map, modernisation_writes x5, store_publisher, vuln_discovery,
wex_e2e_lifecycle x9, workflow_lifecycle x1.

## 3. Artifacts

| Artifact | Path |
|----------|------|
| Screenshots | `.tmp/test_runs/screenshots/` (321 files) |
| Per-failure error context | `.tmp/test_runs/playwright-artifacts/*/error-context.md` |
| HTML report | `npx playwright show-report` |
| Raw output | `.tmp/pw_out.txt` |
| Route smoke | `.tmp/route_smoke_out.txt` |
| Build log | `.logs/build.ndjson` (event `playwright_run`) |
