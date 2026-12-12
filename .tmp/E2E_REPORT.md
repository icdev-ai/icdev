# E2E Full Smoke — task-e2e-8a96ed17 (2026-12-11)

## Step 1 — Route smoke
`python tools/testing/route_smoke.py --all` -> PASS, 88/88 checks OK (`.tmp/route_smoke_out.txt`).

## Step 2 — Playwright (chromium, tests/e2e/, 1 worker, 52.5 min)
| Passed | Failed | Skipped | Total |
|--------|--------|---------|-------|
| 884    | 1      | 26      | 911   |
Exit code 1 (`.tmp/pw_exitcode.txt`), raw output `.tmp/pw_out.txt`.

### Failing tests
1. `tests/e2e/canvases_extended.spec.ts:105` — Canvases Menu — Feature-gated (soft check) ›
   Cloud App Projects (/migration-canvas/projects) — not a 500 error
   - `apiRequestContext.get: Timeout 10000ms exceeded`.
   - Reproduced by hand: the route returns HTTP 200 but takes 9.6–11.0 s (4 samples), so it sits right on the
     10 s request timeout. It is a page latency defect, not a 500. The companion "no traceback in body" test passed.

The previous run's failure (`migration_network_config_map.spec.ts:87`, task-e2e-c77c37a6) passed this time.

### Resolution of the failure (retry attempt 2)
Cause: the hub opened one or two database connections PER PROJECT to judge visibility. Already fixed on main by
`de20a8cae` (PR #2906), which landed after this run's base commit. No second fix was written.
With origin/main merged into this branch and the worktree's own code served on :5090 (same live database):
- `/migration-canvas/projects`: 0.64 s, 0.12 s, 0.11 s (was 9.5-11.1 s on :5050 the same hour).
- `canvases_extended.spec.ts` (the failing spec, whole file): 94 passed, 0 failed.
The full suite was NOT re-run after the merge; the 884/1/26 totals above are the full-run result.
The live :5050 dashboard still runs a checkout without the fix and will keep failing this test until it is updated.

## Step 3 — Build log
`capture_playwright(returncode=1, stdout=...)` called successfully.

## Artifacts
- Screenshots: `.tmp/test_runs/screenshots/` (340 files)
- Failure screenshot/video: `.tmp/test_runs/playwright-artifacts/canvases_extended-Canvases-bd455--projects-—-not-a-500-error-chromium/`
- HTML report: `npx playwright show-report`
