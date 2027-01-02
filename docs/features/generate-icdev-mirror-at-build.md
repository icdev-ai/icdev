# Generate the `icdev/` mirror at build time (migration plan)

Task `tokopt-hyg-04`. **Plan only; no code has changed.** Measured on `11713fefc`, 2027-01-02, from the git index (blob-hash comparison).

## 1. What is there today

`icdev/` holds **10,378 tracked files, 132 MB**. **1,107 of the 1,668 commits** in the last 60 days touch it.

| Area | Byte-identical | Differs | No source twin | Total |
|---|---|---|---|---|
| `icdev/tools/` vs `tools/` | 5,846 | 6 | 90 | 5,942 |
| `icdev/data/{args,context,docs,goals,hardprompts,features}` vs root | 4,148 | 10 (1 is CRLF only) | 30 | 4,188 |
| `icdev/apps/` vs `apps/` | 40 | 2 | 0 | 42 |
| `icdev/data/claude_bootstrap/` (different path mapping) | n/a | n/a | 158, generated | 158 |
| `icdev/data/{__init__.py,bin,omarchy,skills,harness_plugins}` | n/a | n/a | 9 | 9 |
| Package root files, `core/`, and stray `args/ context/ docs/ .claude/` | n/a | n/a | 39 | 39 |

The 10,034 identical files are the prize.

### 1.1 Must stay hand-maintained

- `icdev/{__init__.py, __main__.py, _paths.py, _shim.py, _version.py, py.typed}`.
- `icdev/core/schema/tables.yaml`. This is a data file read by path, not a mirror (CLAUDE.md, "Import Conventions"; `pyproject.toml:231-250`).
- `icdev/tools/__init__.py`. It must differ from `tools/__init__.py`. `sync_package_tree.py:49-57,289-299` writes it from a string constant.
- **Five real implementations** whose `tools/` file is a shim (`icdev/_shim.py:88-111`): `llm/agent_loop`, `showcase/synthetic_data_engine`, `testing/qa_agent_runner`, `testing/selector_healer`, `billing/tier`. These are the other five "differs" rows.
- `icdev/data/{__init__.py, bin/, omarchy/, skills/, harness_plugins/}`. Authored in place.

### 1.2 No source, needs a decision (do not delete blind)

- **90 mirror-only `tools/` files**: 50 under `db/migrations`, 4 dashboard templates, 2 agent cards, and modules. Of 30 non-migration, non-`__init__` `.py` files, 15 are referenced from code or tests (`llm/agent_loop_session` from 20 files, `llm/agent_hitl` from 7). A text match, so treat it as a lead. Only 3 of the 90 ever had a `tools/` twin that was deleted.
  - In a checkout the mirror-only migrations sit outside `tools/db/migrations`, so I infer they only run from a wheel. Verify before moving any.
- **30 mirror-only data files**: 20 `args/` (including `fathomdesk_*` and `options_*`, trading-domain residue in a public repo; see `xit-leak-01`), 6 `context/`, 4 `docs/`.
- **Stray `icdev/{args,context,docs,.claude}`** (32 files; 17 identical to root, 15 differ). Some are probably read by code that self-roots to `icdev/`.

### 1.3 Stale copies (generation would change the wheel)

7 `data/args` files (`ci_test_backlog.txt`, `claude_md_budget.yaml`, `llm_config.yaml`, `projects.yaml`, `red_first_gate.yaml`, `self_root_census.txt`, `self_root_gate.yaml`), 2 `data/docs` (`reference/commands.md`, `security/sandbox-coverage.md`), `apps/__init__.py` and `apps/geosigint/blueprint.py`.

### 1.4 Source files not in the mirror

- `tools/`: 286. 274 are in parent-only packages (`sync_package_tree.py:76-92`). The other 12 are PNGs and a `.bak`, excluded by `EXCLUDE_PATTERNS` (`:109-135`). This includes three vendored Leaflet marker PNGs, which look like an existing wheel bug.
- 15 parent-only files are tracked in the mirror anyway (govcon 10, saas 4, pulse 1). The wheel excludes them (`pyproject.toml:252-268`).
- `apps/`: only 2 sample apps are synced (`:349-352`).

## 2. Consumers of the mirror

`tools/ci/mirror_disk_readers.py --json` (run with the repo venv) already inventories these: 770 `disk_read`, 429 prose, 2,042 dotted-import references, 68 mirror-only and 5 shim import blockers. Use it as the live checklist.

### Packaging and install

| Consumer | Where | Impact |
|---|---|---|
| Publish workflow | `.github/workflows/pypi-publish.yml:35` runs bare `python -m build` | **Ships the committed tree; runs no sync.** Must generate first. |
| sdist | `MANIFEST.in:4-11,49+` (`prune tools`, `prune docs`, ...) | `build` makes the wheel **from the sdist**, which has no sources. Generation must happen before sdist collection. |
| Wheel content | `pyproject.toml:231-315` | Globs over `icdev/`. A missing tree builds an **empty wheel without error**. |
| Exclusion lists | `sync_package_tree.py:76`, `pyproject.toml:252`, `MANIFEST.in:14-30`, `pypi-publish.yml:48-50` | Four copies of one list. |
| Release tools | `tools/installer/{release,build_release}.py` (`build_release.py:117,173-212`), `validate_package_config.py:202,271` | Already sync before building. `--clean` runs `git checkout -- icdev/tools` (`sync_package_tree.py:274-285`), which **breaks once untracked**. |
| Bootstrap | `prebuild_bootstrap.py:42-91` | Already a generator; output is committed. |
| Console scripts | `pyproject.toml:217-229` (`icdev.tools.*`) | Editable and git installs need `icdev/tools/__init__.py` and a resolvable tree. |
| Editable install | `icdev/__init__.py:332-382`, `_shim.py:258-288` | Checkout resolves to `tools/`, but `_shim.py:280` returns None if `icdev/tools/` is **absent**. |
| `icdev init` | `tools/cli/init.py:55-77,104-160` | Reads `data/claude_bootstrap` and `data/{args,goals,hardprompts,context}` via `importlib.resources`. In a non-built checkout these would be missing. |
| Child apps | `tools/builder/child_app_generator.py:503-535` | Reads shim twins from `<root>/icdev/tools/`. |
| Runtime fallbacks | `security/column_security.py:48-51`, `studio/dispatch_parity.py:49-62`, `innovation/*`, `modernization/value_case.py:68` | Read `data/...`. Root paths win in a checkout. |
| AUR and CI smoke | `tools/ci/arch_package_smoke.sh`, `icdev-ci.yml:1630-1660` | Builds a wheel from the checkout. |
| Docker | `docker/Dockerfile.*` | Most copy `tools/ args/` or `.`. Audit the `.` copies for mirror reliance. |

### CI, hooks, gates

| Consumer | Where |
|---|---|
| Parity tool | `tools/dx/mirror_parity.py:76-78` (`DATA_MIRRORS`), `--all/--files/--fix` |
| Pre-commit | `tools/testing/pre_commit_check.py:383-535,1157-1170`; `:691-693` (nav); `:744+` (bootstrap) |
| Coherence | `tools/workflow/coherence_checker.py`: trust coverage `:1012-1060`, dashboard completeness `:5488-5750`, icdev mirror `:8640-8760`, mirror drift `:8769-8915`, bootstrap parity `:10593-10700`, mirror parity `:10850+` |
| Gate configs | `args/mirror_parity{,_gate}.yaml`, `mirror_drift_baseline.yaml`, `bootstrap_parity.yaml` |
| Workflows that commit into the mirror | `gate-promoter.yml:105`, `shard-timings.yml:155-185` |
| Merge machinery | `tools/kanban/union_resolver.py:133-139`, `args/pr_watcher_config.yaml:496-672`, `.gitattributes` (five `icdev/...` union rules) |
| Nav generator | `args/nav_paths.yaml:25-28` writes `icdev/tools/dashboard/templates/base.html` |
| Censuses | `kanban_raw_insert_census.txt` (95 `icdev/` entries, `raw_insert_max: 188` at `board_writer_gate.yaml:77`), `undeclared_import_census.txt` (83), `ci_skip_census.txt` (1); scan roots in `board_writer_gate.yaml:87`, `undeclared_import_gate.yaml:73` |
| Tests | 266 files under `tests/`/`features/` name mirror paths; **175 are in the gated allowlist**. Includes `test_mirror_parity_gate`, `test_mirror_drift_baseline`, `test_mirror_symbol_parity`, `test_manifest_twin_parity`, `ci/test_packaged_args_parity`, `test_pkg_rel02_bootstrap_freshness`, `test_namespace_identity`, `test_pkg_subprocess_namespace` |
| Docs and rules | CLAUDE.md (dashboard gate item 2, TRUST grounding twins, test-gating packaged twin), task seeders that say "mirror to icdev/" |

Test gating: CLAUDE.md currently **requires** a byte-identical twin for every `args/ci_test_files/core.d/` fragment. That rule ends in phase 4. An installed wheel reads the packaged copy (`tools/ci/gated_test_list.py:171,852`), so the generator must produce it.

## 3. Phases

Each phase is one PR and reverts with `git revert`.

**Wheel manifest check** (used throughout). Build from a clean export, so no local untracked files leak in:

```bash
git worktree add <verify-root>/w <ref>   # path from tools.git.worktree_paths
cd <verify-root>/w && python -m build
python -c "import zipfile,hashlib,glob;z=zipfile.ZipFile(glob.glob('dist/*.whl')[0]);print('\n'.join(sorted(hashlib.sha256(z.read(n)).hexdigest()+'  '+n for n in z.namelist() if not n.endswith('/RECORD'))))" > manifest.txt
```

Diff the manifests of base and branch. Do the same for the sdist member list.

| # | Change | Verification | Revert note |
|---|---|---|---|
| 0a | Add the wheel manifest tool and a CI job that uploads the manifest. No behaviour change. | Two builds of one commit give identical manifests. | Delete the job. |
| 0b | Reconcile the 11 stale copies (1.3). Hand-review `llm_config.yaml` and `projects.yaml` for operator or private content first. | Manifest diff lists exactly those files. | Plain revert. |
| 0c | Triage 1.2: move each mirror-only file to its source tree, or delete it, one group per PR. Migrations go last, with `shadowed_migration_audit` and a fresh-DB build from the wheel. | Moves: manifest identical. Deletes: diff equals the reviewed list. Imports in venv pass. | Per group. |
| 1 | Move the five implementations into `tools/` and delete the shims. Keep `is_backcompat_shim` until phase 4. | Manifest identical; `test_namespace_identity`; generated child app imports. | One revert. |
| 2 | Make one generator: evolve `sync_package_tree.py` to copy **`git ls-files` only**, delete stale outputs, never touch the hand-maintained list (1.1), and add `--check`. Move the exclusion list into one file. | `--clean` on a clean checkout leaves `git status` empty. This is the key proof. | Tool only. |
| 3 | Wire generation into builds via a `setup.py` `sdist`/`build_py` hook (sdist already contains the output, so wheel-from-sdist skips it). Add it to `pypi-publish.yml`, AUR smoke and release tools. Make the build **fail** below a minimum file count. Files stay tracked. | Manifest identical with the committed tree present, and with it deleted before building. Install the wheel, run `icdev init`, compare the scaffold tree. | Remove the hook; committed files still serve. |
| 4a | Move consumers off committed copies: tests read root sources or use a `built_mirror` fixture; censuses and scan roots drop `icdev/tools` (lower `raw_insert_max`, never raise); coherence, pre-commit, nav and union rules stop requiring twins; `gate-promoter`/`shard-timings` stop committing them. | Full gated suite with the mirror **deleted** from the working tree (temporary CI job). `skip_census` unchanged. | Gates return with the revert. Split by consumer group. |
| 4b | `git rm --cached` the generated paths in one commit and gitignore them with explicit negations for 1.1. Make `icdev init` say "run the sync" (or fall back to root dirs) in a source checkout. Update CLAUDE.md. | Manifest identical to the last tracked build; editable install, `pip install git+<ref>`, `icdev init`, console scripts all work; `git ls-files icdev` equals the allowlist. | Revert restores the files as they were at removal; **re-run the sync** before relying on them. |
| 5 | Delete the parity gates, baselines and twin tests. Add one test: nothing tracked under a generated path. | Coherence and CI green. | Plain revert. |

## 4. Risks

- **Empty or partial wheel** if generation is skipped. Guard with the file-count floor and the manifest diff.
- **Untracked local files in the wheel** (keys, `.bak`, gitignored `tools/trading/`) if the generator walks the filesystem. `_copy_tree` does today (`sync_package_tree.py:227`). Use `git ls-files`; in a tree without git, fail.
- **Open branches** get modify/delete conflicts at 4b. Drain kanban PRs and pause dispatch for that merge.
- **Stale ignored files** in existing checkouts after 4b: `_shim.py:235-236` can resolve a deleted module from a leftover mirror copy. Ship a clean step and have `--check` flag orphans.
- **Gates that shrink quietly**: a test or census over a missing tree can pass on zero files. Make each fail on an empty denominator (`rem-hyg-13`).
- **Worktrees without the tree**: `_shim.py` is not installed if `icdev/tools/` is missing. Keeping `icdev/tools/__init__.py` tracked prevents this.
- **History size is unchanged** (pack 319 MiB). The gain is worktree writes, diffs, search noise and merge collisions.
- Windows: generate with copies, not symlinks, and preserve bytes (`context/standards/** -text`).

## 5. Rollback

Until 4b the committed tree is intact, so any phase reverts alone. After 4b, revert 5, then 4b, then run the sync and commit the result. Published wheels are unaffected; a bad release is yanked and rebuilt from the last tracked tag.

## 6. Open decisions for the owner

1. **Mirror-only files**: move to `tools/` (`args/`, ...) or delete? Especially the 50 migrations and the `fathomdesk_*`/`options_*` configs in a public repo.
2. **Five implementations**: move into `tools/` (recommended) or keep authored in `icdev/tools/` as tracked exceptions?
3. **`claude_bootstrap`** (158 files): generate at build like the rest (recommended), or keep committed so its diffs stay reviewable?
4. **Git installs**: must `pip install git+...` keep working? If yes, the build hook is mandatory and needs git at build time.
5. **Source checkouts**: should `icdev init` fall back to root `args/ goals/ ...`, or require a sync first?
6. **Wheel content bugs** found here (Leaflet PNGs missing, 15 parent-only files tracked): fix before phase 0b, or preserve bit-for-bit and fix afterwards?
7. **Stray `icdev/{args,context,docs,.claude}`**: delete, or is something in the installed package relying on them?
8. **Payoff check**: is a multi-phase change to 175 gated test files worth it, versus only auto-syncing in a bot commit?
