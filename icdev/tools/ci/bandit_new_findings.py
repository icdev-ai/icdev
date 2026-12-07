#!/usr/bin/env python3
# CUI // SP-CTI
"""Bandit MEDIUM+ findings this change INTRODUCES, against the merge base (item 7).

T1-10 armed bandit at HIGH severity (any confidence), where ``tools/`` has zero
findings. MEDIUM is the next tier and holds ~1,384 pre-existing findings (mostly
B608), so blocking on the tree would be red from birth; the owner's decision is
to block on NEW MEDIUM+ findings only, report-only first.

How a finding is judged new: bandit runs on every ``.py`` file under ``tools/``
the branch changed, at HEAD and at the merge base. A finding's fingerprint is
``(test_id, path, normalised code line)``: line numbers move with any edit above
them, so they are not part of it. A HEAD finding is new when its fingerprint
occurs more often at HEAD than at the base (a copied-in second instance of an
old pattern is new too).

MODES (``--mode`` or ``$ICDEV_BANDIT_NEW_MODE``)
``report``  (how it ships) new findings print ``::warning`` and exit 0.
``enforce`` new findings print ``::error`` and exit 1.
A gate that could not run (no merge base, bandit missing, unreadable output)
prints ``::warning`` and exits 0 under ``report``, exits 2 under ``enforce``.

Usage::

    python -m tools.ci.bandit_new_findings --base origin/main [--json] [--out file]
    python -m tools.ci.bandit_new_findings --survey 30 --json   # recent merges to main
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

# Run by path, sys.path[0] is this file's directory, never the import root.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from icdev.core.paths import repo_root  # noqa: E402

ROOT = repo_root(__file__)
MODE_ENV = "ICDEV_BANDIT_NEW_MODE"
MODES = ("report", "enforce")
SEVERITIES = ("MEDIUM", "HIGH")
SCOPE = "tools/"


class CouldNotRun(RuntimeError):
    """The comparison could not be made -- never read as "nothing new"."""


def _git(*args, root: Path = ROOT) -> str:
    p = subprocess.run(["git", *args], cwd=root, capture_output=True)
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip()[:300]
        raise CouldNotRun(f"git {' '.join(args)}: {err}")
    # surrogateescape: a non-UTF-8 source file round-trips byte for byte into the
    # scratch tree (_scan writes it back the same way) instead of raising.
    return p.stdout.decode("utf-8", "surrogateescape")


def changed_files(base: str, head: str = "HEAD", root: Path = ROOT) -> tuple:
    """``(merge_base, [paths])`` of .py files under tools/ added or modified."""
    mb = _git("merge-base", base, head, root=root).strip()
    out = _git("diff", "--name-only", "--diff-filter=AMR", mb, head, "--", SCOPE, root=root)
    return mb, sorted(p for p in out.splitlines() if p.endswith(".py"))


def _bandit(directory: Path) -> list:
    exe = shutil.which("bandit")
    # absolute: bandit runs inside the scratch tree, where a relative PATH entry
    # no longer resolves
    cmd = [os.path.abspath(exe)] if exe else [sys.executable, "-m", "bandit"]
    try:
        p = subprocess.run([*cmd, "-r", ".", "-f", "json", "-q", "--severity-level", "medium",
                            "--confidence-level", "low"], cwd=directory, capture_output=True, text=True)
    except OSError as exc:
        raise CouldNotRun(f"bandit could not be started: {exc}") from exc
    if p.returncode not in (0, 1):  # 1 = findings present
        raise CouldNotRun(f"bandit exited {p.returncode}: {p.stderr.strip()[:300]}")
    try:
        return json.loads(p.stdout or "{}").get("results", [])
    except json.JSONDecodeError as exc:
        raise CouldNotRun(f"bandit output unreadable: {exc}") from exc


def _fingerprint(result: dict) -> tuple:
    code = result.get("code") or ""
    line = str(result.get("line_number"))
    # bandit's `code` is "<n> <text>" lines; keep the flagged line's text only
    text = next((ln.split(" ", 1)[1] if " " in ln else "" for ln in code.splitlines()
                 if ln.split(" ", 1)[0] == line), code)
    path = os.path.normpath(result.get("filename", "")).lstrip("./")
    return result.get("test_id", ""), path, " ".join(text.split())


def _scan(files: dict) -> list:
    """Bandit over ``{relpath: text}`` written into a scratch tree."""
    with tempfile.TemporaryDirectory(prefix="bandit-new-") as tmp:
        for rel, text in files.items():
            dest = Path(tmp) / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8", errors="surrogateescape")
        if not files:
            return []
        return [r for r in _bandit(Path(tmp)) if r.get("issue_severity") in SEVERITIES]


def new_findings(base: str, head: str = "HEAD", root: Path = ROOT) -> dict:
    mb, paths = changed_files(base, head, root)
    head_files, base_files = {}, {}
    for rel in paths:
        head_files[rel] = _git("show", f"{head}:{rel}", root=root)
        try:
            base_files[rel] = _git("show", f"{mb}:{rel}", root=root)
        except CouldNotRun:
            pass  # added on this branch: every finding in it is new
    at_head, at_base = _scan(head_files), _scan(base_files)
    budget = Counter(_fingerprint(r) for r in at_base)
    new = []
    for r in sorted(at_head, key=lambda r: (r.get("filename", ""), r.get("line_number", 0))):
        fp = _fingerprint(r)
        if budget[fp] > 0:
            budget[fp] -= 1
            continue
        new.append({"test_id": r.get("test_id"), "severity": r.get("issue_severity"),
                    "confidence": r.get("issue_confidence"), "path": fp[1],
                    "line": r.get("line_number"), "text": r.get("issue_text"), "code": fp[2]})
    return {"merge_base": mb, "files": paths, "head_findings": len(at_head),
            "base_findings": len(at_base), "new": new}


def survey(count: int, branch: str = "origin/main", root: Path = ROOT) -> dict:
    """Would-have-fired over the last ``count`` merge commits of ``branch``: each
    merge's second parent judged against its first."""
    merges = _git("rev-list", "--merges", f"-n{count}", branch, root=root).split()
    rows = []
    for m in merges:
        try:
            r = new_findings(f"{m}^1", f"{m}^2", root)
            rows.append({"merge": m[:10], "files": len(r["files"]), "new": r["new"]})
        except CouldNotRun as exc:
            rows.append({"merge": m[:10], "error": str(exc)})
    fired = [r for r in rows if r.get("new")]
    return {"merges": len(rows), "would_have_fired": len(fired),
            "new_findings": sum(len(r.get("new", [])) for r in rows), "rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Bandit MEDIUM+ findings new against the merge base")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--mode", choices=MODES, default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--survey", type=int, metavar="N", help="report over the last N merges instead")
    args = ap.parse_args(argv)
    if args.survey:
        result = survey(args.survey)
        print(json.dumps(result, indent=2) if args.json else
              f"bandit-new survey: {result['would_have_fired']}/{result['merges']} merges would have "
              f"fired, {result['new_findings']} new MEDIUM+ findings")
        return 0
    mode = (args.mode or os.environ.get(MODE_ENV, "report")).strip().lower()
    if mode not in MODES:
        mode = "report"
    try:
        result = new_findings(args.base)
    except Exception as exc:  # noqa: BLE001 -- reported, never read as "nothing new"
        # Review round 17: only CouldNotRun was caught, so any other failure (a
        # non-UTF-8 file, a bandit JSON surprise) exited 1 and failed Security Scan
        # in REPORT mode. Every failure is "could not run": a warning in report
        # mode, red (2) in enforce -- never a green "nothing new".
        why = str(exc) if isinstance(exc, CouldNotRun) else f"{type(exc).__name__}: {exc}"
        print(f"::warning title=bandit new-findings could not run::{why}")
        return 2 if mode == "enforce" else 0
    result["mode"] = mode
    try:
        _report(result, mode, args)
    except Exception as exc:  # noqa: BLE001 -- same rule as above: reported, mode decides
        print(f"::warning title=bandit new-findings could not report::{type(exc).__name__}: {exc}")
        return 2 if mode == "enforce" else 0
    return 1 if (mode == "enforce" and result["new"]) else 0


def _report(result: dict, mode: str, args) -> None:
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
    level = "error" if mode == "enforce" else "warning"
    for f in result["new"]:
        print(f"::{level} file={f['path']},line={f['line']},title=bandit {f['test_id']} "
              f"({f['severity']}) new on this branch::{f['text']}")
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"bandit new-findings ({mode}): {len(result['new'])} new MEDIUM+ finding(s) in "
              f"{len(result['files'])} changed file(s)")


if __name__ == "__main__":
    sys.exit(main())
