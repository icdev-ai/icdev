// CUI // SP-CTI
// ICDEV™ Playwright Configuration
// Native browser test runner for E2E testing

import { defineConfig, devices } from '@playwright/test';
import path from 'path';
import { logEnvironmentDiagnostics } from './globalSetup';
import { resolveBaseUrl } from './tests/e2e/fixtures/base_url';
import { webServerDatabaseEnv } from './tests/e2e/fixtures/e2e_database';

// Root is always the directory that contains this config file — immune to cwd changes.
const ROOT = __dirname;

// Suffix for this invocation's report + artifact paths (dwo-vv-03-d5).
//
// The reporter's outputFile / outputFolder and `outputDir` are fixed paths, and
// Playwright CLEARS outputDir on every run. So two `npx playwright test` calls in
// one CI job — the shared sweep, then the opt-in DWO V&V specs — silently
// overwrite each other's results.json and wipe each other's traces, and the
// uploaded artifact ends up describing only whichever ran last. Setting
// ICDEV_PW_RUN_TAG gives an invocation its own set of paths; unset (the default,
// and every local run) the paths are exactly what they were.
const RUN_TAG = process.env.ICDEV_PW_RUN_TAG ? `-${process.env.ICDEV_PW_RUN_TAG}` : '';

// Port the dashboard under test listens on.
//
// `reuseExistingServer` means an already-running dashboard on this port is used
// instead of starting one. That is convenient and was also a trap: a local run
// silently attached to whatever dashboard happened to be up — a different
// database, and without ICDEV_AUTH_BYPASS, so every mutating request came back
// 403 CSRF_FAILED and looked like a product defect. Overriding the port gives a
// run its own isolated server:
//
//   ICDEV_DASHBOARD_PORT=5090 ICDEV_PG_DATABASE=icdev_e2e npx playwright test
//
// That database override is honoured -- see `webServerDatabaseEnv` below.
// It silently was not before qa-fail-6a87916931be3793.
//
// The variable is read by resolveBaseUrl() below; there is deliberately no
// second binding for it here, so the port and the base URL cannot disagree.

// Base URL under test — and ONE VARIABLE WAS ANSWERING TWO QUESTIONS
// (qa-fail-e2e-baseurl-01).
//
// `ICDEV_DASHBOARD_URL` means "how does a process reach the dashboard", and
// `.env` set it to `http://host.docker.internal:5050` — deliberately, and
// correctly, for an agent running INSIDE a container. This config then read the
// same variable as the URL a test runner ON the host navigates to, which that
// value can never be. Every `page.goto` burned the full 30s navigationTimeout
// and died with net::ERR_CONNECTION_TIMED_OUT. MEASURED, same three specs,
// nothing else changed: 43 of 45 FAILED on host.docker.internal:5050 against
// 14 passed / 1 failed on localhost:5050.
//
// `ICDEV_E2E_BASE_URL` is the answer to the SECOND question only, so a
// deployment can keep the container gateway for agents and still run the suite:
//
//   ICDEV_E2E_BASE_URL=http://localhost:5050 npx playwright test
//
// `ICDEV_DASHBOARD_URL` is still honoured after it — pointing the suite at a
// remote dashboard that way is a legitimate use and removing it would break
// setups that do. What stops a wrong value costing 838 test failures is not
// precedence but globalSetup's reachability assert, which fails the run ONCE
// and names this exact case.
// The precedence itself lives in tests/e2e/fixtures/base_url.ts, because a
// SECOND copy of it in the specs is what produced qa-fail-a5dbf266dfb0ce4a: a
// run setting BOTH variables bootstrapped auth at the origin this line picked
// and issued the specs' requests at the origin theirs picked, so no cookie rode
// along and every mutating request came back 403 CSRF_FAILED.
const DASHBOARD_URL = resolveBaseUrl();

/**
 * ICDEV™ Playwright Test Configuration
 *
 * Aligns with existing playwright-mcp-config.json settings:
 * - Chromium headless, 1920x1080 viewport, video recording
 *
 * Run: npx playwright test
 * Run specific: npx playwright test tests/e2e/dashboard_health.spec.ts
 * Report: npx playwright show-report
 */
const config = defineConfig({
  testDir: path.resolve(ROOT, 'tests/e2e'),
  // Wired as the documented hook, but the report is emitted at config load
  // instead (see below) — Playwright skips globalSetup for `--list`.
  globalSetup: path.resolve(ROOT, 'globalSetup.ts'),
  timeout: 60000, // cold-start server + beforeEach login flows need >30s
  // Sequential for Gov/DoD audit traceability. UNCHANGED, and deliberately so:
  // CI parallelises this suite by SHARDING it across jobs (`--shard=k/N`), not
  // by raising `workers` inside one job. Order within a shard therefore stays
  // deterministic and every spec still runs exactly once — the traceability
  // property is about a spec's execution being reproducible, and splitting the
  // suite across runners does not weaken that, whereas interleaving specs in
  // one process would.
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  // Single worker for deterministic execution order — WITHIN a shard. Do not
  // raise this to parallelise: the specs share one dashboard server and one
  // database per job, so concurrent workers would contend on both. Scale by
  // adding shards (each gets its own server and its own PostgreSQL container),
  // not by adding workers to a shard.
  workers: 1,
  reporter: [
    ['list'],
    ['json', { outputFile: path.resolve(ROOT, `.tmp/test_runs/playwright-results${RUN_TAG}.json`) }],
    ['html', { outputFolder: path.resolve(ROOT, `.tmp/test_runs/playwright-report${RUN_TAG}`), open: 'never' }],
  ],
  outputDir: path.resolve(ROOT, `.tmp/test_runs/playwright-artifacts${RUN_TAG}`),

  use: {
    baseURL: DASHBOARD_URL,
    trace: 'on-first-retry',
    screenshot: 'on',
    video: 'on',
    viewport: { width: 1920, height: 1080 },
    headless: true,
    actionTimeout: 10000,
    navigationTimeout: 30000,
  },

  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        // Use a SYSTEM-INSTALLED browser instead of Playwright's downloaded
        // Chromium. Enclaves that cannot pull the ~267MB browser bundle can
        // still run E2E against the Chrome or Edge already on the box:
        //
        //   ICDEV_PLAYWRIGHT_CHANNEL=chrome    (or msedge / chrome-beta / msedge-dev)
        //   ICDEV_PLAYWRIGHT_EXECUTABLE=C:/Program Files/.../chrome.exe
        //
        // Unset (the default) keeps bundled Chromium, so connected machines and
        // CI are unaffected. See docs/ops/airgap-runbook.md §11.
        ...(process.env.ICDEV_PLAYWRIGHT_CHANNEL
          ? { channel: process.env.ICDEV_PLAYWRIGHT_CHANNEL }
          : {}),
        ...(process.env.ICDEV_PLAYWRIGHT_EXECUTABLE
          ? { launchOptions: { executablePath: process.env.ICDEV_PLAYWRIGHT_EXECUTABLE } }
          : {}),
      },
    },
    // firefox and webkit removed for demo run — chromium covers all functional checks
  ],

  // Dashboard server configuration
  // Always configure webServer so Playwright starts the app when needed.
  // reuseExistingServer:true means: if that port is already up, skip start —
  // set ICDEV_DASHBOARD_PORT to get an isolated server instead (see the note above).
  // Set ICDEV_NO_SERVER=1 to disable (e.g. when an external server manages lifecycle).
  webServer: process.env.ICDEV_NO_SERVER ? undefined : {
    command: `python ${path.resolve(ROOT, 'tools/dashboard/app.py')}`,
    url: DASHBOARD_URL,
    reuseExistingServer: true,
    timeout: 60000,
    cwd: ROOT,
    env: {
      ICDEV_GOVCON_ENABLED: 'true',
      // e2p-back-03: this env no longer pins SQLite.
      //
      // It applies only when Playwright starts the dashboard itself. CI sets
      // ICDEV_NO_SERVER=1, so `webServer` is undefined there and the job's own
      // ICDEV_STORAGE_BACKEND=postgresql governs — CI has always exercised the
      // primary backend. A local run used to pin `sqlite` plus
      // ICDEV_ALLOW_SQLITE_SERVER (which opts past the boot guard in
      // tools/db/backend_guard.py), so ~800 tests ran against the fallback:
      // no PG-only defect was visible, and the run depended on data/icdev.db,
      // which nothing maintains and which has drifted before.
      //
      // Both lines are now gone, so the backend comes from .env like every
      // other entry point — PostgreSQL. Nothing is pinned here on purpose: a
      // config that hardcoded a database would either point every developer at
      // the canonical one or need credentials in the repo.
      //
      // e2p-back-01 — MEASURED, so the switch is not a guess:
      //
      //   full suite on PostgreSQL   732 passed, 55 failed, 25 skipped (41.5m)
      //
      // The same ten specs holding most of those failures, run on each backend
      // with nothing else changed:
      //
      //   SQLite       166 passed, 51 failed
      //   PostgreSQL   172 passed, 45 failed
      //
      // So the ~55 local failures are PRE-EXISTING and backend-independent —
      // PostgreSQL fixes six of them and breaks none. Sampling the errors agrees:
      // they are 403s and timeouts on an onboarding overlay, not SQL. The local
      // suite's gap versus CI is real and still unexplained, but it is not the
      // backend, and it is not a reason to keep running on the fallback.
      //
      // POINT LOCAL RUNS AT A THROWAWAY DATABASE. The suite writes fixtures --
      // running it against the canonical `icdev` leaves them there, and that is
      // a live source of the E2E residue seen on this board. CI uses a
      // disposable container for exactly this reason. Either form works:
      //
      //   python tools/db/bootstrap_pg.py                      # once
      //   ICDEV_PG_DATABASE=icdev_e2e npx playwright test
      //   ICDEV_DATABASE_URL=postgresql://.../icdev_e2e npx playwright test
      //
      // THE FIRST FORM USED TO REDIRECT NOTHING (qa-fail-6a87916931be3793).
      // `.env` sets `ICDEV_DATABASE_URL`, and every connection site in
      // `tools/db/storage.py` reads the DSN FIRST -- the discrete
      // `ICDEV_PG_DATABASE` is consulted only when no DSN is present. Measured
      // 2026-09-05 with exactly those variables exported, `current_database()`
      // answered `icdev`. The operator believed they were isolated and ran
      // ~840 tests' worth of fixture writes into the canonical board.
      //
      // `webServerDatabaseEnv()` is what makes the documented command true: it
      // clears the DSN (to an EMPTY STRING, which is present-but-falsy, so
      // `load_dotenv(override=False)` cannot put `.env`'s DSN back) and lets
      // the discrete name win. It hardcodes NO database, host or credential --
      // the values are the operator's own -- and it returns {} when nothing was
      // asked for, so a plain local run is unchanged.
      //
      // AND IT IS NO LONGER TAKEN ON TRUST: globalSetup asserts the server is
      // actually on the requested database, MEASURED via `current_database()`
      // through /api/health. That also closes the `reuseExistingServer` hole,
      // where attaching to an already-running canonical dashboard ignored this
      // env entirely and nothing said so.
      //
      // THIS ENV REACHES THE SERVER AND NOTHING ELSE (qa-fail-679a43311f34d5c9).
      // `webServer.env` is applied to the dashboard PLAYWRIGHT STARTS. A spec
      // that spawns its OWN ICDEV python process -- the DIC workspace seed
      // fixture, the second dashboard `dwo_restart_durability` starts, the
      // gateway `dwo_trigger_linkage` starts -- inherited the ambient
      // `ICDEV_DATABASE_URL` instead, so the documented recipe above put the
      // SERVER on `icdev_e2e` and those writers on the canonical `icdev`: the
      // spec failed reading a database it had not seeded, and its fixture rows
      // landed on the board while this run printed a tick. Every such spawn now
      // builds its environment from tests/e2e/fixtures/subprocess_env.ts, which
      // wraps the SAME function used here; the census in
      // tests/test_e2e_subprocess_isolation.py refuses a new one that does not,
      // and globalSetup MEASURES that writer by spawning a probe rather than
      // inferring it from this one. `confirmed` now requires every writer --
      // a check that covers one and reports clean is the defect, not the fix.
      ...webServerDatabaseEnv(),
      ICDEV_AAC_ENABLED: 'true',
      ICDEV_CUI_BANNER_ENABLED: 'true',
      ICDEV_MISSION_CANVAS_ENABLED: 'true',
      ICDEV_AUTH_BYPASS: 'true',
      // nav-sec-01: local E2E server opts into dev auto-login explicitly now
      // that merely having ICDEV_DASHBOARD_API_KEY set no longer authenticates.
      ICDEV_DASHBOARD_DEV_AUTOLOGIN: 'true',
      ICDEV_OPS_HUB_ENABLED: 'true',
      // NOC Operations Canvas — required by tests/e2e/noc_canvas.spec.ts (cnr-ops-02).
      // Registry default_enabled is false; without this the noc_canvas blueprint
      // never registers and every /noc route 404s / redirects.
      ICDEV_NOCC_ENABLED: 'true',
      ICDEV_MIGRATION_CANVAS_ENABLED: 'true',
      ICDEV_INNOVATION_ENABLED: 'true',

      // ── Parity with the CI E2E job's env ────────────────────────────────
      //
      // These mirror .github/workflows/icdev-ci.yml jobs.e2e.env, which set
      // sixteen variables this config did not. The PG connection vars from that
      // block are deliberately NOT copied: they belong in .env, and hardcoding a
      // database here is what the note above warns against. If you add a flag to
      // the CI job, add it here too, or a local run stops predicting CI.
      //
      // Honest scope: adding these did NOT fix the local failures (measured —
      // 45 failed before and after on the same ten specs). They are here because
      // a local run diverging from CI on sixteen flags is wrong on its own, not
      // because they were the cause of anything. See e2p-back-01 in the note
      // above `webServer` for what the failures actually are.
      ICDEV_ACE_ENABLED: 'true',
      // icx-cnf-08: the e2e-only test role that offers "Turn auto on" (honoured only under tests/).
      ICDEV_ACE_E2E_ROLES_DIR: path.resolve(ROOT, 'tests/e2e/fixtures/ace_roles'),
      // icx-mdz-05: the team capacity the modernisation seed declares for its synthetic app (honoured only under tests/).
      ICDEV_MODERNISATION_CAPACITY_E2E: path.resolve(ROOT, 'tests/e2e/fixtures/.mdz05_capacity.yaml'),
      // osx-cap-02: the SYNTHETIC source the data discovery export page declares (honoured only under tests/; as in CI).
      // qa-fail-973b8c0b322036b3: without it the local server declared no source, so the spec's
      // [data-source="syn-track-export"] button never rendered.
      ICDEV_DISCOVERY_SOURCES_E2E: 'tests/e2e/fixtures/discovery_sources.yaml',
      // osx-cop-02: the SYNTHETIC AI components the AI-BOM export page declares (honoured only under tests/; as in CI).
      ICDEV_AIBOM_SOURCES_E2E: 'tests/e2e/fixtures/aibom_sources.yaml',
      // osx-cop-05: the FOCUS cost bundles page reads its exports from the directory cop05_seed.py fills (as in CI).
      ICDEV_FINOPS_FOCUS_DIR: path.resolve(ROOT, 'tests/e2e/fixtures/.cop05_focus'),
      // icx-ent-03: the throwaway P-256 key the signed-factory-builds seed writes (honoured only under tests/e2e/fixtures/).
      ICDEV_FACTORY_BUILDS_E2E_KEY: path.resolve(ROOT, 'tests/e2e/fixtures/.ent03_factory_key.pem'),
      // icx-coe-03: the conformance page reads the delivery sources coe03_seed.py writes, never live git
      // (qa-fail-b51009045c4f96df: without these the local server graded the live checkouts, the sample
      // sizes could never match the seed, and the first grade did not render inside the spec's 60 s).
      ICDEV_COE_SOURCES_DIR: path.resolve(ROOT, 'tests/e2e/fixtures/.coe03_sources'),
      ICDEV_COE_LIVE_GIT: '0',
      // icx-cnf-08: the canvases the audited features live on (as in CI's e2e env).
      ICDEV_CORTEX_ENABLED: 'true',
      ICDEV_DIC_ENABLED: 'true',
      ICDEV_TWIN_OBSERVATORY_ENABLED: 'true',
      ICDEV_AIIFY_ENABLED: 'true',
      ICDEV_AIML_CANVAS_ENABLED: 'true',
      ICDEV_AISG_ENABLED: 'true',
      ICDEV_SLIDES_ENABLED: 'true',
      // Explicitly OFF in CI — leaving them unset locally lets a registry
      // default flip them on and change which routes exist.
      ICDEV_NDC_ENABLED: 'false',
      ICDEV_NETWORK_ENABLED: 'false',
      // Canvas-local stores stay on SQLite even in CI: these are separate
      // per-canvas databases, not the platform backend this card switched.
      AIMC_STORAGE_BACKEND: 'sqlite',
      MC_STORAGE_BACKEND: 'sqlite',
      SC_STORAGE_BACKEND: 'sqlite',
    },
  },
});

// tsh-e2e-01-d1: print the local-vs-CI environment diff before anything runs.
//
// Called here rather than left to `globalSetup` because Playwright does not run
// globalSetup for `npx playwright test --list` — and listing is exactly the
// cheap command you reach for when a local run disagrees with CI. Reading the
// values back off `config` keeps the report describing the config that is
// actually in force instead of a second copy of it that could drift.
//
// Silence with ICDEV_E2E_ENV_DIAG=0; diff against a real CI run's snapshot with
// ICDEV_E2E_ENV_BASELINE=<path to e2e-env-diagnostics.json>.
const webServer = config.webServer as { env?: Record<string, string> } | undefined;
logEnvironmentDiagnostics({
  root: ROOT,
  webServerEnv: webServer?.env,
  webServerActive: !!webServer,
  dashboardUrl: DASHBOARD_URL,
});

export default config;
// CUI // SP-CTI
