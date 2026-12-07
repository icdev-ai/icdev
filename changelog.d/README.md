# changelog.d -- one fragment per change

Every PR edited the same lines at the top of `CHANGELOG.md`, so each merge made
every other open PR conflict, and GitHub's update-branch cannot resolve that
(it ignores `merge=union`). Two PRs that write two differently named files
cannot conflict at all.

**Add one file per change; never edit `CHANGELOG.md` directly:**

    changelog.d/<id>.<section>.md

- `<id>`: the finding or task id, lowercase (`r14b`, `t2-item7`, `kpr-watch-22`).
- `<section>`: one of `security`, `added`, `changed`, `deprecated`, `removed`, `fixed`
  (the Keep a Changelog sections).
- Contents: one or more Markdown bullets (`- **What changed.** Why, and any
  upgrade action.`), exactly as they should appear in the changelog.

`python tools/release/assemble_changelog.py --check` validates the fragments (it
runs in the test suite). At release, `--write` folds them under
`## [Unreleased]` in `CHANGELOG.md`, grouped by section and sorted by id, and
removes them.
