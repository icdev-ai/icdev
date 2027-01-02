#!/usr/bin/env python3
# CUI // SP-CTI
"""What can be deleted from ``.tmp`` and ``data/backups`` (tokopt-hyg-03).

Preview by default; ``--apply`` deletes. Anything this cannot prove finished is
kept, with the reason:

* task worktrees (``.tmp/worktrees``): idle, unlocked, nothing uncommitted or
  untracked, and HEAD already on a remote branch. Removed without ``--force``.
* database backups: old, and never one of the newest two of its database.
* integrity quarantine: old, and this database says the assessment is finished.

Usage:
    python tools/maintenance/disk_retention.py [--apply] [--json]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

_IMPORT_ROOT = Path(__file__).resolve().parents[2]
if str(_IMPORT_ROOT) not in sys.path:
    sys.path.insert(0, str(_IMPORT_ROOT))

from icdev.core.paths import repo_root  # noqa: E402

WORKTREE_IDLE_DAYS = 7
BACKUP_DAYS = 30
BACKUPS_KEPT = 2
QUARANTINE_DAYS = 30
_BACKUP_NAME = re.compile(r"^(?P<db>.+)_\d{8}T\d{6}Z\.")


def _git(cwd: Path, *args: str) -> Optional[str]:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


def _days_since(stamp: float) -> float:
    return (time.time() - stamp) / 86400


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())


def _item(kind: str, path: Path, keep: str = "") -> dict:
    return {"kind": kind, "path": str(path), "bytes": _size(path), "delete": not keep, "reason": keep}


def _worktree_keep_reason(tree: Path) -> str:
    if not (tree / ".git").is_file():
        return "not a git worktree"
    if (_git(tree, "rev-parse", "--show-toplevel") or "") != str(tree.resolve()):
        return "git does not answer for it"
    gitdir = _git(tree, "rev-parse", "--git-dir")
    if gitdir is None or (Path(gitdir) / "locked").exists():
        return "locked"
    committed = _git(tree, "log", "-1", "--format=%ct")
    if committed is None:
        return "no readable commit"
    if _days_since(max(float(committed), (tree / ".git").stat().st_mtime, tree.stat().st_mtime)) < WORKTREE_IDLE_DAYS:
        return f"used in the last {WORKTREE_IDLE_DAYS} days"
    status = _git(tree, "status", "--porcelain", "--untracked-files=all")
    if status is None or status:
        return "uncommitted or untracked files"
    if not _git(tree, "branch", "-r", "--contains", "HEAD"):
        return "commits that are on no remote"
    return ""


def plan_worktrees(root: Path) -> list[dict]:
    base = root / ".tmp" / "worktrees"
    if not base.is_dir():
        return []
    return [_item("worktree", d, _worktree_keep_reason(d)) for d in sorted(base.iterdir()) if d.is_dir()]


def plan_backups(root: Path) -> list[dict]:
    base = root / "data" / "backups"
    by_db: dict[str, list[Path]] = {}
    for f in base.glob("*.bak") if base.is_dir() else []:
        match = _BACKUP_NAME.match(f.name)
        if match:
            by_db.setdefault(match["db"], []).append(f)
    items = []
    for files in by_db.values():
        for rank, f in enumerate(sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)):
            keep = ""
            if rank < BACKUPS_KEPT:
                keep = f"one of the newest {BACKUPS_KEPT}"
            elif _days_since(f.stat().st_mtime) < BACKUP_DAYS:
                keep = f"newer than {BACKUP_DAYS} days"
            items.append(_item("backup", f, keep))
    return items


def _assessment_status(assessment_id: int) -> Optional[str]:
    try:
        from tools.db.storage import get_connection

        row = get_connection().execute(
            "SELECT status FROM integrity_assessments WHERE id = %s", (assessment_id,)
        ).fetchone()
    except Exception:  # noqa: BLE001 -- unreadable means unknown, and unknown is kept
        return None
    return row["status"] if row else None


def plan_quarantine(root: Path, status_of=_assessment_status) -> list[dict]:
    base = root / ".tmp" / "integrity_quarantine"
    items = []
    for d in sorted(base.iterdir()) if base.is_dir() else []:
        if not (d.is_dir() and d.name.isdigit()):
            continue
        keep = ""
        if _days_since(d.stat().st_mtime) < QUARANTINE_DAYS:
            keep = f"newer than {QUARANTINE_DAYS} days"
        else:
            status = status_of(int(d.name))
            if status is None:
                keep = "no record of this assessment here"
            elif status == "quarantine":
                keep = "assessment still in quarantine"
        items.append(_item("quarantine", d, keep))
    return items


def apply(root: Path, items: list[dict]) -> list[str]:
    """Delete what the plan marked. Returns the failures."""
    failed = []
    for item in (i for i in items if i["delete"]):
        path = Path(item["path"])
        try:
            if item["kind"] == "worktree":
                # No --force: git refuses if the tree changed since the plan.
                if _git(root, "worktree", "remove", str(path)) is None:
                    failed.append(f"{path}: git refused to remove it")
            elif item["kind"] == "backup":
                for sidecar in (path, Path(f"{path}.sha256"), Path(f"{path}.meta.json")):
                    sidecar.unlink(missing_ok=True)
            else:
                shutil.rmtree(path)
        except OSError as exc:
            failed.append(f"{path}: {exc}")
    return failed


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--apply", action="store_true", help="delete; without it, only report")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = repo_root(__file__)
    items = plan_worktrees(root) + plan_backups(root) + plan_quarantine(root)
    failed = apply(root, items) if args.apply else []
    freed = sum(i["bytes"] for i in items if i["delete"])
    if args.json:
        print(json.dumps({"applied": args.apply, "bytes": freed, "items": items, "failed": failed}))
    else:
        for i in items:
            verdict = "delete" if i["delete"] else f"keep ({i['reason']})"
            print(f"{i['bytes'] / 1e9:7.2f} GB  {i['kind']:10} {i['path']}  {verdict}")
        print(f"{'Deleted' if args.apply else 'Would delete'}: {freed / 1e9:.2f} GB")
        for line in failed:
            print("FAILED", line)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
