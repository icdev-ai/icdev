# E2E Full Smoke — task-e2e-c77c37a6 (2026-12-09)

## Step 1 — Route smoke
`python tools/testing/route_smoke.py --all` -> **PASS, 88/88 checks OK** (78 pages + 10 API endpoints).
Raw output: `.tmp/route_smoke_out.txt`.

## Step 2 — Playwright (chromium, `tests/e2e/`)
Full run produced by attempt #1 of this task in this worktree (output `.tmp/pw_out.txt`, 53.1 min).
Attempt #1 ran the suite but committed nothing; this attempt reuses that run rather than spending another hour.

| Result  | Count |
|---------|-------|
| Passed  | 884   |
| Failed  | 1     |
| Skipped | 26    |
| Total   | 911   |

Exit code: 1 (`.tmp/pw_exitcode.txt`).

### Failing tests
1. `tests/e2e/migration_network_config_map.spec.ts:87` — Network Migration Wizard — Config Mapping Lifecycle ›
   full lifecycle: create session, import config, map, apply, preview, download
   - Full run: assertion at line 283 — body did not contain `Skipped: 1` after clicking Skip on proposal row 4
     (`Approved: 1` / `Rejected: 1` passed; the skip decision tally was not rendered within the fixed 1 s wait).
   - Isolated rerun (`.tmp/pw_rerun_netmig.txt`): **also fails**, earlier — line 137,
     `page.waitForResponse` timed out at 10 000 ms waiting for `POST /migration-canvas/api/network-migration`.
     The spec's own comment notes that route performs a synchronous Telegram notify (10 s timeout) plus a KG
     update before responding, so the default 10 s wait races it.
   - Classification: fails in both runs at different points -> not a one-off flake; two timing races in one
     spec (create-POST latency vs. 10 s wait; fixed `waitForTimeout(1000)` before the decision tally).
     Not fixed here (out of scope for a smoke-run task).

## Step 3 — Build log
`capture_playwright(returncode=1, stdout=<pw_out.txt>)` called successfully.

## Artifacts
- Screenshots: `.tmp/test_runs/screenshots/`
- Failure trace/video: `.tmp/test_runs/playwright-artifacts/migration_network_config_m-7808e--map-apply-preview-download-chromium/`
- HTML report: `npx playwright show-report`
