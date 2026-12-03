#!/usr/bin/env python3
# [TEMPLATE: CUI // SP-CTI]
"""Run the coherence checker as a PR gate, report-only until armed (T1-01).

WHY THIS EXISTS
---------------
The main CI (``.github/workflows/icdev-ci.yml``) never called
``coherence_checker.py``. The one CI call there was, in
``interface_validation_steps.yaml``, ended in ``|| true`` and was reached only
through a path-filtered pipeline -- so the gate could not block, and on most PRs
it did not even run.

This wraps the checker for CI. It works out what the PR changed (reusing
``tools/ci/isolation_run.py``'s base resolution, so a shallow clone is refused
rather than read as "nothing changed"), runs the tier, and decides.

MODES
-----
``report``  (default) a blocking result prints a ``::warning`` "would have
            blocked" annotation per blocking check and exits 0. This is how
            the gate ships, so its fire rate and precision can be measured
            before it is armed.
``enforce`` a blocking result prints ``::error`` and exits 1.

The mode comes from ``--mode`` or ``$ICDEV_COHERENCE_PR_GATE_MODE``. Arming is a
one-line change to that variable in the workflow, in its own PR.

A check is BLOCKING when its status is ``fail`` or ``error`` (``error`` is the
status T1-02 gives a check that crashed, timed out or was unknown).

Exit codes, in both modes:
    0  nothing blocking, or report mode
    1  enforce mode and at least one blocking check
    2  the gate could not run: no usable base ref, or checker output that is not
       a report. Never downgraded to 0 -- a gate that did not run is not a gate
       that found nothing, and report mode must not become ``|| true`` again.

Usage (from the repo root):
    python -m tools.ci.coherence_pr_gate [--tier fast|full] [--base origin/main]
        [--mode report|enforce] [--out coherence-pr-gate.json]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from tools.ci import isolation_run

ROOT = isolation_run.repo_root()
CHECKER = ROOT / "tools" / "workflow" / "coherence_checker.py"

MODE_ENV = "ICDEV_COHERENCE_PR_GATE_MODE"
MODES = ("report", "enforce")
BLOCKING_STATUSES = ("fail", "error")

EXIT_OK = 0
EXIT_BLOCK = 1
EXIT_COULD_NOT_RUN = 2


def decide(stdout: str, mode: str) -> Dict[str, Any]:
    """Turn the checker's ``--json`` stdout into a verdict and an exit code."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    try:
        report = json.loads(stdout)
        checks = report["checks"]
    except (ValueError, KeyError, TypeError):
        return {
            "mode": mode,
            "would_block": None,
            "blocking": [],
            "exit_code": EXIT_COULD_NOT_RUN,
            "reason": "checker output is not a coherence report",
        }
    blocking = [
        {"check_id": c.get("check_id"), "status": c.get("status"),
         "message": str(c.get("message", ""))[:500]}
        for c in checks if c.get("status") in BLOCKING_STATUSES
    ]
    would_block = bool(blocking)
    return {
        "mode": mode,
        "would_block": would_block,
        "blocking": blocking,
        "total_checks": len(checks),
        "exit_code": EXIT_BLOCK if (would_block and mode == "enforce") else EXIT_OK,
        "reason": "",
    }


def _changed_files(base: Optional[str]) -> List[str]:
    resolved = isolation_run.resolve_base(ROOT, base)
    return isolation_run.changed_paths(ROOT, resolved)


def _run_checker(tier: str, changed: Optional[List[str]]) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(CHECKER), "--tier", tier, "--gate", "--json"]
    with tempfile.TemporaryDirectory() as tmp:
        if changed:
            listing = Path(tmp) / "changed.txt"
            listing.write_text("\n".join(changed) + "\n", encoding="utf-8")
            cmd += ["--changed-files-from", str(listing)]
        return subprocess.run(  # nosec B603 -- fixed argv, shell=False
            cmd, cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", check=False,
        )


def _annotate(decision: Dict[str, Any], tier: str) -> None:
    if decision["exit_code"] == EXIT_COULD_NOT_RUN:
        print(f"::error title=coherence {tier} gate could not run::{decision['reason']}")
        return
    level = "error" if decision["mode"] == "enforce" else "warning"
    prefix = "blocked" if decision["mode"] == "enforce" else "would have blocked (report-only)"
    for b in decision["blocking"]:
        msg = b["message"].replace("\n", " ")
        print(f"::{level} title=coherence {tier}: {prefix}::{b['check_id']} [{b['status']}] {msg}")
    print(
        f"coherence {tier} gate: mode={decision['mode']} "
        f"would_block={decision['would_block']} blocking={len(decision['blocking'])}"
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--tier", choices=("fast", "full"), default="fast")
    parser.add_argument("--base", default=None,
                        help="base ref (default: $GITHUB_BASE_REF, then origin/main)")
    parser.add_argument("--mode", default=None, help=f"report|enforce (default: ${MODE_ENV} or report)")
    parser.add_argument("--out", default=None, help="write the decision as JSON here (survey evidence)")
    args = parser.parse_args(argv)

    mode = (args.mode or os.environ.get(MODE_ENV) or "report").strip().lower()
    if mode not in MODES:
        print(f"::error::{MODE_ENV} must be one of {MODES}, got {mode!r}")
        return EXIT_COULD_NOT_RUN

    changed: Optional[List[str]] = None
    if args.tier == "fast":
        # The full tier runs every check whatever changed; only fast needs the diff.
        try:
            changed = _changed_files(args.base)
        except Exception as exc:  # noqa: BLE001 -- reported as could-not-run, exit 2
            decision = {"mode": mode, "would_block": None, "blocking": [],
                        "exit_code": EXIT_COULD_NOT_RUN,
                        "reason": f"could not work out the changed files: {exc}"}
            _annotate(decision, args.tier)
            return EXIT_COULD_NOT_RUN

    proc = _run_checker(args.tier, changed)
    decision = decide(proc.stdout, mode)
    decision.update({"tier": args.tier, "checker_exit": proc.returncode,
                     "changed_files": len(changed or [])})
    if decision["exit_code"] == EXIT_COULD_NOT_RUN:
        sys.stderr.write(proc.stderr[-4000:])
    _annotate(decision, args.tier)
    if args.out:
        Path(args.out).write_text(json.dumps(decision, indent=2), encoding="utf-8")
    return decision["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
