# CUI // SP-CTI
"""TTX Engine — scenario YAML loader and validator."""

from __future__ import annotations
from tools.logging.icdev_logger import get_logger

import json
import re
from pathlib import Path
from typing import Any

import yaml

log = get_logger(__name__)

_SCENARIOS_DIR = Path(__file__).resolve().parent.parent.parent / "scenarios"

SLUG_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
# Ids and slugs that templates place inside HTML attributes and JS handlers.
_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
_MAX_AUTHORED_CHARS = 200_000


def _resolve(pack_dir: Path, rel_path: str) -> Path:
    return (pack_dir / rel_path).resolve()


def load_scenario(slug: str) -> dict[str, Any]:
    """Load and fully resolve a scenario by slug.

    A file pack wins; otherwise the builder-authored row in ``ttx_scenarios``
    is used, so a database row can never shadow a pack.

    Returns the parsed scenario dict with all inject/persona/rubric
    sub-files merged inline under their respective keys.
    Raises FileNotFoundError or ValueError on problems.
    """
    if not SLUG_RE.fullmatch(str(slug)):
        raise FileNotFoundError(f"Invalid scenario slug: {slug!r}")
    pack_dir = _SCENARIOS_DIR / slug
    master = pack_dir / "scenario.yaml"
    if not master.exists():
        text = _authored_yaml().get(slug)
        if text is None:
            raise FileNotFoundError(f"Scenario pack not found: {pack_dir}")
        return parse_authored_scenario(text, slug)

    with master.open(encoding="utf-8") as fh:
        scenario: dict = yaml.safe_load(fh)

    scenario.setdefault("slug", slug)

    # Resolve inject body files inline
    for inject in scenario.get("injects", []):
        if "body_path" in inject:
            bp = _resolve(pack_dir, inject["body_path"])
            if bp.exists():
                with bp.open(encoding="utf-8") as fh:
                    sub = yaml.safe_load(fh) or {}
                inject.update({k: v for k, v in sub.items() if k not in inject})
            inject.pop("body_path", None)

        # Resolve rubric inline
        scoring = inject.get("scoring", {})
        if isinstance(scoring.get("rubric"), str):
            rp = _resolve(pack_dir, scoring["rubric"])
            if rp.exists():
                with rp.open(encoding="utf-8") as fh:
                    scoring["rubric"] = yaml.safe_load(fh)

        # Normalize legacy dict-of-dicts rubric dimensions to the canonical
        # dimensions-LIST format ([{id, weight, prompt, ...}]) so ai_scorer can
        # consume every pack uniformly. This is the SINGLE conversion point —
        # ai_scorer.judge_response only validates shape, it does not convert.
        if isinstance(scoring.get("rubric"), dict):
            normalize_rubric_dimensions(scoring["rubric"])

    # Resolve persona templates inline
    for role in scenario.get("roles", []):
        if "persona_template" in role:
            pp = _resolve(pack_dir, role["persona_template"])
            if pp.exists():
                with pp.open(encoding="utf-8") as fh:
                    role["persona_data"] = yaml.safe_load(fh) or {}
            role.pop("persona_template", None)

    _validate(scenario)
    return scenario


def normalize_rubric_dimensions(rubric: dict) -> dict:
    """Convert a legacy dict-of-dicts rubric to the canonical dimensions-LIST
    format, in place.

    Legacy shape (forge_ascent / hunt_the_fleet / meridian era)::

        dimensions:
          bug_identification: {weight: 0.25, prompt: "..."}
          fix_correctness:    {weight: 0.40, prompt: "..."}

    Canonical shape consumed by ``tools/ttx/ai_scorer``::

        dimensions:
          - {id: bug_identification, weight: 0.25, prompt: "..."}
          - {id: fix_correctness,    weight: 0.40, prompt: "..."}

    The mapping key becomes the dimension ``id`` and every other key (weight,
    prompt, max_pts, ...) is preserved verbatim. No-op when ``dimensions`` is
    already a list or is absent, so it is safe to call unconditionally.
    """
    if not isinstance(rubric, dict):
        return rubric
    dims = rubric.get("dimensions")
    if isinstance(dims, dict):
        rubric["dimensions"] = [
            {**(spec if isinstance(spec, dict) else {"value": spec}), "id": dim_id}
            for dim_id, spec in dims.items()
        ]
    return rubric


def list_scenario_slugs() -> list[str]:
    """Return slugs for all available scenario packs on disk."""
    if not _SCENARIOS_DIR.exists():
        return []
    return sorted(
        d.name for d in _SCENARIOS_DIR.iterdir()
        if d.is_dir() and (d / "scenario.yaml").exists()
    )


def list_runnable_slugs() -> list[str]:
    """File packs, then the builder-authored scenarios a session can load."""
    slugs = list_scenario_slugs()
    for slug, text in sorted(_authored_yaml().items()):
        if slug in slugs or not SLUG_RE.fullmatch(slug):
            continue
        try:
            parse_authored_scenario(text, slug)
        except ValueError as exc:
            log.warning("Authored scenario %s is not runnable: %s", slug, exc)
            continue
        slugs.append(slug)
    return slugs


def _authored_yaml() -> dict[str, str]:
    """``{slug: yaml_content}`` for the active rows the caller may see."""
    from tools.db.storage import get_connection

    try:
        rows = get_connection().execute(
            "SELECT slug, yaml_content FROM ttx_scenarios WHERE is_active = 1"
        ).fetchall()
    except Exception as exc:  # no table or no database: file packs still work
        log.warning("Authored scenarios unavailable: %s", exc)
        return {}
    return {r["slug"]: r["yaml_content"] for r in rows}


def parse_authored_scenario(yaml_content: str, slug: str) -> dict[str, Any]:
    """Parse and validate user-authored scenario YAML. Raises ``ValueError``.

    Authored scenarios are self-contained: the file references a pack may use
    (``body_path``, ``persona_template``, a rubric path) are refused.
    """
    if not isinstance(yaml_content, str) or len(yaml_content) > _MAX_AUTHORED_CHARS:
        raise ValueError(f"YAML must be text of at most {_MAX_AUTHORED_CHARS} characters")
    try:
        data = yaml.safe_load(yaml_content)
    except (yaml.YAMLError, RecursionError, ValueError) as exc:
        raise ValueError(f"Invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("Scenario YAML must be a mapping with name, session_mode, roles and injects")
    try:
        json.dumps(data, allow_nan=False)  # a session stores it as JSON
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError(f"Scenario holds a value a session cannot store: {exc}") from exc

    _require_text(data, "name", "Scenario")
    if data.get("session_mode") not in ("live", "async"):
        raise ValueError("session_mode must be 'live' or 'async'")
    for key in ("duration_minutes", "max_teams"):
        if key in data and not (type(data[key]) is int and data[key] > 0):
            raise ValueError(f"{key} must be a positive whole number")
    if not isinstance(data.get("description", ""), str):
        raise ValueError("description must be text")

    for role in _require_entries(data, "roles", "role"):
        _require_text(role, "label", f"Role {role['id']}")
        if "persona_template" in role:
            raise ValueError("persona_template is only supported in file packs")

    for inject in _require_entries(data, "injects", "inject"):
        where = f"Inject {inject['id']}"
        _require_text(inject, "title", where)
        if "body_path" in inject:
            raise ValueError("body_path is only supported in file packs; use body_md")
        if not isinstance(inject.get("body_md", ""), str):
            raise ValueError(f"{where}: body_md must be text")
        tools = inject.get("ai_tools_allowed", [])
        if not isinstance(tools, list) or not all(_is_token(t) for t in tools):
            raise ValueError(f"{where}: ai_tools_allowed must be a list of tool slugs")
        if "inject_type" in inject and not _is_token(inject["inject_type"]):
            raise ValueError(f"{where}: inject_type is not a valid identifier")
        for key in ("at_minute", "sequence"):
            value = inject.get(key)
            if value is not None and not (type(value) is int and value >= 0):
                raise ValueError(f"{where}: {key} must be a whole number")
        scoring = inject.get("scoring", {})
        if not isinstance(scoring, dict):
            raise ValueError(f"{where}: scoring must be a mapping")
        for key in ("base_pts", "receipt_bonus_per_call", "max_receipt_bonus"):
            if key in scoring and not isinstance(scoring[key], (int, float)):
                raise ValueError(f"{where}: scoring.{key} must be a number")
        if not isinstance(scoring.get("rubric", {}), dict):
            raise ValueError(f"{where}: scoring.rubric must be a mapping")
        normalize_rubric_dimensions(scoring.get("rubric", {}))

    data["slug"] = slug
    return data


def _is_token(value: Any) -> bool:
    return isinstance(value, str) and bool(_TOKEN_RE.fullmatch(value))


def _require_text(entry: dict, key: str, where: str) -> None:
    if not isinstance(entry.get(key), str) or not entry[key].strip():
        raise ValueError(f"{where}: missing required field '{key}'")


def _require_entries(data: dict, key: str, noun: str) -> list[dict]:
    entries = data.get(key)
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"Scenario needs at least one {noun} ('{key}')")
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict) or not _is_token(entry.get("id")):
            raise ValueError(f"Every {noun} needs an 'id' of letters, digits, '.', '_' or '-'")
        if entry["id"] in seen:
            raise ValueError(f"Duplicate {noun} id: {entry['id']}")
        seen.add(entry["id"])
    return entries


def _validate(scenario: dict) -> None:
    required = ("name", "session_mode", "injects")
    for field in required:
        if field not in scenario:
            raise ValueError(f"Scenario missing required field: {field}")
    mode = scenario["session_mode"]
    if mode not in ("live", "async"):
        raise ValueError(f"session_mode must be 'live' or 'async', got: {mode!r}")
    for i, inj in enumerate(scenario["injects"]):
        if "id" not in inj or "title" not in inj:
            raise ValueError(f"Inject [{i}] missing 'id' or 'title'")
