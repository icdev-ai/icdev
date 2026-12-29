# Migration drift re-derivation — task-det-5a30e678a3

Evidence for detector finding `5a30e678a3477493` (`migration_drift`, autonomy-dep-01),
re-derived by `task-det-5a30e678a3-d1` on **2026-12-01 ~21:10 -05:00**.
Detector, threshold and window were NOT edited.

## Verdict

**The set has changed: the finding no longer reproduces.** The detector reports
`state: current`, `pending_count: 0` (437 on branch, 437 applied). All 14 versions the
finding named (20261114162849 ... 20261129164035) are now in `schema_migrations` on the
target database, applied at 2026-11-29 15:12 -05:00 (20:12 UTC) — about 53 minutes after
the finding was first seen (2026-11-29 19:19:49 UTC). The `detector_findings` row is
already `status = cleared` (`cleared_at` 2026-12-01 00:24:23 UTC, `seen_count` 1).

## Target database identity

Measured from the process that ran the detectors (credentials not recorded):

| Field | Value |
|---|---|
| Host machine | `CHUON` (Windows PC) |
| `ICDEV_STORAGE_BACKEND` | `postgresql` |
| Connection (`ICDEV_DATABASE_URL`, parsed) | host `localhost`, port `5432`, database `icdev` |
| Server-side check | `current_database()` = `icdev`, `inet_server_addr()` = `::1`, port 5432, PostgreSQL 19.0 on x86_64-windows |
| SQLite path (`ICDEV_DB_PATH`) | not set — SQLite not in use |
| `python -m icdev.core.context --check` | domain `it`; database declared `['icdev', 'icdev_e2e']`, observed `icdev`; identity **MATCH** |
| `schema_migrations` | 437 rows, newest `applied_at` 2026-12-01 20:02:34 -05:00 |

**Is this the live deployment database?** Development moved to the Omarchy laptop on
2026-10-19, so this was checked rather than assumed. This PC PG is the database the
**live board** on this host uses: the kanban scheduler, PR watcher and genesis daemon are
running here, this task (`task-det-5a30e678a3-d1`, `in_progress`) and its parent finding row
exist in it, and migrations were applied to it as recently as 2026-12-01 20:02 -05:00. It is
NOT a worktree database (no `ICDEV_DB_PATH`, PG `icdev` not `icdev_e2e`). Whether the Omarchy
laptop's own database carries the same set was NOT measured from here — the laptop stack
is a separate deployment and this report says nothing about it.

## The 14 named versions — applied state on the target DB

| Version | Name | applied_at |
|---|---|---|
| 20261114162849 | wf_declared_decisions | 2026-11-29 15:12:04-05 |
| 20261114163435 | twin_governance_observations | 2026-11-29 15:12:04-05 |
| 20261114175314 | cortex_audit_hash_chain | 2026-11-29 15:12:05-05 |
| 20261115114944 | ace_event_dispatch | 2026-11-29 15:12:05-05 |
| 20261117231010 | coe_standard_events | 2026-11-29 15:12:05-05 |
| 20261118010237 | coe_exemptions_adrs | 2026-11-29 15:12:05-05 |
| 20261118024513 | coe_conformance_events | 2026-11-29 15:12:05-05 |
| 20261118070149 | coe_golden_path_events | 2026-11-29 15:12:05-05 |
| 20261118231119 | vr_events | 2026-11-29 15:12:05-05 |
| 20261119040000 | ec_events | 2026-11-29 15:12:05-05 |
| 20261122003636 | fb_events | 2026-11-29 15:12:05-05 |
| 20261122112221 | sp_events | 2026-11-29 15:12:05-05 |
| 20261129161809 | mc_cloud_instances_on_demand_price | 2026-11-29 15:12:05-05 |
| 20261129164035 | retire_cloudforge_finops_cost_tables | 2026-11-29 15:12:05-05 |

(Four further versions inside the same range — `20261118104743`, `20261118113000`,
`20261118140000`, `20261118143737` — were NOT in the finding's set; they merged later and
were applied 2026-12-01 20:02 -05:00. They are why `on_branch_count` rose 432 → 437.)

## Raw output — `python tools/db/migration_drift.py --json` (exit 0, stderr empty)

```json
{
  "state": "current",
  "ref": "origin/main",
  "on_branch_count": 437,
  "applied_count": 437,
  "pending_count": 0,
  "pending": [],
  "applied_not_on_branch_count": 0,
  "applied_not_on_branch": []
}
```

## Raw output — `python tools/genesis/deployment_freshness.py` (exit 0, stderr empty)

Run from the task worktree (its default root):

```
Deployment freshness — current
  C:\AI\ICDev\.tmp\worktrees\task-det-5a30e678a3-d1 vs origin/main: 0 commit(s) behind
  guard says: not on main (on kanban/task-det-5a30e678a3-d1)
```

Run against the main checkout, the deployment the services execute from
(`--root C:/AI/ICDev`):

```
Deployment freshness — current
  C:/AI/ICDev vs origin/main: 0 commit(s) behind
  guard says: already current
```

## What the original finding said (for comparison)

From `detector_findings.evidence_json` for `5a30e678a3477493`: `state: pending`,
`on_branch_count: 432`, `applied_count: 418`, `pending_count: 14`, naming exactly the 14
versions in the table above.

---

# Subtask 2 — up files and dry-run (`task-det-5a30e678a3-d2`)

Measured **2026-12-01 ~21:40 -05:00** from a worktree at `origin/main` (`c9d6f6e65`),
against the target database from subtask 1 (PG `icdev` on `::1:5432`; `icdev.core.context
--check` → identity **MATCH**). Nothing was applied: only read-only queries and `--dry-run`.

## Correction to the task's path

The task said to read `db/migrations/`. That directory does not hold these migrations —
`MigrationRunner` reads `tools/db/migrations/` (`tools/db/migration_runner.py:56`,
`MIGRATIONS_DIR`). All 14 directories are under `tools/db/migrations/`, and each is
byte-identical to its packaged twin under `icdev/tools/db/migrations/` (`diff -rq`, no output).

## Verdict

- **All 14 have an up file** (13 `up.py`, 1 `up.sql`) and all 14 are picked up by
  `discover_migrations`, each version exactly once (no shadowing duplicate).
- **The live dry-run plan says `Pending: 0`, not 14** — the current count. All 14 were
  applied to the target DB on 2026-11-29 15:12 -05:00 (see subtask 1), so there is nothing
  to plan against it. This is the "(or the current count)" branch of the acceptance check.
- To show each migration *would* be in a plan, the same dry-run was also run against a
  **throwaway empty SQLite file** (in `%TEMP%`, deleted afterwards): the plan holds 437
  entries, all 14 are in it, and every entry reports `success: true, dry_run: true`.
- Caveat on "dry-runs clean": `apply_migration(dry_run=True)` does not execute any SQL —
  it reads the file and returns a preview (`migration_runner.py:423-435`). So "clean" here
  means *discovered, readable and planned*, not *executed without error*. The execution
  evidence for these 14 is that they were really applied on the target DB on 2026-11-29.

## Per-migration table

| Version | Name | Has up file | In dry-run plan (target DB) | In dry-run plan (empty DB) | Notes |
|---|---|---|---|---|---|
| 20261114162849 | wf_declared_decisions | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261114163435 | twin_governance_observations | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261114175314 | cortex_audit_hash_chain | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261115114944 | ace_event_dispatch | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261117231010 | coe_standard_events | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261118010237 | coe_exemptions_adrs | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261118024513 | coe_conformance_events | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261118070149 | coe_golden_path_events | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261118231119 | vr_events | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261119040000 | ec_events | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261122003636 | fb_events | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261122112221 | sp_events | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261129161809 | mc_cloud_instances_on_demand_price | yes — `up.py` | no (applied) | yes | also `down.py`, `meta.json` |
| 20261129164035 | retire_cloudforge_finops_cost_tables | yes — `up.sql` | no (applied) | yes | **DROPs 2 tables + 4 indexes** — see below; `down.sql` recreates them |

## `20261129164035_retire_cloudforge_finops_cost_tables` — what it drops

`up.sql` (all `IF EXISTS`):

```sql
DROP INDEX IF EXISTS idx_cf_cost_zone;
DROP INDEX IF EXISTS idx_cf_cost_period;
DROP INDEX IF EXISTS idx_cf_cost_service;
DROP INDEX IF EXISTS idx_cf_budget_tenant;
-- ...then DROP TABLE IF EXISTS on the two CloudForge FinOps tables
-- (cost records, budgets) -- literal names in tools/db/migrations/
-- 20261129164035_retire_cloudforge_finops_cost_tables/up.sql
```

The two table names are written out only in that migration, the PG snapshot and the
ownership manifest -- `tests/db/test_cf_finops_tables_retired.py` keeps them there.

State of those objects on the target DB now:

| Object | `to_regclass('public.<name>')` | Rows |
|---|---|---|
| CloudForge cost-records table | NULL — absent | n/a — `SELECT COUNT(*)` cannot run, the table is gone |
| CloudForge budgets table | NULL — absent | n/a — the table is gone |
| `idx_cf_cost_zone`, `idx_cf_cost_period`, `idx_cf_cost_service`, `idx_cf_budget_tenant` | NULL — absent | — |

`schema_migrations` row: `20261129164035`, applied `2026-11-29 15:12:05.314977-05`.

**Did they hold rows when they were dropped?** This can no longer be measured; the drop
happened two days before this subtask. The only evidence is the migration's own header,
which states it was measured on 2026-11-29 that "the canonical database holds 0 rows in
both, with no foreign key or view referring to either", and that the tables never had a
writer or reader in the tree. This report repeats that claim and did not re-check it.
If those tables did hold rows, `down.sql` brings back the schema only, not the data.

## Raw output — target DB (env from `C:/AI/ICDev/.env`, `ICDEV_DB_PATH` unset)

`python tools/db/migrate.py --status` (exit 0; header only, the 437-line applied list is left out):

```
Database: postgresql (ICDEV_DATABASE_URL)
Engine: postgresql
Migrations table: exists
Current version: 341
Applied: 437  |  Pending: 0
```

(`Current version: 341` is the highest *legacy* 3-digit id; the timestamp ids sort after it
in discovery but the status header reports the legacy maximum. That is cosmetic and was not
changed here.)

`python tools/db/migrate.py --up --dry-run` (exit 0, stderr empty):

```
[postgresql (ICDEV_DATABASE_URL)] No pending migrations.
```

`python tools/db/migrate.py --up --dry-run --json` (exit 0, stderr empty):

```json
{
  "C:\\AI\\ICDev\\.tmp\\worktrees\\task-det-5a30e678a3-d2\\data\\icdev.db": []
}
```

(The JSON key is the default `--db-path` value, printed even when the engine is PostgreSQL;
the text form above shows the real target. Also cosmetic, not changed here.)

## Raw output — throwaway empty SQLite DB (control)

`ICDEV_STORAGE_BACKEND=sqlite python tools/db/migrate.py --db-path <tmp>/empty.db --up --dry-run --json`
(PG variables removed from the environment; exit 0, stderr empty). Summary of the JSON:
plan length **437**; all 14 versions present; every entry `success: true, dry_run: true`;
no failed entries. The entry for the DROP migration:

```json
{"version": "20261129164035", "name": "retire_cloudforge_finops_cost_tables", "success": true, "dry_run": true, "sql_preview": "-- Migration: 20261129164035_retire_cloudforge_finops_cost_tables\n-- CUI // SP-CTI\n..."}
```

`discover_migrations()` returned 488 entries for 437 distinct versions; none of the 51
extra entries belong to the 14 (each of the 14 has a duplicate count of 1).

---

# Subtask 3 — fix (`task-det-5a30e678a3-d3`)

Re-measured **2026-12-02 ~20:30 -05:00** from a worktree at `origin/main` (`c7fca8505`),
against the same target database (PG `icdev`, env from `C:/AI/ICDev/.env`, `ICDEV_DB_PATH` unset).

Subtask 2 recorded no defects among the 14 migrations. The pending set has changed since
then: two migrations landed on main on 2026-12-02 (`b89e6d5f7`, icx-sec-02) and are not yet
applied to the target DB. Both were checked to the same standard:

| Version | Name | Has up file | Version unique | Packaged mirror identical | Dry-run |
|---|---|---|---|---|---|
| 20261124230000 | studio_workflows_tenant | yes — `up.py` | yes | yes (`diff -rq`, no output) | OK |
| 20261203000000 | projects_tenant | yes — `up.py` | yes | yes (`diff -rq`, no output) | OK |

`20261124230000` sorts BEFORE versions already applied (out-of-order timestamp). The
runner applies any not-yet-applied version, so it is still in the plan. It was not
renumbered (never renumber by hand).

`python tools/db/migrate.py --up --dry-run` (exit 0):

```
[postgresql (ICDEV_DATABASE_URL)]
  [20261124230000] studio_workflows_tenant — OK ms (dry run)
  [20261203000000] projects_tenant — OK ms (dry run)
```

`python tools/db/migrate.py --status` header: `Applied: 437  |  Pending: 2`.

Nothing was applied and no migration directory was edited.

No migration defects found; no fix needed

---

# Subtask 4 — apply (`task-det-5a30e678a3-d4`)

Checked **2026-12-02** from a worktree at `origin/main` (`fe7a3e6c8`), against the same
target database (PG `icdev`, env from `C:/AI/ICDev/.env`, `ICDEV_DB_PATH` unset). The target
is PostgreSQL, so the SQLite backup step does not apply.

`python tools/db/migrate.py --status` (read-only, exit 0): `Applied: 437  |  Pending: 2`
(the two versions listed in subtask 3: `20261124230000`, `20261203000000`).

This task ran as an unattended kanban dispatch. No operator was present and no approval was
recorded. `migrate.py --up` was **NOT** run and nothing was applied.

BLOCKED: awaiting operator approval to apply

To finish: an operator approves, then runs `python tools/db/migrate.py --up` from a checkout at
or after `fe7a3e6c8`, and appends the output here along with who approved it and when.

---

# Subtask 5 — confirm (`task-det-5a30e678a3-d5`)

Re-measured **2026-12-02 ~21:45 -05:00** from a worktree at `origin/main` (`80211ee56`),
against the same target database (PG `icdev`, env from `C:/AI/ICDev/.env`, `ICDEV_DB_PATH` unset).

## Result

| Acceptance check | Result |
|---|---|
| Finding `5a30e678a3477493` (the 14 migrations) is `cleared` | **MET**: cleared at `2026-12-01T00:24:23` |
| `migration_drift` reports `pending_count` 0 | **NOT MET**: `state: pending`, `pending_count: 2` |

All 14 migrations this card was opened for are applied. None of the 14 is in the pending list.
The 2 still pending are `20261124230000_studio_workflows_tenant` and
`20261203000000_projects_tenant`. Both landed on main on 2026-12-02 (icx-sec-02), after this
finding was raised. The detector raised them as a **separate** finding,
`4db0ae558aa2b03a` (`active`, first seen `2026-12-03T01:28:39Z`, card `task-det-4db0ae558a`).
Subtask 4 did not apply them because no operator approval was recorded. This task did not
apply them either: applying migrations is an operator-approved deployment act.

`pending_count` returns to 0 once an operator runs `python tools/db/migrate.py --up`. That work
now belongs to `task-det-4db0ae558a`, not to this card.

## `python tools/db/migration_drift.py --json` (exit 0)

```json
{
  "state": "pending",
  "ref": "origin/main",
  "on_branch_count": 439,
  "applied_count": 437,
  "pending_count": 2,
  "pending": [
    {
      "version": "20261124230000",
      "name": "20261124230000_studio_workflows_tenant"
    },
    {
      "version": "20261203000000",
      "name": "20261203000000_projects_tenant"
    }
  ],
  "applied_not_on_branch_count": 0,
  "applied_not_on_branch": []
}
```

## `python -m tools.kanban.detector_findings --list --status cleared` (exit 0)

```
cleared  recovery      x2    -                          qa-fail-49b21d1fa6cdcb4f: pr_watcher escalated after 16 attempt(s)
cleared  migration_drift x1    task-det-3d98b520dc        1 merged migration(s) are not applied on this deployment
cleared  migration_drift x1    task-det-5a30e678a3        14 merged migration(s) are not applied on this deployment
```

Detail for the two migration-drift findings, from `--list --json`:

```
5a30e678a3477493  cleared  first_seen 2026-11-29T19:19:49  cleared_at 2026-12-01T00:24:23  task task-det-5a30e678a3
4db0ae558aa2b03a  active   first_seen 2026-12-03T01:28:39  cleared_at -                    task task-det-4db0ae558a
```
