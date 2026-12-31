# CUI // SP-CTI
"""Network Design Canvas — Blueprint helper functions."""

import json
import re
import uuid
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timezone
from functools import wraps
from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.network.blueprint_helpers")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _row_to_dict(row):
    if row is None:
        return {}
    return dict(row) if hasattr(row, "keys") else {}


# ── Backend-aware existence probes ─────────────────────────────────────────────
# Runtime routes probe table/column existence repeatedly per request. The old
# per-file `SELECT name FROM sqlite_master ...` was SQLite-dialect SQL that only
# worked on PostgreSQL because the storage translate layer regex-rewrites
# sqlite_master; that is fragile. These shared helpers branch explicitly on the
# backend (PG → information_schema, SQLite → sqlite_master / PRAGMA) and cache
# only POSITIVE results process-wide: once a table/column is known to exist it
# never disappears, so caching True is safe. Negatives are NEVER cached —
# migrations and ensure-paths create tables/columns while the process is up, so
# a probe that ran before creation must re-probe rather than latch "absent".
_TABLE_EXISTS_CACHE: dict = {}
_COL_EXISTS_CACHE: dict = {}


def _conn_backend(conn) -> str:
    """Return 'postgresql' or 'sqlite' for a connection, via the canonical is_pg."""
    try:
        from tools.db.storage import is_pg

        return "postgresql" if is_pg(conn) else "sqlite"
    except Exception:
        # Fall back to the connection's own marker; default sqlite.
        return "postgresql" if getattr(conn, "_backend", "sqlite") == "postgresql" else "sqlite"


def table_exists(conn, name: str) -> bool:
    """Backend-aware table existence check with a positive-only cache.

    Only True results are cached (keyed by (backend, table_name)): a table that
    exists never disappears, so the probe can be skipped thereafter. A negative
    is never cached — tables can be created later in-process (migrations,
    ensure-paths) — so absence always re-probes.
    """
    backend = _conn_backend(conn)
    key = (backend, name)
    if _TABLE_EXISTS_CACHE.get(key):
        return True
    if backend == "postgresql":
        row = conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = %s",
            (name,),
        ).fetchone()
    else:
        # pg-portability: sqlite-only path — explicit backend branch (PG branch
        # above uses information_schema); wraps the shared probe semantics with a
        # positive-only per-request cache.
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = %s",
            (name,),
        ).fetchone()
    exists = row is not None
    if exists:
        _TABLE_EXISTS_CACHE[key] = True
    return exists


def col_exists(conn, table: str, col: str) -> bool:
    """Backend-aware column existence check with a positive-only cache.

    Only True results are cached (keyed by (backend, table, col)): a column that
    exists never disappears. A negative is never cached — columns can be added
    later in-process (migrations) — so absence always re-probes. PG uses
    information_schema.columns; SQLite uses PRAGMA table_info.
    """
    backend = _conn_backend(conn)
    key = (backend, table, col)
    if _COL_EXISTS_CACHE.get(key):
        return True
    if backend == "postgresql":
        row = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s AND column_name = %s",
            (table, col),
        ).fetchone()
        exists = row is not None
    else:
        # pg-portability: sqlite-only path — explicit backend branch (PG branch
        # above uses information_schema.columns).
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]  # noqa: S608
        exists = col in cols
    if exists:
        _COL_EXISTS_CACHE[key] = True
    return exists


# ── Parsed-graph LRU cache (ndc-perf-02) ───────────────────────────────────────
# `topologies.graph_json` is a large JSON blob that runtime routes json.loads
# ~126 times (a dashboard EOL loop parses up to 20 blobs per render; the IQE
# node/edge adapters parse the same blob twice per query; the enricher re-parses
# on every call). Parsing large blobs repeatedly is pure waste when the row has
# not changed. This bounded module-level LRU memoizes the parse keyed by
# (topo_id, updated_at): because `updated_at` is bumped on every save, a stale
# entry can never be served — its key simply stops matching and the entry ages
# out. `invalidate_parsed_graph()` is a belt-and-suspenders hook for the rare
# same-timestamp save.
#
# MUTATION-SAFETY CONTRACT: the cached dict is SHARED. Callers MUST treat the
# returned value as read-only. Sites that mutate the graph (e.g. the enricher
# rebuilds nodes and rewrites device config) MUST pass ``copy=True`` to receive
# a private deepcopy; mutating the shared object would corrupt every concurrent
# reader. Read-only sites (dashboard EOL loop, IQE adapters) take the shared
# object directly to avoid the copy cost.
_PARSED_GRAPH_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_PARSED_GRAPH_MAX = 64
_PARSED_GRAPH_STATS = {"hits": 0, "misses": 0, "evictions": 0}


def _scalar(row, key, idx):
    """Read a column from a StorageConnection row (dict-like or tuple)."""
    if row is None:
        return None
    if hasattr(row, "keys"):
        return row[key]
    return row[idx]


def parse_graph_json(raw):
    """Parse a ``graph_json`` column into a graph dict, never raising.

    ``json.loads`` returns whatever JSON type the column holds, and a decode
    that SUCCEEDS can still yield a str/list/None — a double-encoded blob
    (``'"{\\"nodes\\":[]}"'``) decodes to a str. Callers then do
    ``graph.get("nodes")`` and the request dies with ``AttributeError: 'str'
    object has no attribute 'get'``. One such row (written 2026-07-18) made
    ``GET /network/`` return 500 for ~4 weeks, because the index renders every
    topology in one loop and a single bad row takes down the whole page.

    Guarding only the decode is not enough; the RESULT has to be type-checked.
    Returns an empty graph for anything that is not a dict.
    """
    try:
        parsed = json.loads(raw or '{"nodes":[],"edges":[]}')
    except (ValueError, TypeError):
        return {"nodes": [], "edges": []}
    if not isinstance(parsed, dict):
        return {"nodes": [], "edges": []}
    return parsed


def get_parsed_graph(conn, topo_id, copy: bool = False):
    """Return the parsed ``graph_json`` dict for a topology, memoized.

    Fetches ``updated_at`` (cheap PK lookup) on every call to key the cache;
    ``graph_json`` is fetched and parsed ONLY on a miss. The cache is keyed by
    (topo_id, updated_at) so a saved topology (which bumps ``updated_at``)
    naturally misses and re-parses — stale data can never be served.

    Args:
        conn: A canvas StorageConnection (``get_connection()`` / canvas conn).
        topo_id: Topology primary key.
        copy: When True return a private ``deepcopy`` safe to mutate. Default
            False returns the SHARED cached object — the caller MUST NOT mutate
            it (see the module contract above).

    Returns:
        The parsed graph dict, or ``None`` if the topology row does not exist.
    """
    stamp_row = conn.execute(
        "SELECT updated_at FROM topologies WHERE id = %s", (topo_id,)
    ).fetchone()
    if stamp_row is None:
        return None
    updated_at = _scalar(stamp_row, "updated_at", 0)
    key = (topo_id, updated_at)

    cached = _PARSED_GRAPH_CACHE.get(key)
    if cached is not None:
        _PARSED_GRAPH_CACHE.move_to_end(key)
        _PARSED_GRAPH_STATS["hits"] += 1
        return deepcopy(cached) if copy else cached

    # Miss — fetch the blob and parse it exactly once.
    row = conn.execute(
        "SELECT graph_json FROM topologies WHERE id = %s", (topo_id,)
    ).fetchone()
    if row is None:
        return None
    raw = _scalar(row, "graph_json", 0)
    parsed = parse_graph_json(raw)
    _PARSED_GRAPH_STATS["misses"] += 1
    _PARSED_GRAPH_CACHE[key] = parsed
    _PARSED_GRAPH_CACHE.move_to_end(key)
    while len(_PARSED_GRAPH_CACHE) > _PARSED_GRAPH_MAX:
        _PARSED_GRAPH_CACHE.popitem(last=False)
        _PARSED_GRAPH_STATS["evictions"] += 1
    return deepcopy(parsed) if copy else parsed


def invalidate_parsed_graph(topo_id) -> int:
    """Drop every cached parse for a topology (all ``updated_at`` variants).

    Called from graph-save routes for same-timestamp-save safety. Returns the
    number of entries removed.
    """
    stale = [k for k in _PARSED_GRAPH_CACHE if k[0] == topo_id]
    for k in stale:
        _PARSED_GRAPH_CACHE.pop(k, None)
    return len(stale)


def parsed_graph_cache_stats() -> dict:
    """Lightweight debug hook — current cache effectiveness counters."""
    return {
        **_PARSED_GRAPH_STATS,
        "size": len(_PARSED_GRAPH_CACHE),
        "max": _PARSED_GRAPH_MAX,
    }


def parsed_graph_cache_clear() -> None:
    """Reset cache + counters (test isolation; not used in runtime paths)."""
    _PARSED_GRAPH_CACHE.clear()
    _PARSED_GRAPH_STATS.update(hits=0, misses=0, evictions=0)


def _normalize_sop_step(step: dict) -> dict:
    """Normalize any SOP step schema variant to a canonical dict.

    Three schemas exist in ndc_sops.steps:
      A) {number, action, verify, rollback, time_est}           — most seed_sops SOPs
      B) {order, action, verify, rollback, estimated_time_min}  — E2E test SOPs
      C) {number, title, actions:[{label,command}],             — DoD/cloud SOPs
          verification:[{command,expected_output}], time_est}

    Returns: {number, text, verify, time_est, rollback}
    """
    # Step number
    number = step.get("number") or step.get("order") or ""

    # Action text: Schema A/B → 'action' string; Schema C → 'title' string or first action label
    text = step.get("action") or step.get("title") or ""
    if not text:
        actions = step.get("actions") or []
        parts = []
        for a in actions:
            if isinstance(a, dict):
                parts.append(a.get("label") or a.get("command") or "")
            elif isinstance(a, str):
                parts.append(a)
        text = "; ".join(p for p in parts if p)

    # Verification text: Schema A/B → 'verify' string; Schema C → verification[0].expected_output
    verify = step.get("verify") or ""
    if not verify:
        verif = step.get("verification") or []
        if isinstance(verif, list) and verif:
            first = verif[0]
            verify = (first.get("expected_output") or first.get("expected_result") or "") \
                if isinstance(first, dict) else str(first)
        elif isinstance(verif, str):
            verify = verif

    # Time estimate
    time_est = step.get("time_est") or step.get("estimated_time_min") or ""
    if isinstance(time_est, (int, float)):
        time_est = f"{int(time_est)}m"

    return {
        "number": number,
        "text": str(text),
        "verify": str(verify),
        "time_est": str(time_est),
        "rollback": str(step.get("rollback") or ""),
    }


#: R24: the actor recorded for an audit written outside any request (a CLI, a
#: reflex, an import job) -- said explicitly, never left blank or guessed.
SYSTEM_ACTOR = "system"
#: R24: a request with no verified identity (should not reach a login-gated route).
UNAUTHENTICATED_ACTOR = "unauthenticated"


def _audit_actor() -> str:
    """WHO did it: the verified user in a request (``authenticated_user_id()``),
    ``system`` outside one. Never anything from the request body."""
    try:
        from flask import has_request_context
    except ImportError:  # pragma: no cover - flask is a hard dependency of NDC
        return SYSTEM_ACTOR
    if not has_request_context():
        return SYSTEM_ACTOR
    from tools.dashboard.auth import authenticated_user_id

    return authenticated_user_id() or UNAUTHENTICATED_ACTOR


def _audit(action, entity_type="", entity_id="", detail="", classification="CUI"):
    """Append-only audit log entry for NDC operations.

    Called as: _audit("CREATE", "topology", topo_id, "optional detail")
    Opens its own connection so callers don't need to pass one.

    R24: the ``"user"`` column used to receive ``entity_type``, so for every NDC
    caller the audit trail named a table, never a person. It now records
    :func:`_audit_actor`, and ``entity_type`` is kept at the head of ``detail``
    (ndc_audit has no entity-type column). A ``detail`` that is not text -- 12
    callers passed their DB connection there -- is dropped rather than written
    as an object repr. Rows written before this change cannot be corrected:
    ndc_audit is append-only.
    """
    from tools.network.db.init_db import get_connection as _get_conn

    if not isinstance(detail, str):
        detail = ""
    if entity_type:
        detail = f"[{entity_type}] {detail}".rstrip()
    actor = _audit_actor()
    try:
        conn = _get_conn()
        conn.execute(
            'INSERT INTO ndc_audit (id, design_id, "user", action, detail, classification, created_at) '
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (f"na-{uuid.uuid4().hex[:10]}", entity_id, actor, action, detail, classification, _now()),
        )
        conn.commit()
        conn.close()
    except Exception as exc:  # noqa: BLE001 - best-effort persistence; logged, never raised
        # Audit is best-effort — never block the operation
        logger.warning("_audit: best-effort INSERT into ndc_audit failed (non-blocking): %s", exc)


def _notify(event_type, data=None):
    """Placeholder for SSE notification."""
    pass


def nc_login_required(f):
    """Require a VERIFIED user; fail closed (defence in depth).

    This was a no-op that relied on the dashboard's auth hook in front of the
    blueprint; registered anywhere else, every route carrying it ran for anyone.
    The identity is ``authenticated_user_id()`` -- the session/API-key user the
    auth layer put in ``g.current_user``, or the verified JWT subject in
    ``g.user_id`` -- never a cookie, header or body claim. No bypass of its own:
    the dashboard's test bypass already injects its synthetic user there.
    API, JSON and state-changing requests get 401; a page GET goes to /login.
    """

    @wraps(f)
    def decorated(*args, **kwargs):
        from flask import jsonify, redirect, request

        from tools.dashboard.auth import authenticated_user_id

        if authenticated_user_id():
            return f(*args, **kwargs)
        if request.is_json or "/api/" in request.path or request.method not in ("GET", "HEAD"):
            return jsonify({"error": "authentication required"}), 401
        return redirect("/login")

    return decorated


# ndx-ent-06: oversight roles look, export and compare; they do not change designs.
READ_ONLY_ROLES = frozenset({"auditor", "cor"})
# POSTs that only read (or only touch the caller's own state). Anything not listed
# is treated as a write, so a new route is closed to these roles by default.
READ_ONLY_POSTS = frozenset({
    "nc_api_diff_versions", "nc_api_topology_diff", "nc_api_iqe_query", "nc_api_twin_iqe_query",
    "nc_api_export", "nc_api_export_visio", "nc_api_export_ansible", "nc_api_export_terraform",
    "nc_api_export_device_configs", "nc_api_export_vsdx", "nc_api_export_csv",
    "nc_collab_join", "nc_collab_leave", "nc_api_mark_notifications_read", "nc_api_add_favorite",
})


def block_read_only_writes():
    """Blueprint ``before_request``: refuse changes from a read-only role."""
    from flask import g, jsonify, request

    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    user = getattr(g, "current_user", None)
    role = (user or {}).get("role") or getattr(g, "user_role", None)
    if role not in READ_ONLY_ROLES:
        return None
    if (request.endpoint or "").rsplit(".", 1)[-1] in READ_ONLY_POSTS:
        return None
    return jsonify({"error": f"the {role} role is read-only on the network canvas"}), 403


# Generic CRUD for the NDC route modules (import_io, peering_inventory). Commit
# 40a260846 replaced the blueprint's nested helpers -- (table, parent_id, data, fields),
# each opening its own connection and returning a response -- with ones taking a
# connection first; the 12 call sites were never updated and every one raised
# TypeError. These restore the call sites' contract. Columns come ONLY from the
# literal ``fields`` allowlist at the call site, never from request-body keys (the
# replaced create interpolated data.keys() into the SQL), and every identifier is
# checked by _safe_ident before it is formatted into a statement.
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def _safe_ident(name: str) -> str:
    """``name`` if it is a plain lower-case SQL identifier; ValueError otherwise."""
    if not isinstance(name, str) or not _IDENT.match(name):
        raise ValueError(f"not a plain SQL identifier: {name!r}")
    return name


def _crud_list(table, parent_id, order_by="created_at", parent_column="project_id"):
    """Rows of ``table`` whose ``parent_column`` is ``parent_id``, as a JSON response."""
    from flask import jsonify

    from tools.network.db.init_db import get_connection

    sql = (f"SELECT * FROM {_safe_ident(table)} WHERE {_safe_ident(parent_column)} = %s "  # noqa: S608
           f"ORDER BY {_safe_ident(order_by)}")
    conn = get_connection()
    try:
        rows = conn.execute(sql, (parent_id,)).fetchall()
    finally:
        conn.close()
    return jsonify([_row_to_dict(r) for r in rows])


#: Who may delete any row of an owned table (review round 24). The network canvas's
#: admin-only routes use the dashboard "admin" role; there is no separate network role.
CRUD_ADMIN_ROLES = ("admin",)


def _verified_role() -> str:
    """The role the auth layer VERIFIED for this request, derived exactly as
    require_role does (g.current_user, else a verified JWT's g.user_role); '' if none."""
    from flask import g

    user = getattr(g, "current_user", None)
    if user:
        return (user.get("role") if isinstance(user, dict) else getattr(user, "role", "")) or ""
    return (getattr(g, "user_role", None) or "") if getattr(g, "user_id", None) else ""


def _crud_create(table, parent_id, data, fields, parent_column="project_id", owner_column=None):
    """Insert one row: a server-generated id, ``parent_column`` (when ``parent_id``
    is given), ``owner_column`` = the VERIFIED user (when given) and exactly the
    ``fields`` listed; 201 with the new id. A body value for the owner is ignored."""
    from flask import jsonify

    from tools.dashboard.auth import authenticated_user_id
    from tools.network.db.init_db import get_connection

    fields = [f for f in fields if f != owner_column]
    cols = ["id"] + ([_safe_ident(parent_column)] if parent_id else []) + [_safe_ident(f) for f in fields]
    vals = [str(uuid.uuid4())] + ([parent_id] if parent_id else []) + [data.get(f, "") for f in fields]
    if owner_column:
        cols.append(_safe_ident(owner_column))
        vals.append(authenticated_user_id())
    sql = (f"INSERT INTO {_safe_ident(table)} ({', '.join(cols)}) "  # noqa: S608
           f"VALUES ({', '.join(['%s'] * len(cols))})")
    conn = get_connection()
    try:
        conn.execute(sql, vals)
        conn.commit()
    finally:
        conn.close()
    return jsonify({"id": vals[0]}), 201


def _crud_delete(table, row_id, owner_column=None, admin_may=True):
    """Delete the row of ``table`` with this id.

    With ``owner_column`` (review round 24) only the row's owner -- the verified user
    recorded there -- or, when ``admin_may``, a CRUD_ADMIN_ROLES user may delete it:
    404 for no such row, 403 otherwise. A row whose owner is NULL (older than the
    column) is admin-only.
    """
    from flask import jsonify

    from tools.dashboard.auth import authenticated_user_id
    from tools.network.db.init_db import get_connection

    conn = get_connection()
    try:
        if owner_column:
            row = conn.execute(
                f"SELECT {_safe_ident(owner_column)} FROM {_safe_ident(table)} WHERE id = %s",  # noqa: S608
                (row_id,)).fetchone()
            if row is None:
                return jsonify({"error": "not found"}), 404
            owner = row[0]
            caller = authenticated_user_id()
            is_owner = bool(owner) and caller is not None and str(owner) == str(caller)
            if not (is_owner or (admin_may and _verified_role() in CRUD_ADMIN_ROLES)):
                return jsonify({"error": "only its creator or an admin may delete this"}), 403
        conn.execute(f"DELETE FROM {_safe_ident(table)} WHERE id = %s", (row_id,))  # noqa: S608
        conn.commit()
    finally:
        conn.close()
    return jsonify({"ok": True})


_NDC_LIFECYCLE = ["draft", "review", "approved", "deployed", "retired"]
