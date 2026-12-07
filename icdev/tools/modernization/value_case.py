# CUI // SP-CTI
"""Export AI-Ify opportunities and Process-Ify automations as ``icdev.value_case/1``, for ICDEV[TBM] to price.

ICDEV[IT] finds the opportunity, ICDEV[TBM] measures the money. TBM's ``python -m icdev_tbm value-case case.json``
turns a case into an ``icdev_tbm.value_estimate/1``; that estimate comes back through
``tools/modernization/tbm_value.py`` and is shown next to the opportunity's score. Nothing is imported from TBM:
the contract is the JSON schema vendored at ``context/contracts/icdev.value_case.v1.schema.json``.

One case per item:

  ai_ify       one per AI-Ify opportunity (``aiify_opportunities``), case_id ``aiify-<scan_id>-<opportunity_id>``
  process_ify  one per Process-Ify chain (``wfc_process_chains``, the unit the Process-Ify ROI is computed for),
               case_id ``processify-<chain_id>``

Where each part comes from:

  benefit.hours_saved_per_month_by_role
              IT measures no hours saved for an opportunity or a chain, so the figures come from the value
              SIZING an analyst records for the case (``ICDEV_VALUE_SIZING`` or ``--sizing``: a JSON file
              ``{"cases": {case_id: {...}}}``), and the sizing's ``source`` says where they came from (a time
              study, the Process-Ify ROI review, ...). A case with no sized hours is NOT exported -- an empty
              map would be priced as a benefit of $0.
  run_cost    ai_ify: ``tokens_per_month`` from the sizing, under the model the opportunity records
              (``aiify_opportunities.il_recommended_model``, which AI-Ify reads from ``args/aiify_config.yaml``
              ``paradigm_models``). No model id lives here; an opportunity with no recorded model, or a sizing
              with no token volume, is not exported (its run cost would read as $0). ``other_monthly_usd`` from
              the sizing when given.
              process_ify: the sizing must state the run cost (``other_monthly_usd`` and/or ``tokens_per_month``
              with ``model``); a chain whose run cost nobody stated is not exported.
  one_time    ai_ify: the AI-Ify pattern catalogue's effort (midpoint of ``effort_days_min``/``max``) x 8 hours,
              role ``engineer`` -- the same midpoint ``roadmap_generator`` plans with; a pattern the catalogue does
              not size needs ``one_time_hours_by_role`` in the sizing. The sizing overrides the catalogue.
              process_ify: ``one_time_hours_by_role`` from the sizing; else not exported.
  go_live_month
              the sizing's, else (ai_ify) the catalogue effort in working days / 21 rounded up (at least 1).
  horizon_months
              the sizing's, else absent (TBM applies its default).

Amounts and hours are decimal STRINGS, never floats. Every case is validated against the vendored schema before
it is returned; a case that does not validate is never handed out.

CLI:
    python -m tools.modernization.value_case aiify --scan-id 7 [--sizing sizing.json] [--out-dir cases/]
    python -m tools.modernization.value_case processify --chain-id <id> [--sizing sizing.json] [--out-dir cases/]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from icdev.core.paths import repo_root

from tools.modernization.tbm_value import aiify_case_id, processify_case_id

_REPO_ROOT = repo_root(__file__)

VALUE_FORMAT = "icdev.value_case/1"
SCHEMA_NAME = "icdev.value_case.v1.schema.json"
SIZING_ENV = "ICDEV_VALUE_SIZING"
ENGINEER = "engineer"
HOURS_PER_DAY = 8
WORKDAYS_PER_MONTH = 21
_CATALOG_DIRS = ("context/aiify", "context/ai_augmentation", "data/context/aiify", "data/context/ai_augmentation",
                 "icdev/data/context/ai_augmentation")


class ValueCaseError(ValueError):
    """A built case does not validate against the vendored schema."""


def schema_path() -> Path:
    """The vendored schema: ``context/contracts`` in a checkout, ``data/context/contracts`` in the package."""
    for base in (_REPO_ROOT / "context" / "contracts", _REPO_ROOT / "data" / "context" / "contracts"):
        if (base / SCHEMA_NAME).exists():
            return base / SCHEMA_NAME
    raise ValueCaseError(f"vendored schema {SCHEMA_NAME} not found under context/contracts")


def load_schema() -> dict:
    return json.loads(schema_path().read_text(encoding="utf-8"))


def _floats(obj, path="$") -> list[str]:
    if isinstance(obj, float):
        return [path]
    if isinstance(obj, dict):
        return [p for k, v in obj.items() for p in _floats(v, f"{path}.{k}")]
    if isinstance(obj, list):
        return [p for i, v in enumerate(obj) for p in _floats(v, f"{path}[{i}]")]
    return []


def validate_case(case: dict) -> list[str]:
    """Every reason ``case`` is not a valid ``icdev.value_case/1``; empty when it is."""
    import jsonschema

    errors = [f"{'/'.join(str(p) for p in e.absolute_path) or '$'}: {e.message}"
              for e in jsonschema.Draft202012Validator(load_schema()).iter_errors(case)]
    errors += [f"{p}: a float (decimals are strings)" for p in _floats(case)]
    return errors


# ── inputs ────────────────────────────────────────────────────────────────────


def _dec(v) -> str | None:
    """A non-negative decimal string, or None when ``v`` is absent or not a number."""
    if v is None or isinstance(v, (bool, float)):
        return None
    try:
        d = Decimal(str(v).strip())
    except (InvalidOperation, ValueError):
        return None
    return str(d) if d.is_finite() and d >= 0 else None


def _hours(m) -> dict[str, str]:
    out = {}
    for role, h in (m or {}).items() if isinstance(m, dict) else ():
        d = _dec(h)
        if d is not None and str(role).strip():
            out[str(role).strip()] = d
    return out


def load_sizing(source=None) -> dict:
    """``{case_id: sizing}`` from a dict, a JSON file, or ``ICDEV_VALUE_SIZING``; ``{}`` when none is configured."""
    if isinstance(source, dict):
        doc = source
    else:
        source = source or os.environ.get(SIZING_ENV, "").strip() or None
        if source is None:
            return {}
        doc = json.loads(Path(source).read_text(encoding="utf-8"))
    cases = doc.get("cases") if isinstance(doc, dict) else None
    return {str(k): v for k, v in (cases or {}).items() if isinstance(v, dict)}


def load_catalog() -> dict[str, dict]:
    """AI-Ify pattern catalogue: pattern id -> entry (``{}`` when no catalogue is found)."""
    for d in _CATALOG_DIRS:
        p = _REPO_ROOT / d / "pattern_catalog.json"
        if p.exists():
            try:
                return {e["id"]: e for e in json.loads(p.read_text(encoding="utf-8")).get("patterns", [])}
            except (ValueError, KeyError, TypeError):
                return {}
    return {}


def _catalog_effort_days(entry: dict | None) -> int | None:
    if not entry or entry.get("effort_days_min") is None:
        return None
    lo = int(entry["effort_days_min"])
    hi = int(entry.get("effort_days_max", lo))
    days = (lo + hi) // 2
    return days if days > 0 else None


# ── building ──────────────────────────────────────────────────────────────────


def _finish(case: dict) -> dict:
    errors = validate_case(case)
    if errors:
        raise ValueCaseError(f"{case.get('case_id')}: does not validate: {errors}")
    return case


def _run_cost(sizing: dict, model: str | None) -> tuple[dict | None, str | None]:
    """``(run_cost, None)`` or ``(None, why)``. Tokens are only ever filed under a model IT recorded."""
    tokens = _dec(sizing.get("tokens_per_month"))
    other = _dec(sizing.get("other_monthly_usd"))
    run: dict = {}
    if tokens is not None:
        if not model:
            return None, "token volume given but no model is recorded for this case"
        run["tokens_per_month"] = {model: tokens}
    if other is not None:
        run["other_monthly_usd"] = other
    if not run:
        return None, "run cost unmeasured: the sizing states neither tokens_per_month nor other_monthly_usd"
    return run, None


def _benefit(sizing: dict) -> tuple[dict | None, str | None]:
    hours = _hours(sizing.get("hours_saved_per_month_by_role"))
    if not hours:
        return None, "hours saved unmeasured: no hours_saved_per_month_by_role in the value sizing"
    if not str(sizing.get("source") or "").strip():
        return None, "the value sizing does not say where its hours saved came from (source)"
    ben = {"hours_saved_per_month_by_role": hours, "source": str(sizing["source"])}
    other = _dec(sizing.get("benefit_other_monthly_usd"))
    if other is not None:
        ben["other_monthly_usd"] = other
    return ben, None


def _int_in(v, lo=1, hi=120) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None


def aiify_case(opportunity: dict, scan_id, sizing: dict | None, catalog: dict | None = None) -> tuple[dict | None, dict]:
    """``(case, note)``: the value case for one AI-Ify opportunity, or None and the reason it cannot be priced."""
    case_id = aiify_case_id(scan_id, opportunity.get("opportunity_id"))
    sizing = sizing or {}
    note = {"case_id": case_id, "kind": "ai_ify"}
    missing = []
    benefit, why = _benefit(sizing)
    if why:
        missing.append(why)
    model = str(opportunity.get("il_recommended_model") or "").strip() or None
    if _dec(sizing.get("tokens_per_month")) is None:
        missing.append("run cost unmeasured: no tokens_per_month in the value sizing")
        run = None
    elif model is None:
        missing.append("run cost unmeasured: the opportunity records no recommended model")
        run = None
    else:
        run, why = _run_cost(sizing, model)
        if why:
            missing.append(why)
    pattern = opportunity.get("pattern_type")
    days = _catalog_effort_days((catalog if catalog is not None else load_catalog()).get(pattern))
    sized_once = _hours(sizing.get("one_time_hours_by_role"))
    if sized_once:
        one_time = {"labor_hours_by_role": sized_once, "source": str(sizing.get("one_time_source")
                                                                    or sizing.get("source") or "value sizing")}
    elif days is not None:
        one_time = {"labor_hours_by_role": {ENGINEER: str(days * HOURS_PER_DAY)},
                    "source": f"AI-Ify pattern catalogue effort for {pattern} (midpoint, {days} days x "
                              f"{HOURS_PER_DAY} h)"}
    else:
        one_time = None
        missing.append(f"one-time effort unmeasured: the pattern catalogue does not size {pattern!r} and the "
                       "value sizing has no one_time_hours_by_role")
    go_live = _int_in(sizing.get("go_live_month"))
    if go_live is None and days is not None:
        go_live = max(1, math.ceil(days / WORKDAYS_PER_MONTH))
    if go_live is None:
        missing.append("go-live month unknown")
    if missing:
        return None, {**note, "status": "not_exported", "missing": missing}
    if sized_once:
        one_time_other = _dec(sizing.get("one_time_other_usd"))
        if one_time_other is not None:
            one_time["other_usd"] = one_time_other
    case = {"format": VALUE_FORMAT, "case_id": case_id, "kind": "ai_ify",
            "title": f"AI-Ify {pattern} -> {opportunity.get('ai_paradigm')} in "
                     f"{opportunity.get('module_path')}:{opportunity.get('function_name')}",
            "source": f"ICDEV[IT] AI-Ify scan {scan_id}, opportunity {opportunity.get('opportunity_id')}",
            "benefit": benefit, "run_cost": run, "one_time": one_time, "go_live_month": go_live}
    if _int_in(sizing.get("horizon_months")) is not None:
        case["horizon_months"] = sizing["horizon_months"]
    return _finish(case), {**note, "status": "exported"}


def processify_case(chain: dict, sizing: dict | None) -> tuple[dict | None, dict]:
    """``(case, note)``: the value case for one Process-Ify chain, or None and the reason it cannot be priced."""
    case_id = processify_case_id(chain.get("id"))
    sizing = sizing or {}
    note = {"case_id": case_id, "kind": "process_ify"}
    missing = []
    benefit, why = _benefit(sizing)
    if why:
        missing.append(why)
    model = str(sizing.get("model") or "").strip() or None
    run, why = _run_cost(sizing, model)
    if why:
        missing.append(why)
    once = _hours(sizing.get("one_time_hours_by_role"))
    if not once:
        missing.append("one-time effort unmeasured: no one_time_hours_by_role in the value sizing")
    go_live = _int_in(sizing.get("go_live_month"))
    if go_live is None:
        missing.append("go-live month unknown: no go_live_month in the value sizing")
    if missing:
        return None, {**note, "status": "not_exported", "missing": missing}
    one_time = {"labor_hours_by_role": once,
                "source": str(sizing.get("one_time_source") or sizing.get("source"))}
    if _dec(sizing.get("one_time_other_usd")) is not None:
        one_time["other_usd"] = _dec(sizing.get("one_time_other_usd"))
    case = {"format": VALUE_FORMAT, "case_id": case_id, "kind": "process_ify",
            "title": f"Process-Ify {chain.get('name') or chain.get('id')}",
            "source": f"ICDEV[IT] Process-Ify chain {chain.get('id')}",
            "benefit": benefit, "run_cost": run, "one_time": one_time, "go_live_month": go_live}
    if _int_in(sizing.get("horizon_months")) is not None:
        case["horizon_months"] = sizing["horizon_months"]
    return _finish(case), {**note, "status": "exported"}


# ── reading what IT knows ─────────────────────────────────────────────────────


def _rows(cur) -> list[dict]:
    return [dict(r) if hasattr(r, "keys") else {} for r in cur.fetchall()]


def export_aiify(scan_id, sizing=None, conn=None) -> dict:
    """``{"cases": [...], "notes": [...]}`` for every opportunity of an AI-Ify scan."""
    own = conn is None
    if own:
        from tools.aiify.db.init_db import get_connection
        conn = get_connection()
    try:
        opps = _rows(conn.execute("SELECT * FROM aiify_opportunities WHERE scan_id = %s ORDER BY opportunity_id",
                                  (int(scan_id),)))
    finally:
        if own:
            conn.close()
    sz, catalog = load_sizing(sizing), load_catalog()
    cases, notes = [], []
    for o in opps:
        case, note = aiify_case(o, scan_id, sz.get(aiify_case_id(scan_id, o.get("opportunity_id"))), catalog)
        notes.append(note)
        if case:
            cases.append(case)
    return {"cases": cases, "notes": notes}


def export_processify(chain_id: str, sizing=None, conn=None) -> dict:
    """``{"cases": [...], "notes": [...]}`` for one Process-Ify chain."""
    own = conn is None
    if own:
        from tools.db.storage import get_canvas_connection
        conn = get_canvas_connection("ICDEV_WFC_ENABLED")
    try:
        from tools.db.storage import sql_placeholder
        ph = sql_placeholder(conn)
        rows = _rows(conn.execute(f"SELECT * FROM wfc_process_chains WHERE id = {ph}", (chain_id,)))  # nosec B608 - the placeholder comes from sql_placeholder(); chain_id is bound
    finally:
        if own:
            conn.close()
    if not rows:
        raise ValueError(f"Chain {chain_id} not found")
    case, note = processify_case(rows[0], load_sizing(sizing).get(processify_case_id(chain_id)))
    return {"cases": [case] if case else [], "notes": [note]}


def write_cases(cases: list[dict], out_dir) -> list[str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for c in cases:
        p = out / f"{c['case_id']}.json"
        p.write_text(json.dumps(c, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        paths.append(str(p))
    return paths


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Export icdev.value_case/1 files for ICDEV[TBM] to price")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("aiify", help="one case per opportunity of an AI-Ify scan")
    a1.add_argument("--scan-id", required=True, type=int)
    a2 = sub.add_parser("processify", help="one case for a Process-Ify chain")
    a2.add_argument("--chain-id", required=True)
    for p in (a1, a2):
        p.add_argument("--sizing", help=f"value sizing JSON (default ${SIZING_ENV})")
        p.add_argument("--out-dir", help="write each case to <out-dir>/<case_id>.json")
        p.add_argument("--json", action="store_true", help="JSON out (the default; kept for CLI parity)")
    a = ap.parse_args(argv)
    try:
        res = export_aiify(a.scan_id, a.sizing) if a.cmd == "aiify" else export_processify(a.chain_id, a.sizing)
    except (ValueError, OSError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}))
        return 1
    if a.out_dir:
        res["written"] = write_cases(res["cases"], a.out_dir)
    print(json.dumps({"status": "ok", **res}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
