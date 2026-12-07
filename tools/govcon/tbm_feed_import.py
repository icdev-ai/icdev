# CUI // SP-CTI
# ICDEV(TM) GovProposal — ICDEV[TBM] contract feed importer for CPMP.

"""
Import an ICDEV[TBM] contract feed (``icdev_tbm.contract_feed/1``) into CPMP.

ICDEV[TBM] is the source of ACTUAL COST: its ledger allocates billed spend to each
contract and exports, per contract number, the allocated cost of every closed month
(citing the allocation run), plus TBM's own EVM status and appropriation funds where
the contract is mapped to control accounts / appropriations. The file is produced by
``python -m icdev_tbm contract-feed <YYYY-MM> --out feed.json`` and arrives as a LOCAL
file. It is usually labelled CUI.

What this module writes:

  cpmp_evm_periods          one contract-level row (wbs_id NULL) per closed month with
                            ``source='icdev_tbm'``: actual_cost / ac / acwp hold THAT
                            MONTH's actual cost (``metadata.ac_basis = 'period'``, not
                            cumulative), PV/EV/BAC and every indicator are NULL (unknown
                            here, never 0). ``metadata`` carries the provenance: feed
                            period, allocation run id, exact integer micros, line count,
                            TBM classification, feed digest.
  cpmp_tbm_feed_snapshots   TBM's EVM metrics and funds status for a contract, AS GIVEN
                            (integer micros, ratio strings), keyed contract_id + period.

Rules:
  * Unknown months (``micros`` null) are skipped and reported, never written as 0.
  * A month for which a person entered a ``source='manual'`` EVM row for the contract is
    protected: it is reported ``manual_protected`` and not written, unless the caller
    passes ``override=True`` with a reason — then the TBM row is APPENDED (the table is
    append-only, D6; nothing is ever updated or deleted), the overridden manual row ids
    are recorded in its metadata and an audit_trail row is written.
  * A month already imported with the same amount and run is ``unchanged``; a different
    amount (TBM restated the month) appends a new row naming the one it supersedes.
  * CPMP's own EVM is not recomputed here and TBM rows do not enter it: evm_engine's
    contract aggregate joins per-WBS rows only, and the "latest index" / S-curve readers
    exclude ``source='icdev_tbm'``. TBM's EVM is shown AS GIVEN beside CPMP's
    (``contract_tbm_view``).
  * Everything imported is classified CUI. Feed contents are never logged (counts only)
    and never handed to an LLM path: pmo_ai_advisor and the IQE adapter exclude these rows
    and nothing reads cpmp_tbm_feed_snapshots except ``contract_tbm_view``.

Money: the feed carries integer micros (1 USD = 1_000_000). CPMP's money columns are
floats (``REAL`` — on PostgreSQL a 4-byte float, which cannot hold cents exactly above
roughly $100k), so the conversion happens HERE, once, with Decimal: micros / 10**6
quantized to cents with ROUND_HALF_EVEN. The float column is therefore a display value;
the exact amount is the integer ``metadata.micros`` on the same row.

Usage:
    python tools/govcon/tbm_feed_import.py --file feed.json [--override --reason "..."] [--json]
    python tools/govcon/tbm_feed_import.py --view --contract-id <id> [--json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.logging.icdev_logger import get_logger  # noqa: E402

logger = get_logger("icdev.govcon.tbm_feed_import")

FORMAT = "icdev_tbm.contract_feed/1"
SOURCE = "icdev_tbm"
SNAPSHOT_TABLE = "cpmp_tbm_feed_snapshots"
CLASSIFICATION = "CUI"
MAX_FEED_BYTES = 5 * 1024 * 1024
_MICROS_PER_USD = Decimal(1_000_000)
_CENT = Decimal("0.01")
_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class FeedError(ValueError):
    """The file is not a valid icdev_tbm.contract_feed/1 document. Nothing was written."""


# ── Money ────────────────────────────────────────────────────────────


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def micros_to_dollars(micros):
    """Integer micros -> Decimal dollars quantized to cents (ROUND_HALF_EVEN). None stays None."""
    if micros is None:
        return None
    if not _is_int(micros):
        raise FeedError(f"money must be integer micros, got {type(micros).__name__}")
    return (Decimal(micros) / _MICROS_PER_USD).quantize(_CENT, rounding=ROUND_HALF_EVEN)


# ── Parse / validate ─────────────────────────────────────────────────


def _check_micros_fields(obj, where: str) -> None:
    """Every *_micros key in TBM's evm/funds entries must be an integer or null — never a float."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.endswith("_micros") and v is not None and not _is_int(v):
                raise FeedError(f"{where}.{k}: money must be integer micros or null")
            _check_micros_fields(v, f"{where}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_micros_fields(v, f"{where}[{i}]")


def validate_feed(feed) -> dict:
    """Validate the document's shape. Raises FeedError; returns the feed unchanged."""
    if not isinstance(feed, dict):
        raise FeedError("feed must be a JSON object")
    if feed.get("format") != FORMAT:
        raise FeedError(f"unsupported format {feed.get('format')!r}; expected {FORMAT!r}")
    if not _PERIOD_RE.match(str(feed.get("period") or "")):
        raise FeedError("feed.period must be YYYY-MM")
    contracts = feed.get("contracts")
    if not isinstance(contracts, list):
        raise FeedError("feed.contracts must be a list")
    for i, c in enumerate(contracts):
        where = f"contracts[{i}]"
        if not isinstance(c, dict) or not isinstance(c.get("contract_number"), str) or not c["contract_number"].strip():
            raise FeedError(f"{where}.contract_number must be a non-empty string")
        actuals = c.get("actuals", [])
        if not isinstance(actuals, list):
            raise FeedError(f"{where}.actuals must be a list")
        for j, m in enumerate(actuals):
            mw = f"{where}.actuals[{j}]"
            if not isinstance(m, dict) or not _PERIOD_RE.match(str(m.get("period") or "")):
                raise FeedError(f"{mw}.period must be YYYY-MM")
            for key in ("micros", "cumulative_micros"):
                if m.get(key) is not None and not _is_int(m[key]):
                    raise FeedError(f"{mw}.{key}: money must be integer micros or null")
            if m.get("micros") is not None and not isinstance(m.get("run_id"), str):
                raise FeedError(f"{mw}.run_id must cite the allocation run of a known month")
        for key in ("evm", "funds"):
            if key in c:
                if not isinstance(c[key], list) or not all(isinstance(e, dict) for e in c[key]):
                    raise FeedError(f"{where}.{key} must be a list of objects")
                _check_micros_fields(c[key], f"{where}.{key}")
    citation = feed.get("citation", {})
    if not isinstance(citation, dict):
        raise FeedError("feed.citation must be an object")
    return feed


def parse_feed(raw: bytes) -> tuple[dict, str]:
    """Bytes -> (validated feed, sha256 hex digest of the bytes)."""
    if len(raw) > MAX_FEED_BYTES:
        raise FeedError(f"feed is larger than {MAX_FEED_BYTES} bytes")
    try:
        feed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FeedError(f"feed is not valid UTF-8 JSON ({type(exc).__name__})") from None
    return validate_feed(feed), hashlib.sha256(raw).hexdigest()


def load_feed(path) -> tuple[dict, str]:
    p = Path(path)
    if p.stat().st_size > MAX_FEED_BYTES:
        raise FeedError(f"feed is larger than {MAX_FEED_BYTES} bytes")
    return parse_feed(p.read_bytes())


# ── DB helpers ───────────────────────────────────────────────────────


def _connect():
    from tools.db.storage import get_connection

    conn = get_connection()
    try:
        from flask import has_request_context

        if not has_request_context():
            conn.set_security_context(None)  # rls-bypass: CLI import runs without a user session; no tenant context available.
    except Exception:  # noqa: BLE001 - flask absent (CLI) is the no-context case
        conn.set_security_context(None)  # rls-bypass: CLI import runs without a user session; no tenant context available.
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _meta(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        out = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def _audit(conn, action: str, details: str, actor: str) -> None:
    try:
        conn.execute(
            "INSERT INTO audit_trail (event_type, actor, action, details, session_id) "
            "VALUES (%s, %s, %s, %s, %s)",
            ("hook_event_logged", actor, action, details, "cpmp"),
        )
    except Exception as exc:  # noqa: BLE001 - best-effort persistence; logged, never raised
        logger.warning("tbm_feed_import: audit_trail insert failed (non-blocking): %s", type(exc).__name__)


def _canonical_digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


# ── Import ───────────────────────────────────────────────────────────


def _import_month(conn, contract_id, m, provenance, override, override_reason, actor, out) -> None:
    period = m["period"]
    micros = m.get("micros")
    if micros is None:
        out["skipped_unknown"].append(period)
        return
    rows = [dict(r) for r in conn.execute(
        "SELECT id, source, wbs_id, metadata, created_at FROM cpmp_evm_periods "
        "WHERE contract_id = %s AND period_date = %s ORDER BY created_at ASC, id ASC",
        (contract_id, period),
    ).fetchall()]
    manual = [r for r in rows if (r.get("source") or "manual") == "manual"]
    tbm = [r for r in rows if r.get("source") == SOURCE]
    latest = _meta(tbm[-1]["metadata"]) if tbm else None
    if latest is not None and latest.get("micros") == micros and latest.get("run_id") == m.get("run_id"):
        out["unchanged"].append(period)
        return
    if manual and not override:
        out["manual_protected"].append(period)
        return

    dollars = float(micros_to_dollars(micros))
    meta = {
        "origin": SOURCE,
        "format": FORMAT,
        "ac_basis": "period",
        "micros": micros,
        "lines": m.get("lines"),
        "run_id": m.get("run_id"),
        **provenance,
    }
    if tbm:
        meta["supersedes"] = tbm[-1]["id"]
    if manual:
        meta["overrides"] = [r["id"] for r in manual]
        meta["override_reason"] = override_reason
        meta["override_by"] = actor
    row_id = str(uuid.uuid4())
    try:
        conn.execute(
            "INSERT INTO cpmp_evm_periods "
            "(id, contract_id, wbs_id, period_date, budget_at_completion, bac, planned_value, pv, "
            " earned_value, ev, bcws, bcwp, actual_cost, ac, acwp, source, notes, metadata, "
            " created_at, classification) "
            "VALUES (%s, %s, NULL, %s, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, "
            " %s, %s, %s, %s, %s, %s, %s, %s)",
            (row_id, contract_id, period, dollars, dollars, dollars, SOURCE,
             "Actual cost for the month from the ICDEV[TBM] ledger (allocated).",
             json.dumps(meta, sort_keys=True), _now(), CLASSIFICATION),
        )
    except Exception as exc:
        if "check" in str(exc).lower():
            raise RuntimeError(
                "cpmp_evm_periods.source does not accept 'icdev_tbm' on this database; "
                "apply migration 20261201032850_cpmp_tbm_feed"
            ) from None
        raise
    if manual:
        out["overridden"].append(period)
        _audit(conn, "tbm_feed_override",
               f"contract {contract_id} period {period}: TBM actual cost row {row_id} appended over "
               f"{len(manual)} manual EVM row(s); reason recorded in row metadata", actor)
    elif tbm:
        out["restated"].append(period)
    else:
        out["written"].append(period)


def _import_snapshot(conn, contract_id, entry, feed, digest, actor) -> str:
    payload = {k: entry[k] for k in ("evm", "funds") if k in entry}
    if not payload:
        return "none"
    payload_digest = _canonical_digest(payload)
    latest = conn.execute(
        f"SELECT payload_digest FROM {SNAPSHOT_TABLE} WHERE contract_id = %s AND period = %s "  # nosec B608 - table name is a module constant; every value is bound
        "ORDER BY created_at DESC, id DESC LIMIT 1",
        (contract_id, feed["period"]),
    ).fetchone()
    if latest is not None and dict(latest)["payload_digest"] == payload_digest:
        return "unchanged"
    citation = feed.get("citation") or {}
    conn.execute(
        f"INSERT INTO {SNAPSHOT_TABLE} "  # nosec B608 - table name is a module constant; every value is bound
        "(id, contract_id, contract_number, period, feed_format, feed_digest, payload_digest, "
        " tbm_classification, allocation_runs, mapping_source, payload_json, imported_by, "
        " created_at, classification) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (str(uuid.uuid4()), contract_id, entry["contract_number"], feed["period"], FORMAT, digest,
         payload_digest, str(citation.get("classification") or ""),
         json.dumps(sorted({m["run_id"] for m in entry.get("actuals", []) if m.get("run_id")})),
         str(entry.get("mapping_source") or ""), json.dumps(payload, sort_keys=True), actor, _now(),
         CLASSIFICATION),
    )
    return "written"


def import_feed(feed: dict, digest: str, *, conn=None, override: bool = False,
                override_reason: str | None = None, actor: str = "tbm_feed_import") -> dict:
    """Import a validated feed. One transaction: all of it lands or none of it does.

    Returns a report of contract numbers, periods and counts — never amounts.
    """
    validate_feed(feed)
    if override and not (override_reason or "").strip():
        raise FeedError("override requires a reason")
    citation = feed.get("citation") or {}
    provenance = {
        "feed_period": feed["period"],
        "feed_digest": digest,
        "tbm_classification": str(citation.get("classification") or ""),
    }
    own = conn is None
    conn = conn or _connect()
    contracts = []
    try:
        for entry in feed["contracts"]:
            number = entry["contract_number"]
            out = {"contract_number": number, "contract_id": None, "status": "matched",
                   "written": [], "restated": [], "unchanged": [], "overridden": [],
                   "manual_protected": [], "skipped_unknown": [], "snapshot": "none"}
            ids = [dict(r)["id"] for r in conn.execute(
                "SELECT id FROM cpmp_contracts WHERE contract_number = %s", (number,)).fetchall()]
            if len(ids) != 1:
                out["status"] = "unmatched" if not ids else "ambiguous"
                contracts.append(out)
                continue
            out["contract_id"] = ids[0]
            for m in entry.get("actuals", []):
                _import_month(conn, ids[0], m, provenance, override, override_reason, actor, out)
            out["snapshot"] = _import_snapshot(conn, ids[0], entry, feed, digest, actor)
            contracts.append(out)
        counts = {k: sum(len(c[k]) for c in contracts)
                  for k in ("written", "restated", "unchanged", "overridden", "manual_protected",
                            "skipped_unknown")}
        counts["contracts_matched"] = sum(c["status"] == "matched" for c in contracts)
        counts["contracts_unmatched"] = sum(c["status"] != "matched" for c in contracts)
        counts["snapshots_written"] = sum(c["snapshot"] == "written" for c in contracts)
        _audit(conn, "tbm_feed_import",
               f"feed {digest[:12]} period {feed['period']}: " + ", ".join(f"{k}={v}" for k, v in counts.items()),
               actor)
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001 - rollback is best-effort on an already-failed transaction
            pass
        raise
    finally:
        if own:
            conn.close()
    logger.info("tbm_feed_import: period=%s %s", feed["period"],
                " ".join(f"{k}={v}" for k, v in counts.items()))
    return {
        "status": "ok",
        "format": FORMAT,
        "period": feed["period"],
        "feed_digest": digest,
        "classification": CLASSIFICATION,
        "tbm_classification": provenance["tbm_classification"],
        "counts": counts,
        "unmatched": [c["contract_number"] for c in contracts if c["status"] != "matched"],
        "contracts": contracts,
    }


# ── Read: TBM (ledger) beside CPMP (entered) ─────────────────────────


def contract_tbm_view(contract_id: str, *, conn=None, role: str | None = None) -> dict:
    """TBM's imported actuals and snapshot for one contract, beside CPMP's own aggregate EVM.

    CPMP's numbers come from evm_engine.aggregate_contract_evm unchanged; TBM's are shown
    as given (integer micros). Column policies for ``cpmp_tbm_feed_snapshots`` apply to ``role``:
    a role denied ``payload_json`` there is also denied the actual-cost amounts (same data).
    """
    from tools.security.column_security import apply_column_policy, get_column_policies_for_role

    withheld = "payload_json" in get_column_policies_for_role(SNAPSHOT_TABLE, role or "")

    own = conn is None
    conn = conn or _connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, period_date, metadata, created_at FROM cpmp_evm_periods "
            "WHERE contract_id = %s AND source = %s ORDER BY period_date ASC, created_at ASC, id ASC",
            (contract_id, SOURCE),
        ).fetchall()]
        snap = conn.execute(
            f"SELECT * FROM {SNAPSHOT_TABLE} WHERE contract_id = %s "  # nosec B608 - table name is a module constant; every value is bound
            "ORDER BY period DESC, created_at DESC, id DESC LIMIT 1",
            (contract_id,),
        ).fetchone()
    finally:
        if own:
            conn.close()
    latest_by_period = {}
    for r in rows:  # later rows restate / override earlier ones for the same month
        latest_by_period[r["period_date"]] = r
    actuals = []
    for period, r in sorted(latest_by_period.items()):
        meta = _meta(r["metadata"])
        micros = None if withheld else meta.get("micros")
        usd = micros_to_dollars(micros) if _is_int(micros) else None
        actuals.append({"period": period, "micros": micros,
                        "usd": str(usd) if usd is not None else None,
                        "run_id": meta.get("run_id"), "lines": meta.get("lines"),
                        "row_id": r["id"], "imported_at": r["created_at"],
                        "overrides_manual": bool(meta.get("overrides"))})
    snapshot = None
    if snap is not None:
        s = apply_column_policy(SNAPSHOT_TABLE, role or "", dict(snap))
        payload = json.loads(s["payload_json"]) if s.get("payload_json") else None
        snapshot = {
            "period": s.get("period"),
            "imported_at": s.get("created_at"),
            "feed_digest": s.get("feed_digest"),
            "tbm_classification": s.get("tbm_classification"),
            "allocation_runs": json.loads(s.get("allocation_runs") or "[]"),
            "mapping_source": s.get("mapping_source"),
            "evm": (payload or {}).get("evm") if payload is not None else None,
            "funds": (payload or {}).get("funds") if payload is not None else None,
            "masked": payload is None,
        }
    try:
        from tools.govcon.evm_engine import aggregate_contract_evm

        cpmp = aggregate_contract_evm(contract_id)
    except Exception as exc:  # noqa: BLE001 - the TBM side is still worth showing
        cpmp = {"status": "unavailable", "message": type(exc).__name__}
    return {
        "status": "ok" if (actuals or snapshot) else "no_tbm_data",
        "classification": CLASSIFICATION,
        "tbm": {"source": "ICDEV[TBM] ledger", "money": "integer micros", "amounts_withheld": withheld,
                "actuals": actuals, "snapshot": snapshot},
        "cpmp": {"source": "CPMP (entered)", "evm": cpmp},
    }


# ── CLI ──────────────────────────────────────────────────────────────


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Import an ICDEV[TBM] contract feed into CPMP")
    ap.add_argument("--file", help="path to an icdev_tbm.contract_feed/1 JSON file")
    ap.add_argument("--override", action="store_true",
                    help="append TBM actuals for months a person entered manually (recorded)")
    ap.add_argument("--reason", help="why the manual months are overridden (required with --override)")
    ap.add_argument("--actor", default="tbm_feed_import_cli")
    ap.add_argument("--view", action="store_true", help="show TBM vs CPMP for --contract-id")
    ap.add_argument("--contract-id")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.view:
            if not args.contract_id:
                ap.error("--view needs --contract-id")
            result = contract_tbm_view(args.contract_id)
        else:
            if not args.file:
                ap.error("--file is required")
            feed, digest = load_feed(args.file)
            result = import_feed(feed, digest, override=args.override,
                                 override_reason=args.reason, actor=args.actor)
    except FeedError as exc:
        result = {"status": "error", "message": str(exc)}
    if args.json or args.view:
        print(json.dumps(result, indent=2, default=str))
    else:
        if result.get("status") == "error":
            print(f"error: {result['message']}")
        else:
            print(f"[{CLASSIFICATION}] period {result['period']}: "
                  + ", ".join(f"{k}={v}" for k, v in result["counts"].items()))
            for n in result["unmatched"]:
                print(f"  not matched to a CPMP contract: {n}")
    return 0 if result.get("status") != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
