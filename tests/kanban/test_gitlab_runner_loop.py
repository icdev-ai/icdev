# CUI // SP-CTI
"""it-gitlab-loop: the runner's loop closes for a GitLab-hosted external repo.

Three defects measured on icdev_tbm's first runner-built card (tbm-ing-01, 2026-11-29/30):

1. A merged GitLab MR never closed its card. pr_watcher and pr_linker only parse GitHub
   ``/pull/N`` URLs, so a ``/-/merge_requests/N`` card had no executor_url and the watcher
   reported ``checked=0`` every cycle while the MR sat merged.
2. A launcher started before ``ICDEV_KANBAN_REPO_<X>`` was saved parked the card as
   "repo root not configured": repo_registry read only the live process environment, while
   the forge already fell back to the saved user environment.
3. The bandit delta gate called a pre-existing finding "new": the baseline scan runs in a temp
   dir with ``--configfile pyproject.toml`` (relative), bandit exits 2 there, the baseline is
   empty, and every finding in a touched file fails the gate.

Fakes only: no live GitLab, no database. Every value is synthetic.
"""
from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path


from tools.kanban import gitlab_settle as gs
from tools.kanban import repo_registry as rr


# ---------------------------------------------------------------- 1. GitLab MR -> card
class _Target:
    def __init__(self, name, root, external=True):
        self.name, self.root, self.is_external = name, Path(root) if root else None, external


class _Forge:
    def __init__(self, mrs, fail=False):
        self.mrs, self.fail, self.heads = mrs, fail, []

    def list_mrs(self, head=None, state="open", limit=100):
        self.heads.append((head, state))
        if self.fail:
            raise RuntimeError("HTTP 503 on GET /merge_requests")
        return [m for m in self.mrs if m["headRefName"] == head]


def _mr(n, branch, state):
    return {"number": n, "url": f"https://gl.example.test/icdev/icdev_tbm/-/merge_requests/{n}",
            "headRefName": branch, "state": state}


def _run(tasks, mrs, *, repos=None, cfg=True, dry_run=False, fail=False, set_ok=True):
    repos = repos or {}
    linked, statuses = [], []
    forge = _Forge(mrs, fail=fail)

    def set_status(task_id, status, reason):
        statuses.append((task_id, status, reason))
        return set_ok

    out = gs.settle_gitlab_tasks(
        list_tasks=lambda: tasks,
        resolve_repo=lambda tid: repos.get(tid, _Target("icdev_tbm", "C:/repos/icdev_tbm")),
        forge_config=lambda root: ({"forge": "gitlab", "gitlab_project": "icdev/icdev_tbm"}
                                   if cfg and "github" not in str(root) else None),
        forge_factory=lambda c: forge,
        link=lambda tid, url: linked.append((tid, url)) or True,
        set_status=set_status,
        dry_run=dry_run,
    )
    return out, linked, statuses, forge


def test_merged_mr_links_and_closes_the_card():
    out, linked, statuses, forge = _run(
        [{"id": "tbm-ing-01", "executor_url": ""}], [_mr(2, "kanban/tbm-ing-01", "MERGED")])
    assert linked == [("tbm-ing-01", _mr(2, "", "")["url"])]
    assert statuses and statuses[0][:2] == ("tbm-ing-01", "done")
    assert "!2" in statuses[0][2] and "merged" in statuses[0][2]
    assert out["done"] == ["tbm-ing-01"]
    assert forge.heads == [("kanban/tbm-ing-01", "all")]       # exact branch, every state


def test_open_mr_is_linked_but_the_card_stays_open():
    out, linked, statuses, _ = _run(
        [{"id": "tbm-ing-02", "executor_url": None}], [_mr(3, "kanban/tbm-ing-02", "OPEN")])
    assert [t for t, _ in linked] == ["tbm-ing-02"]
    assert statuses == [] and out["done"] == []


def test_an_existing_link_is_never_rewritten():
    _, linked, statuses, _ = _run(
        [{"id": "tbm-ing-03", "executor_url": "https://gl.example.test/x/-/merge_requests/9"}],
        [_mr(4, "kanban/tbm-ing-03", "MERGED")])
    assert linked == []                                          # never-overwrite, as pr_linker
    assert [s[:2] for s in statuses] == [("tbm-ing-03", "done")]


def test_closed_unmerged_mr_changes_nothing():
    out, linked, statuses, _ = _run(
        [{"id": "tbm-ing-04", "executor_url": ""}], [_mr(5, "kanban/tbm-ing-04", "CLOSED")])
    assert linked == [] and statuses == []
    assert out["closed_unmerged"] == ["tbm-ing-04"]


def test_merged_wins_over_a_newer_open_mr_on_the_same_branch():
    _, _, statuses, _ = _run(
        [{"id": "tbm-ing-05", "executor_url": ""}],
        [_mr(7, "kanban/tbm-ing-05", "OPEN"), _mr(6, "kanban/tbm-ing-05", "MERGED")])
    assert [s[:2] for s in statuses] == [("tbm-ing-05", "done")]


def test_github_and_icdev_tasks_are_left_to_pr_watcher():
    repos = {"ctx-core-01": _Target("icdev", "C:/AI/ICDev", external=False),
             "ftl-bz-01": _Target("icdev_ft", "C:/repos/github/icdev_ft")}
    out, linked, statuses, forge = _run(
        [{"id": "ctx-core-01", "executor_url": ""}, {"id": "ftl-bz-01", "executor_url": ""}],
        [_mr(1, "kanban/ctx-core-01", "MERGED")], repos=repos)
    assert forge.heads == [] and linked == [] and statuses == []
    assert out["checked"] == 0


def test_a_task_with_no_repo_root_is_skipped():
    out, _, statuses, forge = _run(
        [{"id": "tbm-x-01", "executor_url": ""}], [],
        repos={"tbm-x-01": _Target("icdev_tbm", None)})
    assert forge.heads == [] and statuses == []


def test_dry_run_reports_but_writes_nothing():
    out, linked, statuses, _ = _run(
        [{"id": "tbm-ing-06", "executor_url": ""}], [_mr(8, "kanban/tbm-ing-06", "MERGED")],
        dry_run=True)
    assert linked == [] and statuses == []
    assert out["done"] == ["tbm-ing-06"] and out["dry_run"] is True


def test_a_refused_status_write_is_not_reported_done():
    # pr_watcher._set_task_status refuses to complete a manual gate; that refusal must surface.
    out, _, statuses, _ = _run(
        [{"id": "tbm-gate-01", "executor_url": ""}], [_mr(9, "kanban/tbm-gate-01", "MERGED")],
        set_ok=False)
    assert statuses and out["done"] == [] and out["refused"] == ["tbm-gate-01"]


def test_a_forge_failure_is_recorded_never_raised():
    out, linked, statuses, _ = _run(
        [{"id": "tbm-ing-07", "executor_url": ""}], [], fail=True)
    assert linked == [] and statuses == []
    assert out["errors"] and out["errors"][0]["task_id"] == "tbm-ing-07"


def test_pr_watcher_poll_runs_the_gitlab_settle(monkeypatch):
    # The watcher is the component that owns pr_opened -> done; the settle must run inside its poll.
    from tools.ci import pr_watcher as pw

    calls = []
    monkeypatch.setattr(gs, "settle_from_watcher", lambda get_conn, dry_run=False: calls.append(dry_run) or {})
    w = pw.PRWatcher(get_connection=lambda: _NoRows(), dry_run=True)
    w.poll_once()
    assert calls == [True]


class _NoRows:
    def execute(self, *a, **k):
        return self

    def fetchall(self):
        return []

    def fetchone(self):
        return None

    def commit(self):
        pass

    def close(self):
        pass


# ---------------------------------------------------------------- 2. registry reads saved env
def test_registry_root_falls_back_to_the_saved_user_environment(tmp_path, monkeypatch):
    reg = tmp_path / "kanban_external_repos.yaml"
    reg.write_text(textwrap.dedent("""
        repos:
          icdev_tbm: { base_branch: main, root_env: TEST_KANBAN_REPO_TBM_SAVED }
        prefixes:
          tbm: icdev_tbm
    """), encoding="utf-8")
    monkeypatch.delenv("TEST_KANBAN_REPO_TBM_SAVED", raising=False)
    from tools.kanban import forge

    saved = {"TEST_KANBAN_REPO_TBM_SAVED": str(tmp_path)}
    monkeypatch.setattr(forge, "_user_env", lambda name, env=None: saved.get(name, ""))
    t = rr.resolve_task_repo("tbm-ing-01", config_path=reg)
    assert t.is_external and t.root == tmp_path and t.dispatchable


def test_registry_process_env_still_wins(tmp_path, monkeypatch):
    reg = tmp_path / "r.yaml"
    reg.write_text("repos:\n  x: { root_env: TEST_KANBAN_REPO_X }\nprefixes:\n  xx: x\n", encoding="utf-8")
    monkeypatch.setenv("TEST_KANBAN_REPO_X", str(tmp_path / "live"))
    from tools.kanban import forge

    monkeypatch.setattr(forge, "_user_env", lambda name, env=None: str(tmp_path / "saved"))
    assert rr.resolve_task_repo("xx-01", config_path=reg).root == tmp_path / "live"


# ---------------------------------------------------------------- 3. bandit baseline config path
def test_bandit_config_flags_are_absolute(tmp_path):
    from tools.workflow import validated_commit as vc

    (tmp_path / "pyproject.toml").write_text("[tool.bandit]\n", encoding="utf-8")
    flags = vc._bandit_config_flags(str(tmp_path))
    assert flags[0] == "--configfile" and Path(flags[1]).is_absolute()
    assert Path(flags[1]) == (tmp_path / "pyproject.toml").resolve()
    assert vc._bandit_config_flags(str(tmp_path / "none")) == []


def test_a_pre_existing_finding_shifted_down_is_not_new(tmp_path, monkeypatch):
    """Real git, a bandit stand-in that behaves as bandit did on tbm-ing-01 (2026-11-29):
    exit 2 -> no results when --configfile is a RELATIVE path that is not in its cwd, and each
    finding echoes the file name exactly as it was passed (relative for the branch scan,
    absolute for the baseline scan in the temp dir)."""
    from tools.workflow import validated_commit as vc

    def git(*a):
        subprocess.run(["git", "-c", "user.email=t@example.test", "-c", "user.name=t", *a],
                       cwd=tmp_path, check=True, capture_output=True)

    calls = []

    def fake_bandit(files, cwd, config_flags):
        calls.append((cwd, list(config_flags)))
        if config_flags and not (Path(cwd) / config_flags[1]).exists():
            return []                                    # bandit: "Could not read config file", exit 2
        return [{"filename": f, "test_id": "B608", "line_number": 2,
                 "issue_text": "Possible SQL injection vector through string-based query construction."}
                for f in files]

    monkeypatch.setattr(vc, "_bandit_findings_json", fake_bandit)
    (tmp_path / "pyproject.toml").write_text("[tool.bandit]\n", encoding="utf-8")
    src = tmp_path / "pkg" / "q.py"
    src.parent.mkdir()
    body = "def q(table, col, m):\n    return f\"SELECT * FROM {table} WHERE {col} = '{m}'\"\n"
    src.write_text(body, encoding="utf-8")
    git("init", "-q", "-b", "main")
    git("add", ".")
    git("commit", "-q", "-m", "base")
    git("checkout", "-q", "-b", "kanban/x-01")
    src.write_text('"""A docstring added above the query."""\n\n\n' + body, encoding="utf-8")

    new_count, detail = vc._bandit_delta(str(tmp_path), ["pkg/q.py"], vc._bandit_config_flags(str(tmp_path)))
    assert len(calls) == 2                               # branch scan + baseline scan both ran
    assert new_count == 0, detail
