#!/usr/bin/env python3
# CUI // SP-CTI
"""Governed per-check guard overrides (item 5 / T1-06 parts 2-3).

A per-check off switch (``ICDEV_<CHECK>_GUARD=0``, see ``CHECK_KILL_SWITCHES`` in
``.claude/hooks/pre_tool_use.py``) is honoured ONLY with a written reason
(``ICDEV_GUARD_OVERRIDE_REASON``) and an unexpired expiry date
(``ICDEV_GUARD_OVERRIDE_EXPIRES``, YYYY-MM-DD, UTC, at most 30 days ahead). Every use is logged -- honoured
or refused -- to stderr and ``.tmp/pretooluse_guard_overrides.jsonl``. A bare ``=0``,
or a missing, malformed or past expiry, is refused and the check runs. There is no
global off switch any more (``ICDEV_PRETOOLUSE_ENFORCE`` was removed).

No check logic lives here: the PreToolUse hook, ``shared_checks``, the other-harness
bridge (``harness_guard``) and the OS write sandbox all ask this one function.
Stdlib only, like ``shared_checks``: it ships beside the packaged hooks into projects
that have no ``tools/`` tree. Callers pass the root the log is written under; without
one it is the current directory.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

GUARD_OVERRIDE_REASON_ENV = "ICDEV_GUARD_OVERRIDE_REASON"
GUARD_OVERRIDE_EXPIRES_ENV = "ICDEV_GUARD_OVERRIDE_EXPIRES"
GUARD_OVERRIDE_LOG = Path(".tmp") / "pretooluse_guard_overrides.jsonl"
_OFF_VALUES = ("0", "false", "no", "off")
#: Review round 16: the farthest an override's expiry may be set.
MAX_OVERRIDE_DAYS = 30
#: (switch, honoured) already reported by this process -- a hook run is one tool
#: call, so this is "logged once per use", not once per check that reads it.
_REPORTED: set = set()


def guard_override_active(name: str, root: Optional[Path] = None) -> bool:
    """True when check switch ``name`` is off AND the override is justified:
    a reason, and an expiry date that has not passed (UTC). Logged either way."""
    if os.environ.get(name, "").strip().lower() not in _OFF_VALUES:
        return False
    reason = os.environ.get(GUARD_OVERRIDE_REASON_ENV, "").strip()
    expires = os.environ.get(GUARD_OVERRIDE_EXPIRES_ENV, "").strip()
    refused = ""
    if not reason:
        refused = f"{GUARD_OVERRIDE_REASON_ENV} is not set"
    elif not expires:
        refused = f"{GUARD_OVERRIDE_EXPIRES_ENV} is not set"
    else:
        try:
            until = date.fromisoformat(expires)
            today = datetime.now(timezone.utc).date()
            if until < today:
                refused = f"the override expired on {expires}"
            elif (until - today).days > MAX_OVERRIDE_DAYS:
                # review round 16: an override is temporary by construction --
                # "2099-12-31" made the expiry a formality
                refused = (f"the expiry {expires} is more than {MAX_OVERRIDE_DAYS} days ahead; "
                           f"set one at most {MAX_OVERRIDE_DAYS} days out and renew it if still needed")
        except ValueError:
            refused = f"{GUARD_OVERRIDE_EXPIRES_ENV}={expires!r} is not YYYY-MM-DD"
    _report(name, reason, expires, refused, root)
    return not refused


def _report(name, reason, expires, refused, root) -> None:
    key = (name, not refused)
    if key in _REPORTED:
        return
    _REPORTED.add(key)
    if refused:
        print(f"GUARD OVERRIDE REFUSED: {name}=0 ignored ({refused}); the check stays on",
              file=sys.stderr)
    else:
        print(f"GUARD OVERRIDE: {name}=0 until {expires} -- {reason}", file=sys.stderr)
    record = {"switch": name, "honoured": not refused, "reason": reason, "expires": expires,
              "refused_because": refused, "pid": os.getpid(),
              "at": datetime.now(timezone.utc).isoformat()}
    try:
        path = Path(root or Path.cwd()) / GUARD_OVERRIDE_LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError as exc:
        print(f"GUARD OVERRIDE: could not append to {GUARD_OVERRIDE_LOG}: {exc}", file=sys.stderr)
