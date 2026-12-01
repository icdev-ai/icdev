# E2E Smoke Suite — Report

- **Task:** task-e2e-b9c1df05
- **Generated:** 2026-11-30
- **Commit under test:** d30bc157a (origin/main, Merge PR #2615)
- **Target:** http://localhost:5050 (live dashboard, PostgreSQL `icdev`)

## 1. Route smoke — PASS

`python tools/testing/route_smoke.py --all`: **88/88 OK** (78 nav routes + 10 API endpoints).

## 2. Playwright E2E (chromium, 1 worker) — FAIL

| Metric | Count |
|--------|-------|
| Scheduled | 899 |
| Passed | 839 |
| **Failed** | **24** |
| Skipped | 19 |
| Did not run | 17 |
| Wall time | 49.2m |

Versus the previous run (task-e2e-8d4d509e, 2026-11-29): 808 → 839 passed, 44 → 24 failed.
The missing-PG-table and `store_publisher` `os.O_DIRECTORY` failures from that run no longer show up.
Results captured to `.logs/build.ndjson` (`capture_playwright`, rc=1). Raw output: `.tmp/pw_out.txt`.

### Root-cause clusters

| Cluster | Tests | Symptom |
|---------|-------|---------|
| Engineering CoE journeys | 5 (coe_conformance, coe_exemptions_adrs, coe_golden_paths, coe_journey, coe_standards) | `page.click` 10s timeout, then `waitForRequest: Test ended`; coe_conformance: element not found |
| Credited-write conformance | 9 (feature_conformance_writes x5, modernisation_writes x4) | click timeouts, or the expected write is never sent; route-id console text not found |
| ICDEV[OS] enterprise publish flows | 4 (evidence_collectors, store_publisher, vuln_discovery, factory_builds) | click timeouts; factory_builds seed fails with `AibomError: no_weights — the model's adapter directory is not there` (`tools/factory_builds/aibom.py:122`) |
| DIC workspace | 2 (dic_workspace_decisions, dic_workspace_two_reviewers) | `locator.click` timeout |
| Other | 4 | chat right panels INTEL tab click timeout; SIPA QUARANTINE assess `apiRequestContext.post` 120s timeout; kanban 9-stage stepper click timeout; network config-map wizard click timeout |

### Failing tests (all 24; the task asked for at most 20)

1. chat_right_panels.spec.ts:88 — INTEL tab renders content structure after load
2. coe_conformance.spec.ts:89 — score, see evidence and unverified, prepare, refuse the preparer, publish…
3. coe_exemptions_adrs.spec.ts:122 — request, refuse the requester, grant, expire, fail, renew; ADRs
4. coe_golden_paths.spec.ts:82 — see a path meet its standards, fall behind a new one, propose…
5. coe_journey.spec.ts:125 — propose and adopt a standard, bring a golden path up to it…
6. coe_standards.spec.ts:100 — propose, review, adopt, see it in force with its history…
7. dic_workspace_decisions.spec.ts:165 — three changes accepted in one session, with no reload
8. dic_workspace_two_reviewers.spec.ts:141 — a second reviewer's page learns, stale decision refused
9. evidence_collectors.spec.ts:73 — see the observations, refuse…, publish, see the report…
10. factory_builds.spec.ts:76 — build and sign on the page… (seed: AibomError no_weights)
11. feature_conformance_writes.spec.ts:81 — ACE: stop all, resume, turn auto on and off
12. feature_conformance_writes.spec.ts:108 — ACE: suggest a name, preview, create, then delete the profile
13. feature_conformance_writes.spec.ts:128 — ACE: chat, run an eval and re-run a session, ask IQE
14. feature_conformance_writes.spec.ts:145 — ACE: a suggested team is confirmed and declined
15. feature_conformance_writes.spec.ts:254 — the conformance page shows each route named by id
16. integrity_backdoor_quarantine.spec.ts:40 — assess fixture -> verdict is QUARANTINE (120s POST timeout)
17. kanban_pipeline.spec.ts:92 — board UI renders the 9-stage stepper for the task
18. migration_network_config_map.spec.ts:87 — full lifecycle: create session, import config, map…
19. modernisation_writes.spec.ts:71 — 7R: assess an application, then record the strategy
20. modernisation_writes.spec.ts:94 — AI-Ify: scan, accept the PRD, dry-run, send to Kanban…
21. modernisation_writes.spec.ts:130 — Process-Ify: launch a process, clean up old runs…
22. modernisation_writes.spec.ts:166 — Modernisation: waves, approve a cloud-native job…
23. store_publisher.spec.ts:76 — prepare and sign on the page, refuse the preparer, publish…
24. vuln_discovery.spec.ts:81 — register, authorise, discover, prove, patch, review…

## 3. Artifacts

- Screenshots / traces / error-context: `.tmp/test_runs/playwright-artifacts/`
- HTML report: `npx playwright show-report`

## 4. Notes

- The run wrote its fixtures into the live `icdev` database. Nothing pointed it at a throwaway
  database (`ICDEV_PG_DATABASE=icdev_e2e`).
