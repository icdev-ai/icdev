"""Retention never deletes work that exists nowhere else (tokopt-hyg-03)."""

import importlib
import os
import subprocess
import time

import pytest

retention = importlib.import_module("tools.maintenance.disk_retention")
OLD = time.time() - 90 * 86400


def _git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_DATE": f"{int(OLD)} +0000", "GIT_COMMITTER_DATE": f"{int(OLD)} +0000"}
    subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "core.hooksPath=/dev/null", *args],
        check=True, capture_output=True, env=env,
    )


@pytest.fixture
def root(tmp_path):
    remote, repo = tmp_path / "remote.git", tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "f").write_text("x")
    _git(repo, "add", "f")
    _git(repo, "commit", "-qm", "one")
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "-q", "origin", "main")
    return repo


def _tree(root, name, mutate=None):
    path = root / ".tmp" / "worktrees" / name
    _git(root, "worktree", "add", "-q", "-b", name, str(path))
    if mutate:
        mutate(path)
    os.utime(path / ".git", (OLD, OLD))
    os.utime(path, (OLD, OLD))
    return path


def _commit(path):
    (path / "g").write_text("y")
    _git(path, "add", "g")
    _git(path, "commit", "-qm", "local only")


def test_only_a_finished_idle_worktree_is_removed(root):
    done = _tree(root, "done")
    dirty = _tree(root, "dirty", lambda p: (p / "notes").write_text("n"))
    unpushed = _tree(root, "unpushed", _commit)
    items = retention.plan_worktrees(root)
    assert [i["path"] for i in items if i["delete"]] == [str(done)]
    assert retention.apply(root, items) == []
    assert not done.exists() and dirty.exists() and unpushed.exists()


def test_a_recently_used_worktree_is_kept(root):
    path = root / ".tmp" / "worktrees" / "fresh"
    _git(root, "worktree", "add", "-q", "-b", "fresh", str(path))
    assert not retention.plan_worktrees(root)[0]["delete"]


def test_the_newest_backups_are_kept_however_old(tmp_path):
    base = tmp_path / "data" / "backups"
    base.mkdir(parents=True)
    for i in range(1, 5):
        f = base / f"icdev_2026010{i}T000000Z.sql.bak"
        f.write_text("x")
        os.utime(f, (OLD + i, OLD + i))
    deleted = sorted(os.path.basename(i["path"]) for i in retention.plan_backups(tmp_path) if i["delete"])
    assert deleted == ["icdev_20260101T000000Z.sql.bak", "icdev_20260102T000000Z.sql.bak"]


def test_quarantine_is_kept_unless_the_assessment_is_known_finished(tmp_path):
    base = tmp_path / ".tmp" / "integrity_quarantine"
    for name in ("1", "2", "3", ".superseded"):
        (base / name).mkdir(parents=True)
        os.utime(base / name, (OLD, OLD))
    items = retention.plan_quarantine(tmp_path, {1: "complete", 2: "quarantine"}.get)
    assert [os.path.basename(i["path"]) for i in items if i["delete"]] == ["1"]
