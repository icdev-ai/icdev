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
