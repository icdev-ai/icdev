# CUI // SP-CTI
"""ICDEV[TBM] value estimates -> next to the AI-Ify / Process-Ify score.

ICDEV[TBM] prices the ``icdev.value_case/1`` this repo exports (``modernization/value_case.py``) and returns an
``icdev_tbm.value_estimate/1``. The operator drops those files in a directory named by
``ICDEV_TBM_VALUE_ESTIMATES``; they are read as DATA (nothing is imported from TBM), the way
``ICDEV_TBM_MIGRATION_ESTIMATES`` feeds the 7R cost criteria (``tbm_estimate.py``).

Accepted only when ALL hold, else REFUSED (named, never used):
  * ``format`` is ``icdev_tbm.value_estimate/1`` and ``case_id`` is set;
  * ``citation.classification`` is not a restricted label (cui, cui_sp, secret, contract_pricing);
  * every money figure used is an integer (micros, 1 USD = 1_000_000) or null -- never a float.

``value_for(case_id)`` is what the opportunity shows: ``measured`` with net savings, NPV and payback when the
estimate priced everything; otherwise ``unmeasured`` with the reason (no estimate, or the estimate's own
``unknown`` list) and every money figure None -- never $0.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ENV = "ICDEV_TBM_VALUE_ESTIMATES"
ESTIMATE_FORMAT = "icdev_tbm.value_estimate/1"
RESTRICTED_LABELS = frozenset({"cui", "cui_sp", "secret", "contract_pricing"})
UNMEASURED = "unmeasured"
MEASURED = "measured"


class ValueEstimateRefused(ValueError):
    """An estimate this repo must not use (wrong format, restricted label, float money)."""


def _is_micros(v) -> bool:
    return v is None or (isinstance(v, int) and not isinstance(v, bool))


def check(est: dict) -> dict:
    """Return ``est`` when it may be used here, else raise ``ValueEstimateRefused`` saying why."""
    if not isinstance(est, dict):
        raise ValueEstimateRefused("not a JSON object")
    if est.get("format") != ESTIMATE_FORMAT:
        raise ValueEstimateRefused(f"format must be {ESTIMATE_FORMAT!r}, got {est.get('format')!r}")
    if not est.get("case_id"):
        raise ValueEstimateRefused("case_id is required")
    label = str((est.get("citation") or {}).get("classification") or "").lower()
    if label in RESTRICTED_LABELS:
        raise ValueEstimateRefused(f"classification {label!r} must not leave ICDEV[TBM]")
    figures = [est.get(k) for k in ("net_savings_micros", "npv_micros")]
    figures += [(est.get(k) or {}).get("monthly_micros") for k in ("benefit", "run_cost")]
    figures.append((est.get("one_time") or {}).get("micros"))
    if not all(_is_micros(v) for v in figures) or not (est.get("payback_month") is None
                                                       or _is_micros(est.get("payback_month"))):
        raise ValueEstimateRefused("money must be integer micros, never a float")
    return est


def load_estimates(source=None) -> dict:
    """``{"estimates": {case_id: estimate}, "files", "refused", "superseded", "status"}``.

    ``source``: a directory, a single file, a list of parsed estimates, or None to read ``ICDEV_TBM_VALUE_
    ESTIMATES``. With several usable estimates for one case the newest file (mtime, then name) wins."""
    if source is None:
        source = os.environ.get(ENV, "").strip() or None
        if source is None:
            return {"status": "not_configured", "estimates": {}, "files": {}, "refused": [], "superseded": []}
    docs: list[tuple[tuple, str, object]] = []
    refused: list[dict] = []
    if isinstance(source, list):
        docs = [((0, str(i)), f"<given:{i}>", d) for i, d in enumerate(source)]
    else:
        path = Path(source)
        files = sorted(path.glob("*.json")) if path.is_dir() else [path] if path.exists() else []
        for f in files:
            try:
                docs.append(((f.stat().st_mtime, f.name), f.name, json.loads(f.read_text(encoding="utf-8"))))
            except (OSError, ValueError) as exc:
                refused.append({"file": f.name, "reason": f"unreadable: {exc}"})
    estimates, names, superseded = {}, {}, []
    for _key, name, doc in sorted(docs, key=lambda d: d[0]):
        try:
            est = check(doc)
        except ValueEstimateRefused as exc:
            refused.append({"file": name, "reason": str(exc)})
            continue
        if est["case_id"] in names:
            superseded.append({"file": names[est["case_id"]], "by": name})
        estimates[est["case_id"]], names[est["case_id"]] = est, name
    return {"status": "ok", "estimates": estimates, "files": names, "refused": refused, "superseded": superseded}


def value_for(case_id: str, loaded: dict | None = None) -> dict:
    """The money to show beside an opportunity: ``measured`` figures, or ``unmeasured`` and why (never $0)."""
    loaded = loaded if loaded is not None else load_estimates()
    est = loaded["estimates"].get(case_id)
    blank = {"case_id": case_id, "net_savings_micros": None, "npv_micros": None, "payback_month": None}
    if est is None:
        reason = ("ICDEV_TBM_VALUE_ESTIMATES is not configured" if loaded.get("status") == "not_configured"
                  else "no ICDEV[TBM] value estimate for this case")
        return {**blank, "status": UNMEASURED, "reason": reason, "estimate": None}
    ref = {"file": loaded["files"].get(case_id), "case_sha256": est.get("case_sha256"),
           "horizon_months": est.get("horizon_months"),
           "classification": (est.get("citation") or {}).get("classification"),
           "rates_source": (est.get("citation") or {}).get("rates_source")}
    if est.get("unknown") or est.get("net_savings_micros") is None:
        return {**blank, "status": UNMEASURED, "estimate": ref,
                "reason": f"ICDEV[TBM] could not price: {est.get('unknown') or ['net_savings']}"}
    return {**blank, "status": MEASURED, "estimate": ref, "reason": None,
            "net_savings_micros": est["net_savings_micros"], "npv_micros": est.get("npv_micros"),
            "payback_month": est.get("payback_month")}


def aiify_case_id(scan_id, opportunity_id) -> str:
    return f"aiify-{scan_id}-{opportunity_id}"


def processify_case_id(chain_id) -> str:
    return f"processify-{chain_id}"


def annotate_opportunities(opps: list[dict], scan_id, loaded: dict | None = None) -> list[dict]:
    """Each AI-Ify opportunity dict gains ``tbm_value`` (``value_for`` its case); returns the same list."""
    loaded = loaded if loaded is not None else load_estimates()
    for o in opps:
        o["tbm_value"] = value_for(aiify_case_id(scan_id, o.get("opportunity_id")), loaded)
    return opps
