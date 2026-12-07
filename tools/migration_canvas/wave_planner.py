from __future__ import annotations

from tools.logging.icdev_logger import get_logger
# CUI // SP-CTI
"""Wave Planner — server migration wave grouping and dependency visualization.

Groups server migration sessions into sequenced waves based on risk, readiness,
and inter-server dependencies.  All functions are deterministic; no LLM required.
"""

import json
import uuid
from datetime import datetime, timezone


logger = get_logger("icdev.wave_planner")

WAVE_STATUSES = ("planned", "in_progress", "complete", "blocked")
DEP_TYPES = ("network", "application", "database", "auth", "storage")
DEP_DIRECTIONS = ("inbound", "outbound", "bidirectional")


def _conn():
    from tools.migration_canvas.db.init_db import get_connection
    return get_connection()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _wave_id() -> str:
    return "wave-" + uuid.uuid4().hex[:10]


# ── Read ─────────────────────────────────────────────────────────────────────

def get_waves(session_id: str) -> list[dict]:
    """Return all waves for a session, ordered by wave_number."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT * FROM mc_migration_waves WHERE session_id=%s ORDER BY wave_number",
            (session_id,),
        ).fetchall()
        cols = [d[0] for d in conn.execute(
            "SELECT * FROM mc_migration_waves LIMIT 0"
        ).description]
        result = []
        for r in rows:
            d = dict(zip(cols, r))
            d["server_ids"] = json.loads(d.get("server_ids_json") or "[]")
            app_names = json.loads(d.get("app_names") or "[]")
            d["app_names"] = app_names
            d["app_count"] = d.get("app_count") or len(app_names)
            result.append(d)
        return result
    finally:
        conn.close()


def get_dependencies(session_id: str) -> list[dict]:
    """Return server dependency edges for a session."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT * FROM mc_server_dependencies WHERE session_id=%s ORDER BY created_at",
            (session_id,),
        ).fetchall()
        cols = [d[0] for d in conn.execute(
            "SELECT * FROM mc_server_dependencies LIMIT 0"
        ).description]
        return [dict(zip(cols, r)) for r in rows]
    finally:
        conn.close()


# ── Write ────────────────────────────────────────────────────────────────────

def upsert_wave(session_id: str, wave_data: dict) -> dict:
    """Create or update a wave.  Returns the upserted wave dict."""
    wave_id = wave_data.get("id") or _wave_id()
    now = _now()
    server_ids = wave_data.get("server_ids", wave_data.get("server_ids_json", []))
    if isinstance(server_ids, list):
        server_ids_json = json.dumps(server_ids)
    else:
        server_ids_json = server_ids

    app_names = wave_data.get("app_names", [])
    if isinstance(app_names, list):
        app_names_json = json.dumps(app_names)
    else:
        app_names_json = app_names
        app_names = json.loads(app_names_json or "[]")
    app_count = wave_data.get("app_count", len(app_names))

    conn = _conn()
    try:
        existing = conn.execute(
            "SELECT id, status FROM mc_migration_waves WHERE id=%s AND session_id=%s",
            (wave_id, session_id),
        ).fetchone()
        # R29 (review round 16): `complete` is set only by close_wave, through its
        # validation gate -- a developer set it here, from the body. A completed
        # wave keeps its status; it is not reopened or re-closed by an edit.
        current = (existing["status"] if hasattr(existing, "keys") else existing[1]) if existing else None
        requested = wave_data.get("status") or current or "planned"
        if current == "complete":
            requested = "complete"
        elif requested == "complete":
            raise ValueError("a wave is completed only by closing it (POST .../close)")

        if existing:
            conn.execute(
                """UPDATE mc_migration_waves SET
                   wave_number=%s, name=%s, cutover_date=%s, status=%s,
                   server_ids_json=%s, notes=%s, app_names=%s, app_count=%s
                   WHERE id=%s AND session_id=%s""",
                (
                    wave_data.get("wave_number", 1),
                    wave_data.get("name", "Wave"),
                    wave_data.get("cutover_date"),
                    requested,
                    server_ids_json,
                    wave_data.get("notes"),
                    app_names_json,
                    app_count,
                    wave_id, session_id,
                ),
            )
        else:
            conn.execute(
                """INSERT INTO mc_migration_waves
                   (id, session_id, wave_number, name, cutover_date, status,
                    server_ids_json, notes, created_at, classification,
                    app_names, app_count)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    wave_id, session_id,
                    wave_data.get("wave_number", 1),
                    wave_data.get("name", "Wave"),
                    wave_data.get("cutover_date"),
                    requested,
                    server_ids_json,
                    wave_data.get("notes"),
                    now,
                    wave_data.get("classification", "CUI"),
                    app_names_json,
                    app_count,
                ),
            )
        conn.commit()
    finally:
        conn.close()

    wave_data["id"] = wave_id
    wave_data["session_id"] = session_id
    wave_data["status"] = requested  # R29: what was stored, not what was asked
    wave_data["created_at"] = now
    wave_data["app_names"] = app_names
    wave_data["app_count"] = app_count
    return wave_data


def delete_wave(wave_id: str, session_id: str) -> bool:
    """Delete a wave.  Returns True if a row was removed."""
    conn = _conn()
    try:
        cur = conn.execute(
            "DELETE FROM mc_migration_waves WHERE id=%s AND session_id=%s",
            (wave_id, session_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def upsert_dependency(session_id: str, dep: dict) -> dict:
    """Upsert a server dependency edge."""
    dep_id = dep.get("id") or "dep-" + uuid.uuid4().hex[:10]
    now = _now()
    conn = _conn()
    try:
        conn.execute(
            """INSERT OR REPLACE INTO mc_server_dependencies
               (id, session_id, source_server_id, target_server_id,
                dep_type, direction, notes, created_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                dep_id, session_id,
                dep.get("source_server_id", ""),
                dep.get("target_server_id", ""),
                dep.get("dep_type", "network"),
                dep.get("direction", "bidirectional"),
                dep.get("notes"),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    dep["id"] = dep_id
    return dep


def delete_dependency(dep_id: str, session_id: str) -> bool:
    conn = _conn()
    try:
        cur = conn.execute(
            "DELETE FROM mc_server_dependencies WHERE id=%s AND session_id=%s",
            (dep_id, session_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# ── Auto-Assign ──────────────────────────────────────────────────────────────

_DEFAULT_WAVES = [
    {"wave_number": 1, "name": "Wave 1 — Rehost (Low Risk)", "status": "planned",
     "notes": "Low-risk servers: direct lift-and-shift to cloud."},
    {"wave_number": 2, "name": "Wave 2 — Replatform (Medium Risk)", "status": "planned",
     "notes": "Medium-risk servers: minor refactoring for cloud compatibility."},
    {"wave_number": 3, "name": "Wave 3 — Refactor (High Risk)", "status": "planned",
     "notes": "High-risk servers: application modernization required."},
]


def _readiness_wave(score) -> int:
    if score is None:
        return 3
    return 1 if score >= 70 else 2 if score >= 40 else 3


def _rows(conn, sql: str, params=()) -> list[dict]:
    """Rows as dicts, or [] when the table is absent (an older canvas DB): no edge, said by the caller."""
    try:
        cur = conn.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    except Exception as exc:  # noqa: BLE001 -- a missing table is no dependency, never a crash
        logger.debug("wave_planner: %s unreadable: %s", sql.split("FROM")[1].split()[0], exc)
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return []


def dependency_edges(session_id: str, server_ids: list[str], conn) -> tuple[set, list[dict]]:
    """``(edges, unresolved)``: ``(a, b)`` in edges means server ``a`` DEPENDS ON server ``b``.

    Sources, all read (migration-money):
      * mc_server_dependencies (this planning session): source depends on target for ``outbound``,
        target depends on source for ``inbound``, both ways for ``bidirectional`` (they move together);
      * mc_srv_dependencies (each server's own discovered dependencies): ``outbound`` -- this server
        depends on ``dep_hostname``; ``inbound`` -- ``dep_hostname`` depends on it; the host is
        resolved to a server by ``src_hostname``, and an unresolved host is REPORTED, never dropped;
      * mc_app_dependencies (``hard`` / ``soft``; ``optional`` does not order waves): every server
        hosting the source app (mc_app_server_bindings -> mc_srv_inventory) depends on every server
        hosting the target app, or on the target server.
    """
    ids = set(server_ids)
    by_host: dict[str, str] = {}
    for r in _rows(conn, "SELECT id, src_hostname FROM mc_srv_sessions"):
        if r.get("src_hostname"):
            by_host.setdefault(str(r["src_hostname"]).lower(), r["id"])
    edges: set[tuple[str, str]] = set()
    unresolved: list[dict] = []

    def add(a, b):
        if a in ids and b in ids and a != b:
            edges.add((a, b))

    for d in _rows(conn, "SELECT source_server_id, target_server_id, direction FROM mc_server_dependencies "
                         "WHERE session_id=%s", (session_id,)):
        s, t, direction = d["source_server_id"], d["target_server_id"], d.get("direction") or "bidirectional"
        if direction in ("outbound", "bidirectional"):
            add(s, t)
        if direction in ("inbound", "bidirectional"):
            add(t, s)
    for d in _rows(conn, "SELECT session_id, dep_hostname, dep_type FROM mc_srv_dependencies"):
        if d["session_id"] not in ids:
            continue
        other = by_host.get(str(d.get("dep_hostname") or "").lower())
        if other is None:
            unresolved.append({"server_id": d["session_id"], "dep_hostname": d.get("dep_hostname"),
                               "reason": "no server session has this src_hostname"})
            continue
        if (d.get("dep_type") or "outbound") == "inbound":
            add(other, d["session_id"])
        else:
            add(d["session_id"], other)
    # app -> the server sessions hosting it
    hosts: dict[str, set] = {}
    for b in _rows(conn, "SELECT b.app_id, i.session_id FROM mc_app_server_bindings b "
                         "JOIN mc_srv_inventory i ON CAST(i.id AS TEXT) = CAST(b.server_id AS TEXT)"):
        hosts.setdefault(b["app_id"], set()).add(b["session_id"])
    inv_session = {str(r["id"]): r["session_id"] for r in _rows(conn, "SELECT id, session_id FROM mc_srv_inventory")}
    for d in _rows(conn, "SELECT source_app_id, target_app_id, target_server_id, dep_type FROM mc_app_dependencies"):
        if (d.get("dep_type") or "hard") == "optional":
            continue
        targets = set(hosts.get(d.get("target_app_id"), set())) if d.get("target_app_id") else set()
        if d.get("target_server_id") is not None and str(d["target_server_id"]) in inv_session:
            targets.add(inv_session[str(d["target_server_id"])])
        for s in hosts.get(d.get("source_app_id"), set()):
            for t in targets:
                add(s, t)
    return edges, unresolved


def _sccs(nodes: list[str], edges: set) -> list[list[str]]:
    """Strongly connected components (Tarjan, iterative), in reverse topological order of the condensation:
    a component comes AFTER every component it depends on."""
    succ: dict[str, list[str]] = {n: [] for n in nodes}
    for a, b in sorted(edges):
        succ[a].append(b)
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on, stack, out, counter = set(), [], [], [0]
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(succ[root]))]
        index[root] = low[root] = counter[0]
        counter[0] += 1
        stack.append(root)
        on.add(root)
        while work:
            node, it = work[-1]
            nxt = next(it, None)
            if nxt is not None:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter[0]
                    counter[0] += 1
                    stack.append(nxt)
                    on.add(nxt)
                    work.append((nxt, iter(succ[nxt])))
                elif nxt in on:
                    low[node] = min(low[node], index[nxt])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == node:
                        break
                out.append(sorted(comp))
    return out


def plan_waves(servers: list[tuple[str, float | None]], edges: set) -> dict:
    """Pure: each server's wave, never earlier than a server it depends on.

    Start from readiness (>= 70 wave 1, 40-69 wave 2, below 40 or unknown wave 3); then, in dependency order,
    a server's wave is raised to the latest wave of anything it depends on (the same wave is allowed). A
    dependency CYCLE cannot be ordered: its members move together, in the latest wave any of them needs, and
    the cycle is REPORTED. Returns ``{"wave": {id: n}, "cycles": [[ids]], "moved": [...]}``."""
    base = {sid: _readiness_wave(score) for sid, score in servers}
    nodes = [sid for sid, _ in servers]
    wave: dict[str, int] = {}
    cycles, moved = [], []
    for comp in _sccs(nodes, edges):          # dependencies first
        members = set(comp)
        need = max(base[m] for m in comp)
        because = None
        for a, b in sorted(edges):
            if a in members and b not in members and wave[b] > need:
                need, because = wave[b], b
        if len(comp) > 1:
            cycles.append(comp)
        for m in comp:
            wave[m] = need
            if need != base[m]:
                moved.append({"server_id": m, "readiness_wave": base[m], "wave": need,
                              "because": "dependency cycle " + ",".join(comp) if len(comp) > 1 and because is None
                              else f"depends on {because}"})
    return {"wave": wave, "cycles": cycles, "moved": moved}


def auto_assign_waves(session_id: str) -> dict:
    """Auto-assign server migration sessions to waves on readiness AND dependencies.

    Wave 1 (rehost):   readiness >= 70
    Wave 2 (replatform): readiness 40–69
    Wave 3 (refactor): readiness < 40 or unknown
    then a server never lands in an earlier wave than a server it depends on (``dependency_edges``,
    ``plan_waves``); dependency cycles move together and are reported in ``cycles``.

    Returns {"waves": [...], "assignments": {wave_id: [server_ids]}, "total_servers": N,
             "cycles": [[server_ids]], "moved": [...], "unresolved_dependencies": [...]}
    """
    conn = _conn()
    try:
        servers = conn.execute(
            "SELECT id, src_hostname, readiness_score FROM mc_srv_sessions ORDER BY readiness_score DESC"
        ).fetchall()
        server_list = [(r[0], r[2]) for r in servers]
        edges, unresolved = dependency_edges(session_id, [s for s, _ in server_list], conn)
    finally:
        conn.close()

    plan = plan_waves(server_list, edges)
    buckets: dict[int, list[str]] = {1: [], 2: [], 3: []}
    for srv_id, _score in server_list:
        buckets[plan["wave"][srv_id]].append(srv_id)
    if plan["cycles"]:
        logger.warning("auto_assign_waves %s: dependency cycle(s) %s", session_id, plan["cycles"])

    # Delete existing waves and rebuild
    conn = _conn()
    try:
        conn.execute("DELETE FROM mc_migration_waves WHERE session_id=%s", (session_id,))
        conn.commit()
    finally:
        conn.close()

    created_waves = []
    assignments: dict[str, list[str]] = {}
    for tpl in _DEFAULT_WAVES:
        wave_server_ids = buckets[tpl["wave_number"]]
        wave_data = {**tpl, "server_ids": wave_server_ids}
        w = upsert_wave(session_id, wave_data)
        created_waves.append(w)
        assignments[w["id"]] = wave_server_ids

    # Populate app_names and app_count for each wave from server bindings
    conn = _conn()
    try:
        for w in created_waves:
            wave_server_ids = assignments[w["id"]]
            if not wave_server_ids:
                w["app_names"] = []
                w["app_count"] = 0
                continue
            placeholders = ",".join(["%s"] * len(wave_server_ids))
            rows = conn.execute(
                f"SELECT DISTINCT b.app_id, a.name FROM mc_app_server_bindings b"  # nosec B608
                f" JOIN mc_app_inventory a ON a.id = b.app_id"
                f" WHERE b.server_id IN ({placeholders})",
                wave_server_ids,
            ).fetchall()
            app_names = [r[1] for r in rows]
            app_count = len(app_names)
            conn.execute(
                "UPDATE mc_migration_waves SET app_names=%s, app_count=%s WHERE id=%s",
                (json.dumps(app_names), app_count, w["id"]),
            )
            w["app_names"] = app_names
            w["app_count"] = app_count
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "waves": created_waves,
        "assignments": assignments,
        "total_servers": len(servers),
        "cycles": plan["cycles"],
        "moved": plan["moved"],
        "unresolved_dependencies": unresolved,
    }


# ── Graph Data (Sigma.js) ─────────────────────────────────────────────────────

_WAVE_COLORS = {
    1: "#27ae60",
    2: "#e67e22",
    3: "#c0392b",
    None: "#4a6080",
}


def build_graph(session_id: str) -> dict:
    """Build Sigma.js-compatible graph nodes/edges from waves and dependencies."""
    waves = get_waves(session_id)
    deps = get_dependencies(session_id)

    wave_lookup: dict[str, int] = {}
    for w in waves:
        for srv_id in w.get("server_ids", []):
            wave_lookup[srv_id] = w["wave_number"]

    # Collect all server IDs
    server_ids: set[str] = set()
    for w in waves:
        server_ids.update(w.get("server_ids", []))
    for d in deps:
        server_ids.add(d["source_server_id"])
        server_ids.add(d["target_server_id"])

    # Lay nodes out in rows by wave
    nodes = []
    wave_servers: dict[int | None, list[str]] = {}
    for srv in server_ids:
        wn = wave_lookup.get(srv)
        wave_servers.setdefault(wn, []).append(srv)

    x_spacing = 180
    y_spacing = 120
    for wn, srvs in sorted(wave_servers.items(), key=lambda kv: (kv[0] is None, kv[0])):
        base_x = ((wn or 0) - 1) * x_spacing
        for i, srv in enumerate(srvs):
            nodes.append({
                "id": srv,
                "label": srv[:16],
                "x": base_x,
                "y": i * y_spacing,
                "size": 12,
                "color": _WAVE_COLORS.get(wn, _WAVE_COLORS[None]),
            })

    edges = []
    for d in deps:
        edges.append({
            "id": d["id"],
            "source": d["source_server_id"],
            "target": d["target_server_id"],
            "label": d.get("dep_type", ""),
            "color": "#2980b9",
            "size": 2,
        })

    return {"nodes": nodes, "edges": edges}


# ── Backout / Recovery Section (per-wave) ─────────────────────────────────────
#
# crx-mig-01 gap #2: each wave carries a template-driven, editable, HITL-approved
# backout/recovery plan — snapshot prerequisites, decision points, and go/no-go
# criteria — persisted alongside the wave in mc_wave_backout.  Any edit resets
# the approved flag; the plan must be (re-)approved by a human before the wave
# is considered ready.

_BACKOUT_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS mc_wave_backout (
    id                     TEXT PRIMARY KEY,
    session_id             TEXT NOT NULL,
    wave_id                TEXT NOT NULL,
    snapshot_prerequisites TEXT DEFAULT '[]',
    decision_points        TEXT DEFAULT '[]',
    go_no_go_criteria      TEXT DEFAULT '[]',
    recovery_steps         TEXT DEFAULT '[]',
    approved               INTEGER DEFAULT 0,
    approved_by            TEXT,
    approved_at            TEXT,
    created_at             TEXT NOT NULL,
    updated_at             TEXT NOT NULL,
    classification         TEXT DEFAULT 'CUI'
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_mc_wave_backout_wave
    ON mc_wave_backout(session_id, wave_id);
"""

_BACKOUT_FIELDS = (
    "snapshot_prerequisites",
    "decision_points",
    "go_no_go_criteria",
    "recovery_steps",
)


def _ensure_backout_table() -> None:
    conn = _conn()
    try:
        conn.executescript(_BACKOUT_TABLE_DDL)
        conn.commit()
    finally:
        conn.close()


def generate_backout_section(wave: dict) -> dict:
    """Return a template-driven, editable backout/recovery section for a wave.

    Deterministic; no LLM.  The returned lists are sensible starting defaults a
    human reviewer edits before approving alongside the wave plan.
    """
    server_ids = wave.get("server_ids", [])
    n = len(server_ids) if isinstance(server_ids, list) else 0
    scope = f"the {n} server(s) in this wave" if n else "all in-scope servers"
    return {
        "snapshot_prerequisites": [
            f"Capture a full VM/instance snapshot of {scope} before cutover.",
            "Verify every snapshot is restorable in an isolated recovery subnet.",
            "Back up application databases and confirm the restore checksum.",
            "Record source DNS records and load-balancer member state.",
        ],
        "decision_points": [
            "T-24h: Go/No-Go review — snapshots verified and rollback rehearsed.",
            "T-0: Begin cutover only after the change-freeze window is confirmed.",
            "T+30m: First smoke-test gate — proceed or trigger backout.",
            "T+2h: Steady-state gate — accept the wave or roll back.",
        ],
        "go_no_go_criteria": [
            "GO: all snapshot prerequisites complete and validated.",
            "GO: post-migration validation checklist passing for every workload.",
            "NO-GO: any CAT I STIG finding unresolved on a target host.",
            "NO-GO: rollback rehearsal failed or a snapshot is unrestorable.",
        ],
        "recovery_steps": [
            "Halt further cutover activity and freeze changes.",
            f"Restore {scope} from the pre-cutover snapshot.",
            "Revert DNS and load-balancer members to the source environment.",
            "Re-run the post-migration validation checklist to confirm recovery.",
            "Log the backout decision and notify stakeholders.",
        ],
    }


def get_backout_section(session_id: str, wave_id: str) -> dict | None:
    """Return the stored backout section for a wave, or None if not yet created."""
    _ensure_backout_table()
    conn = _conn()
    try:
        cols = [d[0] for d in conn.execute(
            "SELECT * FROM mc_wave_backout LIMIT 0"
        ).description]
        row = conn.execute(
            "SELECT * FROM mc_wave_backout WHERE session_id=%s AND wave_id=%s",
            (session_id, wave_id),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    d = dict(zip(cols, row))
    for f in _BACKOUT_FIELDS:
        d[f] = json.loads(d.get(f) or "[]")
    d["approved"] = bool(d.get("approved"))
    return d


def upsert_backout_section(session_id: str, wave_id: str, data: dict | None = None) -> dict:
    """Create or replace a wave's backout section.

    When *data* is None the template defaults are used.  Any write resets the
    approved flag — an edited plan must be re-approved by a human (HITL).
    """
    _ensure_backout_table()
    now = _now()
    payload = data or generate_backout_section({"id": wave_id})
    vals = {f: json.dumps(payload.get(f, [])) for f in _BACKOUT_FIELDS}
    conn = _conn()
    try:
        existing = conn.execute(
            "SELECT id FROM mc_wave_backout WHERE session_id=%s AND wave_id=%s",
            (session_id, wave_id),
        ).fetchone()
        if existing:
            conn.execute(
                """UPDATE mc_wave_backout SET
                   snapshot_prerequisites=%s, decision_points=%s,
                   go_no_go_criteria=%s, recovery_steps=%s,
                   approved=0, approved_by=NULL, approved_at=NULL, updated_at=%s
                   WHERE session_id=%s AND wave_id=%s""",
                (vals["snapshot_prerequisites"], vals["decision_points"],
                 vals["go_no_go_criteria"], vals["recovery_steps"], now,
                 session_id, wave_id),
            )
        else:
            conn.execute(
                """INSERT INTO mc_wave_backout
                   (id, session_id, wave_id, snapshot_prerequisites, decision_points,
                    go_no_go_criteria, recovery_steps, approved, created_at, updated_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,0,%s,%s)""",
                ("bko-" + uuid.uuid4().hex[:10], session_id, wave_id,
                 vals["snapshot_prerequisites"], vals["decision_points"],
                 vals["go_no_go_criteria"], vals["recovery_steps"], now, now),
            )
        conn.commit()
    finally:
        conn.close()
    return get_backout_section(session_id, wave_id)


class BackoutAlreadyApproved(ValueError):
    """R27: an approved backout section is not approved again; editing it clears
    the approval (upsert_backout_section), and only then can it be re-approved."""


def approve_backout_section(session_id: str, wave_id: str, user: str = "") -> dict | None:
    """Mark a wave's backout section as HITL-approved by ``user`` (the VERIFIED
    approver -- R27). Returns None when there is no section; raises
    BackoutAlreadyApproved when it is already approved."""
    if not user:
        raise ValueError("an approver is required")
    _ensure_backout_table()
    current = get_backout_section(session_id, wave_id)
    if current is None:
        return None
    if current.get("approved"):
        raise BackoutAlreadyApproved("backout section is already approved; edit it to reopen")
    now = _now()
    conn = _conn()
    try:
        # R27 (review round 16): `approved=0` is IN the UPDATE, so two concurrent
        # approvals cannot both pass the check above and both write.
        cur = conn.execute(
            "UPDATE mc_wave_backout SET approved=1, approved_by=%s, approved_at=%s "
            "WHERE session_id=%s AND wave_id=%s AND (approved = 0 OR approved IS NULL)",
            (user, now, session_id, wave_id),
        )
        if getattr(cur, "rowcount", 1) != 1:
            conn.rollback()
            raise BackoutAlreadyApproved("backout section was approved concurrently")
        conn.commit()
    finally:
        conn.close()
    return get_backout_section(session_id, wave_id)


# ── CLI ───────────────────────────────────────────────────────────────────────

def main() -> None:
    import argparse
    import json

    ap = argparse.ArgumentParser(description="MCE Wave Planner — manage migration waves via CLI")
    ap.add_argument("--session-id", required=True, help="Migration session ID")
    action_grp = ap.add_mutually_exclusive_group(required=True)
    action_grp.add_argument("--list", action="store_true", help="List waves for the session")
    action_grp.add_argument("--graph", action="store_true", help="Output Sigma.js graph data")
    action_grp.add_argument("--auto-assign", action="store_true", help="Auto-assign servers to waves")
    action_grp.add_argument("--deps", action="store_true", help="List server dependencies")
    ap.add_argument("--output-json", action="store_true", help="Emit JSON to stdout")
    args = ap.parse_args()

    if args.list:
        result = get_waves(args.session_id)
    elif args.graph:
        result = build_graph(args.session_id)
    elif args.auto_assign:
        result = auto_assign_waves(args.session_id)
    else:
        result = get_dependencies(args.session_id)

    if args.output_json:
        print(json.dumps(result, indent=2))
    else:
        if isinstance(result, list):
            print(f"[wave_planner] {len(result)} item(s) for session {args.session_id}")
            for item in result[:10]:
                print(f"  {item}")
        else:
            print(f"[wave_planner] {result}")


if __name__ == "__main__":
    main()
