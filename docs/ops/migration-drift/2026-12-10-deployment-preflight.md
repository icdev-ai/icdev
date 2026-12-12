# Deployment preflight — the 10 migrations 20261206210125 … 20261207233158

Task `task-det-6d6a1bed33-d1`. Read-only preflight: `migrate.py --up` was **NOT** run.
Measured 2026-12-11T13:39:12-05:00 (the file is named for the task's 2026-12-10 schedule).

## Verdict

**Pending count = 0, and the checkout is NOT behind.** The checkout contains all 10
versions (both `tools/db/migrations/` and the `icdev/tools/db/migrations/` mirror) and is
0 commits behind `origin/main`. The count is 0 because all 10 are **already applied** to the
target database — `schema_migrations` records each one at 2026-12-09 19:32:08 -05:00,
about a day before this task was scheduled. `migration_drift` reports `state: current`,
`pending: []`, so it does not list the 10 as pending; there is nothing for a deploy to apply.

The task's acceptance clause "if that count is 0, the file must say the checkout is behind"
assumed 0 could only mean a stale checkout. That premise does not hold here, and stating the
checkout is behind would be false: `deployment_freshness` measures it at 0 commits behind.

## Checkout and backend

| Field | Value |
|---|---|
| Checkout | `C:\AI\ICDev\.tmp\worktrees\task-det-6d6a1bed33-d1` (branch `kanban/task-det-6d6a1bed33-d1`, fast-forwarded to `origin/main`) |
| HEAD sha | `b680540f3d03ec403632d528918330a7b13e60b0` (= `origin/main` at measurement) |
| Host | `CHUON` (Windows PC) |
| `ICDEV_STORAGE_BACKEND` | `postgresql` (`.env` of the main checkout loaded) |
| Connection (`ICDEV_DATABASE_URL`, parsed; credentials not recorded) | host `localhost`, port `5432`, database `icdev` |
| SQLite (`ICDEV_DB_PATH`) | unset — SQLite not in use |
| `python -m icdev.core.context --check` | domain `it`; declared `['icdev', 'icdev_e2e']`, observed `icdev`; identity **MATCH** |

## The 10 versions — state on the target DB (from `migrate.py --status`)

| Version | Name | Applied |
|---|---|---|
| `20261206210125` | `dashboard_users_security_decision_roles` | 2026-12-09 19:32:08.033677-05 |
| `20261206233241` | `saml_replay_cache` | 2026-12-09 19:32:08.232391-05 |
| `20261207004309` | `idc_sop_authorship` | 2026-12-09 19:32:08.26684-05 |
| `20261207010751` | `dashboard_users_ao_role` | 2026-12-09 19:32:08.272942-05 |
| `20261207011611` | `ndc_party_approval` | 2026-12-09 19:32:08.300644-05 |
| `20261207025944` | `drop_nc_users` | 2026-12-09 19:32:08.317306-05 |
| `20261207040153` | `audit_trail_append_only` | 2026-12-09 19:32:08.329455-05 |
| `20261207041047` | `security_audit_append_only` | 2026-12-09 19:32:08.3628-05 |
| `20261207220907` | `canvas_audit_append_only` | 2026-12-09 19:32:08.393877-05 |
| `20261207233158` | `ndc_crud_created_by` | 2026-12-09 19:32:08.406572-05 |

None of the 10 appears in the `Issues:` section of `--status`. That section lists 305
`checksum_mismatch: Expected , found …` lines, all for the squashed/legacy numeric versions
(`001` … `341`), where the stored checksum is empty. That is pre-existing and not about these 10.

## Verbatim: `python tools/db/migration_drift.py --json`

Exit code 0, empty stderr.

```json
{
  "state": "current",
  "ref": "origin/main",
  "on_branch_count": 449,
  "applied_count": 449,
  "pending_count": 0,
  "pending": [],
  "applied_not_on_branch_count": 0,
  "applied_not_on_branch": []
}
```

## Verbatim: `python tools/genesis/deployment_freshness.py`

Exit code 0, empty stderr.

```text
Deployment freshness — current
  C:\AI\ICDev\.tmp\worktrees\task-det-6d6a1bed33-d1 vs origin/main: 0 commit(s) behind
  guard says: not on main (on kanban/task-det-6d6a1bed33-d1)
```

## Verbatim: `python tools/db/migrate.py --status`

Exit code 0, empty stderr. **Pending count: `Applied: 449  |  Pending: 0`.**

```text
Database: postgresql (ICDEV_DATABASE_URL)
Engine: postgresql
Migrations table: exists
Current version: 341
Applied: 449  |  Pending: 0

Applied migrations:
  [001] squashed-001 (applied 2026-11-28 23:20:28.567369-05)
  [002] squashed-002 (applied 2026-11-28 23:20:28.567369-05)
  [003] squashed-003 (applied 2026-11-28 23:20:28.567369-05)
  [004] squashed-004 (applied 2026-11-28 23:20:28.567369-05)
  [005] squashed-005 (applied 2026-11-28 23:20:28.567369-05)
  [006] squashed-006 (applied 2026-11-28 23:20:28.567369-05)
  [007] squashed-007 (applied 2026-11-28 23:20:28.567369-05)
  [008] squashed-008 (applied 2026-11-28 23:20:28.567369-05)
  [009] squashed-009 (applied 2026-11-28 23:20:28.567369-05)
  [010] squashed-010 (applied 2026-11-28 23:20:28.567369-05)
  [011] squashed-011 (applied 2026-11-28 23:20:28.567369-05)
  [012] squashed-012 (applied 2026-11-28 23:20:28.567369-05)
  [013] squashed-013 (applied 2026-11-28 23:20:28.567369-05)
  [014] squashed-014 (applied 2026-11-28 23:20:28.567369-05)
  [015] squashed-015 (applied 2026-11-28 23:20:28.567369-05)
  [016] squashed-016 (applied 2026-11-28 23:20:28.567369-05)
  [017] squashed-017 (applied 2026-11-28 23:20:28.567369-05)
  [018] squashed-018 (applied 2026-11-28 23:20:28.567369-05)
  [019] squashed-019 (applied 2026-11-28 23:20:28.567369-05)
  [020] squashed-020 (applied 2026-11-28 23:20:28.567369-05)
  [021] squashed-021 (applied 2026-11-28 23:20:28.567369-05)
  [022] squashed-022 (applied 2026-11-28 23:20:28.567369-05)
  [023] squashed-023 (applied 2026-11-28 23:20:28.567369-05)
  [024] squashed-024 (applied 2026-11-28 23:20:28.567369-05)
  [025] squashed-025 (applied 2026-11-28 23:20:28.567369-05)
  [026] squashed-026 (applied 2026-11-28 23:20:28.567369-05)
  [027] squashed-027 (applied 2026-11-28 23:20:28.567369-05)
  [028] squashed-028 (applied 2026-11-28 23:20:28.567369-05)
  [029] squashed-029 (applied 2026-11-28 23:20:28.567369-05)
  [030] squashed-030 (applied 2026-11-28 23:20:28.567369-05)
  [031] squashed-031 (applied 2026-11-28 23:20:28.567369-05)
  [032] squashed-032 (applied 2026-11-28 23:20:28.567369-05)
  [033] squashed-033 (applied 2026-11-28 23:20:28.567369-05)
  [034] squashed-034 (applied 2026-11-28 23:20:28.567369-05)
  [035] squashed-035 (applied 2026-11-28 23:20:28.567369-05)
  [036] squashed-036 (applied 2026-11-28 23:20:28.567369-05)
  [037] squashed-037 (applied 2026-11-28 23:20:28.567369-05)
  [038] squashed-038 (applied 2026-11-28 23:20:28.567369-05)
  [039] squashed-039 (applied 2026-11-28 23:20:28.567369-05)
  [040] squashed-040 (applied 2026-11-28 23:20:28.567369-05)
  [041] squashed-041 (applied 2026-11-28 23:20:28.567369-05)
  [042] squashed-042 (applied 2026-11-28 23:20:28.567369-05)
  [043] squashed-043 (applied 2026-11-28 23:20:28.567369-05)
  [044] squashed-044 (applied 2026-11-28 23:20:28.567369-05)
  [046] squashed-046 (applied 2026-11-28 23:20:28.567369-05)
  [047] squashed-047 (applied 2026-11-28 23:20:28.567369-05)
  [048] squashed-048 (applied 2026-11-28 23:20:28.567369-05)
  [049] squashed-049 (applied 2026-11-28 23:20:28.567369-05)
  [050] squashed-050 (applied 2026-11-28 23:20:28.567369-05)
  [051] squashed-051 (applied 2026-11-28 23:20:28.567369-05)
  [052] squashed-052 (applied 2026-11-28 23:20:28.567369-05)
  [053] squashed-053 (applied 2026-11-28 23:20:28.567369-05)
  [054] squashed-054 (applied 2026-11-28 23:20:28.567369-05)
  [055] squashed-055 (applied 2026-11-28 23:20:28.567369-05)
  [056] squashed-056 (applied 2026-11-28 23:20:28.567369-05)
  [057] squashed-057 (applied 2026-11-28 23:20:28.567369-05)
  [058] squashed-058 (applied 2026-11-28 23:20:28.567369-05)
  [059] squashed-059 (applied 2026-11-28 23:20:28.567369-05)
  [060] squashed-060 (applied 2026-11-28 23:20:28.567369-05)
  [061] squashed-061 (applied 2026-11-28 23:20:28.567369-05)
  [062] squashed-062 (applied 2026-11-28 23:20:28.567369-05)
  [063] squashed-063 (applied 2026-11-28 23:20:28.567369-05)
  [064] squashed-064 (applied 2026-11-28 23:20:28.567369-05)
  [065] squashed-065 (applied 2026-11-28 23:20:28.567369-05)
  [066] squashed-066 (applied 2026-11-28 23:20:28.567369-05)
  [067] squashed-067 (applied 2026-11-28 23:20:28.567369-05)
  [069] squashed-069 (applied 2026-11-28 23:20:28.567369-05)
  [070] squashed-070 (applied 2026-11-28 23:20:28.567369-05)
  [071] squashed-071 (applied 2026-11-28 23:20:28.567369-05)
  [072] squashed-072 (applied 2026-11-28 23:20:28.567369-05)
  [073] squashed-073 (applied 2026-11-28 23:20:28.567369-05)
  [074] squashed-074 (applied 2026-11-28 23:20:28.567369-05)
  [075] squashed-075 (applied 2026-11-28 23:20:28.567369-05)
  [076] squashed-076 (applied 2026-11-28 23:20:28.567369-05)
  [077] squashed-077 (applied 2026-11-28 23:20:28.567369-05)
  [078] squashed-078 (applied 2026-11-28 23:20:28.567369-05)
  [079] squashed-079 (applied 2026-11-28 23:20:28.567369-05)
  [080] squashed-080 (applied 2026-11-28 23:20:28.567369-05)
  [081] squashed-081 (applied 2026-11-28 23:20:28.567369-05)
  [082] squashed-082 (applied 2026-11-28 23:20:28.567369-05)
  [083] squashed-083 (applied 2026-11-28 23:20:28.567369-05)
  [084] squashed-084 (applied 2026-11-28 23:20:28.567369-05)
  [085] squashed-085 (applied 2026-11-28 23:20:28.567369-05)
  [086] squashed-086 (applied 2026-11-28 23:20:28.567369-05)
  [087] squashed-087 (applied 2026-11-28 23:20:28.567369-05)
  [088] squashed-088 (applied 2026-11-28 23:20:28.567369-05)
  [089] squashed-089 (applied 2026-11-28 23:20:28.567369-05)
  [090] squashed-090 (applied 2026-11-28 23:20:28.567369-05)
  [091] squashed-091 (applied 2026-11-28 23:20:28.567369-05)
  [092] squashed-092 (applied 2026-11-28 23:20:28.567369-05)
  [093] squashed-093 (applied 2026-11-28 23:20:28.567369-05)
  [094] squashed-094 (applied 2026-11-28 23:20:28.567369-05)
  [095] squashed-095 (applied 2026-11-28 23:20:28.567369-05)
  [096] squashed-096 (applied 2026-11-28 23:20:28.567369-05)
  [097] squashed-097 (applied 2026-11-28 23:20:28.567369-05)
  [098] squashed-098 (applied 2026-11-28 23:20:28.567369-05)
  [099] squashed-099 (applied 2026-11-28 23:20:28.567369-05)
  [100] squashed-100 (applied 2026-11-28 23:20:28.567369-05)
  [101] squashed-101 (applied 2026-11-28 23:20:28.567369-05)
  [102] squashed-102 (applied 2026-11-28 23:20:28.567369-05)
  [105] squashed-105 (applied 2026-11-28 23:20:28.567369-05)
  [106] squashed-106 (applied 2026-11-28 23:20:28.567369-05)
  [107] squashed-107 (applied 2026-11-28 23:20:28.567369-05)
  [108] squashed-108 (applied 2026-11-28 23:20:28.567369-05)
  [109] squashed-109 (applied 2026-11-28 23:20:28.567369-05)
  [110] squashed-110 (applied 2026-11-28 23:20:28.567369-05)
  [111] squashed-111 (applied 2026-11-28 23:20:28.567369-05)
  [112] squashed-112 (applied 2026-11-28 23:20:28.567369-05)
  [113] squashed-113 (applied 2026-11-28 23:20:28.567369-05)
  [114] squashed-114 (applied 2026-11-28 23:20:28.567369-05)
  [115] squashed-115 (applied 2026-11-28 23:20:28.567369-05)
  [116] squashed-116 (applied 2026-11-28 23:20:28.567369-05)
  [117] squashed-117 (applied 2026-11-28 23:20:28.567369-05)
  [118] squashed-118 (applied 2026-11-28 23:20:28.567369-05)
  [119] squashed-119 (applied 2026-11-28 23:20:28.567369-05)
  [120] squashed-120 (applied 2026-11-28 23:20:28.567369-05)
  [121] squashed-121 (applied 2026-11-28 23:20:28.567369-05)
  [122] squashed-122 (applied 2026-11-28 23:20:28.567369-05)
  [123] squashed-123 (applied 2026-11-28 23:20:28.567369-05)
  [124] squashed-124 (applied 2026-11-28 23:20:28.567369-05)
  [125] squashed-125 (applied 2026-11-28 23:20:28.567369-05)
  [126] squashed-126 (applied 2026-11-28 23:20:28.567369-05)
  [127] squashed-127 (applied 2026-11-28 23:20:28.567369-05)
  [128] squashed-128 (applied 2026-11-28 23:20:28.567369-05)
  [129] squashed-129 (applied 2026-11-28 23:20:28.567369-05)
  [130] squashed-130 (applied 2026-11-28 23:20:28.567369-05)
  [131] squashed-131 (applied 2026-11-28 23:20:28.567369-05)
  [132] squashed-132 (applied 2026-11-28 23:20:28.567369-05)
  [133] squashed-133 (applied 2026-11-28 23:20:28.567369-05)
  [134] squashed-134 (applied 2026-11-28 23:20:28.567369-05)
  [135] squashed-135 (applied 2026-11-28 23:20:28.567369-05)
  [136] squashed-136 (applied 2026-11-28 23:20:28.567369-05)
  [137] squashed-137 (applied 2026-11-28 23:20:28.567369-05)
  [138] squashed-138 (applied 2026-11-28 23:20:28.567369-05)
  [139] squashed-139 (applied 2026-11-28 23:20:28.567369-05)
  [140] squashed-140 (applied 2026-11-28 23:20:28.567369-05)
  [141] squashed-141 (applied 2026-11-28 23:20:28.567369-05)
  [142] squashed-142 (applied 2026-11-28 23:20:28.567369-05)
  [146] squashed-146 (applied 2026-11-28 23:20:28.567369-05)
  [154] squashed-154 (applied 2026-11-28 23:20:28.567369-05)
  [155] squashed-155 (applied 2026-11-28 23:20:28.567369-05)
  [157] squashed-157 (applied 2026-11-28 23:20:28.567369-05)
  [158] squashed-158 (applied 2026-11-28 23:20:28.567369-05)
  [159] squashed-159 (applied 2026-11-28 23:20:28.567369-05)
  [160] squashed-160 (applied 2026-11-28 23:20:28.567369-05)
  [161] squashed-161 (applied 2026-11-28 23:20:28.567369-05)
  [162] squashed-162 (applied 2026-11-28 23:20:28.567369-05)
  [163] squashed-163 (applied 2026-11-28 23:20:28.567369-05)
  [166] squashed-166 (applied 2026-11-28 23:20:28.567369-05)
  [167] squashed-167 (applied 2026-11-28 23:20:28.567369-05)
  [169] squashed-169 (applied 2026-11-28 23:20:28.567369-05)
  [174] squashed-174 (applied 2026-11-28 23:20:28.567369-05)
  [175] squashed-175 (applied 2026-11-28 23:20:28.567369-05)
  [176] squashed-176 (applied 2026-11-28 23:20:28.567369-05)
  [180] squashed-180 (applied 2026-11-28 23:20:28.567369-05)
  [181] squashed-181 (applied 2026-11-28 23:20:28.567369-05)
  [182] squashed-182 (applied 2026-11-28 23:20:28.567369-05)
  [183] squashed-183 (applied 2026-11-28 23:20:28.567369-05)
  [184] squashed-184 (applied 2026-11-28 23:20:28.567369-05)
  [185] squashed-185 (applied 2026-11-28 23:20:28.567369-05)
  [187] squashed-187 (applied 2026-11-28 23:20:28.567369-05)
  [188] squashed-188 (applied 2026-11-28 23:20:28.567369-05)
  [189] squashed-189 (applied 2026-11-28 23:20:28.567369-05)
  [190] squashed-190 (applied 2026-11-28 23:20:28.567369-05)
  [191] squashed-191 (applied 2026-11-28 23:20:28.567369-05)
  [192] squashed-192 (applied 2026-11-28 23:20:28.567369-05)
  [193] squashed-193 (applied 2026-11-28 23:20:28.567369-05)
  [194] squashed-194 (applied 2026-11-28 23:20:28.567369-05)
  [195] squashed-195 (applied 2026-11-28 23:20:28.567369-05)
  [196] squashed-196 (applied 2026-11-28 23:20:28.567369-05)
  [200] squashed-200 (applied 2026-11-28 23:20:28.567369-05)
  [201] squashed-201 (applied 2026-11-28 23:20:28.567369-05)
  [202] squashed-202 (applied 2026-11-28 23:20:28.567369-05)
  [20260802145147] scorecard_component_id (applied 2026-11-28 23:20:32.769805-05)
  [20260802205402] audit_event_type_procurement_vehicle (applied 2026-11-28 23:20:32.997366-05)
  [20260802222900] idp_score_history (applied 2026-11-28 23:20:33.003153-05)
  [20260803002224] agent_approval_log (applied 2026-11-28 23:20:33.007963-05)
  [20260803005919] fa_mission_learning_objective (applied 2026-11-28 23:20:33.013012-05)
  [20260803030514] idp_rule_exemptions (applied 2026-11-28 23:20:34.528556-05)
  [20260803031229] idp_scorecard_history_tenant_index (applied 2026-11-28 23:20:34.534493-05)
  [20260803201015] proposal_reviews_white_team_review_type (applied 2026-11-28 23:20:34.538081-05)
  [20260803204235] mvs_audit_03_shadowed_gaps (applied 2026-11-28 23:20:34.551676-05)
  [20260808010301] mvs_audit_03_p1_tenant_overrides_and_dic_source_links (applied 2026-11-28 23:20:34.557758-05)
  [20260808030213] sbom_2026_minimum_elements (applied 2026-11-28 23:20:34.568714-05)
  [20260808043009] restore_migration_209_tables_on_postgresql (applied 2026-11-28 23:20:34.578043-05)
  [20260808053058] sbom_conformance_assessments (applied 2026-11-28 23:20:34.582002-05)
  [20260808063350] sbom_revision_frequency (applied 2026-11-28 23:20:34.585879-05)
  [20260808064841] audit_event_types_sbom_revision (applied 2026-11-28 23:20:34.593401-05)
  [20260808071512] sbom_distribution_audit_event_types (applied 2026-11-28 23:20:34.601747-05)
  [20260808103001] mc_audit_table_for_pg (applied 2026-11-28 23:20:34.61169-05)
  [20260808161052] sag_runtime_observability_columns (applied 2026-11-28 23:20:34.62135-05)
  [20260808161736] sag_standing_goals (applied 2026-11-28 23:20:34.624905-05)
  [20260808195754] resync_hook_events_id_sequence (applied 2026-11-28 23:20:34.630463-05)
  [20260809041642] harness_eval_graph_node_columns (applied 2026-11-28 23:20:34.640355-05)
  [20260809201320] agov_agent_findings (applied 2026-11-28 23:20:34.644562-05)
  [20260809203855] agov_approval_items (applied 2026-11-28 23:20:34.648913-05)
  [20260809213046] agov_unattended_sessions (applied 2026-11-28 23:20:34.653432-05)
  [20260809221051] agov_agent_wakes (applied 2026-11-28 23:20:34.657543-05)
  [20260809232803] sbom_relationship_type_vocabulary (applied 2026-11-28 23:20:34.673111-05)
  [20260810040445] kanban_dispatch_pid (applied 2026-11-28 23:20:34.676566-05)
  [20260812041301] audit_chain_genesis_marker (applied 2026-11-28 23:20:34.679416-05)
  [20260812054330] agent_session_policy_state (applied 2026-11-28 23:20:34.683251-05)
  [20260812074403] supplemental_state_snapshots_and_refinements (applied 2026-11-28 23:20:34.692364-05)
  [20260813235920] ungated_test_baseline (applied 2026-11-28 23:20:34.701222-05)
  [20260814181227] idr_publish_audit_trust_v2_gates (applied 2026-11-28 23:20:34.704622-05)
  [20260814192722] cortex_rls_composite_indexes (applied 2026-11-28 23:20:34.708787-05)
  [20260814201513] idr_publish_audit_kg_guard (applied 2026-11-28 23:20:34.712345-05)
  [20260814235530] idr_publish_audit_structure_guard (applied 2026-11-28 23:20:34.715819-05)
  [20260815002727] rag_retrieval_log_reflective_modes (applied 2026-11-28 23:20:34.719361-05)
  [20260815003153] module_budget_usage_cost_basis (applied 2026-11-28 23:20:34.722487-05)
  [20260815063941] trust_hitl_deltas (applied 2026-11-28 23:20:34.72649-05)
  [20260815095725] trust_validation_citation_type (applied 2026-11-28 23:20:34.730463-05)
  [20260815191145] seed_canvas_grants_for_existing_tenants (applied 2026-11-28 23:20:35.00077-05)
  [20260815200101] reflex_observations (applied 2026-11-28 23:20:35.006519-05)
  [20260815200102] sg_sigint_events (applied 2026-11-28 23:20:35.011208-05)
  [20260815200103] sg_eo_signals (applied 2026-11-28 23:20:35.015806-05)
  [20260815200104] sg_socmint_signals (applied 2026-11-28 23:20:35.020181-05)
  [20260815200105] telegram_inbox (applied 2026-11-28 23:20:35.024651-05)
  [20260815200106] cpmp_contract_mods (applied 2026-11-28 23:20:35.028873-05)
  [20260815200107] initiative_budget_allocations (applied 2026-11-28 23:20:35.034263-05)
  [20260815200108] integrity_tables (applied 2026-11-28 23:20:35.050456-05)
  [20260815200109] kanban_task_revivals (applied 2026-11-28 23:20:35.054121-05)
  [20260815210101] backlog_task_reassign (applied 2026-11-28 23:20:35.080793-05)
  [20260815210102] nc_topologies_schema (applied 2026-11-28 23:20:35.08514-05)
  [20260815210103] adversarial_loop (applied 2026-11-28 23:20:35.089294-05)
  [20260815210104] cpmp_obligation_periods (applied 2026-11-28 23:20:35.094059-05)
  [20260815210105] blockchain_audit_hash_chain (applied 2026-11-28 23:20:35.184957-05)
  [20260815210106] wf_citations_source_hash (applied 2026-11-28 23:20:35.190416-05)
  [20260815210107] ai_decision_nonrepudiation (applied 2026-11-28 23:20:35.193794-05)
  [20260815210108] memory_classification (applied 2026-11-28 23:20:35.204432-05)
  [20260815210109] ontology_id (applied 2026-11-28 23:20:35.233459-05)
  [20260816122036] agent_session_events (applied 2026-11-28 23:20:35.238129-05)
  [20260816123233] llm_response_cache_set_logged (applied 2026-11-28 23:20:35.241526-05)
  [20260816125047] gepa_decision_columns (applied 2026-11-28 23:20:35.248682-05)
  [20260816135136] ai_telemetry_cache_tokens (applied 2026-11-28 23:20:35.25573-05)
  [20260817010532] databridge_agent_access_log (applied 2026-11-28 23:20:35.259345-05)
  [20260817010533] entity_currency (applied 2026-11-28 23:20:35.26642-05)
  [20260817011242] docmod_defacto_evidence_provenance (applied 2026-11-28 23:20:35.27007-05)
  [20260817014511] rag_provenance_ledger_retrieval_events (applied 2026-11-28 23:20:35.274039-05)
  [20260817024050] docmod_nist_pubs (applied 2026-11-28 23:20:35.278142-05)
  [20260819011454] pr_merge_eligibility_events (applied 2026-11-28 23:20:35.282064-05)
  [20260819020723] dic_docdrift_resolutions (applied 2026-11-28 23:20:35.285624-05)
  [20260819021003] dic_hitl_decision_audit_event_types (applied 2026-11-28 23:20:35.293423-05)
  [20260819030255] cortex_entity_findings_store (applied 2026-11-28 23:20:35.299338-05)
  [20260820231102] ungated_test_first_status (applied 2026-11-28 23:20:35.306066-05)
  [20260821024132] agent_sessions_code_identity (applied 2026-11-28 23:20:35.311141-05)
  [20260821032741] widen_noc_mops_generated_by_check_reapply (applied 2026-11-28 23:20:35.314804-05)
  [20260821045946] restore_act_audit_event_type (applied 2026-11-28 23:20:35.322264-05)
  [20260821050135] detector_findings_projection (applied 2026-11-28 23:20:35.32752-05)
  [20260827223358] cli_llm_jobs_prompt_cache_counters (applied 2026-11-28 23:20:35.331035-05)
  [20260827224903] knowledge_patterns_use_count (applied 2026-11-28 23:20:35.340419-05)
  [20260827235301] llm_cache_savings_ledger (applied 2026-11-28 23:20:35.346999-05)
  [20260828011419] module_budget_declared_modules (applied 2026-11-28 23:20:35.355793-05)
  [20260902205902] asset_identity (applied 2026-11-28 23:20:35.370232-05)
  [20260902210030] ni_devices_source_provenance (applied 2026-11-28 23:20:35.376306-05)
  [20260902214729] oscal_artifacts_assessment_plan (applied 2026-11-28 23:20:35.380126-05)
  [20260902223458] asset_visibility_snapshots (applied 2026-11-28 23:20:35.388977-05)
  [20260902233931] rmf_workflow_stage_clocks (applied 2026-11-28 23:20:35.395667-05)
  [20260902235404] oscal_cato_audit_event_types (applied 2026-11-28 23:20:35.4035-05)
  [20260903003116] zta_maturity_unmeasured_level (applied 2026-11-28 23:20:35.40784-05)
  [20260903003714] audit_event_type_zt_stub_gate (applied 2026-11-28 23:20:35.415363-05)
  [20260903100336] dic_documents_template_type_whitepaper (applied 2026-11-28 23:20:35.431831-05)
  [20260903185253] rfp_one_compliance_matrix (applied 2026-11-28 23:20:35.447833-05)
  [20260903194350] dic_artifacts (applied 2026-11-28 23:20:35.455965-05)
  [20260905070028] floci_twin_snapshots (applied 2026-11-28 23:20:35.514178-05)
  [20260905093010] floci_az_twin_snapshots (applied 2026-11-28 23:20:35.523078-05)
  [20260905104843] floci_gcp_twin_snapshots (applied 2026-11-28 23:20:35.531621-05)
  [20260905115811] floci_oci_twin_snapshots (applied 2026-11-28 23:20:35.540714-05)
  [20260906120818] protected_merge_override_audit_event_type (applied 2026-11-28 23:20:35.548536-05)
  [20260907213944] dic_suggestions_anchor (applied 2026-11-28 23:20:35.5563-05)
  [20260907215506] dic_versions_section_basis (applied 2026-11-28 23:20:35.563023-05)
  [20260907221048] docmod_findings_anchor (applied 2026-11-28 23:20:35.569304-05)
  [20260908003311] dic_original_retention (applied 2026-11-28 23:20:35.575977-05)
  [20260908003513] dic_sections_verification (applied 2026-11-28 23:20:35.582653-05)
  [20260908003920] dic_author_assertions (applied 2026-11-28 23:20:35.601932-05)
  [20260908065203] dic_section_annotations_threads_and_anchors (applied 2026-11-28 23:20:35.609234-05)
  [20260908071149] dic_sme_assertions (applied 2026-11-28 23:20:35.628809-05)
  [20260908071432] dic_suggestions_supersede_columns (applied 2026-11-28 23:20:35.635446-05)
  [20260908071433] dic_redraft_audit_event_type (applied 2026-11-28 23:20:35.643762-05)
  [20260908091858] dic_page_geometry (applied 2026-11-28 23:20:35.670705-05)
  [20260909004511] dic_artifacts_format_check_from_constant (applied 2026-11-28 23:20:35.684427-05)
  [20260911220746] hook_events_session_start_type (applied 2026-11-28 23:20:35.698228-05)
  [20260912122759] add_experiment_candidate_lane (applied 2026-11-28 23:20:35.727779-05)
  [20261006080431] ndc_pna_predictive_tables (applied 2026-11-28 23:20:35.775919-05)
  [20261008003850] aisg_audit_pg_immutability (applied 2026-11-28 23:20:35.834544-05)
  [20261011222631] audit_event_types_re_analysis (applied 2026-11-28 23:20:35.842645-05)
  [20261114162849] wf_declared_decisions (applied 2026-11-29 15:12:04.74142-05)
  [20261114163435] twin_governance_observations (applied 2026-11-29 15:12:04.869488-05)
  [20261114175314] cortex_audit_hash_chain (applied 2026-11-29 15:12:05.100215-05)
  [20261115114944] ace_event_dispatch (applied 2026-11-29 15:12:05.114807-05)
  [20261117231010] coe_standard_events (applied 2026-11-29 15:12:05.127515-05)
  [20261118010237] coe_exemptions_adrs (applied 2026-11-29 15:12:05.200057-05)
  [20261118024513] coe_conformance_events (applied 2026-11-29 15:12:05.213926-05)
  [20261118070149] coe_golden_path_events (applied 2026-11-29 15:12:05.222236-05)
  [20261118104743] cop_academy_events (applied 2026-12-01 20:02:33.898199-05)
  [20261118113000] data_discovery_export_events (applied 2026-12-01 20:02:34.232418-05)
  [20261118140000] aibom_export_events (applied 2026-12-01 20:02:34.265513-05)
  [20261118143737] finops_focus_events (applied 2026-12-01 20:02:34.297988-05)
  [20261118231119] vr_events (applied 2026-11-29 15:12:05.238115-05)
  [20261119040000] ec_events (applied 2026-11-29 15:12:05.247006-05)
  [20261122003636] fb_events (applied 2026-11-29 15:12:05.257745-05)
  [20261122112221] sp_events (applied 2026-11-29 15:12:05.271118-05)
  [20261124230000] studio_workflows_tenant (applied 2026-12-07 19:40:59.475924-05)
  [20261129161809] mc_cloud_instances_on_demand_price (applied 2026-11-29 15:12:05.280119-05)
  [20261129164035] retire_cloudforge_finops_cost_tables (applied 2026-11-29 15:12:05.314977-05)
  [20261201032850] cpmp_tbm_feed (applied 2026-12-01 20:02:34.313261-05)
  [20261203000000] projects_tenant (applied 2026-12-07 19:41:00.004811-05)
  [20261206210125] dashboard_users_security_decision_roles (applied 2026-12-09 19:32:08.033677-05)
  [20261206233241] saml_replay_cache (applied 2026-12-09 19:32:08.232391-05)
  [20261207004309] idc_sop_authorship (applied 2026-12-09 19:32:08.26684-05)
  [20261207010751] dashboard_users_ao_role (applied 2026-12-09 19:32:08.272942-05)
  [20261207011611] ndc_party_approval (applied 2026-12-09 19:32:08.300644-05)
  [20261207025944] drop_nc_users (applied 2026-12-09 19:32:08.317306-05)
  [20261207040153] audit_trail_append_only (applied 2026-12-09 19:32:08.329455-05)
  [20261207041047] security_audit_append_only (applied 2026-12-09 19:32:08.3628-05)
  [20261207220907] canvas_audit_append_only (applied 2026-12-09 19:32:08.393877-05)
  [20261207233158] ndc_crud_created_by (applied 2026-12-09 19:32:08.406572-05)
  [203] squashed-203 (applied 2026-11-28 23:20:28.567369-05)
  [204] squashed-204 (applied 2026-11-28 23:20:28.567369-05)
  [206] squashed-206 (applied 2026-11-28 23:20:28.567369-05)
  [207] squashed-207 (applied 2026-11-28 23:20:28.567369-05)
  [208] squashed-208 (applied 2026-11-28 23:20:28.567369-05)
  [209] squashed-209 (applied 2026-11-28 23:20:28.567369-05)
  [210] squashed-210 (applied 2026-11-28 23:20:28.567369-05)
  [211] squashed-211 (applied 2026-11-28 23:20:28.567369-05)
  [212] squashed-212 (applied 2026-11-28 23:20:28.567369-05)
  [213] squashed-213 (applied 2026-11-28 23:20:28.567369-05)
  [214] squashed-214 (applied 2026-11-28 23:20:28.567369-05)
  [215] squashed-215 (applied 2026-11-28 23:20:28.567369-05)
  [216] squashed-216 (applied 2026-11-28 23:20:28.567369-05)
  [217] squashed-217 (applied 2026-11-28 23:20:28.567369-05)
  [218] squashed-218 (applied 2026-11-28 23:20:28.567369-05)
  [219] squashed-219 (applied 2026-11-28 23:20:28.567369-05)
  [221] squashed-221 (applied 2026-11-28 23:20:28.567369-05)
  [222] squashed-222 (applied 2026-11-28 23:20:28.567369-05)
  [223] squashed-223 (applied 2026-11-28 23:20:28.567369-05)
  [224] squashed-224 (applied 2026-11-28 23:20:28.567369-05)
  [225] squashed-225 (applied 2026-11-28 23:20:28.567369-05)
  [226] squashed-226 (applied 2026-11-28 23:20:28.567369-05)
  [227] squashed-227 (applied 2026-11-28 23:20:28.567369-05)
  [228] squashed-228 (applied 2026-11-28 23:20:28.567369-05)
  [229] squashed-229 (applied 2026-11-28 23:20:28.567369-05)
  [230] squashed-230 (applied 2026-11-28 23:20:28.567369-05)
  [231] squashed-231 (applied 2026-11-28 23:20:28.567369-05)
  [233] squashed-233 (applied 2026-11-28 23:20:28.567369-05)
  [234] squashed-234 (applied 2026-11-28 23:20:28.567369-05)
  [235] squashed-235 (applied 2026-11-28 23:20:28.567369-05)
  [236] squashed-236 (applied 2026-11-28 23:20:28.567369-05)
  [237] squashed-237 (applied 2026-11-28 23:20:28.567369-05)
  [238] squashed-238 (applied 2026-11-28 23:20:28.567369-05)
  [239] squashed-239 (applied 2026-11-28 23:20:28.567369-05)
  [240] squashed-240 (applied 2026-11-28 23:20:28.567369-05)
  [241] squashed-241 (applied 2026-11-28 23:20:28.567369-05)
  [242] squashed-242 (applied 2026-11-28 23:20:28.567369-05)
  [243] squashed-243 (applied 2026-11-28 23:20:28.567369-05)
  [244] squashed-244 (applied 2026-11-28 23:20:28.567369-05)
  [245] squashed-245 (applied 2026-11-28 23:20:28.567369-05)
  [246] squashed-246 (applied 2026-11-28 23:20:28.567369-05)
  [247] squashed-247 (applied 2026-11-28 23:20:28.567369-05)
  [248] squashed-248 (applied 2026-11-28 23:20:28.567369-05)
  [249] squashed-249 (applied 2026-11-28 23:20:28.567369-05)
  [250] squashed-250 (applied 2026-11-28 23:20:28.567369-05)
  [251] squashed-251 (applied 2026-11-28 23:20:28.567369-05)
  [252] squashed-252 (applied 2026-11-28 23:20:28.567369-05)
  [253] squashed-253 (applied 2026-11-28 23:20:28.567369-05)
  [254] squashed-254 (applied 2026-11-28 23:20:28.567369-05)
  [255] squashed-255 (applied 2026-11-28 23:20:28.567369-05)
  [256] squashed-256 (applied 2026-11-28 23:20:28.567369-05)
  [257] squashed-257 (applied 2026-11-28 23:20:28.567369-05)
  [258] squashed-258 (applied 2026-11-28 23:20:28.567369-05)
  [260] squashed-260 (applied 2026-11-28 23:20:28.567369-05)
  [261] squashed-261 (applied 2026-11-28 23:20:28.567369-05)
  [262] squashed-262 (applied 2026-11-28 23:20:28.567369-05)
  [263] squashed-263 (applied 2026-11-28 23:20:28.567369-05)
  [264] squashed-264 (applied 2026-11-28 23:20:28.567369-05)
  [265] squashed-265 (applied 2026-11-28 23:20:28.567369-05)
  [266] squashed-266 (applied 2026-11-28 23:20:28.567369-05)
  [267] squashed-267 (applied 2026-11-28 23:20:28.567369-05)
  [268] squashed-268 (applied 2026-11-28 23:20:28.567369-05)
  [269] squashed-269 (applied 2026-11-28 23:20:28.567369-05)
  [270] squashed-270 (applied 2026-11-28 23:20:28.567369-05)
  [271] squashed-271 (applied 2026-11-28 23:20:28.567369-05)
  [272] squashed-272 (applied 2026-11-28 23:20:28.567369-05)
  [273] squashed-273 (applied 2026-11-28 23:20:28.567369-05)
  [274] squashed-274 (applied 2026-11-28 23:20:28.567369-05)
  [275] squashed-275 (applied 2026-11-28 23:20:28.567369-05)
  [276] squashed-276 (applied 2026-11-28 23:20:28.567369-05)
  [277] squashed-277 (applied 2026-11-28 23:20:28.567369-05)
  [278] squashed-278 (applied 2026-11-28 23:20:28.567369-05)
  [279] squashed-279 (applied 2026-11-28 23:20:28.567369-05)
  [280] squashed-280 (applied 2026-11-28 23:20:28.567369-05)
  [281] squashed-281 (applied 2026-11-28 23:20:28.567369-05)
  [282] squashed-282 (applied 2026-11-28 23:20:28.567369-05)
  [283] squashed-283 (applied 2026-11-28 23:20:28.567369-05)
  [284] squashed-284 (applied 2026-11-28 23:20:28.567369-05)
  [285] squashed-285 (applied 2026-11-28 23:20:28.567369-05)
  [286] squashed-286 (applied 2026-11-28 23:20:28.567369-05)
  [287] squashed-287 (applied 2026-11-28 23:20:28.567369-05)
  [288] squashed-288 (applied 2026-11-28 23:20:28.567369-05)
  [289] squashed-289 (applied 2026-11-28 23:20:28.567369-05)
  [290] squashed-290 (applied 2026-11-28 23:20:28.567369-05)
  [291] squashed-291 (applied 2026-11-28 23:20:28.567369-05)
  [292] squashed-292 (applied 2026-11-28 23:20:28.567369-05)
  [293] squashed-293 (applied 2026-11-28 23:20:28.567369-05)
  [294] squashed-294 (applied 2026-11-28 23:20:28.567369-05)
  [295] squashed-295 (applied 2026-11-28 23:20:28.567369-05)
  [296] squashed-296 (applied 2026-11-28 23:20:28.567369-05)
  [297] squashed-297 (applied 2026-11-28 23:20:28.567369-05)
  [300] squashed-300 (applied 2026-11-28 23:20:28.567369-05)
  [301] squashed-301 (applied 2026-11-28 23:20:28.567369-05)
  [302] squashed-302 (applied 2026-11-28 23:20:28.567369-05)
  [303] squashed-303 (applied 2026-11-28 23:20:28.567369-05)
  [304] squashed-304 (applied 2026-11-28 23:20:28.567369-05)
  [305] squashed-305 (applied 2026-11-28 23:20:28.567369-05)
  [306] squashed-306 (applied 2026-11-28 23:20:28.567369-05)
  [307] squashed-307 (applied 2026-11-28 23:20:28.567369-05)
  [308] squashed-308 (applied 2026-11-28 23:20:28.567369-05)
  [309] squashed-309 (applied 2026-11-28 23:20:28.567369-05)
  [310] squashed-310 (applied 2026-11-28 23:20:28.567369-05)
  [311] squashed-311 (applied 2026-11-28 23:20:28.567369-05)
  [312] squashed-312 (applied 2026-11-28 23:20:28.567369-05)
  [313] squashed-313 (applied 2026-11-28 23:20:28.567369-05)
  [314] squashed-314 (applied 2026-11-28 23:20:28.567369-05)
  [315] squashed-315 (applied 2026-11-28 23:20:28.567369-05)
  [316] squashed-316 (applied 2026-11-28 23:20:28.567369-05)
  [317] squashed-317 (applied 2026-11-28 23:20:28.567369-05)
  [318] squashed-318 (applied 2026-11-28 23:20:28.567369-05)
  [319] squashed-319 (applied 2026-11-28 23:20:28.567369-05)
  [320] squashed-320 (applied 2026-11-28 23:20:28.567369-05)
  [322] squashed-322 (applied 2026-11-28 23:20:28.567369-05)
  [323] squashed-323 (applied 2026-11-28 23:20:28.567369-05)
  [324] squashed-324 (applied 2026-11-28 23:20:28.567369-05)
  [325] squashed-325 (applied 2026-11-28 23:20:28.567369-05)
  [326] squashed-326 (applied 2026-11-28 23:20:28.567369-05)
  [327] squashed-327 (applied 2026-11-28 23:20:28.567369-05)
  [328] squashed-328 (applied 2026-11-28 23:20:28.567369-05)
  [329] squashed-329 (applied 2026-11-28 23:20:28.567369-05)
  [330] squashed-330 (applied 2026-11-28 23:20:28.567369-05)
  [331] squashed-331 (applied 2026-11-28 23:20:28.567369-05)
  [332] squashed-332 (applied 2026-11-28 23:20:28.567369-05)
  [333] squashed-333 (applied 2026-11-28 23:20:28.567369-05)
  [334] squashed-334 (applied 2026-11-28 23:20:28.567369-05)
  [335] squashed-335 (applied 2026-11-28 23:20:28.567369-05)
  [336] squashed-336 (applied 2026-11-28 23:20:28.567369-05)
  [337] squashed-337 (applied 2026-11-28 23:20:28.567369-05)
  [338] squashed-338 (applied 2026-11-28 23:20:28.567369-05)
  [339] squashed-339 (applied 2026-11-28 23:20:28.567369-05)
  [340] squashed-340 (applied 2026-11-28 23:20:28.567369-05)
  [341] squashed-341 (applied 2026-11-28 23:20:28.567369-05)

Issues:
  [001] checksum_mismatch: Expected , found 9ce4532975a1fa7d
  [002] checksum_mismatch: Expected , found 86a99de2314781ae
  [003] checksum_mismatch: Expected , found 4335cedef3ae67f0
  [004] checksum_mismatch: Expected , found 888014bbb3f558df
  [005] checksum_mismatch: Expected , found 29dffa0ab09b5bb1
  [006] checksum_mismatch: Expected , found 16d5f343d45c5de0
  [007] checksum_mismatch: Expected , found 80a0249850504647
  [008] checksum_mismatch: Expected , found 715f6ad92bb0c2b8
  [009] checksum_mismatch: Expected , found 77f4a4d13920f31c
  [010] checksum_mismatch: Expected , found 7f947f417c2a0ceb
  [011] checksum_mismatch: Expected , found 1269f96b414eea74
  [012] checksum_mismatch: Expected , found 25edda61c0db28f0
  [013] checksum_mismatch: Expected , found 4cfebd96877fa2b0
  [014] checksum_mismatch: Expected , found 62119a65850ab993
  [015] checksum_mismatch: Expected , found 7ccef4998f83107e
  [016] checksum_mismatch: Expected , found f2202a550a1afb6d
  [017] checksum_mismatch: Expected , found 0c1882591a716439
  [018] checksum_mismatch: Expected , found fb729cdbbd839fa6
  [019] checksum_mismatch: Expected , found 295f300e3d126f16
  [020] checksum_mismatch: Expected , found 0c2169255f8ff065
  [021] checksum_mismatch: Expected , found 5c47d97df25e6cad
  [022] checksum_mismatch: Expected , found 32c473f1b8e61ee8
  [023] checksum_mismatch: Expected , found 548817c21f39a9f6
  [024] checksum_mismatch: Expected , found df5652e6361cfae8
  [025] checksum_mismatch: Expected , found e79c9fc2453517bd
  [026] checksum_mismatch: Expected , found ae07748c6a9683ca
  [027] checksum_mismatch: Expected , found fa7bd2ae3121b71b
  [028] checksum_mismatch: Expected , found ccddb264cf89107d
  [029] checksum_mismatch: Expected , found be24b288d78cd245
  [030] checksum_mismatch: Expected , found 42bbf8110c87a7a6
  [031] checksum_mismatch: Expected , found af31a5843cc1a529
  [032] checksum_mismatch: Expected , found ee4c200a0404fac1
  [033] checksum_mismatch: Expected , found afc5aa2ed124daa7
  [034] checksum_mismatch: Expected , found 2d60c344b8359adc
  [035] checksum_mismatch: Expected , found dacb0686d2ea0061
  [036] checksum_mismatch: Expected , found ec48626fea8d40f8
  [037] checksum_mismatch: Expected , found efda5a3dd25925af
  [038] checksum_mismatch: Expected , found 0ee2f530c7a4db19
  [039] checksum_mismatch: Expected , found af58465b2848a991
  [040] checksum_mismatch: Expected , found 789bc241112b7ca7
  [041] checksum_mismatch: Expected , found 41249e647ad3e788
  [042] checksum_mismatch: Expected , found f673b4dd4f283411
  [043] checksum_mismatch: Expected , found fc6b73c55aa563b1
  [044] checksum_mismatch: Expected , found c32a93a4212f3384
  [046] checksum_mismatch: Expected , found 9db4d32d8be70a02
  [047] checksum_mismatch: Expected , found 14321637365c734d
  [048] checksum_mismatch: Expected , found 6f4c0f2acee996d8
  [049] checksum_mismatch: Expected , found eabc7b07d0fed05b
  [050] checksum_mismatch: Expected , found b2c8a3c86f7707f4
  [051] checksum_mismatch: Expected , found 468d3ccce89eea7e
  [052] checksum_mismatch: Expected , found 68a941e95769293b
  [053] checksum_mismatch: Expected , found 9597e9f81d1f6dc4
  [054] checksum_mismatch: Expected , found 9dfdde84e46f9570
  [055] checksum_mismatch: Expected , found 1ed007f6066fe531
  [056] checksum_mismatch: Expected , found 23dbe3c3426de52b
  [057] checksum_mismatch: Expected , found 07887fea96712525
  [058] checksum_mismatch: Expected , found 1f4466046ab484f0
  [059] checksum_mismatch: Expected , found 466b659883057933
  [060] checksum_mismatch: Expected , found f632799f02619d56
  [061] checksum_mismatch: Expected , found db316c524a5d1fe5
  [062] checksum_mismatch: Expected , found c03fa8ff881240a6
  [063] checksum_mismatch: Expected , found c4ffb0f20dd7053a
  [064] checksum_mismatch: Expected , found d24c4b77be52863b
  [065] checksum_mismatch: Expected , found 5aa0e23f0fe84bf4
  [066] checksum_mismatch: Expected , found 6e122228b6167d5e
  [067] checksum_mismatch: Expected , found bf1fbb2c78024b6c
  [069] checksum_mismatch: Expected , found 9a39e41cc6d29030
  [070] checksum_mismatch: Expected , found 322f25092f9668e9
  [071] checksum_mismatch: Expected , found fa7a75258fa46239
  [072] checksum_mismatch: Expected , found 8180b60098faee54
  [073] checksum_mismatch: Expected , found 2c8ad0344cef99f6
  [074] checksum_mismatch: Expected , found 34bf49dbb224d473
  [075] checksum_mismatch: Expected , found ea611396ef966127
  [076] checksum_mismatch: Expected , found e6b5bdf57a1c91c9
  [077] checksum_mismatch: Expected , found 16cf5ac5824515a3
  [078] checksum_mismatch: Expected , found 6c7c4fa36296cf24
  [079] checksum_mismatch: Expected , found 59e6a934f7cb90e8
  [080] checksum_mismatch: Expected , found d3c7f9dd7461bb4d
  [081] checksum_mismatch: Expected , found cce0b6bd6ff6c789
  [082] checksum_mismatch: Expected , found 20ce2b6cc6de0279
  [083] checksum_mismatch: Expected , found 041420e6968a7f7f
  [084] checksum_mismatch: Expected , found f9b9f76b785024f4
  [085] checksum_mismatch: Expected , found 45967371c7954fdd
  [086] checksum_mismatch: Expected , found 61fa378e52b7f6fa
  [087] checksum_mismatch: Expected , found ea803a7dd20c3d9d
  [088] checksum_mismatch: Expected , found 4250af87d08f529e
  [089] checksum_mismatch: Expected , found 0aa734b36c3bd636
  [090] checksum_mismatch: Expected , found eae154843f01c98c
  [091] checksum_mismatch: Expected , found 60c521c28f772882
  [092] checksum_mismatch: Expected , found 08cb6bf3ab94bd8a
  [093] checksum_mismatch: Expected , found 798493e34079daec
  [094] checksum_mismatch: Expected , found c8f78cfc39436ec2
  [095] checksum_mismatch: Expected , found a2966408944eebd5
  [096] checksum_mismatch: Expected , found 3d34465a00355807
  [097] checksum_mismatch: Expected , found 143280e4105e1191
  [098] checksum_mismatch: Expected , found de73985d93670496
  [099] checksum_mismatch: Expected , found c724225abfdc777c
  [100] checksum_mismatch: Expected , found 53b13f56fdbdbba2
  [101] checksum_mismatch: Expected , found 0c59490e1c2b0c3e
  [102] checksum_mismatch: Expected , found 7eb31f6571cd8d03
  [105] checksum_mismatch: Expected , found 28ce731fccb1eb71
  [106] checksum_mismatch: Expected , found 6b31df8bb7535cac
  [107] checksum_mismatch: Expected , found 96e31e4b6e42efb5
  [108] checksum_mismatch: Expected , found df91a571fd7581c0
  [109] checksum_mismatch: Expected , found 8e38b4b69270fe15
  [110] checksum_mismatch: Expected , found 0e7d6439216f1b72
  [111] checksum_mismatch: Expected , found dc1999a48319d355
  [112] checksum_mismatch: Expected , found 3d3d003bcda1ef04
  [113] checksum_mismatch: Expected , found b593f01c78477ef0
  [114] checksum_mismatch: Expected , found 68e4d2ae15b39cea
  [115] checksum_mismatch: Expected , found 788eea7f8385b4b5
  [116] checksum_mismatch: Expected , found 53bcfc4ac2f0b1e9
  [117] checksum_mismatch: Expected , found 01a04b45734a4561
  [118] checksum_mismatch: Expected , found 82fc592df0cac4a6
  [119] checksum_mismatch: Expected , found 71a2b85e58301dda
  [120] checksum_mismatch: Expected , found 6bb165001401c6da
  [121] checksum_mismatch: Expected , found e5d054fbf757faef
  [122] checksum_mismatch: Expected , found c3dfc294889aace4
  [123] checksum_mismatch: Expected , found 5a78e00a3df4c45e
  [124] checksum_mismatch: Expected , found 15dd634db8a3c6f2
  [125] checksum_mismatch: Expected , found 1b19fc7088f314da
  [126] checksum_mismatch: Expected , found 2769f640e8a04ec2
  [127] checksum_mismatch: Expected , found 219fc3ceede6e934
  [128] checksum_mismatch: Expected , found 0e156a477d8c6725
  [129] checksum_mismatch: Expected , found 48126f50b681c329
  [130] checksum_mismatch: Expected , found 2b042e3d1545f0cb
  [131] checksum_mismatch: Expected , found fc1081a98d78e34d
  [132] checksum_mismatch: Expected , found b7201e1a337ffc7f
  [133] checksum_mismatch: Expected , found 2ef0317f654679d3
  [134] checksum_mismatch: Expected , found 5f8c2f81ecabcc50
  [135] checksum_mismatch: Expected , found 51ee8803013afede
  [136] checksum_mismatch: Expected , found 6d79c4930ef45e5e
  [137] checksum_mismatch: Expected , found f22ebdce3c5a2707
  [138] checksum_mismatch: Expected , found 844de0e449d19702
  [139] checksum_mismatch: Expected , found 0905e64e57717d51
  [140] checksum_mismatch: Expected , found 4672eacf4ec99341
  [141] checksum_mismatch: Expected , found b7100cdf9229acbd
  [142] checksum_mismatch: Expected , found b733629a4a8b3e11
  [146] checksum_mismatch: Expected , found 1c1527d3266e1803
  [154] checksum_mismatch: Expected , found 6a717c2491a42f13
  [155] checksum_mismatch: Expected , found 199d211710728f46
  [157] checksum_mismatch: Expected , found f818f49c8668206e
  [158] checksum_mismatch: Expected , found 032fae2d39b12632
  [159] checksum_mismatch: Expected , found b04bb6cfef28455a
  [160] checksum_mismatch: Expected , found 55d3161b2bd1ad38
  [161] checksum_mismatch: Expected , found 61c093da13857660
  [162] checksum_mismatch: Expected , found 42eb9883023f93df
  [163] checksum_mismatch: Expected , found 179ea6611e896219
  [166] checksum_mismatch: Expected , found 37a336bda8900708
  [167] checksum_mismatch: Expected , found 38815d3704e1aa67
  [169] checksum_mismatch: Expected , found 07cb35a4fb106118
  [174] checksum_mismatch: Expected , found 71084e8c538a53ea
  [175] checksum_mismatch: Expected , found a65e3c60d2453678
  [176] checksum_mismatch: Expected , found 24f89a42998c6e35
  [180] checksum_mismatch: Expected , found c2089ac422fce5b7
  [181] checksum_mismatch: Expected , found aef5498d24470f53
  [182] checksum_mismatch: Expected , found f055a1789331e2bb
  [183] checksum_mismatch: Expected , found de58c482f2e037a8
  [184] checksum_mismatch: Expected , found fd5d6eed64d5eddb
  [185] checksum_mismatch: Expected , found 790deaa378eb5002
  [187] checksum_mismatch: Expected , found 2ba70b48c375572a
  [188] checksum_mismatch: Expected , found fee25acd5db3a95d
  [189] checksum_mismatch: Expected , found 547bdfba15e1dedb
  [190] checksum_mismatch: Expected , found cdb008fde067c825
  [191] checksum_mismatch: Expected , found 3879d1a94a67389a
  [192] checksum_mismatch: Expected , found 1e7f18416203e72b
  [193] checksum_mismatch: Expected , found 90a14fc57b4eb637
  [194] checksum_mismatch: Expected , found aef02983ff501776
  [195] checksum_mismatch: Expected , found bad24ba4f470c8f3
  [196] checksum_mismatch: Expected , found 1c8488e6333cc17a
  [200] checksum_mismatch: Expected , found 8e02c5013b4c35b0
  [201] checksum_mismatch: Expected , found 615e8414b5c39cb5
  [202] checksum_mismatch: Expected , found d78e5309547e1731
  [203] checksum_mismatch: Expected , found 2d43428750bde179
  [204] checksum_mismatch: Expected , found e9be834eae9857e0
  [206] checksum_mismatch: Expected , found 67a35a9dd6f939b0
  [207] checksum_mismatch: Expected , found 5afe3e905861955b
  [208] checksum_mismatch: Expected , found 9cd1006510f96747
  [209] checksum_mismatch: Expected , found 26aef10cd5a7b41a
  [210] checksum_mismatch: Expected , found f121cfe1a8a688d7
  [211] checksum_mismatch: Expected , found e2be6d638195ff82
  [212] checksum_mismatch: Expected , found a805e06714e00555
  [213] checksum_mismatch: Expected , found 8914d476bc0f0b34
  [214] checksum_mismatch: Expected , found b60637c70954115b
  [215] checksum_mismatch: Expected , found ebaa32052926b407
  [216] checksum_mismatch: Expected , found 0642687194602764
  [217] checksum_mismatch: Expected , found f75f072952f4e535
  [218] checksum_mismatch: Expected , found 6d7a505798768af8
  [219] checksum_mismatch: Expected , found 87f5f28a59f2568f
  [221] checksum_mismatch: Expected , found 946e073165370299
  [222] checksum_mismatch: Expected , found 40e864c3fd68f37c
  [223] checksum_mismatch: Expected , found 4278f9d2f63ebd92
  [224] checksum_mismatch: Expected , found d64bf4075117d0e0
  [225] checksum_mismatch: Expected , found e5089219fbb6c0ec
  [226] checksum_mismatch: Expected , found ecfdcffdcb074c20
  [227] checksum_mismatch: Expected , found 4fc5d5ac21feb3e9
  [228] checksum_mismatch: Expected , found a572434e6ad24d35
  [229] checksum_mismatch: Expected , found 2fd9593d0141ea7e
  [230] checksum_mismatch: Expected , found e1073258682571a3
  [231] checksum_mismatch: Expected , found e7334c7c32aca9b3
  [233] checksum_mismatch: Expected , found 404b8980e905bf06
  [234] checksum_mismatch: Expected , found 3b6788a1731684a4
  [235] checksum_mismatch: Expected , found 085a829c640ba6a7
  [236] checksum_mismatch: Expected , found 778c27e63d06eeb6
  [237] checksum_mismatch: Expected , found aa9b76d9634d8775
  [238] checksum_mismatch: Expected , found 4fa4ab69279f526f
  [239] checksum_mismatch: Expected , found 6ce9e30fd2e8977d
  [240] checksum_mismatch: Expected , found a1182d42f2e9259b
  [241] checksum_mismatch: Expected , found 90323fdb247f5ff7
  [242] checksum_mismatch: Expected , found 2c07344d2ade6b99
  [243] checksum_mismatch: Expected , found c85a94187243bdc4
  [244] checksum_mismatch: Expected , found efbcbc8158e3c69c
  [245] checksum_mismatch: Expected , found dd41e075dba3afa4
  [246] checksum_mismatch: Expected , found 8f04ab0b26da3ebe
  [247] checksum_mismatch: Expected , found e78b24a4cb9bb112
  [248] checksum_mismatch: Expected , found 4fb5b2cde39e5e0a
  [249] checksum_mismatch: Expected , found de0ad29147ed45fd
  [250] checksum_mismatch: Expected , found dcf6e7e50bcdcf15
  [251] checksum_mismatch: Expected , found beb80c26385b5fa9
  [252] checksum_mismatch: Expected , found 83f8ccca0cc5b842
  [253] checksum_mismatch: Expected , found 33819eb4ecbbb64f
  [254] checksum_mismatch: Expected , found fd7c6ed9c672efee
  [255] checksum_mismatch: Expected , found 6c5f7a006071bc39
  [256] checksum_mismatch: Expected , found 1d49329ea6e61e7a
  [257] checksum_mismatch: Expected , found 342c014fbe56b1ce
  [258] checksum_mismatch: Expected , found 1ca8c9efacdf0624
  [260] checksum_mismatch: Expected , found 546234462ca0a613
  [261] checksum_mismatch: Expected , found 7ee2539b7a5db203
  [262] checksum_mismatch: Expected , found 1a261eef803edcf3
  [263] checksum_mismatch: Expected , found 38a04381bfeaefde
  [264] checksum_mismatch: Expected , found 17fddaed399c9a4e
  [265] checksum_mismatch: Expected , found 5f599fc0e0fbaacf
  [266] checksum_mismatch: Expected , found 2d299c875ec3f864
  [267] checksum_mismatch: Expected , found 622a141132e3ca85
  [268] checksum_mismatch: Expected , found 23f3e4934e8bf02e
  [269] checksum_mismatch: Expected , found 206aef88c57627d6
  [270] checksum_mismatch: Expected , found 6832f0daf716a099
  [271] checksum_mismatch: Expected , found d2883b515584be1a
  [272] checksum_mismatch: Expected , found 2396bf1efe0c26e8
  [273] checksum_mismatch: Expected , found 857d658fcf3721df
  [274] checksum_mismatch: Expected , found bf6cd031dbdd791c
  [275] checksum_mismatch: Expected , found c07bea51840d2f63
  [276] checksum_mismatch: Expected , found 837ac13bccff9dc5
  [277] checksum_mismatch: Expected , found 9d73fe2e60e04902
  [278] checksum_mismatch: Expected , found 1a17763243641e84
  [279] checksum_mismatch: Expected , found 18eac33d84340a4a
  [280] checksum_mismatch: Expected , found 6d6fc86436ee0cfc
  [281] checksum_mismatch: Expected , found 574aaab3780b0f2f
  [282] checksum_mismatch: Expected , found e4a13c9177112b11
  [283] checksum_mismatch: Expected , found c49b0abe71b36ea4
  [284] checksum_mismatch: Expected , found d8c065f7d1b9537e
  [285] checksum_mismatch: Expected , found aa59ccb209fb2b16
  [286] checksum_mismatch: Expected , found 419cd402380d17ab
  [287] checksum_mismatch: Expected , found c271c4ddb638839c
  [288] checksum_mismatch: Expected , found 3edec60338b2a938
  [289] checksum_mismatch: Expected , found 93ec358f58d3933f
  [290] checksum_mismatch: Expected , found 4a299279785c71ef
  [291] checksum_mismatch: Expected , found 95f322f24f4435a0
  [292] checksum_mismatch: Expected , found a2714185046aae9b
  [293] checksum_mismatch: Expected , found ab9902f1605e69f5
  [294] checksum_mismatch: Expected , found 66817a8d8c315846
  [295] checksum_mismatch: Expected , found ba13603d41e5d2db
  [296] checksum_mismatch: Expected , found f8da902999c23755
  [297] checksum_mismatch: Expected , found 9bb6ba6b787a7b2d
  [300] checksum_mismatch: Expected , found e86f529a98edea0c
  [301] checksum_mismatch: Expected , found 673ba4822959b8e5
  [302] checksum_mismatch: Expected , found 369e3119f00045c0
  [303] checksum_mismatch: Expected , found 92cb9e0885d7a002
  [304] checksum_mismatch: Expected , found 491805578123e7f8
  [305] checksum_mismatch: Expected , found aa1130e3d45a0653
  [306] checksum_mismatch: Expected , found 758f2e4d229b0a35
  [307] checksum_mismatch: Expected , found cf0d12b1fc0487de
  [308] checksum_mismatch: Expected , found e1fc360951f08358
  [309] checksum_mismatch: Expected , found ef2bc32c8e502c2a
  [310] checksum_mismatch: Expected , found 83497d7d6a627f65
  [311] checksum_mismatch: Expected , found 85114c620d5cb792
  [312] checksum_mismatch: Expected , found bf694ac54611b890
  [313] checksum_mismatch: Expected , found 15a9ba82f7a98cc5
  [314] checksum_mismatch: Expected , found efdb936199172cdb
  [315] checksum_mismatch: Expected , found 2cf283029e44d78b
  [316] checksum_mismatch: Expected , found 4c1c22df90068556
  [317] checksum_mismatch: Expected , found 81d60017e466ca97
  [318] checksum_mismatch: Expected , found 05d7b42208fbaafc
  [319] checksum_mismatch: Expected , found 7b3576dd3d05656a
  [320] checksum_mismatch: Expected , found 754fcfebb40c4567
  [322] checksum_mismatch: Expected , found 8a56b0408aff7b04
  [323] checksum_mismatch: Expected , found c1c8a30ae5e8e757
  [324] checksum_mismatch: Expected , found 47bdc3e8026b39cc
  [325] checksum_mismatch: Expected , found 42ccce463a637c43
  [326] checksum_mismatch: Expected , found c3d188dfbaa94294
  [327] checksum_mismatch: Expected , found ce7868db750229f0
  [328] checksum_mismatch: Expected , found e2a39a3d486d00fe
  [329] checksum_mismatch: Expected , found 5fa11bea13821cd3
  [330] checksum_mismatch: Expected , found efda8b6d834c6981
  [331] checksum_mismatch: Expected , found ad51e6ae847e9ac7
  [332] checksum_mismatch: Expected , found 7181438b956f05fc
  [333] checksum_mismatch: Expected , found e521d979f0eb0b4b
  [334] checksum_mismatch: Expected , found eb14fe3273059390
  [335] checksum_mismatch: Expected , found 5809316035467fa9
  [336] checksum_mismatch: Expected , found 3d0c141a2215e70f
  [337] checksum_mismatch: Expected , found feb6f8a3154c8e65
  [338] checksum_mismatch: Expected , found 9c5362f8c2e2e07a
  [339] checksum_mismatch: Expected , found 46b3f8b90402a5dd
  [340] checksum_mismatch: Expected , found 0463e9ab3449fdb1
  [341] checksum_mismatch: Expected , found bd222584997109b0
```

## Classification of each migration's `up.py` (task `task-det-6d6a1bed33-d2`)

Read from `tools/db/migrations/<version>/up.py` (all 10 are `up.py`; none has an `up.sql`).
"Reversible" is the migration's own `meta.json` `reversible` flag, checked against what
its `down.py` actually does. Row counts are a read-only `SELECT COUNT(*)` against the same
target (`icdev` on `localhost:5432`, PostgreSQL), run 2026-12-11 16:04:05 -05:00 in a session
opened read-only (psycopg2 `readonly=True`; `SHOW transaction_read_only` = `on`), ending in a
ROLLBACK. Nothing was written to the database.

**Read these counts as POST-apply.** As the verdict above says, all 10 were applied on
2026-12-09 19:32:08 -05:00, so each count is the table as it stands *after* its migration ran,
not what a deploy would face. `absent` = `to_regclass('public.<t>')` is NULL (the migration
skips an absent table, so it was a no-op for it).

| # | Version | Name | Kind | Tables it touches | Reversible | Live rows (`COUNT(*)`) |
|---|---|---|---|---|---|---|
| 1 | `20261206210125` | `dashboard_users_security_decision_roles` | additive (CHECK widened: DROP + re-ADD `dashboard_users_role_check` with 17 roles; PG only) | `dashboard_users` | **no** (`down` is a no-op: narrowing would reject users holding the new roles) | `dashboard_users` 838 |
| 2 | `20261206233241` | `saml_replay_cache` | additive (new table + index) | `saml_replay_cache` | yes (`down` drops it — a cache, no durable data) | `saml_replay_cache` 0 |
| 3 | `20261207004309` | `idc_sop_authorship` | additive (new table + index) **+ append-only triggers on that new table** (UPDATE/DELETE; no TRUNCATE trigger) | `idc_sop_authorship` | yes, conditionally (`down` drops it only while empty; refuses with rows) | `idc_sop_authorship` 0 |
| 4 | `20261207010751` | `dashboard_users_ao_role` | additive (CHECK widened to 18 roles, adds `ao`; PG only) | `dashboard_users` | **no** (`down` is a no-op) | `dashboard_users` 838 |
| 5 | `20261207011611` | `ndc_party_approval` | additive (new table **+ append-only triggers** UPDATE/DELETE/TRUNCATE; 5 nullable `ADD COLUMN`s) | `nc_org_membership_events` (new), `nc_peering_agreements` (+3 cols), `federal_ip_space_definitions` (+2 cols) | **no** (`down` is a no-op: would erase approval history) | `nc_org_membership_events` 0; `nc_peering_agreements` 0; `federal_ip_space_definitions` absent |
| 6 | `20261207025944` | `drop_nc_users` | **DESTRUCTIVE** (`DROP TABLE IF EXISTS nc_users`) | `nc_users` | **no** (`down` is a no-op; the table and its default `admin`/`admin` credential are not restored) | `nc_users` **absent — 0 rows** (already dropped on 2026-12-09) |
| 7 | `20261207040153` | `audit_trail_append_only` | **trigger** (immutability: `icdev_append_only()` + BEFORE UPDATE/DELETE row triggers + BEFORE TRUNCATE statement trigger) | `audit_trail`, `audit`, `audit_chain_genesis`, `audit_trail_archive` | **no** (`down` is a no-op: the audit trail stays append-only) | `audit_trail` 19,686; `audit` absent; `audit_chain_genesis` 1; `audit_trail_archive` 0 |
| 8 | `20261207041047` | `security_audit_append_only` | **trigger** (same immutability triggers on 16 tables) **+ drops a FK constraint** `aac_audit_log_scan_id_fkey` (PG `DROP CONSTRAINT`; SQLite rebuilds `aac_audit_log` copying every row) | `aac_audit_log`, `rls_audit`, `column_mask_audit`, `field_filter_audit`, `osint_privacy_audit`, `ace_audit_log`, `ace_step_audit_log`, `ace_trust_ledger`, `cortex_audit`, `cortex_search_history`, `llm_gateway_audit`, `prompt_audit_log`, `redaction_audit`, `egress_policy_audit`, `encryption_key_history`, `zta_lac_audit` | **no** (`down` is a no-op) | `ace_audit_log` 553; `ace_trust_ledger` 11; `cortex_audit` 170; `cortex_search_history` 22; `redaction_audit` 1,336; the other 11 are 0 (`aac_audit_log`, `rls_audit`, `column_mask_audit`, `field_filter_audit`, `osint_privacy_audit`, `ace_step_audit_log`, `llm_gateway_audit`, `prompt_audit_log`, `egress_policy_audit`, `encryption_key_history`, `zta_lac_audit`) |
| 9 | `20261207220907` | `canvas_audit_append_only` | **trigger** (same immutability triggers on 14 canvas audit tables) | `aadc_audit`, `aiify_audit_log`, `aiml_audit`, `ccc_audit`, `dsoc_audit`, `noc_audit`, `pmc_audit`, `qdc_audit`, `slides_audit`, `mc_audit`, `od_audit`, `pc_audit`, `idc_audit`, `nc_nqe_audit_log` | **no** (`down` is a no-op) | `aiify_audit_log` 51; `qdc_audit` 48; `slides_audit` 3; `mc_audit` 129; the other 10 are 0 |
| 10 | `20261207233158` | `ndc_crud_created_by` | additive (nullable `created_by TEXT` added to 3 tables) | `nc_alert_rules`, `nc_facilities`, `nc_racks` | **no** (`down` is a no-op: keeps the recorded creator) | `nc_alert_rules` 0; `nc_facilities` 0; `nc_racks` 0 |

Totals: 10 rows — 6 additive (two of which, #3 and #5, also put append-only triggers on
the new table they create), **1 DESTRUCTIVE** (#6), 3 trigger (#7, #8, #9). Only #2 and
#3 can be rolled back, and #3 only while its table is empty.

### `20261207025944_drop_nc_users` — DESTRUCTIVE

- **Live row count: `nc_users` does not exist on the target — 0 rows.** It was dropped when the
  migration applied on 2026-12-09 19:32:08 -05:00. The row count from *before* the drop was
  not recorded anywhere this preflight could read; by design it held only the `admin`/`admin`
  default seeded by the network canvas `init_db` (an unsalted sha256), and no code ever read it.
- **FK dependents: none.** `pg_constraint` holds no foreign key whose target is `nc_users`, and
  none could have existed when it ran: `DROP TABLE` without `CASCADE` fails on a referenced
  table, and this migration succeeded. In source, `git log -S "REFERENCES nc_users"` over
  `tools/` finds no commit that ever declared one. The `user_id` columns on
  `nc_audit`, `nc_collab_sessions`, `nc_favorites`, `nc_ingestion_log` and
  `nc_org_membership_events` are plain `TEXT` with no FK to it.
- Former shape (from `tools/network/db/init_db.py` before commit `204c22594`): `id`,
  `username UNIQUE`, `display_name`, `password_hash`, `role`, `is_active`, `last_login`,
  `created_at`. The canvas `init_db` now also runs `DROP TABLE IF EXISTS nc_users` for an
  older SQLite canvas database, which this migration never reaches.
- Data-loss risk on a NOT-yet-migrated database: whatever rows `nc_users` holds there. Run
  `SELECT COUNT(*) FROM nc_users` on that database first; expect 1 (the seeded default).

### The three `*_append_only` migrations — immutability triggers

`20261207040153_audit_trail_append_only`, `20261207041047_security_audit_append_only` and
`20261207220907_canvas_audit_append_only` change no data. They make 34 declared tables (33 present on the target) refuse
`UPDATE`, `DELETE` and, on PostgreSQL, `TRUNCATE`, through the shared
`icdev_append_only()` trigger function. That holds for every role, including the
application's own SQL and operator maintenance. After they are applied:

- **Any job that prunes, archives or corrects these tables in place now fails.** For example,
  a retention purge on `redaction_audit` (1,336 rows) or `audit_trail` (19,686 rows) now
  raises `<table> is append-only`. Archival must copy and never delete. To undo this you
  would `DROP TRIGGER` by hand, because each `down` is a deliberate no-op.
- Verified on the target: every present table in all three batches carries
  `<t>_no_update`, `<t>_no_delete` and `<t>_no_truncate` (read from `pg_trigger`). One table
  in the three batches is absent and was skipped: `audit`.
- `security_audit_append_only` also drops the `aac_audit_log.scan_id` FK (`ON DELETE SET
  NULL`), which would otherwise UPDATE audit rows when a scan is deleted. On the target
  `aac_audit_log_scan_id_fkey` is gone. On a SQLite database this step rebuilds
  `aac_audit_log` in one transaction.
- `idc_sop_authorship` (#3) also installs append-only triggers, but only on the table it
  creates. Its PG triggers are UPDATE/DELETE only, with no TRUNCATE trigger (`pg_trigger`
  shows 2 triggers, not 3). `nc_org_membership_events` (#5) has all three.

## Dry run, backup and rollback (task `task-det-6d6a1bed33-d3`)

### Result: the dry run lists 0 versions, not the 10 expected

**The expected listing of 10 cannot be produced on this target, because nothing is pending.**
All 10 were applied on 2026-12-09 19:32:08 -05:00 (see the verdict above), so
`--up --dry-run` has nothing to preview.

| Check | Expected by the task | Measured |
|---|---|---|
| Versions listed by the dry run | the 10 above | **0** |
| Of the 10, missing from the dry run | 0 | 10, all already recorded in `schema_migrations` |
| Extra versions (blockers) | 0 | **0: no extra version, no blocker** |
| Checkout behind `origin/main` | no | no (0 commits; no "absent here" warning printed) |

There is nothing to deploy to this database: a real `--up` from this commit would apply nothing.
On a different database that still has the 10 pending, re-run the dry run there. Every version
it lists beyond these 10 is a blocker until reviewed, because `--up` applies every pending one.

### Verbatim: `python tools/db/migrate.py --up --dry-run`

Run 2026-12-11T16:52:59-05:00 from `C:\AI\ICDev\.tmp\worktrees\task-det-6d6a1bed33-d3` at
`6cfa28b2054694e72f0ea6cedeff60fc221f9940` (= `origin/main`). Exit code 0, empty stderr.
`python -m icdev.core.context --check` in the same checkout: domain `it`, database `icdev`,
identity MATCH.

```text
[postgresql (ICDEV_DATABASE_URL)] No pending migrations.
```

Cross-check in the same run: `migration_drift.py --json` reported `state: current`,
`on_branch_count: 449`, `applied_count: 449`, `pending_count: 0`.

### Backup command: run BEFORE any `--up`

The active backend is PostgreSQL 19.0, database `icdev` on `localhost:5432` (327 MB). The
client tools are not on `PATH`, so use the full path. PowerShell, from the repo root with the
main checkout's `.env` loaded (that supplies `ICDEV_DATABASE_URL`):

```powershell
$bin = 'C:\Program Files\PostgreSQL\19\bin'
$out = "C:\AI\ICDev\data\backups\icdev_pre-migrate_$(Get-Date -Format yyyyMMddTHHmmss).dump"
& "$bin\pg_dump.exe" --format=custom --no-owner --no-acl --file $out --dbname $env:ICDEV_DATABASE_URL
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed: do NOT migrate" }
& "$bin\pg_restore.exe" --list $out | Select-Object -First 15
if ($LASTEXITCODE -ne 0) { throw "backup is unreadable: do NOT migrate" }
```

- **What was tested:** the same `pg_dump` call with `--schema-only` added, written to a temp file
  and then deleted: exit 0, and `pg_restore --list` read it back. The full data dump was **not**
  run, because nothing is pending.
- The dump holds all the data, including user password hashes. `data/backups/` is gitignored;
  keep it there or on encrypted storage.
- **Do not use `python tools/db/backup.py --backup --db icdev` here.** That name resolves to the
  SQLite path in `args/db_config.yaml`, not to the PostgreSQL database.
- Only if the backend is SQLite (not the case here), use that command instead. It takes an online
  copy of `data/icdev.db`; a plain file copy can miss rows still in the WAL.

### Rollback note: `20261207025944_drop_nc_users`

- **The migration cannot be rolled back.** Its `down.py` is a deliberate no-op and `meta.json`
  says `reversible: false`. Rolling it back marks the row rolled back but does not recreate the
  table.
- **Only a dump taken before the drop can restore it.** With one, restore that table alone:

  ```powershell
  & "$bin\pg_restore.exe" --no-owner --no-acl --table=nc_users --dbname $env:ICDEV_DATABASE_URL <pre-drop dump>
  ```

  `--table` restores the table and its rows but not its indexes or constraints (the primary key
  and `UNIQUE (username)`); add those by hand.
- **On this target the drop already happened.** `to_regclass('public.nc_users')` is NULL. The top
  level of `data/backups/` holds no PostgreSQL dump, only a SQLite copy from February 2026, so no
  pre-drop backup was found there. A dump taken now does not contain the table.
- **Restoring it is not recommended.** No code reads it, and it was seeded with a default
  `admin`/`admin` credential. If the empty table is ever needed, its DDL is in
  `git show 204c22594^:tools/network/db/init_db.py` (line 514). Do not restore the seed row.

### WARNING: do not use `migrate.py --down` to undo these migrations

Found by reading `MigrationRunner.migrate_down` and by a read-only count against this target;
`--down` was not run.

- **`--down` with no `--target` rolls back every applied migration**, 449 here, although its help
  text says "Roll back last migration". It stops only at the first failure.
- **`--down --target <timestamp>` also goes too far.** Versions are compared as strings, and
  `"203"` to `"341"` sort after `"2026…"`. `--target 20261207011611` selects 137 migrations, not
  the 5 intended; the other 132 are legacy ones, all with files on disk.

To undo a bad deploy, restore the full pre-migration dump instead.

## Verification after the apply (task `task-det-6d6a1bed33-d5`)

### Result: nothing is pending, and the finding is cleared

Run 2026-12-12T06:35:31-05:00 at `da05cbb950ec1effb48991e4b1bab51dd485dbc0` (= `origin/main`).
`python -m icdev.core.context --check`: domain `it`, database `icdev`, identity MATCH.
The detector, its threshold and its window were not changed.

| Check | Expected | Measured |
|---|---|---|
| `migration_drift` state | not `pending` | **`current`** |
| `pending_count` | 0 | **0** (449 on branch, 449 applied) |
| Of the 10 versions, listed as pending | 0 | **0** |
| Finding `6d6a1bed33bbd2d2` | `cleared` | **`cleared`** at 2026-12-10T00:46:13.670679Z |
| Active `migration_drift` findings | 0 | **0** |

Order of events, in UTC, from `genesis_audit`, `schema_migrations` and the finding row:

| Time | Event |
|---|---|
| 2026-12-10 00:15:57 | Reflex cycle: `pending`, 10 pending, finding still active |
| 2026-12-10 00:32:08 | The 10 migrations are applied |
| 2026-12-10 00:46:13 | The finding is marked cleared |
| 2026-12-10 23:01:39 | Reflex cycle: `clean`, 0 pending |
| 2026-12-11 17:57:35 | Reflex cycle: `clean`, 0 pending (the latest cycle) |

No completed reflex cycle is logged in `genesis_audit` at 00:46:13, so what ran the clearing
pass is not established. The two later cycles measured the deployment independently and did not
reopen the finding.

### Verbatim: `python tools/db/migration_drift.py --json` (after the apply)

```json
{
  "state": "current",
  "ref": "origin/main",
  "on_branch_count": 449,
  "applied_count": 449,
  "pending_count": 0,
  "pending": [],
  "applied_not_on_branch_count": 0,
  "applied_not_on_branch": []
}
```

### Verbatim: `python -m tools.kanban.detector_findings --list --status cleared`

This view does not print finding ids. The finding is the `migration_drift x6` line; the record
below it ties that line to the id.

```text
cleared  migration_drift x6    task-det-6d6a1bed33        10 merged migration(s) are not applied on this deployment
cleared  recovery      x4    -                          task-785bddae18: pr_watcher escalated after 11 attempt(s)
cleared  recovery      x3    -                          task-d1f13058d1: pr_watcher escalated after 5 attempt(s)
cleared  recovery      x3    task-det-b8c8eb8352        task-f511412e45: pr_watcher escalated after 19 attempt(s)
cleared  recovery      x3    task-det-8f34747cd2        task-5b9c974044: pr_watcher escalated after 12 attempt(s)
cleared  recovery      x4    task-det-3a92108df5        task-d55b85096c: pr_watcher escalated after 11 attempt(s)
cleared  recovery      x4    task-det-5b782e3e9b        task-1425c16f4f: pr_watcher escalated after 7 attempt(s)
cleared  recovery      x4    task-det-6ec80742fa        task-be08496072: pr_watcher escalated after 8 attempt(s)
cleared  recovery      x4    -                          task-0245f16624: pr_watcher escalated after 17 attempt(s)
cleared  recovery      x4    -                          task-fb723d8306: pr_watcher escalated after 3 attempt(s)
cleared  recovery      x4    -                          task-1149f22f9b: pr_watcher escalated after 12 attempt(s)
cleared  recovery      x4    -                          task-db3f047530: pr_watcher escalated after 7 attempt(s)
cleared  recovery      x4    task-det-159ecc6d3f        task-4ccfc9b17f: pr_watcher escalated after 31 attempt(s)
cleared  recovery      x4    -                          task-c4504cace6: pr_watcher escalated after 6 attempt(s)
cleared  recovery      x3    task-det-287a6b02e7        task-05e8f4fee4: pr_watcher escalated after 12 attempt(s)
cleared  recovery      x3    task-det-9184eb18c5        task-fa29a5c395: pr_watcher escalated after 13 attempt(s)
cleared  recovery      x4    task-det-2b0cb9d7ae        task-c56de1ef06: pr_watcher escalated after 10 attempt(s)
cleared  recovery      x4    -                          task-6946b13946: pr_watcher escalated after 10 attempt(s)
cleared  recovery      x3    task-det-7c0bd55d42        task-f47144aebe: pr_watcher escalated after 23 attempt(s)
cleared  recovery      x3    task-det-557f7427a7        task-63a0e2dcc0: pr_watcher escalated after 30 attempt(s)
cleared  recovery      x3    task-det-d54c6f0755        task-cd34afc545: pr_watcher escalated after 28 attempt(s)
cleared  union_candidate x1    task-det-1c82b895ae        union rung refuses `args/integrity_config.yaml` (67 refusal(s)) and the survey says a union would have been RIGHT
cleared  migration_drift x1    task-det-4b473fd9cf        12 merged migration(s) are not applied on this deployment
cleared  migration_drift x3    task-det-4db0ae558a        2 merged migration(s) are not applied on this deployment
cleared  recovery      x1    -                          aiify-rm-adfa7-p2-epic: pr_watcher escalated after 2 attempt(s)
cleared  recovery      x1    -                          task-det-5a30e678a3-d2: pr_watcher escalated after 3 attempt(s)
cleared  recovery      x2    -                          qa-fail-49b21d1fa6cdcb4f: pr_watcher escalated after 16 attempt(s)
cleared  migration_drift x1    task-det-3d98b520dc        1 merged migration(s) are not applied on this deployment
cleared  migration_drift x1    task-det-5a30e678a3        14 merged migration(s) are not applied on this deployment
```

From the same command with `--detector migration_drift --json`, selected fields of that record.
Its `fingerprint` is exactly the 10 versions:

```json
{
  "finding_id": "6d6a1bed33bbd2d2",
  "detector": "migration_drift",
  "subject": "deployment",
  "fingerprint": "20261206210125|20261206233241|20261207004309|20261207010751|20261207011611|20261207025944|20261207040153|20261207041047|20261207220907|20261207233158",
  "title": "10 merged migration(s) are not applied on this deployment",
  "status": "cleared",
  "seen_count": 6,
  "task_id": "task-det-6d6a1bed33",
  "first_seen_at": "2026-12-08T00:41:39.758528",
  "last_seen_at": "2026-12-10T00:14:59.576077",
  "cleared_at": "2026-12-10T00:46:13.670679"
}
```
