# CUI // SP-CTI
"""Which ICDEV services run: the profile declared in args/services.yaml (svc-core-01).

One answer for every reader -- the supervisor (which children to start and
restart), supervisor_status (what counts as DOWN) and ``icdev service`` (which
unsupervised services to start) -- so the three cannot drift apart.

``ICDEV_SERVICE_PROFILE`` picks the profile; unset means ``default_profile``.
An unknown profile name is an ERROR, never a silent fallback: starting the
autonomous runners on a host that asked for ``production`` is the failure this
file exists to prevent.

``KANBAN_SCHEDULER_ENABLED=false`` (also 0/no/off) switches off the autonomous
task dispatcher alone, whatever the profile says.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

ENV = "ICDEV_SERVICE_PROFILE"
SCHEDULER_ENV = "KANBAN_SCHEDULER_ENABLED"
_FALSE = ("0", "false", "no", "off")
# The value this process was STARTED with. Several reflexes load .env with
# override=True, so a later read alone could lose an operator's "false".
_SCHEDULER_AT_START = os.environ.get(SCHEDULER_ENV, "")
SUPERVISED = ("dashboard", "genesis_daemon", "proposal_genesis", "kanban_scheduler",
              "pr_watcher")
UNSUPERVISED = ("portal", "poll_trigger")
_FALLBACK = {  # used only when args/services.yaml is absent (e.g. a stripped wheel)
    "default_profile": "full",
    "profiles": {"full": {"supervised": list(SUPERVISED), "unsupervised": list(UNSUPERVISED)}},
}


class ProfileError(ValueError):
    """args/services.yaml or ICDEV_SERVICE_PROFILE names something that does not exist."""


@dataclass(frozen=True)
class Profile:
    name: str
    supervised: Tuple[str, ...]
    unsupervised: Tuple[str, ...]


def kanban_scheduler_enabled() -> bool:
    """False when the process started with, or now carries, a false switch.

    Unset or empty means enabled. Every path that starts or runs the dispatcher
    asks this one function.
    """
    return not any(value.strip().lower() in _FALSE
                   for value in (_SCHEDULER_AT_START, os.environ.get(SCHEDULER_ENV, "")))


def _config_path() -> Optional[Path]:
    try:
        from icdev.core.paths import config_path

        return Path(config_path("args/services.yaml", anchor=__file__))
    except Exception:  # noqa: BLE001 -- no resolvable config: the built-in fallback applies
        return None


def load(path: Optional[Path] = None) -> dict:
    path = path or _config_path()
    if path is None or not Path(path).exists():
        return _FALLBACK
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data.get("profiles"), dict) or not data["profiles"]:
        raise ProfileError(f"{path}: no `profiles:` mapping")
    return data


def resolve(name: Optional[str] = None, config: Optional[dict] = None) -> Profile:
    """The active profile: *name*, else $ICDEV_SERVICE_PROFILE, else default_profile."""
    config = config or load()
    chosen = (name or os.environ.get(ENV, "").strip() or str(config.get("default_profile", ""))).strip()
    profiles = config["profiles"]
    if chosen not in profiles:
        raise ProfileError(f"service profile {chosen!r} is not declared in args/services.yaml "
                           f"(declared: {', '.join(sorted(profiles))})")
    entry = profiles[chosen] or {}
    sup = tuple(entry.get("supervised") or ())
    unsup = tuple(entry.get("unsupervised") or ())
    unknown = [s for s in sup if s not in SUPERVISED] + [s for s in unsup if s not in UNSUPERVISED]
    if unknown:
        raise ProfileError(f"profile {chosen!r} names unknown service(s): {', '.join(unknown)}")
    if not kanban_scheduler_enabled():
        sup = tuple(s for s in sup if s != "kanban_scheduler")
    return Profile(chosen, sup, unsup)
