# E2E Full Smoke — task-e2e-148e7d2d (2026-12-12)

## Step 1 — Route smoke
`python tools/testing/route_smoke.py --all` -> PASS, 88/88 checks OK (`.tmp/route_smoke_out.txt`).

## Step 2 — Playwright (chromium, tests/e2e/, 1 worker, 55.2 min)
| Passed | Failed | Skipped | Total |
|--------|--------|---------|-------|
| 884    | 1      | 26      | 911   |

Exit code 1 (`.tmp/pw_exitcode.txt`), raw output `.tmp/pw_out.txt`.
Target: the live dashboard on :5050 (database `icdev`), NOT this branch's code.

### Failing tests
1. `tests/e2e/canvases_extended.spec.ts:105` — Canvases Menu — Feature-gated (soft check) ›
   Cloud App Projects (/migration-canvas/projects) — not a 500 error
   - `apiRequestContext.get: Timeout 10000ms exceeded`. Same single failure as task-e2e-8a96ed17.

### Cause
- The route answers HTTP 200 on :5050 but takes 10.2, 10.6 and 11.2 s, over the 10 s request timeout.
- Fixed on main by `de20a8cae` (PR #2906). The main checkout that :5050 serves does not contain it: it is
  87 commits behind origin/main (HEAD 023c0ccb7, 2026-12-08).
- This branch's own code on :5090 (same database): the whole failing spec, 94 passed, 0 failed.
- No product change is needed. The main checkout must be brought up to date and the dashboard on :5050 restarted;
  until then this card will keep reporting this failure.

## Step 3 — Build log
`capture_playwright(returncode=1, stdout=...)` ran without error.

## Residue
The suite wrote its fixtures into the live `icdev` database (no throwaway database was requested).
It also leaves one `args/ace/roles/cnf08_e2e_profile_*.yaml` per run in the main checkout: 17 there now, the
newest (`1797078499400`) written during this run. Not removed.

## Artifacts (local, in this worktree)
- Screenshots: `.tmp/test_runs/screenshots/` (340 files)
- HTML report: `npx playwright show-report .tmp/test_runs/playwright-report`
