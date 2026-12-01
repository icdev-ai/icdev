# CUI // SP-CTI
"""Export an ``icdev.migration_bom/1`` for one application, for ICDEV[TBM] to price (migration-money).

ICDEV[IT] does the migration work, ICDEV[TBM] measures the money. TBM's ``python -m icdev_tbm
migration-estimate bom.json`` turns this BOM into an ``icdev_tbm.migration_estimate/1``; that estimate comes
back through ``tools/modernization/tbm_estimate.py`` and fills the 7R cost criteria. Nothing is imported from
TBM: the contract is the JSON schema vendored at ``context/contracts/icdev.migration_bom.v1.schema.json``.

What goes in the BOM, and where each part comes from:

  app_id      the legacy application id -- the key the 7R assessment (``migration_assessments``) is stored
              under, so the estimate TBM returns matches back to it by app_id + strategy.
  baseline    ``{"tag": {"Application": <value>}}``: the cost-allocation tag IT's Terraform generator already
              requires on everything it builds (``terraform_generator.COST_TAG_FIELDS``). The value defaults to
              the canvas application's name, else the legacy application's name; ``tag_value`` overrides it.
  options     one per strategy the latest 7R assessment evaluated, in the assessor's order:
                rehost      each bound server's chosen target (``mc_srv_sessions.tgt_instance_id``), else its
                            like-for-like fit (``server_migration.recommend_target`` with no utilisation data)
                replatform  each bound server right-sized on its measured utilisation (``mc_srv_performance``);
                            with none measured, the rehost fit (and the export says so)
                refactor / rearchitect / repurchase
                            the canvas does not design their target architecture, so they are OMITTED and the
                            export says why -- an option with no resources would be priced at $0 by TBM
                retire      no target; ``retire_fraction`` 1
                retain      no target; ``retire_fraction`` 0 (the current estate keeps running)
              Disks: ``aws_ebs_volume`` gp3 / ``azurerm_managed_disk`` Premium_LRS at the server's total size.
              A migrating option is omitted when a bound server has no catalogued instance that fits it, the
              servers target more than one provider/region, or the provider is not aws/azure.
  one_time    hours under ONE role, ``engineer``: the assessor estimates person-hours with no split by role
              (``seven_r_assessor._estimate_cost``). The recommended strategy uses the assessment's stored
              ``cost_estimate_hours``; every other strategy the same formula over the same profile. Decimal
              strings, never floats.
  cutover     ``cutover_month`` = the assessor's timeline weeks / 4.348 rounded up (at least 1);
              ``dual_run_months`` is an assumption the caller states (default 1, 0 for retire / retain).

The BOM is validated against the vendored schema plus the one rule a schema cannot say (exactly one
baseline selector) before it is returned; a BOM that does not validate is never handed out.

CLI:
    python tools/migration_canvas/migration_bom.py --app-id A-001 [--canvas-app-id app-1] [--out bom.json]
Route:
    GET /migration-canvas/api/modernisation/apps/<app_id>/migration-bom[?canvas_app_id=...&download=1]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

BOM_FORMAT = "icdev.migration_bom/1"
SCHEMA_NAME = "icdev.migration_bom.v1.schema.json"
HOURS_ROLE = "engineer"
WEEKS_PER_MONTH = Decimal("4.348")              # 365.25 / 12 / 7
BASELINE_TAG_KEY = "Application"                # terraform_generator.COST_TAG_FIELDS
MIGRATING = ("rehost", "replatform", "refactor", "rearchitect", "repurchase")
UNDESIGNED = {"refactor", "rearchitect", "repurchase"}
STRATEGY_ORDER = ("rehost", "replatform", "refactor", "rearchitect", "repurchase", "retire", "retain")


class BomError(ValueError):
    """No BOM can be built (no assessment, unknown application) or the built BOM does not validate."""


def schema_path() -> Path:
    """The vendored schema: ``context/contracts`` in a checkout, ``data/context/contracts`` in the package."""
    for base in (_REPO_ROOT / "context" / "contracts", _REPO_ROOT / "data" / "context" / "contracts"):
        if (base / SCHEMA_NAME).exists():
            return base / SCHEMA_NAME
    raise BomError(f"vendored schema {SCHEMA_NAME} not found under context/contracts")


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


def validate_bom(bom: dict) -> list[str]:
    """Every reason ``bom`` is not a valid ``icdev.migration_bom/1``; empty when it is."""
    import jsonschema

    errors = [f"{'/'.join(str(p) for p in e.absolute_path) or '$'}: {e.message}"
              for e in jsonschema.Draft202012Validator(load_schema()).iter_errors(bom)]
    errors += [f"{p}: a float (decimals are strings)" for p in _floats(bom)]
    base = bom.get("baseline") if isinstance(bom.get("baseline"), dict) else {}
    given = [k for k in ("tag", "solution", "consumer", "billing_account_ids") if base.get(k)]
    if len(given) != 1:
        errors.append(f"baseline: exactly one selector (tag | solution | consumer | billing_account_ids), got {given}")
    if base.get("tag") is not None and len(base.get("tag") or {}) != 1:
        errors.append("baseline.tag: one key: value pair")
    return errors


# ── reading what IT knows ─────────────────────────────────────────────────────


def _latest_assessment(app_id: str, conn) -> dict | None:
    row = conn.execute("SELECT * FROM migration_assessments WHERE legacy_app_id = %s AND assessment_scope = "
                       "'application' ORDER BY assessed_at DESC LIMIT 1", (app_id,)).fetchone()
    return dict(row) if row else None


def _assessed_strategies(assessment: dict) -> list[str]:
    try:
        ev = json.loads(assessment.get("evidence") or "{}")
    except ValueError:
        ev = {}
    strategies = ev.get("strategies") if isinstance(ev, dict) else None
    named = set(strategies) if isinstance(strategies, dict) else {
        s for s in STRATEGY_ORDER if assessment.get(f"{s}_score") is not None}
    return [s for s in STRATEGY_ORDER if s in named]


def _cutover_month(weeks) -> int:
    if weeks is None:
        return 1
    return max(1, int((Decimal(int(weeks)) / WEEKS_PER_MONTH).to_integral_value(rounding=ROUND_CEILING)))


def _hours_and_timeline(app_id: str, assessment: dict, strategies: list[str], db_path=None) -> dict:
    """``{strategy: (hours: int, weeks: int, source: str)}`` from the assessor's own formulas."""
    from tools.modernization import seven_r_assessor as sr

    catalog = sr.load_seven_rs_catalog()
    profile = sr._get_app_profile(app_id, db_path=db_path)
    out = {}
    for sid in strategies:
        hours = sr._estimate_cost(profile, sid, catalog)
        weeks = sr._estimate_timeline(profile, sid, catalog)
        source = f"ICDEV[IT] 7R assessment {assessment['id']}: seven_r_assessor._estimate_cost({sid})"
        if sid == assessment.get("recommended_strategy") and assessment.get("cost_estimate_hours") is not None:
            hours = int(math.ceil(float(assessment["cost_estimate_hours"])))
            weeks = assessment.get("timeline_weeks") or weeks
            source = f"ICDEV[IT] 7R assessment {assessment['id']}: cost_estimate_hours ({sid}, recommended)"
        out[sid] = (int(hours), int(weeks), source)
    return out


def _mc_conn():
    from tools.migration_canvas.db.init_db import get_connection
    return get_connection()


def _book(provider: str, region: str) -> str | None:
    r = (region or "").lower()
    if not r:
        return None
    return "govcloud" if (r.startswith("us-gov") or r.startswith("usgov")) else "commercial"


def _instance(conn, inst_id):
    if inst_id is None:
        return None
    row = conn.execute("SELECT * FROM mc_cloud_instances WHERE id = %s", (inst_id,)).fetchone()
    return dict(row) if row else None


def _compute(provider: str, os_family: str, instance_type: str) -> dict:
    if provider == "aws":
        return {"type": "aws_instance", "values": {"instance_type": instance_type}}
    vm = "azurerm_windows_virtual_machine" if os_family == "windows" else "azurerm_linux_virtual_machine"
    return {"type": vm, "values": {"size": instance_type}}


def _disk(provider: str, gb) -> dict | None:
    size = int(math.ceil(float(gb or 0)))
    if size <= 0:
        return None
    if provider == "aws":
        return {"type": "aws_ebs_volume", "values": {"type": "gp3", "size": size}}
    return {"type": "azurerm_managed_disk", "values": {"storage_account_type": "Premium_LRS", "disk_size_gb": size}}


def canvas_servers(canvas_app_id: str) -> tuple[str | None, list[dict]]:
    """The canvas application's name and each server bound to it, with its session, inventory and utilisation."""
    conn = _mc_conn()
    try:
        app = conn.execute("SELECT id, name FROM mc_app_inventory WHERE id = %s", (canvas_app_id,)).fetchone()
        if app is None:
            raise BomError(f"canvas application {canvas_app_id!r} not found in mc_app_inventory")
        bindings = conn.execute("SELECT server_id, role FROM mc_app_server_bindings WHERE app_id = %s "
                                "ORDER BY server_id", (canvas_app_id,)).fetchall()
        servers = []
        for b in bindings:
            inv = conn.execute("SELECT * FROM mc_srv_inventory WHERE id = %s", (b[0],)).fetchone()
            if inv is None:
                servers.append({"server_id": str(b[0]), "missing": "no mc_srv_inventory row"})
                continue
            inv = dict(inv)
            sess = conn.execute("SELECT * FROM mc_srv_sessions WHERE id = %s", (inv["session_id"],)).fetchone()
            perf = conn.execute("SELECT * FROM mc_srv_performance WHERE session_id = %s ORDER BY id DESC LIMIT 1",
                                (inv["session_id"],)).fetchone()
            sess = dict(sess) if sess else {}
            servers.append({"server_id": str(b[0]), "role": b[1], "inventory": inv, "session": sess,
                            "performance": dict(perf) if perf else None,
                            "chosen": _instance(conn, sess.get("tgt_instance_id"))})
        return dict(app)["name"], servers
    finally:
        conn.close()


def _fit(server: dict, perf) -> dict | None:
    from tools.migration_canvas import server_migration as sm

    sess = server["session"]
    recs = sm.recommend_target(server["inventory"], sess.get("migration_type", ""), sess.get("tgt_platform", ""), perf)
    top = recs[0] if recs else None
    return top["instance"] if top and top.get("fits") else None


def _target_resources(strategy: str, servers: list[dict]) -> tuple[dict | None, list[dict], str | None, list[str]]:
    """(target, resources, why-omitted, notes) for a migrating strategy over the bound servers."""
    if not servers:
        return None, [], "no server is bound to the canvas application (mc_app_server_bindings)", []
    notes, places, grouped = [], set(), {}
    for s in servers:
        if s.get("missing"):
            return None, [], f"server {s['server_id']}: {s['missing']}", notes
        sess, inv = s["session"], s["inventory"]
        provider = (sess.get("tgt_platform") or "").lower()
        if provider not in ("aws", "azure"):
            return None, [], f"server {s['server_id']} targets {provider or 'no provider'}; TBM prices aws and azure", notes
        places.add((provider, sess.get("tgt_region") or ""))
        if strategy == "rehost":
            inst = s.get("chosen") or _fit(s, None)
        else:
            if s.get("performance") is None:
                notes.append(f"server {s['server_id']}: no utilisation measured; replatform uses the rehost fit")
            inst = _fit(s, s.get("performance"))
        if inst is None:
            return None, [], f"server {s['server_id']}: no catalogued {provider} instance fits it", notes
        if provider == "aws" and (inv.get("os_family") or "") == "windows":
            notes.append(f"server {s['server_id']}: Windows on aws_instance -- TBM's book prices the Linux rate")
        for res in (_compute(provider, inv.get("os_family") or "", inst["instance_type"]),
                    _disk(provider, inv.get("total_disk_gb"))):
            if res is None:
                continue
            key = (res["type"], json.dumps(res["values"], sort_keys=True))
            grouped.setdefault(key, {**res, "count": 0})["count"] += 1
    if len(places) > 1:
        return None, [], f"the servers target more than one provider/region: {sorted(places)}", notes
    (provider, region), = places
    target = {"provider": provider, "book": _book(provider, region), "region": region or None}
    return target, [grouped[k] for k in sorted(grouped)], None, notes


# ── the BOM ───────────────────────────────────────────────────────────────────


def build_bom(app_id: str, canvas_app_id: str | None = None, *, tag_value: str | None = None,
              dual_run_months: int = 1, horizon_months: int | None = None, db_path=None) -> dict:
    """``{"bom": <icdev.migration_bom/1>, "omitted": [...], "notes": [...], "assessment_id": ...}``.

    Raises ``BomError`` when the application has no 7R assessment, or the BOM built does not validate."""
    from tools.modernization import seven_r_assessor as sr

    conn = sr._get_db(db_path)
    try:
        assessment = _latest_assessment(app_id, conn)
        legacy = conn.execute("SELECT name FROM legacy_applications WHERE id = %s", (app_id,)).fetchone()
    finally:
        conn.close()
    if assessment is None:
        raise BomError(f"application {app_id!r} has no 7R assessment: run seven_r_assessor.py --app-id {app_id} first")
    strategies = _assessed_strategies(assessment)
    effort = _hours_and_timeline(app_id, assessment, strategies, db_path=db_path)
    canvas_name, servers = canvas_servers(canvas_app_id) if canvas_app_id else (None, [])
    app_name = canvas_name or (dict(legacy)["name"] if legacy else None)

    options, omitted, notes = [], [], []
    for sid in strategies:
        hours, weeks, source = effort[sid]
        option = {"strategy": sid, "label": None,
                  "one_time": {"labor_hours_by_role": {HOURS_ROLE: str(hours)}, "other_usd": "0", "source": source},
                  "cutover_month": _cutover_month(weeks)}
        if sid in UNDESIGNED:
            omitted.append({"strategy": sid, "reason": "the canvas does not design a target architecture for "
                                                       f"{sid}; with no resources TBM would price it at $0"})
            continue
        if sid in MIGRATING:
            if not canvas_app_id:
                omitted.append({"strategy": sid, "reason": "no canvas application given (canvas_app_id): "
                                                           "no servers, so no target resources"})
                continue
            target, resources, why, opt_notes = _target_resources(sid, servers)
            notes += [n for n in opt_notes if n not in notes]
            if why:
                omitted.append({"strategy": sid, "reason": why})
                continue
            option.update(target=target, resources=resources, dual_run_months=int(dual_run_months),
                          retire_fraction="1",
                          label="like-for-like fit" if sid == "rehost" else "right-sized on measured utilisation")
        elif sid == "retire":
            option.update(label="decommission", dual_run_months=0, retire_fraction="1")
        else:  # retain
            option.update(label="keep the current estate", dual_run_months=0, retire_fraction="0")
        options.append(option)
    if not options:
        raise BomError(f"application {app_id!r}: no option could be built ({omitted})")

    bom = {"format": BOM_FORMAT, "app_id": app_id, "app_name": app_name,
           "source": f"ICDEV[IT] migration canvas: 7R assessment {assessment['id']}"
                     + (f", canvas application {canvas_app_id}" if canvas_app_id else ""),
           "baseline": {"tag": {BASELINE_TAG_KEY: tag_value or app_name or app_id}, "months": 3},
           "options": options}
    if horizon_months:
        bom["horizon_months"] = int(horizon_months)
    errors = validate_bom(bom)
    if errors:
        raise BomError(f"the BOM built for {app_id!r} does not validate: {errors}")
    return {"bom": bom, "omitted": omitted, "notes": notes, "assessment_id": assessment["id"],
            "assessed_at": str(assessment.get("assessed_at") or "")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Export an icdev.migration_bom/1 for ICDEV[TBM] to price")
    ap.add_argument("--app-id", required=True, help="legacy application id (the 7R assessment's key)")
    ap.add_argument("--canvas-app-id", help="mc_app_inventory id whose bound servers give the target resources")
    ap.add_argument("--tag-value", help=f"baseline {BASELINE_TAG_KEY} tag value (default: the application's name)")
    ap.add_argument("--dual-run-months", type=int, default=1)
    ap.add_argument("--horizon-months", type=int)
    ap.add_argument("--out", help="write the BOM here (default: stdout)")
    ap.add_argument("--json", action="store_true", help="print the whole export report, not only the BOM")
    args = ap.parse_args(argv)
    try:
        res = build_bom(args.app_id, args.canvas_app_id, tag_value=args.tag_value,
                        dual_run_months=args.dual_run_months, horizon_months=args.horizon_months)
    except BomError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    text = json.dumps(res if args.json else res["bom"], indent=2, sort_keys=True)
    if args.out:
        Path(args.out).write_text(json.dumps(res["bom"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({"written": args.out, "options": [o["strategy"] for o in res["bom"]["options"]],
                          "omitted": res["omitted"], "notes": res["notes"]}, indent=2))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
