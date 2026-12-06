#!/usr/bin/env python3
# [TEMPLATE: CUI // SP-CTI]
"""pip-audit as a gate, with a reviewed and expiring ignore list (T1-10).

The security job ran ``pip-audit`` with ``continue-on-error: true``, so a known
vulnerable dependency could never fail the build. This runs pip-audit over the
installed environment and decides:

* a vulnerability covered by an unexpired entry in ``args/pip_audit_ignore.yaml``
  is ``ignored``, and listed;
* any other vulnerability is ``blocking``, including one whose ignore entry has
  expired (named, so the reviewer sees what lapsed).

An ignore entry without an id, a package, a reason and a valid ``expires`` date
is a configuration error: an exception nobody justified is not a reviewed one.

MODES (``--mode`` or ``$ICDEV_DEP_AUDIT_MODE``)
``report``  (how it ships) blocking vulnerabilities print a ``::warning`` "would
            have blocked" and the step exits 0.
``enforce`` blocking vulnerabilities print ``::error`` and exit 1.

COULD NOT RUN: an import failed, pip could not be started, the requirements did
not install (``--requirements``), pip-audit produced no report, or the ignore list
is invalid or malformed. A gate that did not run is not
a gate that found nothing, so it is always annotated and recorded as
``could_not_run``; ``enforce`` exits 2, ``report`` warns and exits 0. The Security
Scan check is required, so a report-only gate must not start blocking it through
its failure path either (owner review of #2686).

Usage (from the repo root):
    python -m tools.ci.dep_audit_gate --requirements requirements.txt [--mode report|enforce] [--out dep-audit.json]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# A broken environment is a could-not-run, decided by the mode in main(), not a
# traceback: an import failure here would exit 1 whatever the mode said.
try:
    import yaml

    from tools.ci import isolation_run
except ImportError as _exc:
    yaml = None  # type: ignore[assignment]
    IMPORT_ERROR = f"{type(_exc).__name__}: {_exc}"
    IGNORE_FILE = None
else:
    IMPORT_ERROR = ""
    IGNORE_FILE = isolation_run.repo_root() / "args" / "pip_audit_ignore.yaml"

MODE_ENV = "ICDEV_DEP_AUDIT_MODE"
MODES = ("report", "enforce")
EXIT_OK = 0
EXIT_BLOCK = 1
EXIT_COULD_NOT_RUN = 2


class ConfigError(ValueError):
    """The ignore list is not a list of reviewed, dated exceptions."""


def load_ignores(path: Optional[Path] = None) -> Any:
    path = path or IGNORE_FILE
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _valid_ignores(config: Any) -> Dict[str, date]:
    """``{advisory id: expiry}``. Raises ConfigError on a malformed shape or any
    incomplete entry."""
    if not isinstance(config, dict):
        raise ConfigError(f"top level must be a mapping, got {type(config).__name__}")
    entries = config.get("ignores") or []
    if not isinstance(entries, list):
        raise ConfigError(f"ignores must be a list, got {type(entries).__name__}")
    out: Dict[str, date] = {}
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ConfigError(f"ignore entry {i} must be a mapping, got {entry!r}")
        missing = [k for k in ("id", "package", "reason", "expires") if not str(entry.get(k) or "").strip()]
        if missing:
            raise ConfigError(f"ignore entry {i} is missing {', '.join(missing)}: {entry}")
        try:
            expires = date.fromisoformat(str(entry["expires"]))
        except ValueError as exc:
            raise ConfigError(f"ignore entry {i}: expires must be YYYY-MM-DD, got {entry['expires']!r}") from exc
        out[str(entry["id"]).strip()] = expires
    return out


def decide(stdout: str, config: Dict[str, Any], mode: str, today: Optional[date] = None) -> Dict[str, Any]:
    """Turn pip-audit's JSON into a verdict and an exit code."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    today = today or datetime.now(timezone.utc).date()
    ignores = _valid_ignores(config)
    try:
        deps = json.loads(stdout)["dependencies"]
    except (ValueError, KeyError, TypeError):
        return _could_not_run(mode, "pip-audit produced no report")

    blocking: List[Dict[str, Any]] = []
    ignored: List[Dict[str, Any]] = []
    for dep in deps:
        for vuln in dep.get("vulns") or []:
            ids = [vuln.get("id")] + list(vuln.get("aliases") or [])
            row = {"package": dep.get("name"), "version": dep.get("version"),
                   "id": vuln.get("id"), "fix_versions": vuln.get("fix_versions") or []}
            covering = [ignores[i] for i in ids if i in ignores]
            if covering and max(covering) >= today:
                ignored.append(row)
                continue
            if covering:
                row["expired_ignore"] = max(covering).isoformat()
            blocking.append(row)
    would_block = bool(blocking)
    return {
        "mode": mode,
        "would_block": would_block,
        "blocking": blocking,
        "ignored": ignored,
        "packages": len(deps),
        "could_not_run": False,
        "exit_code": EXIT_BLOCK if (would_block and mode == "enforce") else EXIT_OK,
        "reason": "",
    }


def _could_not_run(mode: str, reason: str) -> Dict[str, Any]:
    return {"mode": mode, "would_block": None, "blocking": [], "ignored": [],
            "could_not_run": True, "reason": reason,
            "exit_code": EXIT_COULD_NOT_RUN if mode == "enforce" else EXIT_OK}


def _install(requirements: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # nosec B603 -- fixed argv, shell=False
        [sys.executable, "-m", "pip", "install", "--quiet", "-r", requirements],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )


def _run_pip_audit() -> subprocess.CompletedProcess:
    # pip-audit exits 1 when it finds vulnerabilities; the decision is ours, so
    # its exit code is not the verdict -- the JSON is.
    return subprocess.run(  # nosec B603 -- fixed argv, shell=False
        [sys.executable, "-m", "pip_audit", "--skip-editable", "-f", "json"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )


def _run(mode: str, requirements: Optional[str]) -> Tuple[Dict[str, Any], str]:
    """The decision and the stderr worth showing; every failure to run is a
    could-not-run, never an exception."""
    if IMPORT_ERROR:
        return _could_not_run(mode, f"import failed: {IMPORT_ERROR}"), ""
    try:
        config = load_ignores()
        _valid_ignores(config)
    except (OSError, ConfigError, yaml.YAMLError) as exc:
        return _could_not_run(mode, f"invalid {IGNORE_FILE.name}: {exc}"), ""
    try:
        if requirements:
            installed = _install(requirements)
            if installed.returncode != 0:
                reason = f"pip install -r {requirements} failed (exit {installed.returncode})"
                return _could_not_run(mode, reason), installed.stderr
        proc = _run_pip_audit()
    except (OSError, subprocess.SubprocessError) as exc:
        return _could_not_run(mode, f"could not start pip: {type(exc).__name__}: {exc}"), ""
    return decide(proc.stdout, config, mode), proc.stderr


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--mode", default=None, help=f"report|enforce (default: ${MODE_ENV} or report)")
    parser.add_argument("--out", default=None, help="write the decision as JSON here")
    parser.add_argument("--requirements", default=None,
                        help="pip install -r this first; a failed install could not run")
    args = parser.parse_args(argv)
    mode = (args.mode or os.environ.get(MODE_ENV) or "report").strip().lower()
    if mode not in MODES:
        print(f"::error::{MODE_ENV} must be one of {MODES}, got {mode!r}")
        return EXIT_COULD_NOT_RUN
    decision, stderr = _run(mode, args.requirements)
    if decision["could_not_run"]:
        level = "error" if mode == "enforce" else "warning"
        suffix = "" if mode == "enforce" else " (report-only: red once armed)"
        print(f"::{level} title=dependency audit could not run::{decision['reason']}{suffix}")
        sys.stderr.write(stderr[-4000:])
    else:
        level = "error" if mode == "enforce" else "warning"
        prefix = "blocked" if mode == "enforce" else "would have blocked (report-only)"
        for b in decision["blocking"]:
            lapsed = f" (ignore expired {b['expired_ignore']})" if b.get("expired_ignore") else ""
            print(f"::{level} title=pip-audit: {prefix}::{b['package']} {b['version']} "
                  f"{b['id']}{lapsed}; fix: {', '.join(b['fix_versions']) or 'none'}")
        print(f"dependency audit: mode={mode} packages={decision['packages']} "
              f"blocking={len(decision['blocking'])} ignored={len(decision['ignored'])}")
    if args.out:
        Path(args.out).write_text(json.dumps(decision, indent=2), encoding="utf-8")
    return decision["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
