#!/usr/bin/env python3
# CUI // SP-CTI
"""Tell an AI system's named owner when it stops being fit (aia-act-03).

"A named person has the authority to act when it isn't" only works if that person
HEARS about it. aia-fit-01 gave each ``ai_use_case_inventory`` row an
``owner_user_id`` and aia-act-01 gave that owner a suspend lever; nothing told them
when to pull it. This sweep does, for four triggers:

* ``breach``   -- a mission metric's latest verdict is ``fail``
  (``ai_evidence.latest_measurements`` judged by ``ai_mission_metrics.evaluate``);
* ``stale``    -- a metric's evidence aged past its window (verdict ``unknown`` for
  age, not for "never measured"), or one of the use case's AI ``cato_evidence`` rows
  (source ``ai_<kind>:<use case>:<metric>``, written by aia-eval-01) has expired;
* ``drift``    -- a ``model_drift_events`` row for one of the use case's router
  functions (``llm_functions_json``) inside the lookback window;
* ``forecast`` -- ``ai_degradation_forecast.forecast_use_case`` puts a metric in
  ``degrading`` (projected crossing inside the horizon) or ``already_breached``.

A fifth, ``unowned``, fires for a HIGH-IMPACT use case with no active owner. Any
notification for a use case without an active owner goes to the authority roles
(:data:`tools.compliance.ai_suspension.AUTHORITY_ROLES`) instead of to nobody.

Delivery goes through the existing ``tools/notifications/gateway.py``
(``NotificationGateway.send``) -- no second channel. The recipients ride in the
``metadata``.

Dedupe is append-only. ``ai_owner_notifications`` gets one row per send
(``notified`` on a transition, ``reminded`` on the reminder cadence) and one
``cleared`` row when a condition that was notified stops holding. The latest row per
(project, use case, trigger, subject) is the state: a persisting condition is not
re-sent until ``reminder_days`` have passed, and one that clears and comes back is
a new transition and is sent at once. ``drift`` is an occurrence, not a state -- its
subject is the drift event id -- so it is sent once and never reminded. Every send
writes an ``audit_trail`` event (``ai.owner_notification``) in the same transaction
as its log row.

Scheduled by riding the 6-hourly ``cato_monitor`` reflex (``owner_notifications``
in ``args/genesis_config.yaml``).

Usage:
    python -m tools.compliance.ai_owner_notifications --sweep [--dry-run] [--reminder-days 7] [--json]
    python -m tools.compliance.ai_owner_notifications --status [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.compliance.ai_owner_notifications")

TABLE = "ai_owner_notifications"

#: What can make the owner hear about their system. The CHECK is generated from this.
TRIGGERS = ("breach", "stale", "drift", "forecast", "unowned")

#: Occurrence triggers: each subject is one event, sent once, never reminded.
OCCURRENCE_TRIGGERS = ("drift",)

#: The sent-log's row kinds. ``cleared`` records that a notified condition ended,
#: so its return is a new transition.
LOG_STATES = ("notified", "reminded", "cleared")

#: audit_trail event type written for every send.
AUDIT_EVENT_TYPE = "ai.owner_notification"

#: event_type handed to NotificationGateway.send (routing key in notification_config.yaml).
GATEWAY_EVENT_TYPE = "ai_owner_alert"

DEFAULT_REMINDER_DAYS = 7
DEFAULT_DRIFT_LOOKBACK_DAYS = 7

#: Gateway severity per trigger (notification_log admits info/warning/error/critical).
_SEVERITY = {"breach": "critical", "stale": "warning", "forecast": "warning", "unowned": "warning"}


def _in_list(values) -> str:
    return ", ".join(f"'{v}'" for v in values)


#: The table's DDL, PostgreSQL- and SQLite-valid. The migration executes exactly this.
SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS ai_owner_notifications (
    id              TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL,
    use_case        TEXT NOT NULL,
    trigger_kind    TEXT NOT NULL CHECK(trigger_kind IN ({_in_list(TRIGGERS)})),
    subject         TEXT NOT NULL,
    state           TEXT NOT NULL CHECK(state IN ({_in_list(LOG_STATES)})),
    severity        TEXT,
    recipients_json TEXT,
    unowned         INTEGER NOT NULL DEFAULT 0,
    detail_json     TEXT,
    delivery_json   TEXT,
    created_at      TEXT NOT NULL,
    classification  TEXT NOT NULL DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_ai_owner_notifications_key
    ON ai_owner_notifications(project_id, use_case, trigger_kind, subject, created_at);
"""


def _conn(db_path=None):
    from tools.db.storage import get_connection

    return get_connection(db_path=str(db_path)) if db_path else get_connection()


def _parse_ts(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00").replace(" ", "T", 1))
    except (TypeError, ValueError):
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def _functions_of(row: dict) -> List[str]:
    try:
        value = json.loads(row.get("llm_functions_json") or "[]")
    except (TypeError, ValueError):
        return []
    return [str(f) for f in value] if isinstance(value, list) else []


def is_high_impact(row: dict) -> bool:
    """High-impact per the inventory's determination (aia-fit-01): any risk level above
    minimal, or either impact flag set."""
    from tools.compliance.ai_inventory_manager import VALID_RISK_LEVELS

    return (row.get("risk_level") or VALID_RISK_LEVELS[0]) != VALID_RISK_LEVELS[0] \
        or bool(row.get("rights_impacting")) or bool(row.get("safety_impacting"))


# ── recipients ───────────────────────────────────────────────────────────


def _active_user(conn, user_id: str) -> Optional[dict]:
    row = conn.execute(
        "SELECT id, email, display_name, role, status FROM dashboard_users WHERE id = %s", (user_id,)
    ).fetchone()
    row = dict(row) if row else None
    return row if row and row.get("status") == "active" else None


def _authority_users(conn) -> List[dict]:
    from tools.compliance.ai_suspension import AUTHORITY_ROLES

    rows = conn.execute(
        "SELECT id, email, display_name, role, status FROM dashboard_users WHERE status = 'active'"
    ).fetchall()
    return sorted((dict(r) for r in rows if dict(r).get("role") in AUTHORITY_ROLES), key=lambda u: u["id"])


def resolve_recipients(conn, use_case_row: dict) -> Tuple[List[dict], bool]:
    """(recipients, unowned). The active owner, else every active authority-role user."""
    owner_id = use_case_row.get("owner_user_id")
    owner = _active_user(conn, owner_id) if owner_id else None
    if owner:
        return [owner], False
    return _authority_users(conn), True


# ── conditions ───────────────────────────────────────────────────────────


def _metric_conditions(row: dict, spec: Optional[dict], now: datetime, db_path) -> List[dict]:
    if not spec:
        return []
    from tools.compliance.ai_evidence import latest_measurements
    from tools.compliance.ai_mission_metrics import evaluate

    evaluation = evaluate(spec, latest_measurements(row["project_id"], row["name"], db_path=db_path), now=now)
    out = []
    for m in evaluation["metrics"]:
        if m["verdict"] == "fail":
            out.append({"trigger": "breach", "subject": f"metric:{m['id']}",
                        "summary": f"mission metric '{m['id']}' fails its threshold ({m['reason']})", "detail": m})
        elif m["verdict"] == "unknown" and m["value"] is not None and m["measured_at"]:
            # Aged out -- not "never measured", which is a fitness gap, not stale evidence.
            out.append({"trigger": "stale", "subject": f"metric:{m['id']}",
                        "summary": f"evidence for mission metric '{m['id']}' is stale ({m['reason']})", "detail": m})
    return out


def _evidence_conditions(conn, row: dict, now: datetime) -> List[dict]:
    from tools.db.storage import table_exists

    if not table_exists(conn, "cato_evidence"):
        return []
    rows = conn.execute(
        "SELECT evidence_source, control_id, expires_at, status FROM cato_evidence WHERE project_id = %s",
        (row["project_id"],),
    ).fetchall()
    out = []
    for ev in (dict(r) for r in rows):
        parts = str(ev.get("evidence_source") or "").split(":")
        if len(parts) < 3 or not parts[0].startswith("ai_") or parts[1] != row["name"]:
            continue
        expires = _parse_ts(ev.get("expires_at"))
        if ev.get("status") == "expired" or (expires is not None and expires <= now):
            out.append({"trigger": "stale", "subject": f"evidence:{ev['evidence_source']}",
                        "summary": f"cATO evidence {ev['evidence_source']} ({ev['control_id']}) expired "
                                   f"at {ev.get('expires_at')}",
                        "detail": {k: str(v) if v is not None else None for k, v in ev.items()}})
    return out


def _drift_conditions(conn, row: dict, now: datetime, lookback_days: int) -> List[dict]:
    from tools.db.storage import table_exists

    functions = set(_functions_of(row))
    if not functions or not table_exists(conn, "model_drift_events"):
        return []
    cutoff = now - timedelta(days=lookback_days)
    rows = conn.execute(
        "SELECT id, model_id, function_name, drift_type, baseline_value, current_value, deviation_pct, "
        "severity, created_at FROM model_drift_events"
    ).fetchall()
    out = []
    for ev in (dict(r) for r in rows):
        created = _parse_ts(ev.get("created_at"))
        if ev.get("function_name") not in functions or created is None or created < cutoff:
            continue
        out.append({"trigger": "drift", "subject": f"drift:{ev['id']}",
                    "severity": ev.get("severity") if ev.get("severity") in ("info", "warning", "critical") else "warning",
                    "summary": f"{ev['drift_type']} on {ev['model_id']} for '{ev['function_name']}' "
                               f"({ev['deviation_pct']:+.1f}% vs baseline)",
                    "detail": {k: str(v) if v is not None else None for k, v in ev.items()}})
    return out


def _forecast_conditions(row: dict, spec: Optional[dict], now: datetime, db_path) -> List[dict]:
    if not spec:
        return []
    from tools.compliance.ai_degradation_forecast import DEGRADED_STATUSES, forecast_use_case

    fc = forecast_use_case(row["project_id"], row["name"], db_path=db_path, now=now, spec=spec)
    out = []
    for m in fc.get("metrics") or []:
        if m.get("status") not in DEGRADED_STATUSES:
            continue
        out.append({"trigger": "forecast", "subject": f"metric:{m['id']}",
                    "severity": "error" if m["status"] == "already_breached" else "warning",
                    "summary": f"mission metric '{m['id']}' forecast {m['status']}: "
                               f"{m.get('reason', '')}",
                    "detail": {k: v for k, v in m.items() if isinstance(v, (str, int, float, bool, type(None)))}})
    return out


def detect_conditions(conn, row: dict, now: datetime, *, db_path=None,
                      drift_lookback_days: int = DEFAULT_DRIFT_LOOKBACK_DAYS,
                      unowned: bool = False) -> List[dict]:
    """Every condition that currently holds for one use case."""
    from tools.compliance.ai_mission_metrics import get_spec

    spec = get_spec(row["project_id"], row["name"])
    conditions = (_metric_conditions(row, spec, now, db_path) + _evidence_conditions(conn, row, now)
                  + _drift_conditions(conn, row, now, drift_lookback_days)
                  + _forecast_conditions(row, spec, now, db_path))
    if unowned and is_high_impact(row):
        conditions.append({"trigger": "unowned", "subject": "owner",
                           "summary": "unowned high-impact AI system: no active dashboard user is its owner_user_id",
                           "detail": {"owner_user_id": row.get("owner_user_id"), "risk_level": row.get("risk_level")}})
    for c in conditions:
        c.setdefault("severity", _SEVERITY.get(c["trigger"], "warning"))
    return conditions


# ── sent-log ─────────────────────────────────────────────────────────────


def _latest_log(conn) -> Dict[Tuple[str, str, str, str], dict]:
    """Latest sent-log row per (project_id, use_case, trigger_kind, subject). Ordered in Python."""
    from tools.db.storage import table_exists

    if not table_exists(conn, TABLE):
        return {}
    rows = [dict(r) for r in conn.execute(
        f"SELECT project_id, use_case, trigger_kind, subject, state, created_at FROM {TABLE}").fetchall()]
    rows.sort(key=lambda r: str(r["created_at"]))
    return {(r["project_id"], r["use_case"], r["trigger_kind"], r["subject"]): r for r in rows}


def decide(latest: Optional[dict], trigger: str, now: datetime, reminder_days: int) -> Optional[str]:
    """``notified`` (a transition), ``reminded`` (cadence due) or None (suppress)."""
    if latest is None or latest["state"] == "cleared":
        return "notified"
    if trigger in OCCURRENCE_TRIGGERS:
        return None
    last = _parse_ts(latest["created_at"])
    if last is None or now - last >= timedelta(days=reminder_days):
        return "reminded"
    return None


def _append(conn, row: dict, cond: dict, state: str, now_iso: str, recipients=None, unowned=False,
            delivery=None) -> str:
    entry_id = str(uuid.uuid4())
    conn.execute(
        f"""INSERT INTO {TABLE}
            (id, project_id, use_case, trigger_kind, subject, state, severity, recipients_json,
             unowned, detail_json, delivery_json, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (entry_id, row["project_id"], row["name"], cond["trigger"], cond["subject"], state,
         cond.get("severity"), json.dumps([u["id"] for u in recipients or []]), 1 if unowned else 0,
         json.dumps(cond.get("detail"), default=str) if cond.get("detail") is not None else None,
         json.dumps(delivery, default=str) if delivery is not None else None, now_iso),
    )
    return entry_id


def _message(row: dict, cond: dict, state: str, recipients: List[dict], unowned: bool) -> Tuple[str, str]:
    prefix = "[UNOWNED] " if unowned else ""
    again = " (reminder)" if state == "reminded" else ""
    title = f"{prefix}AI system '{row['name']}' ({row['project_id']}): {cond['trigger']}{again}"
    lines = [cond["summary"], "",
             f"Use case: {row['name']} in project {row['project_id']}",
             f"Trigger: {cond['trigger']}  Subject: {cond['subject']}"]
    if unowned:
        lines.append("This system has no active named owner; authority roles are notified instead. "
                     "Assign owner_user_id in ai_use_case_inventory.")
    lines += ["", "You may suspend it: python -m tools.compliance.ai_suspension --suspend "
                  f"--project-id {row['project_id']} --use-case {row['name']} --actor <you> --reason <why>",
              f"Recipients: {', '.join(u['id'] for u in recipients) or '(none)'}"]
    return title, "\n".join(lines)


def _gateway():
    from tools.notifications.gateway import NotificationGateway

    return NotificationGateway()


# ── sweep ────────────────────────────────────────────────────────────────


def sweep(db_path=None, now: Optional[datetime] = None, gateway=None, *,
          reminder_days: int = DEFAULT_REMINDER_DAYS,
          drift_lookback_days: int = DEFAULT_DRIFT_LOOKBACK_DAYS, dry_run: bool = False) -> Dict:
    """Detect every use case's conditions, notify on transitions and reminders, log it all.

    ``gateway`` is anything with ``send(event_type, severity, title, body, metadata)``;
    a ``NotificationGateway`` is built when omitted. ``dry_run`` decides but neither
    sends nor writes. Per-use-case failures are reported in ``errors``, never hidden in
    a zero.
    """
    from tools.audit.audit_logger import log_event
    from tools.db.storage import table_exists

    now = now or datetime.now(timezone.utc)
    now_iso = now.isoformat()
    out: Dict = {"generated_at": now_iso, "dry_run": dry_run, "reminder_days": reminder_days,
                 "use_cases": 0, "owned": 0, "unowned": 0,
                 "sent": [], "suppressed": [], "cleared": [], "errors": []}
    conn = _conn(db_path)
    try:
        if not table_exists(conn, "ai_use_case_inventory"):
            out["errors"].append({"stage": "inventory", "error": "ai_use_case_inventory absent"})
            return out
        use_cases = [dict(r) for r in conn.execute(
            "SELECT project_id, name, risk_level, rights_impacting, safety_impacting, owner_user_id, "
            "llm_functions_json FROM ai_use_case_inventory").fetchall()]
        latest = _latest_log(conn)
        gw = gateway
        for row in use_cases:
            out["use_cases"] += 1
            key_base = (row["project_id"], row["name"])
            try:
                recipients, unowned = resolve_recipients(conn, row)
                out["unowned" if unowned else "owned"] += 1
                conditions = detect_conditions(conn, row, now, db_path=db_path,
                                               drift_lookback_days=drift_lookback_days, unowned=unowned)
            except Exception as exc:  # noqa: BLE001 - one use case failing is reported, not fatal
                out["errors"].append({"stage": "detect", "use_case": key_base, "error": str(exc)})
                try:
                    conn.rollback()
                except Exception:  # noqa: BLE001
                    pass
                continue

            active = set()
            for cond in conditions:
                key = key_base + (cond["trigger"], cond["subject"])
                active.add(key)
                state = decide(latest.get(key), cond["trigger"], now, reminder_days)
                tag = {"project_id": row["project_id"], "use_case": row["name"], "trigger": cond["trigger"],
                       "subject": cond["subject"]}
                if state is None:
                    out["suppressed"].append(tag)
                    continue
                entry = {**tag, "state": state, "severity": cond["severity"], "unowned": unowned,
                         "recipients": [u["id"] for u in recipients]}
                if dry_run:
                    out["sent"].append(entry)
                    continue
                title, body = _message(row, cond, state, recipients, unowned)
                metadata = {"source": "ai_owner_notifications", **tag, "state": state, "unowned": unowned,
                            "recipients": [{"user_id": u["id"], "email": u.get("email"), "role": u.get("role")}
                                           for u in recipients]}
                try:
                    gw = gw or _gateway()
                    delivery = gw.send(event_type=GATEWAY_EVENT_TYPE, severity=cond["severity"], title=title,
                                       body=body, metadata=metadata)
                except Exception as exc:  # noqa: BLE001 - not logged as sent, so the next sweep retries
                    out["errors"].append({"stage": "send", **tag, "error": str(exc)})
                    continue
                try:
                    log_id = _append(conn, row, cond, state, now_iso, recipients, unowned, delivery)
                    audit_project = row["project_id"] if table_exists(conn, "projects") and conn.execute(
                        "SELECT 1 FROM projects WHERE id = %s", (row["project_id"],)).fetchone() else None
                    # Same connection, raise_on_error: the log row and its audit row land together.
                    log_event(event_type=AUDIT_EVENT_TYPE, actor="ai_owner_notifications",
                              action=f"ai_owner.notify.{cond['trigger']}", project_id=audit_project,
                              details={"notification_id": log_id, **tag, "state": state,
                                       "severity": cond["severity"], "unowned": unowned,
                                       "recipients": entry["recipients"], "summary": cond["summary"]},
                              conn=conn, raise_on_error=True)
                except Exception as exc:  # noqa: BLE001
                    out["errors"].append({"stage": "record", **tag, "error": str(exc)})
                    try:
                        conn.rollback()
                    except Exception:  # noqa: BLE001
                        pass
                    continue
                latest[key] = {"state": state, "created_at": now_iso}
                out["sent"].append(entry)

            # Conditions that were notified and no longer hold: record the clear, so
            # their return is a fresh transition. Occurrence triggers never "clear".
            for key, last in list(latest.items()):
                if key[:2] != key_base or key in active or last["state"] == "cleared" \
                        or key[2] in OCCURRENCE_TRIGGERS:
                    continue
                tag = {"project_id": key[0], "use_case": key[1], "trigger": key[2], "subject": key[3]}
                if not dry_run:
                    try:
                        _append(conn, row, {"trigger": key[2], "subject": key[3]}, "cleared", now_iso)
                        conn.commit()
                    except Exception as exc:  # noqa: BLE001
                        out["errors"].append({"stage": "clear", **tag, "error": str(exc)})
                        try:
                            conn.rollback()
                        except Exception:  # noqa: BLE001
                            pass
                        continue
                    latest[key] = {"state": "cleared", "created_at": now_iso}
                out["cleared"].append(tag)
    finally:
        conn.close()
    return out


def status(db_path=None) -> Dict:
    """The sent-log's current state per key."""
    conn = _conn(db_path)
    try:
        latest = _latest_log(conn)
    finally:
        conn.close()
    return {"keys": len(latest),
            "open": [dict(zip(("project_id", "use_case", "trigger", "subject"), k), **v)
                     for k, v in sorted(latest.items()) if v["state"] != "cleared"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Notify AI use-case owners of breach/stale/drift/forecast (aia-act-03)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--sweep", action="store_true", help="detect and notify")
    mode.add_argument("--status", action="store_true", help="show open notified conditions")
    ap.add_argument("--dry-run", action="store_true", help="decide only: send nothing, write nothing")
    ap.add_argument("--reminder-days", type=int, default=DEFAULT_REMINDER_DAYS)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.sweep:
        result = sweep(reminder_days=args.reminder_days, dry_run=args.dry_run)
    else:
        result = status()
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    elif args.sweep:
        print(f"use cases {result['use_cases']} (owned {result['owned']}, unowned {result['unowned']}): "
              f"sent {len(result['sent'])}, suppressed {len(result['suppressed'])}, "
              f"cleared {len(result['cleared'])}, errors {len(result['errors'])}")
    else:
        print(f"{len(result['open'])} open notified condition(s) of {result['keys']}")
    return 1 if args.sweep and result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
