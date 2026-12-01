# CUI // SP-CTI
"""ICDEV[TBM] migration estimates -> the 7R cost criteria (migration-money).

ICDEV[TBM] prices the ``icdev.migration_bom/1`` this repo exports (``migration_canvas/migration_bom.py``) and
returns an ``icdev_tbm.migration_estimate/1``. The operator drops those files in a directory named by
``ICDEV_TBM_MIGRATION_ESTIMATES``; they are read as DATA (nothing is imported from TBM), the way
``ICDEV_TBM_PRICE_CATALOG`` feeds the canvas's instance prices.

Accepted only when ALL hold, else REFUSED (named, never used):
  * ``format`` is ``icdev_tbm.migration_estimate/1``;
  * ``basis`` is ``public_list`` -- a negotiated (``effective``) estimate is contract pricing and must not be
    stored where it can leave this machine;
  * ``citation.classification`` is not a restricted label (cui, cui_sp, secret, contract_pricing);
  * every money figure used is an integer (micros, 1 USD = 1_000_000) or null -- never a float.

The criteria this fills, which ``seven_r_assessor`` otherwise leaves unmeasured (None):

  replatform.cost_optimization, repurchase.total_cost_of_ownership, retire.cost_savings
      from that strategy's option: ratio = net_savings_micros / the status-quo cost over the horizon
      (sum of ``cash_flow[].status_quo_micros``). ratio >= 0.20 and paid back -> 1.0; ratio > 0 and paid
      back -> 0.5; otherwise 0.0.
  retain.cost_justification
      keeping the estate is justified on cost when no migrating option saves money: from the estimate's
      OTHER options, any scoring 1.0 above -> 0.0; else any scoring 0.5 -> 0.5; else, when every other
      option is known (and none saves) -> 1.0.

An option whose figures are unknown (``unknown`` non-empty, or ``net_savings_micros`` / ``cash_flow`` null),
a strategy the estimate has no option for, an app with no estimate, a status-quo total of zero: the
criterion stays None -- UNMEASURED, never a default.

Money is compared in integers and Decimal; the resulting criterion is a score in [0, 1], not money.
"""
from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path

ENV = "ICDEV_TBM_MIGRATION_ESTIMATES"
ESTIMATE_FORMAT = "icdev_tbm.migration_estimate/1"
RESTRICTED_LABELS = frozenset({"cui", "cui_sp", "secret", "contract_pricing"})
GOOD_RATIO = Decimal("0.20")

#: strategy -> the catalog criterion the estimate measures for it
CRITERIA = {
    "replatform": "cost_optimization",
    "repurchase": "total_cost_of_ownership",
    "retire": "cost_savings",
    "retain": "cost_justification",
}


class EstimateRefused(ValueError):
    """An estimate this repo must not use (wrong format, not public list, restricted label, float money)."""


def _is_micros(v) -> bool:
    return v is None or (isinstance(v, int) and not isinstance(v, bool))


def check(est: dict) -> dict:
    """Return ``est`` when it may be used here, else raise ``EstimateRefused`` saying why."""
    if not isinstance(est, dict):
        raise EstimateRefused("not a JSON object")
    if est.get("format") != ESTIMATE_FORMAT:
        raise EstimateRefused(f"format must be {ESTIMATE_FORMAT!r}, got {est.get('format')!r}")
    if est.get("basis") != "public_list":
        raise EstimateRefused(f"basis must be 'public_list' (negotiated estimates are never stored here), "
                              f"got {est.get('basis')!r}")
    label = str((est.get("citation") or {}).get("classification") or "").lower()
    if label in RESTRICTED_LABELS:
        raise EstimateRefused(f"classification {label!r} must not leave ICDEV[TBM]")
    if not est.get("app_id") or not est.get("bom_sha256"):
        raise EstimateRefused("app_id and bom_sha256 are required")
    for opt in est.get("options") or []:
        figures = [opt.get("net_savings_micros"), opt.get("npv_micros")]
        figures += [m.get("status_quo_micros") for m in opt.get("cash_flow") or []]
        if not all(_is_micros(v) for v in figures):
            raise EstimateRefused(f"option {opt.get('strategy')!r}: money must be integer micros, never a float")
    return est


def load_estimates(source=None) -> dict:
    """``{"estimates": {app_id: estimate}, "refused": [{file, reason}], "files": {app_id: file}, "status"}``.

    ``source``: a directory, a single file, a list of parsed estimates, or None to read ``ICDEV_TBM_MIGRATION_
    ESTIMATES``. With several usable estimates for one app the newest file (mtime, then name) wins; the others
    are listed in ``superseded``."""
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
        files = sorted(path.glob("*.json")) if path.is_dir() else [path]
        for f in files:
            try:
                docs.append(((f.stat().st_mtime, f.name), f.name, json.loads(f.read_text(encoding="utf-8"))))
            except (OSError, ValueError) as exc:
                refused.append({"file": f.name, "reason": f"unreadable: {exc}"})
    estimates, names, superseded = {}, {}, []
    for _key, name, doc in sorted(docs, key=lambda d: d[0]):
        try:
            est = check(doc)
        except EstimateRefused as exc:
            refused.append({"file": name, "reason": str(exc)})
            continue
        if est["app_id"] in names:
            superseded.append({"file": names[est["app_id"]], "by": name})
        estimates[est["app_id"]], names[est["app_id"]] = est, name
    return {"status": "ok", "estimates": estimates, "files": names, "refused": refused, "superseded": superseded}


def _option_score(opt: dict | None) -> tuple[float | None, dict]:
    """(score | None, why) for one estimate option, per the module docstring."""
    if not opt:
        return None, {"reason": "the estimate has no option for this strategy"}
    if opt.get("unknown") or opt.get("net_savings_micros") is None or not opt.get("cash_flow"):
        return None, {"reason": f"unknown inputs: {opt.get('unknown') or ['net_savings']}"}
    status_quo = sum(int(m.get("status_quo_micros") or 0) for m in opt["cash_flow"])
    if status_quo <= 0:
        return None, {"reason": "status-quo cost over the horizon is zero: no ratio"}
    net = int(opt["net_savings_micros"])
    ratio = Decimal(net) / Decimal(status_quo)
    paid_back = opt.get("payback_month") is not None
    score = 1.0 if (ratio >= GOOD_RATIO and paid_back) else 0.5 if (ratio > 0 and paid_back) else 0.0
    return score, {"net_savings_micros": net, "status_quo_micros": status_quo,
                   "savings_ratio": str(ratio.quantize(Decimal("0.0001"))),
                   "npv_micros": opt.get("npv_micros"), "payback_month": opt.get("payback_month")}


def cost_criteria(app_id: str, source=None) -> dict:
    """The 7R cost criteria ICDEV[TBM]'s estimate measures for ``app_id``.

    Returns ``{"criteria": {strategy: {criterion: score | None}}, "provenance": {...} | None}``; every criterion is
    present (None when unmeasured) so the caller can apply the measured ones only."""
    loaded = load_estimates(source)
    criteria = {sid: {name: None} for sid, name in CRITERIA.items()}
    est = loaded["estimates"].get(app_id)
    base = {"status": loaded["status"], "refused": loaded["refused"]}
    if est is None:
        return {"criteria": criteria, "provenance": {**base, "estimate": None,
                                                     "reason": "no usable ICDEV[TBM] estimate for this application"}}
    by_strategy = {o.get("strategy"): o for o in est.get("options") or []}
    detail = {}
    for sid in ("replatform", "repurchase", "retire"):
        score, why = _option_score(by_strategy.get(sid))
        criteria[sid][CRITERIA[sid]] = score
        detail[sid] = {"criterion": CRITERIA[sid], "score": score, **why}
    others = [(_option_score(o)[0], s) for s, o in by_strategy.items() if s != "retain"]
    known = [sc for sc, _ in others if sc is not None]
    if any(sc == 1.0 for sc in known):
        retain = 0.0
    elif any(sc == 0.5 for sc in known):
        retain = 0.5
    elif others and len(known) == len(others):
        retain = 1.0
    else:
        retain = None
    criteria["retain"]["cost_justification"] = retain
    detail["retain"] = {"criterion": "cost_justification", "score": retain,
                        "from_options": {s: sc for sc, s in others}}
    return {"criteria": criteria, "provenance": {
        **base, "estimate": {"file": loaded["files"].get(app_id), "bom_sha256": est.get("bom_sha256"),
                             "basis": est.get("basis"), "estimate_id": est.get("estimate_id"),
                             "classification": (est.get("citation") or {}).get("classification"),
                             "horizon_months": est.get("horizon_months")},
        "criteria": detail}}
