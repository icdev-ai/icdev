# CUI // SP-CTI

# Playwright E2E Full Smoke — 2026-12-07, second run (task-e2e-8bc8a163)

Route smoke gate and the full Playwright suite, run as the
`[AUTO-RUN] Playwright E2E Suite — full smoke` card prescribes.
Successor to [`e2e-full-smoke-2026-12-07.md`](e2e-full-smoke-2026-12-07.md) (task-e2e-88443395,
which could not complete step 2).

Tree under test: `380bcab22` (origin/main at dispatch).

## Results

| Step | Outcome |
|---|---|
| 1. Route smoke (`route_smoke.py --all`) | **PASS — 88/88** checks, 0 failures |
| 2. Full E2E (`npx playwright test tests/e2e/ --project=chromium --reporter=line`) | **911 tests: 892 passed, 1 failed, 18 skipped** (34.2m, exit 1) |
| 3. `capture_playwright(returncode=1, stdout=...)` | Captured to the build log |

## The one failure, and its re-run

- `ace_event_dispatch.spec.ts:70` — *ACE event feed and auto-dispatch › stop all auto needs a
  reason, then takes effect at once*
  - Failed at line 85: `#ace-auto-stopstate` expected to contain `STOPPED`, received
    `Auto-dispatch runs where granted.` (5s timeout). The preceding assertion
    (`#ace-auto-msg` contains `All auto-dispatch stopped`) passed, so the stop was accepted
    but the state label had not re-rendered within the timeout.
  - **Re-run alone it passes**: `ace_event_dispatch.spec.ts` was 3/3 passed in 18.2s.
  - Classification: an intermittent timing failure on the state label, not a broken page.
    The run was too short to show a pattern, so no fix was attempted.

## Side effect checked

This run was **not isolated**. globalSetup measured both the server and the subprocess
on `icdev` (via `ICDEV_DATABASE_URL`) and warned that the suite writes its fixtures there.
`icdev_e2e` still does not exist on this host (see the predecessor record for the
unblock steps). The only test known to change live control state is the one above: it
stops all ACE auto-dispatch and then resumes it. Afterwards, `GET /api/ace/auto-dispatch`
returned `stop_all.stopped = false`, reason `e2e: icx-ace-01 resume check`, so
auto-dispatch is running. Fixture rows in other tables were not surveyed.

## Artifacts

| What | Where |
|---|---|
| Screenshots | `.tmp/test_runs/screenshots/` |
| Failure screenshot/video | `.tmp/test_runs/playwright-artifacts/ace_event_dispatch-ACE-eve-853d6-n-then-takes-effect-at-once-chromium/` |
| HTML report | not produced: `--reporter=line` replaces the config's reporters |

The run rewrote the tracked `.tmp/pw_out.txt` and
`playwright/screenshots/xrv-cost-04-spend-panel.png`. That is output churn, so both were
restored and not committed. The dispatcher also auto-registered a `task-` card in
`args/projects.yaml`. That edit is outside this task's scope, so it was reverted.
