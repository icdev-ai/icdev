# Kanban runner on a GitLab forge (it-gitlab-forge)

## Why

ICDEV[TBM] (`tbm-` tasks, repo `icdev_tbm`) is hosted on a private GitLab CE (`icdev/icdev_tbm`), not on GitHub.

What already worked:
- the runner could build a `tbm-` task in the right repo (`repo_registry`);
- it could push the branch, since `git push origin` works over the SSH alias.

What didn't: every pull-request call is a `gh pr ...` subprocess. For a GitLab origin `gh` exits non-zero, so a task never got a merge request or a board link. Every PR lookup for it read as "the forge could not answer".

## The GitHub coupling (measured on origin/main, 2026-11-29)

| Call site | `gh` call | What it is for | Non-GitHub origin before this change |
|---|---|---|---|
| `reflexes/kanban.py::_push_branch_and_open_pr` | `pr create [--draft]` (and the ready retry) | open the task's PR after a verified build | exit 1, logged; then `_ensure_pr_base(branch)` also fails, so **no PR and no URL**. The task stays unlinked; the branch is pushed. |
| `reflexes/kanban.py::_ensure_pr_base` | `pr view --json baseRefName,url`, `pr edit --base` | retarget a PR opened against a wrong base | exit 1, so it returns None (fail-open) |
| `reflexes/kanban.py::_open_prs_for_task` | `pr list --head --state open` | one task, one PR: reuse an existing PR | exit 1, so the branch is skipped, giving `[]` (fail-open, may open a duplicate) |
| `reflexes/kanban.py::_supersede_stale_prs` | `pr close --comment` | close a retry's superseded PR | never reached (the list is empty) |
| `reflexes/kanban.py` branch-abandoned check (about line 2093) | `pr list --head --state all --json state` | a branch whose PRs are all closed/merged is abandoned | exception or non-zero, so "not abandoned" (fail-open) |
| `reflexes/kanban.py::_has_open_pr` | `pr list --head --state open --json number` | don't redispatch a task with an open PR | non-zero, so `PR_UNKNOWN` (fail-open) |
| `reflexes/kanban.py::_open_pr_head_branches` | `pr list --state open --limit 200` | the same, board-wide, cached | non-zero, so empty set plus "listing failed" recorded (fail-open) |
| `kanban/startup_recovery.py` open-PR listing | `pr list --state open --limit 200` | classify parked tasks at startup | non-zero, so `None` = UNMEASURED |
| `kanban/dispatch_admission.py::_run_gh` | `pr list --head --state all` | prior-merged admission check | runs in the **ICDev** checkout (no `cwd`), so for external tasks it asks ICDev's GitHub; no history means admit (fail-open). Unchanged here. |
| `kanban/pr_linker.py` | `pr list`, `pr view` | link open PRs to `executor_url` | ICDev's own PRs only (no repo argument); never sees external branches. Unchanged. |
| `kanban/stranded_audit.py` | `pr list --state all` | stranded-work audit | ICDev's PRs only (`BASE_DIR`). Unchanged. |
| `tools/ci/pr_watcher.py` | `pr view/checks/merge ...` | promote a draft, watch CI, auto-merge, then done | only selects tasks whose `executor_url` matches a **github.com** `/pull/` URL, so a GitLab MR URL is **ignored**: no auto-merge, no failure. |
| `kanban/cli.py::_refuses_done` → `_branch_has_unmerged_commits` | none (`git fetch` + `git cherry`) | the done gate: is the work on `origin/<default>`? | **provider-agnostic, already works** with a GitLab origin |

## Phase 1 (this change)

**One shim, `tools/kanban/forge.py::run_pr_cli`.** Every call site above that passes the task's repo as `cwd` now calls it with the argv it always built.

- **GitHub stays untouched:** a repo without `forge: gitlab` in `args/kanban_external_repos.yaml` (ICDev and every existing external repo) goes to `subprocess.run(argv, cwd, **kwargs)` exactly as before.
- **A `forge: gitlab` repo** is answered through the GitLab REST API v4 (stdlib `urllib`) and translated to `gh`'s JSON shape:
  - **Fields:** `number` (iid), `url` (web_url), `headRefName`, `baseRefName`, `state` (OPEN / MERGED / CLOSED), `createdAt`, `mergedAt`, `isDraft`;
  - **Wrapper:** the result comes back in a `CompletedProcess`, so each call site's parsing and fail-open handling apply unchanged.
- **Supported calls:**
  - `pr list` (`--head`, `--state`, `--json`, `--limit`);
  - `pr view <url|number|branch>` (`--json`, `-q .field`);
  - `pr create` (`--draft` becomes a `Draft:` title prefix, GitLab's draft mechanism);
  - `pr edit --base`;
  - `pr close --comment`.
- **Anything else** exits 1, the same signal as an unreachable forge.
- **Rewired:** all eight `gh pr` calls in `reflexes/kanban.py` (plus the create retry) and `startup_recovery`.

**What a `tbm-` task now does:**
1. It is built in `icdev_tbm`.
2. Its branch is pushed to the GitLab origin.
3. A draft MR is opened, and its URL is returned and stored like a PR URL.
4. Retries reuse or supersede it.
5. Open-MR checks stop reading as unknown.
6. A person merges the MR in GitLab.
7. The done gate (`--set-status <id> done`, git-verified) recognises the landing.

**Registry entry:**
```yaml
icdev_tbm:
  base_branch: main
  root_env: ICDEV_KANBAN_REPO_TBM
  forge: gitlab
  gitlab_api: http://127.0.0.1:8929/api/v4     # or gitlab_api_env: <VAR>
  gitlab_project: icdev/icdev_tbm
  token_env: ICDEV_GITLAB_TOKEN_TBM            # name only; the token lives in that env var
```

**Connectivity:**
- **Tunnel:** the GitLab API listens on the GitLab host's loopback, so the scheduler machine reaches it through `ssh -L 127.0.0.1:8929:127.0.0.1:8929 <host>`.
- **Fail-open:** without the tunnel every call exits 1, which is the existing fail-open behaviour.
- **Token handling:** the token is only ever the `PRIVATE-TOKEN` header. It's never in argv, output or logs (tested).

## Still GitHub-only (follow-ups)

- **No auto-merge or CI watch on GitLab:** `pr_watcher` doesn't promote drafts, watch pipelines or auto-merge on GitLab. A person merges the MR, then the task is completed through the git-verified done gate. A follow-up could teach `pr_watcher` to read MR pipelines through `GitLabForge.pipeline_status`, with the same land gates.
- **`dispatch_admission`, `pr_linker` and `stranded_audit` stay ICDev-scoped.** As before, they don't see external repos' PRs at all; that's true for GitHub-hosted external repos too.
- **`--set-status <id> done --merge`** (land through `tools/kanban/land.py`) remains GitHub-only. Use plain `--set-status <id> done` after merging in GitLab.

## LAN HTTPS with a private CA (it-gitlab-lan-tls)

The laptop GitLab listens only on its own loopback. Other machines on the LAN reach it through an HTTPS
front on the laptop: container `tbm-gitlab-tls` (nginx), port **8944**, which forwards to GitLab over Docker's
internal network.
- **Certificate:** issued by a **private CA** whose key never leaves the laptop. Its SANs are
  `192.168.1.179`, `omarchy` and `127.0.0.1`.
- **What's unchanged:** GitLab itself, its loopback HTTP and its runners. No tunnel is needed any more.

The registry entry sets `gitlab_api: https://192.168.1.179:8944/api/v4` and `ca_file_env: ICDEV_GITLAB_CA_TBM`,
the path to the CA's PEM.
- **Pinned for this repo only:** for that repo the forge builds an SSL context from that CA alone (hostname
  checked, no system store). Other repos and GitHub keep normal verification.
- **Refused setups:** a CA with a non-https API, a missing CA file, or an unset CA variable are all refused.

**Operations notes:**
- **Fixed address:** give the laptop a DHCP reservation, because its address is in the certificate.
- **Expiry:** the server certificate expires after 825 days and the CA after 5 years. Re-issue the server
  certificate from the CA on the laptop.

**Verified live 2026-11-29, with no tunnel:** `run_pr_cli` `gh pr list` returned the project's MRs over LAN
HTTPS. A client without the CA is rejected.
