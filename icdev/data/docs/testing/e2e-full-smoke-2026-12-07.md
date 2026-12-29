# CUI // SP-CTI

# Playwright E2E Full Smoke — 2026-12-07 (task-e2e-88443395)

Route smoke gate and the full Playwright suite, run as the
`[AUTO-RUN] Playwright E2E Suite — full smoke` card prescribes.
Successor to [`e2e-full-smoke-2026-10-10.md`](e2e-full-smoke-2026-10-10.md).

Tree under test: `80211ee56` (origin/main at dispatch).

## Results

| Step | Outcome |
|---|---|
| 1. Route smoke (`route_smoke.py --all`) | **PASS — 88/88** (78 nav routes + 10 API endpoints), 0 failures |
| 2. Full E2E (`npx playwright test tests/e2e/ --project=chromium --reporter=line`) | **NOT COMPLETED: blocked on the isolation database.** See below. |
| 3. `capture_playwright(...)` build log | **Not captured.** No complete run exists to record, and a capture from a partial or failed launch would write a false `playwright_run` row into the append-only `build.ndjson`. |

This was attempt #3. Attempts #1 and #2 failed as `no_commits`.

## Why step 2 did not complete

### Launch 1: the card's command as written, stopped at test 12 of 911

Run exactly as the card states, the suite attached to the **live** dashboard and the
**canonical** database. globalSetup measured both writers:

```
base URL     : http://localhost:5050   (server: playwright-managed)
✓ E2E database confirmed (server): measured on 'icdev' (via ICDEV_DATABASE_URL)
✓ E2E database confirmed (subprocess): measured on 'icdev' (via ICDEV_DATABASE_URL)
Running 911 tests using 1 worker
```

The E2E suite writes fixtures. Earlier runs left fixture cards on the canonical board,
and the runner later dispatched them. So this launch was stopped after 12 tests. The
stop targeted the exact PIDs: the `npx` launcher 20520 with `taskkill /T`, which also
ended the Playwright CLI 3460, its runner 7104 and the browser children. No other
process was touched. The 2026-10-10 record noted that stopping only the bash wrapper
leaves node running, which is why the stop went by PID.

The 12 tests that ran against `icdev` were `ace_event_dispatch` (3), `activity_feed` (4),
`agents_page` (4) and `ai_ify` (1). Only one of them writes:
`ace_event_dispatch › stop all auto needs a reason, then takes effect at once`. It
stops all ACE auto-dispatch and then resumes it. **Its effect was checked afterwards
on the live board.** `GET /api/ace/auto-dispatch` returns
`stop_all.stopped = false`, last set at `2026-12-08 00:56:07` with reason
`e2e: icx-ace-01 resume check`. Auto-dispatch is running, and that test left no stop
in place. Other tables were not surveyed.

### Launch 2: isolated, refused at webServer start

Relaunched with the isolation env that `playwright.config.ts` and card
`qa-fail-6a87916931be3793` document:

```
ICDEV_DASHBOARD_PORT=5093 ICDEV_E2E_BASE_URL=http://127.0.0.1:5093 ICDEV_PG_DATABASE=icdev_e2e
```

The playwright-managed server on :5093 exited with code 1:

```
FATAL:  database "icdev_e2e" does not exist
Error: Process from config.webServer was not able to start. Exit code: 1
```

`icdev_e2e` does not exist on this host's PostgreSQL. Two obstacles block creating it:

- `python tools/db/bootstrap_pg.py` loads schema into an **existing** database. It never
  issues `CREATE DATABASE`, so with `ICDEV_PG_DATABASE=icdev_e2e` it fails with the same
  `does not exist`.
- `CREATE DATABASE icdev_e2e` as the configured `icdev` role fails with
  `permission denied to create database`. The role has no `CREATEDB`.

Creating it needs a superuser or a `CREATEDB` role. No such credential is configured
here, and none was guessed.

## To unblock (operator, once)

```bash
# as a PG superuser (e.g. postgres):
psql -c "CREATE DATABASE icdev_e2e OWNER icdev"
# then load the schema into it:
ICDEV_DATABASE_URL= ICDEV_PG_DATABASE=icdev_e2e python tools/db/bootstrap_pg.py
```

After that, launch 2's command runs the suite isolated. globalSetup will refuse the run
unless the server measures `icdev_e2e`.

Card fix worth making: step 2 should carry the isolation env, not the bare command. As
written, the command targets the canonical board whenever `.env` sets
`ICDEV_DATABASE_URL`. The 2026-10-10 record found the same thing.

## Last full result on record (prior attempt, 2026-12-03)

An earlier attempt of this task finished a full run at about 16:16 local on 2026-12-03,
against an older tree than the one above. Its summary block, read from
`.tmp/pw_out.txt` before this attempt overwrote that file:

- **911 total: 874 passed, 5 failed, 20 skipped, 12 did not run** (51.3m, exit 1)
- Failing tests (all ICDEV[OS] prepare / refuse-preparer / publish flows, plus one
  modernisation credited write):
  1. `aibom_export.spec.ts:69` — AI-BOM export to ICDEV[OS] (osx-cop-02)
  2. `data_discovery_export.spec.ts:71` — Data discovery export to ICDEV[OS] (osx-cap-02)
  3. `factory_builds.spec.ts:76` — Signed factory builds published by another person (icx-ent-03)
  4. `finops_focus.spec.ts:70` — FOCUS cost bundles prepared and published (osx-cop-05)
  5. `modernisation_writes.spec.ts:71` — 7R: assess an application, then record the strategy (icx-mdz-01)

Which database that run used was not recorded, and its diagnostics header is gone, so
whether it was isolated is **unknown**. Given the missing `icdev_e2e`, it most likely
ran against the canonical `icdev`. Treat it as indicative only: it is not a result for
`80211ee56`, and it was not captured to `build.ndjson`.

## Artifacts

| What | Where |
|---|---|
| Route smoke output | console of this session (88/88 OK) |
| Aborted live-run output (12 tests) | `.tmp/pw_out_aborted_live.txt` in the task worktree (gitignored, disposable) |
| Screenshots | `.tmp/test_runs/screenshots/` |
| HTML report | not produced: `--reporter=line` replaces the config's `json`/`html` reporters |

The tracked `.tmp/pw_out.txt` and `playwright/screenshots/xrv-cost-04-spend-panel.png`
were rewritten by test runs. That is output churn, so both were restored and not committed.
