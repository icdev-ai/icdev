#!/usr/bin/env python3
# CUI // SP-CTI
"""Per-AI-system suspend: a named person has the authority to act when a system is not fit (aia-act-01).

Before this the only lever was ``tools/autonomy/kill_switch.py`` -- global (all
autonomy at once), with no actor, no RBAC and no tie to any AI system. This adds a
per-use-case lever, anchored on an ``ai_use_case_inventory`` row:

* ``ai_system_suspensions`` is an APPEND-ONLY ledger. Each ``suspend`` / ``resume`` is a
  new row carrying who acted, under which role and why. The current state of a use case
  is its LATEST row; nothing is ever updated, so the history of every decision stays.
* Only a person with authority may act: an ACTIVE ``dashboard_users`` row whose role is
  in :data:`AUTHORITY_ROLES`, or the use case's own ``owner_user_id`` (aia-fit-01).
  Anyone else is refused with the reason.
* Every suspend/resume writes an ``audit_trail`` event (``ai.system_suspension``) in the
  SAME transaction as the ledger row: both land or neither does.
* ``tools/llm/router.py`` refuses a call whose ``function`` belongs to a suspended use
  case (``llm_functions_json``), raising ``AISystemSuspendedError``.

Router functions are global names, so a suspension of use case U in project P refuses
U's functions for every caller of the router -- the router has no project context, and
a suspension that a different caller could walk around would not be one.

Usage:
    python -m tools.compliance.ai_suspension --suspend --project-id P --use-case U \\
        --actor U1 --reason "eval pass rate fell below threshold"
    python -m tools.compliance.ai_suspension --resume  --project-id P --use-case U --actor U1 --reason "..."
    python -m tools.compliance.ai_suspension --status [--project-id P --use-case U] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple

from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.compliance.ai_suspension")

TABLE = "ai_system_suspensions"

#: The two acts the ledger records. The CHECK constraint is generated from this.
SUSPENSION_ACTIONS = ("suspend", "resume")

#: Dashboard roles that may suspend or resume ANY AI system. Must stay a subset of
#: tools/dashboard/auth.py::VALID_DASHBOARD_ROLES (pinned by the tests). There is no
#: 'caio' dashboard role, so none is invented here; the use case's named owner can act
#: on their own system whatever their role.
AUTHORITY_ROLES = ("ao", "issm", "isso", "admin")

#: Why the actor was allowed to act: by holding an authority role, or by being the
#: use case's named owner.
AUTHORITY_BASES = ("role", "owner")

#: audit_trail event type written for every act (admitted by the migration that
#: creates the table, so the two cannot exist apart).
AUDIT_EVENT_TYPE = "ai.system_suspension"

#: How long the router may serve the suspended-function map from memory.
CACHE_TTL_SECONDS = 30.0


def _in_list(values) -> str:
    return ", ".join(f"'{v}'" for v in values)


#: The table's DDL, PostgreSQL- and SQLite-valid. The migration executes exactly this.
SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS ai_system_suspensions (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL,
    use_case      TEXT NOT NULL,
    action        TEXT NOT NULL CHECK(action IN ({_in_list(SUSPENSION_ACTIONS)})),
    actor_user_id TEXT NOT NULL,
    actor_role    TEXT NOT NULL,
    authority     TEXT NOT NULL CHECK(authority IN ({_in_list(AUTHORITY_BASES)})),
    reason        TEXT NOT NULL CHECK(length(trim(reason)) > 0),
    created_at    TEXT NOT NULL,
    classification TEXT NOT NULL DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_ai_system_suspensions_key
    ON ai_system_suspensions(project_id, use_case, created_at);
"""


class SuspensionError(ValueError):
    """A suspend/resume request that was refused (bad input, no authority, wrong state)."""


class SuspensionLookupError(RuntimeError):
    """The suspension ledger could not be read (and the table is not simply absent)."""


def _conn(db_path=None):
    from tools.db.storage import get_connection

    return get_connection(db_path=str(db_path)) if db_path else get_connection()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── state ────────────────────────────────────────────────────────────────


def _latest_rows(conn, project_id: Optional[str] = None, use_case: Optional[str] = None) -> Dict[Tuple[str, str], dict]:
    """The latest ledger row per (project_id, use_case). Ordering is done in Python."""
    sql = f"SELECT id, project_id, use_case, action, actor_user_id, actor_role, authority, reason, created_at FROM {TABLE}"
    params: tuple = ()
    if project_id is not None and use_case is not None:
        sql += " WHERE project_id = %s AND use_case = %s"
        params = (project_id, use_case)
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    rows.sort(key=lambda r: str(r["created_at"]))
    latest: Dict[Tuple[str, str], dict] = {}
    for r in rows:
        latest[(r["project_id"], r["use_case"])] = r
    return latest


def current_state(project_id: str, use_case: str, db_path=None) -> Optional[dict]:
    """The latest ledger row for the use case, or None if it was never suspended."""
    conn = _conn(db_path)
    try:
        from tools.db.storage import table_exists

        if not table_exists(conn, TABLE):
            return None
        return _latest_rows(conn, project_id, use_case).get((project_id, use_case))
    finally:
        conn.close()


def is_suspended(project_id: str, use_case: str, db_path=None) -> bool:
    """True when the use case's latest ledger row is a suspend."""
    row = current_state(project_id, use_case, db_path=db_path)
    return bool(row and row["action"] == "suspend")


def history(project_id: str, use_case: str, db_path=None) -> list:
    """Every ledger row for the use case, oldest first."""
    conn = _conn(db_path)
    try:
        rows = conn.execute(
            f"SELECT * FROM {TABLE} WHERE project_id = %s AND use_case = %s",
            (project_id, use_case),
        ).fetchall()
    finally:
        conn.close()
    return sorted((dict(r) for r in rows), key=lambda r: str(r["created_at"]))


# ── authority ────────────────────────────────────────────────────────────


def _use_case(conn, project_id: str, use_case: str) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM ai_use_case_inventory WHERE project_id = %s AND name = %s",
        (project_id, use_case),
    ).fetchone()
    return dict(row) if row else None


def _functions_of(use_case_row: dict) -> list:
    raw = use_case_row.get("llm_functions_json")
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [str(f) for f in value] if isinstance(value, list) else []


def authorize(conn, use_case_row: dict, actor_user_id: str, act: str = "suspend or resume") -> Tuple[str, str]:
    """Return (actor_role, authority) or raise SuspensionError naming why not.

    ``act`` only words the refusal; the rule is the same for every act that reuses it
    (aia-act-02 risk acceptance calls this with ``act="accept risk for"``).
    """
    user = conn.execute(
        "SELECT id, role, status FROM dashboard_users WHERE id = %s", (actor_user_id,)
    ).fetchone()
    if not user:
        raise SuspensionError(f"actor '{actor_user_id}' is not a dashboard user; no authority to act")
    user = dict(user)
    if user.get("status") != "active":
        raise SuspensionError(f"actor '{actor_user_id}' is {user.get('status')!r}, not active; no authority to act")
    role = user.get("role") or ""
    if role in AUTHORITY_ROLES:
        return role, "role"
    if use_case_row.get("owner_user_id") and use_case_row["owner_user_id"] == actor_user_id:
        return role, "owner"
    raise SuspensionError(
        f"actor '{actor_user_id}' (role {role!r}) may not {act} "
        f"'{use_case_row.get('name')}': requires a role in {AUTHORITY_ROLES} or to be its owner_user_id"
    )


# ── acts ─────────────────────────────────────────────────────────────────


def _act(action: str, project_id: str, use_case: str, actor_user_id: str, reason: str, db_path=None) -> dict:
    if action not in SUSPENSION_ACTIONS:
        raise SuspensionError(f"unknown action {action!r}")
    reason = (reason or "").strip()
    if not reason:
        raise SuspensionError(f"a reason is required to {action} an AI system")
    if not project_id or not use_case or not actor_user_id:
        raise SuspensionError("project_id, use_case and actor_user_id are all required")

    from tools.audit.audit_logger import log_event

    conn = _conn(db_path)
    try:
        uc = _use_case(conn, project_id, use_case)
        if uc is None:
            raise SuspensionError(f"no ai_use_case_inventory row '{use_case}' in project '{project_id}'")
        actor_role, authority = authorize(conn, uc, actor_user_id)

        latest = _latest_rows(conn, project_id, use_case).get((project_id, use_case))
        suspended_now = bool(latest and latest["action"] == "suspend")
        if action == "suspend" and suspended_now:
            raise SuspensionError(f"'{use_case}' is already suspended (by {latest['actor_role']} at {latest['created_at']})")
        if action == "resume" and not suspended_now:
            raise SuspensionError(f"'{use_case}' is not suspended; nothing to resume")

        entry_id = str(uuid.uuid4())
        created_at = _now()
        conn.execute(
            f"""INSERT INTO {TABLE}
                (id, project_id, use_case, action, actor_user_id, actor_role, authority, reason, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (entry_id, project_id, use_case, action, actor_user_id, actor_role, authority, reason, created_at),
        )
        functions = _functions_of(uc)
        # audit_trail.project_id REFERENCES projects(id) and the inventory's does not:
        # an inventory row for a project not in `projects` would fail that FK and, with
        # raise_on_error, refuse the act. The project id is always kept in details.
        audit_project = project_id if conn.execute(
            "SELECT 1 FROM projects WHERE id = %s", (project_id,)).fetchone() else None
        # Same connection, raise_on_error: log_event commits the ledger row with the
        # audit row, or rolls both back. An unaudited suspend/resume cannot stand.
        log_event(
            event_type=AUDIT_EVENT_TYPE,
            actor=actor_user_id,
            action=f"ai_system.{action}",
            project_id=audit_project,
            details={"suspension_id": entry_id, "project_id": project_id, "use_case": use_case, "actor_role": actor_role,
                     "authority": authority, "reason": reason, "llm_functions": functions},
            conn=conn,
            raise_on_error=True,
        )
    finally:
        conn.close()
    invalidate_cache()
    return {"id": entry_id, "project_id": project_id, "use_case": use_case, "action": action,
            "actor_user_id": actor_user_id, "actor_role": actor_role, "authority": authority,
            "reason": reason, "created_at": created_at, "llm_functions": functions}


def suspend(project_id: str, use_case: str, actor_user_id: str, reason: str, db_path=None) -> dict:
    """Suspend an AI use case: the router refuses its llm functions until resumed."""
    return _act("suspend", project_id, use_case, actor_user_id, reason, db_path=db_path)


def resume(project_id: str, use_case: str, actor_user_id: str, reason: str, db_path=None) -> dict:
    """Resume a suspended AI use case."""
    return _act("resume", project_id, use_case, actor_user_id, reason, db_path=db_path)


# ── router lookup ────────────────────────────────────────────────────────


def _read_suspended_function_map(db_path=None) -> Dict[str, dict]:
    """function -> {project_id, use_case, actor_role, actor_user_id, reason, created_at}.

    Returns {} when the ledger table does not exist (a database that has not run the
    migration has suspended nothing). Raises SuspensionLookupError on any other failure.
    """
    from tools.db.storage import table_exists

    try:
        conn = _conn(db_path)
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides the fail mode
        raise SuspensionLookupError(f"cannot connect: {exc}") from exc
    try:
        if not table_exists(conn, TABLE):
            return {}
        suspended = {k: r for k, r in _latest_rows(conn).items() if r["action"] == "suspend"}
        result: Dict[str, dict] = {}
        for (project_id, use_case), row in suspended.items():
            uc = _use_case(conn, project_id, use_case) or {}
            for fn in _functions_of(uc):
                result.setdefault(fn, {k: row[k] for k in (
                    "project_id", "use_case", "actor_role", "actor_user_id", "reason", "created_at")})
        return result
    except SuspensionLookupError:
        raise
    except Exception as exc:  # noqa: BLE001 - see above
        raise SuspensionLookupError(str(exc)) from exc
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


_cache_lock = threading.Lock()
_cache: dict = {"map": None, "fetched_at": 0.0, "last_good": {}, "degraded": False}


def invalidate_cache() -> None:
    """Drop the in-process cache so the next lookup re-reads the ledger."""
    with _cache_lock:
        _cache["map"] = None
        _cache["fetched_at"] = 0.0


def suspended_function_map(db_path=None) -> Dict[str, dict]:
    """Cached map of router function -> the suspension that refuses it.

    Fail mode, decided per case:

    * table ABSENT -> {} (fail open). A database without the migration cannot hold a
      suspension, so there is nothing to enforce; refusing every LLM call there would
      turn a missing migration into a platform outage.
    * any other READ ERROR -> the map from the LAST SUCCESSFUL read (fail closed for
      exactly the functions known to be suspended). A transient DB error must not lift
      a suspension a named person imposed -- a control that silently fails open is
      believed in while doing nothing. Nor may it block every function, most of which
      no one suspended. A process that has never read successfully gets {} and an
      ERROR log: it has no suspension it could know of.

    A degraded result is cached for the TTL too, so a dead database costs one attempt
    per TTL rather than one per LLM call.
    """
    with _cache_lock:
        if _cache["map"] is not None and (time.monotonic() - _cache["fetched_at"]) < CACHE_TTL_SECONDS:
            return _cache["map"]
    try:
        fresh = _read_suspended_function_map(db_path=db_path)
        degraded = False
    except SuspensionLookupError as exc:
        with _cache_lock:
            fresh = dict(_cache["last_good"])
        degraded = True
        logger.error(
            "ai_suspension: suspension ledger unreadable (%s); enforcing the %d function(s) "
            "suspended at the last successful read", exc, len(fresh),
        )
    with _cache_lock:
        _cache["map"] = fresh
        _cache["fetched_at"] = time.monotonic()
        _cache["degraded"] = degraded
        if not degraded:
            _cache["last_good"] = dict(fresh)
    return fresh


def suspended_functions(db_path=None) -> set:
    """The router ``llm_function`` names belonging to currently suspended use cases."""
    return set(suspended_function_map(db_path=db_path))


# ── CLI ──────────────────────────────────────────────────────────────────


def _status(project_id: Optional[str], use_case: Optional[str]) -> dict:
    if project_id and use_case:
        row = current_state(project_id, use_case)
        return {"project_id": project_id, "use_case": use_case,
                "suspended": bool(row and row["action"] == "suspend"), "latest": row}
    invalidate_cache()
    return {"suspended_functions": suspended_function_map(), "degraded": _cache["degraded"]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--suspend", action="store_true")
    mode.add_argument("--resume", action="store_true")
    mode.add_argument("--status", action="store_true")
    parser.add_argument("--project-id")
    parser.add_argument("--use-case")
    parser.add_argument("--actor", help="dashboard_users id of the person acting")
    parser.add_argument("--reason")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.status:
            result = _status(args.project_id, args.use_case)
        else:
            fn = suspend if args.suspend else resume
            result = fn(args.project_id, args.use_case, args.actor, args.reason)
    except SuspensionError as exc:
        print(json.dumps({"error": str(exc)}) if args.json else f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, default=str) if args.json else json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
