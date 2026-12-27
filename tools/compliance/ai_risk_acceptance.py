#!/usr/bin/env python3
# CUI // SP-CTI
"""Time-boxed AI risk acceptance: a named official accepts a risk for a limited time (aia-act-02).

When an AI use case is not fit (a failing or unknown mission metric, a failing
pre-deployment gate, drift), the person with authority has two levers: suspend it
(``tools/compliance/ai_suspension.py``, aia-act-01) or accept the risk for a limited
time. This module is the second lever:

* ``ai_risk_acceptances`` is an APPEND-ONLY ledger. Each ``accept`` / ``revoke`` is a new
  row. The state of a (project_id, use_case, scope) is its LATEST row; nothing is ever
  updated.
* Every acceptance ENDS. ``expires_at`` is required, must be in the future and may be at
  most :data:`MAX_ACCEPTANCE_DAYS` ahead. An expired acceptance is excluded at READ time
  -- no job has to run for it to lapse.
* Authority is aia-act-01's, imported rather than copied:
  :func:`tools.compliance.ai_suspension.authorize` (an active dashboard user holding one
  of its ``AUTHORITY_ROLES``, or the use case's ``owner_user_id``).
* Every accept/revoke writes an ``audit_trail`` event (``ai.risk_acceptance``) in the SAME
  transaction as the ledger row.
* An accepted risk is tracked to closure in the existing POA&M table (``poam_items``,
  written through ``poam_auto_generator``'s inserter): accept either references an
  existing item (``poam_ref``) or creates one, status ``open`` with the expiry as its
  milestone. It is deliberately NOT ``accepted_risk``: that status never lapses, and
  this acceptance does. When no POA&M item can be written the acceptance still stands,
  ``poam_ref`` is NULL, and the result's ``poam.status`` says ``unavailable`` and why.

Scope names WHAT is accepted: ``<kind>`` or ``<kind>:<detail>``, kind from
:data:`SCOPE_KINDS` (e.g. ``mission_metric:grounding_rate``, ``predeploy_gate``,
``drift``). Matching is exact.

Stable read contract (the fitness verdict, aia-ao-01, renders "accepted until
<expires_at>" from it): :func:`active_acceptances` returns a list of dicts with exactly
the keys in :data:`ACTIVE_FIELDS`, sorted by ``expires_at`` ascending; timestamps are
ISO-8601 UTC strings.

Usage:
    python -m tools.compliance.ai_risk_acceptance --accept --project-id P --use-case U \\
        --scope mission_metric:grounding_rate --actor U1 --rationale "..." --days 30
    python -m tools.compliance.ai_risk_acceptance --revoke --project-id P --use-case U \\
        --scope mission_metric:grounding_rate --actor U1 --rationale "fixed"
    python -m tools.compliance.ai_risk_acceptance --list [--project-id P --use-case U] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Union

from tools.compliance.ai_suspension import SuspensionError, _use_case, authorize
from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.compliance.ai_risk_acceptance")

TABLE = "ai_risk_acceptances"

#: The two acts the ledger records. The CHECK constraint is generated from this.
ACCEPTANCE_ACTIONS = ("accept", "revoke")

#: What may be accepted. ``scope`` is ``<kind>`` or ``<kind>:<detail>``; the kind
#: column's CHECK is generated from this.
SCOPE_KINDS = ("mission_metric", "predeploy_gate", "drift", "degradation_forecast", "stale_evidence")

#: The longest an acceptance may run. An acceptance with no end is refused.
MAX_ACCEPTANCE_DAYS = 180

#: poam_items.severity values (its CHECK); the severity of a created POA&M item.
POAM_SEVERITIES = ("critical", "high", "moderate", "low")

#: Why the actor was allowed to act (same bases as aia-act-01).
AUTHORITY_BASES = ("role", "owner")

#: audit_trail event type written for every act.
AUDIT_EVENT_TYPE = "ai.risk_acceptance"

#: poam_items.source prefix for items this module creates.
POAM_SOURCE = "ai_risk_acceptance"

#: The keys of each dict :func:`active_acceptances` returns -- a stable contract.
ACTIVE_FIELDS = ("id", "project_id", "use_case", "scope", "scope_kind", "rationale",
                 "actor_user_id", "actor_role", "authority", "expires_at", "poam_ref", "created_at")


def _in_list(values) -> str:
    return ", ".join(f"'{v}'" for v in values)


#: The table's DDL, PostgreSQL- and SQLite-valid. The migration executes exactly this.
SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS ai_risk_acceptances (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL,
    use_case      TEXT NOT NULL,
    action        TEXT NOT NULL CHECK(action IN ({_in_list(ACCEPTANCE_ACTIONS)})),
    scope         TEXT NOT NULL,
    scope_kind    TEXT NOT NULL CHECK(scope_kind IN ({_in_list(SCOPE_KINDS)})),
    rationale     TEXT NOT NULL CHECK(length(trim(rationale)) > 0),
    actor_user_id TEXT NOT NULL,
    actor_role    TEXT NOT NULL,
    authority     TEXT NOT NULL CHECK(authority IN ({_in_list(AUTHORITY_BASES)})),
    expires_at    TEXT,
    poam_ref      TEXT,
    revokes_id    TEXT,
    created_at    TEXT NOT NULL,
    classification TEXT NOT NULL DEFAULT 'CUI',
    CHECK(action <> 'accept' OR expires_at IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_ai_risk_acceptances_key
    ON ai_risk_acceptances(project_id, use_case, scope, created_at);
"""

_COLUMNS = ("id", "project_id", "use_case", "action", "scope", "scope_kind", "rationale", "actor_user_id",
            "actor_role", "authority", "expires_at", "poam_ref", "revokes_id", "created_at")


class RiskAcceptanceError(ValueError):
    """An accept/revoke request that was refused (bad input, no authority, wrong state)."""


def _conn(db_path=None):
    from tools.db.storage import get_connection

    return get_connection(db_path=str(db_path)) if db_path else get_connection()


def _utc(value: Union[datetime, str, None], what: str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise RiskAcceptanceError(f"{what} {value!r} is not an ISO-8601 timestamp") from exc
    if not isinstance(value, datetime):
        raise RiskAcceptanceError(f"{what} is required")
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _now(now=None) -> datetime:
    return datetime.now(timezone.utc) if now is None else _utc(now, "now")


def parse_scope(scope: str) -> str:
    """Validate ``scope`` and return its kind. Raises RiskAcceptanceError."""
    scope = (scope or "").strip()
    kind, _, detail = scope.partition(":")
    if kind not in SCOPE_KINDS:
        raise RiskAcceptanceError(f"scope {scope!r} must be '<kind>' or '<kind>:<detail>' with kind in {SCOPE_KINDS}")
    if _ and not detail.strip():
        raise RiskAcceptanceError(f"scope {scope!r} has an empty detail after ':'")
    return kind


# ── state ────────────────────────────────────────────────────────────────


def _table_exists(conn) -> bool:
    from tools.db.storage import table_exists

    return table_exists(conn, TABLE)


def _rows(conn, project_id: Optional[str], use_case: Optional[str]) -> List[dict]:
    sql = f"SELECT {', '.join(_COLUMNS)} FROM {TABLE}"
    params: tuple = ()
    if project_id is not None and use_case is not None:
        sql += " WHERE project_id = %s AND use_case = %s"
        params = (project_id, use_case)
    elif project_id is not None:
        sql += " WHERE project_id = %s"
        params = (project_id,)
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    rows.sort(key=lambda r: str(r["created_at"]))
    return rows


def _active(rows: List[dict], now: datetime) -> List[dict]:
    latest = {}
    for r in rows:
        latest[(r["project_id"], r["use_case"], r["scope"])] = r
    active = [r for r in latest.values()
              if r["action"] == "accept" and r["expires_at"] and _utc(str(r["expires_at"]), "expires_at") > now]
    active.sort(key=lambda r: str(r["expires_at"]))
    return [{k: r[k] for k in ACTIVE_FIELDS} for r in active]


def active_acceptances(project_id: Optional[str] = None, use_case: Optional[str] = None,
                       now=None, db_path=None) -> List[dict]:
    """The acceptances in force at ``now`` (default: the current time).

    Filtered to a project and/or use case when given. An expired acceptance, and one
    whose latest row is a revoke, is excluded. Returns [] when the ledger table does not
    exist. Each item has exactly the keys in :data:`ACTIVE_FIELDS`; sorted by expiry.
    """
    conn = _conn(db_path)
    try:
        if not _table_exists(conn):
            return []
        return _active(_rows(conn, project_id, use_case), _now(now))
    finally:
        conn.close()


def is_accepted(project_id: str, use_case: str, scope: str, now=None, db_path=None) -> bool:
    """True when an unexpired, unrevoked acceptance of exactly ``scope`` is in force."""
    scope = (scope or "").strip()
    return any(a["scope"] == scope for a in active_acceptances(project_id, use_case, now=now, db_path=db_path))


def history(project_id: str, use_case: str, db_path=None) -> List[dict]:
    """Every ledger row for the use case, oldest first."""
    conn = _conn(db_path)
    try:
        return _rows(conn, project_id, use_case)
    finally:
        conn.close()


# ── POA&M link ───────────────────────────────────────────────────────────


def _existing_poam(conn, project_id: str, poam_ref: str) -> Optional[dict]:
    from tools.db.storage import table_exists

    if not table_exists(conn, "poam_items"):
        raise RiskAcceptanceError(f"poam_ref {poam_ref!r} given but this database has no poam_items table")
    row = conn.execute(
        "SELECT id, project_id, weakness_id, status FROM poam_items WHERE project_id = %s AND "
        "(CAST(id AS TEXT) = %s OR weakness_id = %s)", (project_id, poam_ref, poam_ref),
    ).fetchone()
    return dict(row) if row else None


def _create_poam(conn, acceptance_id: str, project_id: str, use_case: str, scope: str, rationale: str,
                 actor_user_id: str, expires_at: datetime, severity: str) -> dict:
    """Create the POA&M item for an acceptance. Never raises: reports ``unavailable``."""
    from tools.db.storage import table_exists

    if not table_exists(conn, "poam_items"):
        return {"status": "unavailable", "poam_ref": None, "reason": "this database has no poam_items table"}
    weakness_id = f"AIRA-{acceptance_id}"
    item = {
        "project_id": project_id,
        "weakness_id": weakness_id,
        "weakness_description": f"AI use case '{use_case}': risk accepted for {scope} -- {rationale}",
        "severity": severity,
        "source": f"{POAM_SOURCE}:{scope}",
        "control_id": None,
        "status": "open",
        "corrective_action": (f"Risk accepted by {actor_user_id} until {expires_at.date().isoformat()} "
                              f"(ai_risk_acceptances {acceptance_id}); remediate {scope} before then "
                              f"or suspend the AI system."),
        "milestone_date": expires_at.date().isoformat(),
        "responsible_party": actor_user_id,
        "resources_required": None,
    }
    try:
        from tools.compliance import poam_auto_generator
        from tools.db.storage import is_pg

        # A failed INSERT aborts a PostgreSQL transaction; the savepoint keeps the
        # acceptance writable when the POA&M write is refused. SQLite needs none (a
        # failed statement leaves the transaction usable) and must not get one: with
        # no transaction open yet, RELEASE of an outermost savepoint COMMITS, which
        # would land the POA&M item even if the acceptance then rolled back.
        savepoint = is_pg(conn)
        if savepoint:
            conn.execute("SAVEPOINT ai_risk_poam")
        try:
            poam_auto_generator._insert_poam_item(conn, item)
            row = conn.execute("SELECT id FROM poam_items WHERE project_id = %s AND weakness_id = %s",
                               (project_id, weakness_id)).fetchone()
        except Exception:
            if savepoint:
                conn.execute("ROLLBACK TO SAVEPOINT ai_risk_poam")
            raise
        finally:
            if savepoint:
                conn.execute("RELEASE SAVEPOINT ai_risk_poam")
    except Exception as exc:  # noqa: BLE001 - reported in the result, never swallowed
        logger.warning("ai_risk_acceptance: POA&M item not created for %s: %s", acceptance_id, exc)
        return {"status": "unavailable", "poam_ref": None, "reason": f"POA&M insert failed: {exc}"}
    ref = str(dict(row)["id"]) if row else None
    if ref is None:
        return {"status": "unavailable", "poam_ref": None, "reason": "POA&M item written but not found again"}
    return {"status": "created", "poam_ref": ref, "weakness_id": weakness_id}


# ── acts ─────────────────────────────────────────────────────────────────


def _authorize(conn, project_id: str, use_case: str, actor_user_id: str, act: str):
    uc = _use_case(conn, project_id, use_case)
    if uc is None:
        raise RiskAcceptanceError(f"no ai_use_case_inventory row '{use_case}' in project '{project_id}'")
    try:
        return authorize(conn, uc, actor_user_id, act=act)
    except SuspensionError as exc:
        raise RiskAcceptanceError(str(exc)) from exc


def _write(conn, row: dict, details: dict) -> None:
    from tools.audit.audit_logger import log_event

    conn.execute(
        f"INSERT INTO {TABLE} ({', '.join(_COLUMNS)}) VALUES ({', '.join(['%s'] * len(_COLUMNS))})",
        tuple(row[c] for c in _COLUMNS),
    )
    # audit_trail.project_id REFERENCES projects(id); the inventory's does not (see aia-act-01).
    audit_project = row["project_id"] if conn.execute(
        "SELECT 1 FROM projects WHERE id = %s", (row["project_id"],)).fetchone() else None
    # Same connection, raise_on_error: the ledger row (and any POA&M item) commits with
    # the audit row, or everything rolls back.
    log_event(
        event_type=AUDIT_EVENT_TYPE,
        actor=row["actor_user_id"],
        action=f"ai_risk.{row['action']}",
        project_id=audit_project,
        details=details,
        conn=conn,
        raise_on_error=True,
    )


def _require(project_id, use_case, actor_user_id, rationale, what: str) -> str:
    if not project_id or not use_case or not actor_user_id:
        raise RiskAcceptanceError("project_id, use_case and actor_user_id are all required")
    rationale = (rationale or "").strip()
    if not rationale:
        raise RiskAcceptanceError(f"a rationale is required to {what}")
    return rationale


def accept(project_id: str, use_case: str, scope: str, actor_user_id: str, rationale: str,
           expires_at: Union[datetime, str, None] = None, poam_ref: Optional[str] = None,
           severity: str = "moderate", now=None, db_path=None) -> dict:
    """Accept ``scope``'s risk on an AI use case until ``expires_at``.

    Refused without authority, rationale or expiry, with an expiry not in the future or
    more than MAX_ACCEPTANCE_DAYS ahead, or while an acceptance of the same scope is in
    force. ``poam_ref`` references an existing POA&M item (by id or weakness_id) of the
    project; otherwise one is created. Returns the ledger row plus ``poam`` (status
    ``created`` | ``referenced`` | ``unavailable``, and ``reason`` when unavailable).
    """
    rationale = _require(project_id, use_case, actor_user_id, rationale, "accept a risk")
    scope = (scope or "").strip()
    kind = parse_scope(scope)
    if expires_at is None or (isinstance(expires_at, str) and not expires_at.strip()):
        raise RiskAcceptanceError("expires_at is required: an acceptance without an end is refused")
    at = _now(now)
    expiry = _utc(expires_at, "expires_at")
    if expiry <= at:
        raise RiskAcceptanceError(f"expires_at {expiry.isoformat()} is not in the future")
    if expiry > at + timedelta(days=MAX_ACCEPTANCE_DAYS):
        raise RiskAcceptanceError(
            f"expires_at {expiry.isoformat()} is beyond the {MAX_ACCEPTANCE_DAYS}-day maximum")
    if severity not in POAM_SEVERITIES:
        raise RiskAcceptanceError(f"severity {severity!r} must be one of {POAM_SEVERITIES}")

    conn = _conn(db_path)
    try:
        actor_role, authority = _authorize(conn, project_id, use_case, actor_user_id, "accept risk for")
        for a in _active(_rows(conn, project_id, use_case), at):
            if a["scope"] == scope:
                raise RiskAcceptanceError(
                    f"'{scope}' on '{use_case}' is already accepted until {a['expires_at']}; revoke it first")

        entry_id = str(uuid.uuid4())
        if poam_ref:
            found = _existing_poam(conn, project_id, str(poam_ref).strip())
            if found is None:
                raise RiskAcceptanceError(f"no poam_items row {poam_ref!r} in project '{project_id}'")
            poam = {"status": "referenced", "poam_ref": str(found["id"]), "weakness_id": found["weakness_id"]}
        else:
            poam = _create_poam(conn, entry_id, project_id, use_case, scope, rationale, actor_user_id,
                                expiry, severity)
        row = {"id": entry_id, "project_id": project_id, "use_case": use_case, "action": "accept",
               "scope": scope, "scope_kind": kind, "rationale": rationale, "actor_user_id": actor_user_id,
               "actor_role": actor_role, "authority": authority, "expires_at": expiry.isoformat(),
               "poam_ref": poam["poam_ref"], "revokes_id": None, "created_at": at.isoformat()}
        _write(conn, row, {"acceptance_id": entry_id, "project_id": project_id, "use_case": use_case,
                           "scope": scope, "actor_role": actor_role, "authority": authority,
                           "rationale": rationale, "expires_at": row["expires_at"], "poam": poam})
    finally:
        conn.close()
    return {**row, "poam": poam}


def revoke(project_id: str, use_case: str, scope: str, actor_user_id: str, rationale: str,
           now=None, db_path=None) -> dict:
    """End the acceptance of ``scope`` in force on an AI use case before it expires."""
    rationale = _require(project_id, use_case, actor_user_id, rationale, "revoke a risk acceptance")
    scope = (scope or "").strip()
    kind = parse_scope(scope)
    at = _now(now)
    conn = _conn(db_path)
    try:
        actor_role, authority = _authorize(conn, project_id, use_case, actor_user_id, "revoke risk acceptance for")
        current = next((a for a in _active(_rows(conn, project_id, use_case), at) if a["scope"] == scope), None)
        if current is None:
            raise RiskAcceptanceError(f"no acceptance of '{scope}' on '{use_case}' is in force; nothing to revoke")
        row = {"id": str(uuid.uuid4()), "project_id": project_id, "use_case": use_case, "action": "revoke",
               "scope": scope, "scope_kind": kind, "rationale": rationale, "actor_user_id": actor_user_id,
               "actor_role": actor_role, "authority": authority, "expires_at": None,
               "poam_ref": current["poam_ref"], "revokes_id": current["id"], "created_at": at.isoformat()}
        _write(conn, row, {"acceptance_id": row["id"], "revokes_id": current["id"], "project_id": project_id,
                           "use_case": use_case, "scope": scope, "actor_role": actor_role,
                           "authority": authority, "rationale": rationale, "poam_ref": current["poam_ref"]})
    finally:
        conn.close()
    return row


# ── CLI ──────────────────────────────────────────────────────────────────


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--accept", action="store_true")
    mode.add_argument("--revoke", action="store_true")
    mode.add_argument("--list", action="store_true", help="acceptances in force now")
    parser.add_argument("--project-id")
    parser.add_argument("--use-case")
    parser.add_argument("--scope", help=f"<kind>[:<detail>], kind in {SCOPE_KINDS}")
    parser.add_argument("--actor", help="dashboard_users id of the person acting")
    parser.add_argument("--rationale", "--reason", dest="rationale")
    expiry = parser.add_mutually_exclusive_group()
    expiry.add_argument("--expires-at", help="ISO-8601 timestamp")
    expiry.add_argument("--days", type=int, help=f"expire this many days from now (max {MAX_ACCEPTANCE_DAYS})")
    parser.add_argument("--poam-ref", help="existing poam_items id or weakness_id to link instead of creating one")
    parser.add_argument("--severity", default="moderate", choices=POAM_SEVERITIES)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.list:
            result = active_acceptances(args.project_id, args.use_case)
        elif args.accept:
            expires = args.expires_at
            if args.days is not None:
                expires = datetime.now(timezone.utc) + timedelta(days=args.days)
            result = accept(args.project_id, args.use_case, args.scope, args.actor, args.rationale,
                            expires_at=expires, poam_ref=args.poam_ref, severity=args.severity)
        else:
            result = revoke(args.project_id, args.use_case, args.scope, args.actor, args.rationale)
    except RiskAcceptanceError as exc:
        print(json.dumps({"error": str(exc)}) if args.json else f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, default=str) if args.json else json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
