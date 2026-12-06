# CUI // SP-CTI
"""SIPA — Software Integrity & Provenance Assessor — PR diff gate.

``assess_changed_files(base, mode, conn)`` runs a SIPA assessment over **only the
Python files changed on a branch** (the ``git diff`` against a base ref), so a
pre-merge / CI hook can block a pull request that introduces unauthorized or
malicious code without re-scanning the whole tree on every push.

Pipeline (a thin orchestration over the existing SIPA building blocks — nothing
here re-implements scanning):

  1. ``git diff --name-only <base>...HEAD`` (or ``--cached`` for the staged index)
     and keep the changed ``*.py`` paths plus any changed dependency manifest
     (requirements.txt, package.json, go.mod, …) that still exists on disk (a
     deleted file cannot be assessed). Staging the changed manifest — and only the
     changed manifest — keeps the deps / SCA scanner scoped to the PR instead of
     auditing the ambient repo environment.
  2. Copy just those files into a throw-away subtree under the quarantine root,
     **preserving their repo-relative paths** so intra-package imports still
     resolve and every finding's ``file_path`` maps back to the real PR path.
  3. ``ingest.stage`` the subtree (quarantine-first staging + assessment row) ->
     ``scanners.scan_all`` -> ``capability_extractor.extract_and_persist`` ->
     ``scoring.score`` over that staged subset.
  4. Return ``{verdict, risk_score, findings, files_assessed}``; the CLI maps the
     verdict to an exit code via the shared ``engine.gate_exit_code`` (exit 1 on a
     blocking verdict — QUARANTINE by default — exit 0 otherwise).

SECURITY INVARIANTS (inherited from every reused stage — the SIPA static-only
contract): the changed files are only *copied* into quarantine and analyzed
statically (isolated scanner subprocesses + AST parsing). Nothing here imports,
``exec``-es, or runs the changed code. The single ``subprocess`` call is a
fixed-arg, ``shell=False`` ``git diff`` that reads file *names* only.

The feature flag ``ICDEV_INTEGRITY_ENABLED`` gates the *CLI* (so a CI hook no-ops
to a pass when the canvas is toggled off); :func:`assess_changed_files` is the
explicit primitive and runs whenever a caller invokes it directly (mirrors
``engine.assess``).
"""
from __future__ import annotations

import os
import shutil
# subprocess is used ONLY for a fixed-arg, shell=False ``git diff --name-only``
# (file names only); the changed code is never executed.
import subprocess  # nosec B404
import tempfile
from pathlib import Path
from typing import Any, Optional

import sys

# kax-conflict-05: run by path, sys.path[0] is this file's own directory — never
# the import root. Bootstrap it before the first first-party import below.
# parents[N] is whatever holds this file's `tools` package: the repo root in
# tools/, and <repo>/icdev in the icdev/ mirror (which is what a wheel ships).
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.integrity import (
    capability_extractor,
    claim_parser,
    engine,
    ingest,
    intent_reconciler,
    scanners,
    scoring,
)
from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.integrity.pr_gates")

BASE_DIR = Path(__file__).resolve().parents[2]  # tools/integrity/pr_gates.py -> repo root

# Default base ref the branch is diffed against (the integration target).
DEFAULT_BASE = "origin/main"

# Fixed timeout for the name-only diff; a hung git is killed, not left running.
_DIFF_TIMEOUT = 60

# Dependency manifests we stage alongside the changed *.py files so the deps /
# SCA scanner stays scoped to the *changed subset*: a PR that bumps a dependency
# has its manifest assessed, but a benign code-only change stages no manifest and
# the deps scanner finds nothing (rather than auditing the ambient repo
# environment). Basenames are matched case-sensitively; ``*.csproj`` by suffix.
_DEP_MANIFESTS = {
    "requirements.txt",
    "pyproject.toml",
    "setup.py",
    "package.json",
    "package-lock.json",
    "go.mod",
    "go.sum",
    "Cargo.toml",
    "Cargo.lock",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
}


#: T1-08. ``enforce``: ``--gate`` exits GATE_INCOMPLETE when any enabled scanner
#: failed, timed out or printed nothing. ``report`` (default): the exit code is
#: unchanged and the gate prints "WOULD HAVE BLOCKED".
SCANNER_ERROR_MODE_ENV = "ICDEV_SIPA_SCANNER_ERROR_MODE"

#: The gate could not assess the change (a scanner did not run). Distinct from
#: engine.GATE_BLOCK (1), which means it assessed and found a blocking verdict.
GATE_INCOMPLETE = 2

#: T1-09. ``--gate`` behaviour on a blocking verdict. ``enforce`` (default, so
#: local callers such as the ANVIL step are unchanged) exits GATE_BLOCK;
#: ``report`` prints "WOULD HAVE BLOCKED" and exits GATE_OK, which is how the CI
#: job ships until its fire rate and precision are surveyed (ground rule 4).
PR_GATE_MODE_ENV = "ICDEV_SIPA_PR_GATE_MODE"
PR_GATE_MODES = ("report", "enforce")

#: T1-11. With ICDEV_INTEGRITY_ENABLED off the gate does not run, and says so
#: (verdict ``not_run``). ``enforce``: ``--gate`` exits GATE_NOT_RUN. ``report``
#: (default, ground rule 4): exits 0 and prints "WOULD HAVE FAILED".
DISABLED_GATE_MODE_ENV = "ICDEV_SIPA_DISABLED_GATE_MODE"

#: The gate did not run (SIPA disabled). Never the same as a pass.
GATE_NOT_RUN = 3

#: T2-10. The PR gate now reconciles disclosed vs exercised capabilities (Mode
#: B), so the "undisclosed process_exec forces QUARANTINE" override can fire
#: here. ``enforce``: reconciliation findings are persisted before scoring.
#: ``report`` (default): reconciliation runs without persisting, the verdict is
#: unchanged, and ``result["reconciliation"]`` names what would have forced
#: QUARANTINE.
RECONCILE_MODE_ENV = "ICDEV_SIPA_PR_RECONCILE_MODE"


def _is_dep_manifest(name: str) -> bool:
    """True when ``name`` (a repo-relative path) is a dependency manifest.

    Matches the known manifest basenames plus ``*.csproj`` (C# project files);
    ``setup.py`` is intentionally included even though it ends in ``.py`` so the
    intent is explicit (it is staged either way).
    """
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return base in _DEP_MANIFESTS or base.endswith(".csproj")


class GitDiffError(RuntimeError):
    """Raised when the ``git diff`` that drives the gate cannot be computed."""


# --------------------------------------------------------------------------- #
# Changed-file discovery
# --------------------------------------------------------------------------- #
def _git(args: list[str], repo_root: Path, text: bool = True) -> Any:
    """Run a fixed-arg git command; raise GitDiffError on any failure."""
    git = shutil.which("git") or "git"
    try:
        proc = subprocess.run(  # nosec B603 — fixed arg list, shell=False
            [git, *args],
            cwd=str(repo_root),
            shell=False,
            capture_output=True,
            text=text,
            timeout=_DIFF_TIMEOUT,
            check=False,
        )
    except FileNotFoundError as exc:  # git binary absent
        raise GitDiffError("git executable not found on PATH; cannot diff") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitDiffError(f"git {args[0]} timed out after {_DIFF_TIMEOUT}s") from exc
    if proc.returncode != 0:
        detail = proc.stderr if text else proc.stderr.decode("utf-8", "replace")
        raise GitDiffError(f"git {' '.join(args)} failed (exit {proc.returncode}): {detail.strip()}")
    return proc.stdout


def _git_changed_files(base: str, cached: bool, repo_root: Path, worktree: bool = False,
                       uncommitted: bool = False) -> list[str]:
    """Repo-relative paths changed, via fixed-arg ``git`` calls.

    ``cached``: the staged index against HEAD (``git diff --cached``), deletions
    excluded. ``worktree``: tracked changes against HEAD (staged or not) plus
    untracked files -- what is on disk now (T1-12). Otherwise the branch is
    diffed against ``base`` with the three-dot ``<base>...HEAD`` form (changes
    since the merge-base, i.e. what the PR adds); ``uncommitted`` adds the
    working-tree set to it -- what the review loop lints in branch mode. ``shell=False`` and a fixed arg
    list — the refs are never interpolated into a shell string.
    """
    if cached:
        out = _git(["diff", "--cached", "--name-only", "--diff-filter=d"], repo_root)
    elif worktree:
        out = _git(["diff", "--name-only", "HEAD"], repo_root)
        out += "\n" + _git(["ls-files", "--others", "--exclude-standard"], repo_root)
    else:
        out = _git(["diff", "--name-only", f"{base}...HEAD"], repo_root)
        if uncommitted:
            out += "\n" + _git(["diff", "--name-only", "HEAD"], repo_root)
            out += "\n" + _git(["ls-files", "--others", "--exclude-standard"], repo_root)
    return sorted({line.strip() for line in out.splitlines() if line.strip()})


def _changed_assessable_files(base: str, cached: bool, repo_root: Path, worktree: bool = False,
                              uncommitted: bool = False) -> list[str]:
    """The changed ``*.py`` paths + dependency manifests that still exist on disk.

    The assessable subset is the changed Python files (for the SAST / secret /
    signature scanners) plus any changed dependency manifest (for the deps / SCA
    scanner) — so the deps scan stays scoped to what the PR actually touched
    instead of auditing the ambient repo environment. Deleted / renamed-away files
    are dropped — there is nothing on disk to stage and assess. Paths are returned
    repo-relative (git's native ``--name-only`` form), with forward slashes
    preserved so they round-trip back to PR paths.
    """
    changed = _git_changed_files(base, cached, repo_root, worktree=worktree, uncommitted=uncommitted)
    return [
        name
        for name in changed
        if (name.endswith(".py") or _is_dep_manifest(name))
        # The index already excludes deletions (--diff-filter=d), and a staged
        # file need not exist on disk to be committed.
        and (cached or (repo_root / name).is_file())
    ]


# --------------------------------------------------------------------------- #
# Staging — copy just the changed files into a path-preserving subtree
# --------------------------------------------------------------------------- #
def _build_subset_tree(py_files: list[str], repo_root: Path, from_index: bool = False) -> tuple[Path, list[str]]:
    """Copy the changed files into a temp subtree under the quarantine root.

    The subtree mirrors each file's repo-relative path (parent dirs created) so
    intra-package imports still resolve and every finding's ``file_path`` maps
    back to the PR path. With ``from_index`` each file's content is its STAGED
    blob (``git show :<path>``), not the disk copy -- the index is what a
    commit will contain (T1-12). Lives under the SIPA quarantine root (honoring the
    ``ICDEV_INTEGRITY_QUARANTINE_DIR`` override) so it shares the canvas's
    disposable scratch area. Returns ``(subtree_dir, staged_rel_paths)``.
    """
    quarantine_base = ingest._quarantine_base(ingest._load_config())
    quarantine_base.mkdir(parents=True, exist_ok=True)
    subtree = Path(tempfile.mkdtemp(prefix="pr_subset_", dir=str(quarantine_base)))

    staged_rel: list[str] = []
    for rel in py_files:
        dest = subtree / rel
        if from_index:
            blob = _git(["show", f":{rel}"], repo_root, text=False)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob)
            staged_rel.append(rel)
            continue
        src = repo_root / rel
        if not src.is_file():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        staged_rel.append(rel)
    return subtree, staged_rel


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def assess_changed_files(
    base: str = DEFAULT_BASE,
    mode: str = "auto",
    conn: Any = None,
    cached: bool = False,
    repo_root: Any = None,
    worktree: bool = False,
    uncommitted: bool = False,
) -> dict:
    """Run a SIPA assessment over the Python files changed on the branch.

    Diffs the branch against ``base`` (or the staged index when ``cached``), keeps
    the changed ``*.py`` files and any changed dependency manifest, stages just
    those into a path-preserving subtree, and runs the existing SIPA pipeline
    (ingest -> scan_all -> capability extract -> score) over the subset.

    Args:
        base: base ref to diff against (default ``origin/main``); ignored when
            ``cached`` is set.
        mode: ``'auto'`` (default), ``'provenance_aware'``, or
            ``'provenance_blind'`` — resolved via :func:`engine.resolve_mode` and
            stamped onto the assessment row. With no provenance handle ``auto``
            resolves to ``provenance_blind`` (the diff-gate default).
        conn: optional existing RLS-aware connection to reuse (CLI / tests); when
            ``None`` one is opened and closed internally.
        cached: assess the staged index -- names from ``git diff --cached`` and
            content from the index blobs -- instead of ``<base>...HEAD``; for a
            pre-commit hook.
        worktree: assess the working tree -- tracked changes against HEAD plus
            untracked files, content from disk. Ignored when ``cached`` is set.
        uncommitted: with a ``base``, also assess the working-tree changes (tracked
            vs HEAD plus untracked) on top of ``<base>...HEAD``, content from disk
            -- the set the review loop lints in branch mode. Ignored when
            ``cached`` or ``worktree`` is set.
        repo_root: repository root to run ``git diff`` in (default: the ICDEV repo
            root containing this module).

    Returns:
        ``{"verdict", "risk_score", "findings", "files_assessed", "assessment_id",
        "mode"}``. With no changed ``*.py`` files or dependency manifests this
        short-circuits to an ALLOW with an empty ``findings`` / ``files_assessed``
        and ``assessment_id=None`` (nothing is staged or written).

    Never executes the changed code — every stage is static-only.
    """
    repo_root = Path(repo_root) if repo_root else BASE_DIR
    changed_files = _changed_assessable_files(base, cached, repo_root, worktree=worktree,
                                              uncommitted=uncommitted)

    if not changed_files:
        logger.info(
            "assess_changed_files: no changed *.py / dependency-manifest files "
            "(base=%s, cached=%s)", base, cached,
        )
        return {
            "assessment_id": None,
            "verdict": "allow",
            "risk_score": 0.0,
            "findings": [],
            "files_assessed": [],
            "mode": engine.resolve_mode(mode, None, None),
            "scan_complete": True,
            "failed_scanners": [],
            "files_staged": 0,
            "scanners": {},
        }

    # PR gate carries no provenance handle, so 'auto' -> provenance_blind: the
    # claim is parsed from the changed files themselves (README / docstrings).
    resolved_mode = engine.resolve_mode(mode, None, None)

    subtree, staged_rel = _build_subset_tree(changed_files, repo_root, from_index=cached)

    own_conn = conn is None
    if own_conn:
        from tools.db.storage import get_connection

        conn = get_connection()
    try:
        # 1. Ingest — quarantine-first staging of the changed-file subtree.
        staged = ingest.stage(str(subtree), conn=conn)
        assessment_id = staged["assessment_id"]
        staged_path = staged["staged_path"]
        engine._set_mode(conn, assessment_id, resolved_mode)
        logger.info(
            "assess_changed_files: staged %d changed file(s) -> assessment %s at %s",
            len(staged_rel), assessment_id, staged_path,
        )

        # 2. Scanners — SAST / secrets / deps / malicious-signature over the subset.
        # This repository's own diff is a first-party self-scan; another repo's
        # (--repo-root) is not, so its signature hits are never allowlisted (T2-14).
        scan_summary = scanners.scan_all(
            assessment_id, staged_path=staged_path, conn=conn,
            self_scan=(Path(repo_root).resolve() == BASE_DIR.resolve()),
        )

        # 3. Capabilities — AST behavioral manifest of the subset (extracted once:
        #    it feeds reconciliation too).
        manifest = capability_extractor.extract(staged_path)
        capability_extractor._persist(conn, assessment_id, manifest)

        # 3b. Reconciliation (Mode B) — claimed vs exercised capabilities (T2-10).
        claim = claim_parser.parse_claim(staged_path)
        reconcile_mode = "enforce" if os.environ.get(RECONCILE_MODE_ENV, "report").strip().lower() == "enforce" else "report"
        if reconcile_mode == "enforce":
            intent_reconciler.reconcile_and_persist(assessment_id, manifest, claim, conn=conn)
            would_force: list[str] = []
        else:
            would_force = scoring._forced_quarantine_reasons(
                intent_reconciler.reconcile_blind(manifest, claim)
            )

        # 4. Scoring — combine the subset's signals into a risk score + verdict.
        score_result = scoring.score(assessment_id, conn=conn)

        # Findings (detail parsed) for the caller's report, reusing the scorer's reader.
        findings = scoring._fetch_findings(conn, assessment_id)
    finally:
        if own_conn:
            conn.close()
        # The path-preserving subtree was a copy into scratch; the authoritative
        # staged tree lives at <quarantine>/<assessment_id>/. Drop the subtree.
        shutil.rmtree(subtree, ignore_errors=True)

    logger.info(
        "assess_changed_files: assessment %s -> %s (%.1f) over %d file(s), %d finding(s)",
        assessment_id, score_result["verdict"], score_result["risk_score"],
        len(staged_rel), len(findings),
    )
    return {
        "assessment_id": assessment_id,
        "verdict": score_result["verdict"],
        "risk_score": score_result["risk_score"],
        "findings": findings,
        "files_assessed": staged_rel,
        "mode": resolved_mode,
        "scan_complete": not scan_summary["failed_scanners"],
        "failed_scanners": scan_summary["failed_scanners"],
        "files_staged": scan_summary["files_staged"],
        "scanners": {
            name: {k: r.get(k) for k in ("status", "success", "skipped", "files_scanned", "error")}
            for name, r in scan_summary["scanners"].items()
        },

        "reconciliation": {"mode": reconcile_mode, "would_force_quarantine": would_force},
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv: Optional[list] = None, conn: Any = None) -> int:
    """SIPA PR-gate CLI entrypoint.

    ``python tools/integrity/pr_gates.py --base origin/main [--cached]
    [--mode auto|provenance_aware|provenance_blind] [--repo-root .] [--gate]
    [--json]``

    ``--gate`` maps the verdict to a CI / pre-merge exit code via the shared
    ``engine.gate_exit_code`` (exit 1 on ``gate.block_on`` — QUARANTINE by default
    — exit 0 otherwise). Honors ``ICDEV_INTEGRITY_ENABLED``: when the canvas is
    toggled off nothing is assessed and the verdict is ``not_run`` -- never a pass
    (T1-11). With ``--gate`` that exits GATE_NOT_RUN under
    ``ICDEV_SIPA_DISABLED_GATE_MODE=enforce``; ``report`` (default) exits 0.

    Args:
        argv: optional argument vector (defaults to ``sys.argv[1:]``); passed by
            tests to drive the CLI without touching the process args.
        conn: optional DB connection threaded into :func:`assess_changed_files`
            (tests inject in-memory SQLite); ``None`` opens one internally.

    Returns:
        The process exit code (also raised via ``SystemExit``): ``GATE_BLOCK`` (1)
        when ``--gate`` and the verdict is blocking, else ``GATE_OK`` (0).
    """
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(
        prog="pr_gates.py",
        description="SIPA PR diff gate — assess only the Python files changed on a "
        "branch (git diff vs a base ref) and emit an ALLOW / REVIEW / QUARANTINE "
        "verdict. Static-only: the changed code is never executed.",
    )
    parser.add_argument("--base", default=DEFAULT_BASE, help=f"base ref to diff against (default: {DEFAULT_BASE})")
    parser.add_argument("--cached", action="store_true", help="diff the staged index (git diff --cached) instead of <base>...HEAD")
    parser.add_argument(
        "--mode",
        default="auto",
        choices=["auto", engine.PROVENANCE_AWARE, engine.PROVENANCE_BLIND],
        help="provenance strategy (default: auto)",
    )
    parser.add_argument("--repo-root", default=None, help="repository root to diff in (default: the ICDEV repo root)")
    parser.add_argument(
        "--gate",
        action="store_true",
        help="exit non-zero on a blocking verdict (gate.block_on; QUARANTINE by default) for CI / pre-merge",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args(argv)

    # Honor the feature flag at the CLI seam. A toggled-off canvas assesses
    # nothing, so it reports `not_run` -- it used to report `allow` (T1-11).
    if not engine.is_enabled():
        result = {
            "assessment_id": None,
            "verdict": "not_run",
            "risk_score": None,
            "findings": [],
            "files_assessed": [],
            "skipped": True,
            "reason": f"{engine.FEATURE_FLAG} is off; the PR gate did NOT run",
        }
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"SIPA PR gate NOT RUN — {engine.FEATURE_FLAG} is off")
        if not args.gate:
            sys.exit(engine.GATE_OK)
        if os.environ.get(DISABLED_GATE_MODE_ENV, "report").strip().lower() == "enforce":
            print(f"GATE: NOT RUN - {engine.FEATURE_FLAG} is off; a gate that did not run "
                  "cannot pass", file=sys.stderr)
            sys.exit(GATE_NOT_RUN)
        print(f"GATE: WOULD HAVE FAILED ({DISABLED_GATE_MODE_ENV}=report) - "
              f"{engine.FEATURE_FLAG} is off, so the gate did not run", file=sys.stderr)
        sys.exit(engine.GATE_OK)

    result = assess_changed_files(
        base=args.base,
        mode=args.mode,
        conn=conn,
        cached=args.cached,
        repo_root=args.repo_root,
    )

    verdict = str(result["verdict"]).lower()
    block_set, warn_set = engine._gate_verdicts()

    if args.json:
        payload = dict(result)
        if args.gate:
            payload["gate"] = {
                "blocked": verdict in block_set,
                "warned": verdict in warn_set,
                "exit_code": engine.gate_exit_code(verdict),
            }
        print(json.dumps(payload, indent=2))
    else:
        print(f"SIPA PR gate — {result['mode']}")
        print(f"  verdict:        {result['verdict'].upper()}")
        print(f"  risk_score:     {result['risk_score']}")
        print(f"  files_assessed: {len(result['files_assessed'])}")
        print(f"  findings:       {len(result['findings'])}")
        for rel in result["files_assessed"]:
            print(f"    - {rel}")

    code = engine.GATE_OK
    if args.gate:
        code = engine.gate_exit_code(verdict)
        report_only = os.environ.get(PR_GATE_MODE_ENV, "enforce").strip().lower() == "report"
        if verdict in block_set and report_only:
            print(
                f"GATE: WOULD HAVE BLOCKED ({PR_GATE_MODE_ENV}=report) - verdict "
                f"{verdict.upper()} is blocking",
                file=sys.stderr,
            )
            code = engine.GATE_OK
        elif verdict in block_set:
            print(f"GATE: BLOCKED - verdict {verdict.upper()} is blocking", file=sys.stderr)
        elif verdict in warn_set:
            print(f"GATE: WARN - verdict {verdict.upper()} (non-blocking)", file=sys.stderr)
        failed = result.get("failed_scanners") or []
        if failed:
            why = "scanner(s) did not run: " + ", ".join(
                f"{n} ({(result.get('scanners', {}).get(n) or {}).get('error') or 'failed'})"
                for n in failed
            )
            if os.environ.get(SCANNER_ERROR_MODE_ENV, "report").strip().lower() == "enforce":
                print(f"GATE: INCOMPLETE - {why}", file=sys.stderr)
                if code != engine.GATE_BLOCK:
                    code = GATE_INCOMPLETE
            else:
                print(f"GATE: WOULD HAVE BLOCKED ({SCANNER_ERROR_MODE_ENV}=report) - {why}",
                      file=sys.stderr)

    sys.exit(code)


if __name__ == "__main__":
    main()
