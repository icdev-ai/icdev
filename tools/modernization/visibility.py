# CUI // SP-CTI
"""Who may see a modernisation item (icx-sec-02).

A modernisation record belongs to a PROJECT, and a project carries its tenant (``projects.tenant_id``, migration
20261203000000). The rule is the project's: a reader of the project's org (``tools.saas.auth.middleware.same_org``),
cleared for the project's marking and the record's own. A project that records no tenant is the single tenant's on
a single-tenant install and no one's on a shared one (``item_org``).

  legacy application       its ``project_id``
  assessment, plan         their ``legacy_app_id`` -> the legacy application
  CAM refactor job         its ``mc_projects`` row: its ``tenant_id``; one with none that was made for a legacy
                           application (``mcp-<legacy app id>``, tools/modernization/refactor_jobs.project) is
                           that application's
  AI-Ify decision          no project: its source is a platform feed (innovation, creative, research) or a roadmap.
                           It is its DECIDER's org's -- the decision names a person and their reason -- for a reader
                           cleared for the source's marking

Every function answers False for an item that does not exist and for one the reader may not see alike, and False on
any error (fail closed), so no caller can tell the two apart.
"""
from __future__ import annotations

from typing import Any

from tools.logging.icdev_logger import get_logger

logger = get_logger(__name__)

#: AI-Ify decision sources: source_type -> (core table, id column). ``prd`` is a roadmap phase in the AI-Ify DB.
AIIFY_SOURCES = {"innovation": ("innovation_signals", "id"),
                 "creative": ("creative_pain_points", "id"),
                 "research": ("research_regulatory_map", "id")}
#: The CAM project a legacy application's jobs run under (tools/modernization/refactor_jobs.project).
MC_PROJECT_PREFIX = "mcp-"


def _one(conn, sql: str, params: tuple) -> tuple | None:
    rows = conn.execute(sql, params).fetchall()
    return tuple(rows[0]) if len(rows) == 1 else None


def _marked(conn, table: str, cols: str, item_id: str) -> tuple | None:
    """``(*cols, marking)`` of one row. A table with no ``classification`` column (an older SQLite schema) has the
    column's default, CUI, on every row: the marking reads as CUI, never as unmarked."""
    try:
        return _one(conn, f"SELECT {cols}, classification FROM {table} WHERE id = %s",  # nosec B608 — fixed names
                    (str(item_id),))
    except Exception:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        r = _one(conn, f"SELECT {cols} FROM {table} WHERE id = %s", (str(item_id),))  # nosec B608 — fixed names
        return None if r is None else (*r, "CUI")


def _core():
    from tools.db.storage import get_canvas_connection

    return get_canvas_connection()


def _close(conn) -> None:
    try:
        conn.close()
    except Exception:  # noqa: BLE001
        pass


def _cleared(reader: dict | None, *labels: Any) -> bool:
    from tools.twin_core.governance import cleared_for

    # An unset marking on a modernisation row is the column default, CUI: read as CUI, never as "unmarked".
    return all(cleared_for(reader, label or "CUI") for label in labels)


def _project_ok(conn, project_id: str, reader: dict | None, *row_markings: Any) -> bool:
    from tools.saas.auth.middleware import same_org

    p = _marked(conn, "projects", "tenant_id", project_id)
    if p is None:
        return False
    return same_org(reader, p[0]) and _cleared(reader, p[1], *row_markings)


def _guard(fn, what: str, ref: Any, reader: dict | None, *args) -> bool:
    if not reader:
        return False
    conn = None
    try:
        conn = _core()
        return bool(fn(conn, *args))
    except Exception as exc:  # noqa: BLE001 — an item that cannot be looked up is not visible
        logger.debug("%s %s: %s", what, ref, exc)
        return False
    finally:
        if conn is not None:
            _close(conn)


def project_visible(project_id: str, reader: dict | None) -> bool:
    return _guard(lambda c: _project_ok(c, project_id, reader), "project", project_id, reader)


def _app_ok(conn, app_id: str, reader: dict | None, *markings: Any) -> bool:
    a = _marked(conn, "legacy_applications", "project_id", app_id)
    return a is not None and _project_ok(conn, a[0], reader, a[1], *markings)


def legacy_app_visible(app_id: str, reader: dict | None) -> bool:
    return _guard(lambda c: _app_ok(c, app_id, reader), "legacy app", app_id, reader)


def legacy_app_by_key_visible(key: str, reader: dict | None) -> bool:
    """A capacity key is a legacy application's id or its NAME (tools/modernization/wave_schedule.capacity_for); a
    name that is not exactly one application's is no item."""
    def ok(conn) -> bool:
        if _one(conn, "SELECT id FROM legacy_applications WHERE id = %s", (str(key),)) is not None:
            return _app_ok(conn, key, reader)
        rows = conn.execute("SELECT id FROM legacy_applications WHERE name = %s", (str(key),)).fetchall()
        return len(rows) == 1 and _app_ok(conn, tuple(rows[0])[0], reader)

    return _guard(ok, "capacity key", key, reader)


def _via_app(table: str):
    def ok(conn, item_id: str, reader: dict | None) -> bool:
        r = _marked(conn, table, "legacy_app_id", item_id)
        return r is not None and _app_ok(conn, r[0], reader, r[1])
    return ok


def assessment_visible(assessment_id: str, reader: dict | None) -> bool:
    return _guard(lambda c: _via_app("migration_assessments")(c, assessment_id, reader), "assessment",
                  assessment_id, reader)


def plan_visible(plan_id: str, reader: dict | None) -> bool:
    return _guard(lambda c: _via_app("migration_plans")(c, plan_id, reader), "plan", plan_id, reader)


def mc_project_visible(mc_project_id: str, reader: dict | None, *markings: Any) -> bool:
    """A CAM project: its own tenant; with none, the legacy application it was made for (``mcp-<app id>``); else
    :func:`item_org`'s rule on no tenant."""
    from tools.saas.auth.middleware import same_org

    if not reader:
        return False
    mc = None
    try:
        from tools.migration_canvas.db.init_db import get_connection as mc_connection

        mc = mc_connection()
        r = _marked(mc, "mc_projects", "tenant_id", mc_project_id)
    except Exception as exc:  # noqa: BLE001
        logger.debug("mc project %s: %s", mc_project_id, exc)
        return False
    finally:
        if mc is not None:
            _close(mc)
    if r is None or not _cleared(reader, r[1], *markings):
        return False
    tenant = str(r[0] or "").strip()
    if not tenant and str(mc_project_id).startswith(MC_PROJECT_PREFIX):
        return legacy_app_visible(str(mc_project_id)[len(MC_PROJECT_PREFIX):], reader)
    return same_org(reader, tenant)


def refactor_job_visible(job_id: str, reader: dict | None) -> bool:
    if not reader:
        return False
    mc = None
    try:
        from tools.migration_canvas.db.init_db import get_connection as mc_connection

        mc = mc_connection()
        j = _one(mc, "SELECT project_id FROM mc_refactor_jobs WHERE id = %s", (str(job_id),))
    except Exception as exc:  # noqa: BLE001
        logger.debug("refactor job %s: %s", job_id, exc)
        return False
    finally:
        if mc is not None:
            _close(mc)
    return j is not None and mc_project_visible(str(j[0]), reader)


# ── many rows for one reader (icx-sec-03) ────────────────────────────────────
#
# A list, a count or a statistic over modernisation records is filtered BEFORE anything is counted, paged or summed,
# by the same rule as one record: :func:`visible_ids` answers which of ``ids`` the reader may see, on one connection,
# with each project and application looked up once. Unknown and hidden ids are both left out; any error leaves
# everything out (fail closed).

class _Batch:
    def __init__(self, conn, reader: dict | None):
        self.conn, self.reader = conn, reader
        self.projects: dict[str, tuple | None] = {}
        self.apps: dict[str, tuple | None] = {}

    def project_ok(self, project_id: str, *markings: Any) -> bool:
        from tools.saas.auth.middleware import same_org

        pid = str(project_id)
        if pid not in self.projects:
            self.projects[pid] = _marked(self.conn, "projects", "tenant_id", pid)
        p = self.projects[pid]
        return p is not None and same_org(self.reader, p[0]) and _cleared(self.reader, p[1], *markings)

    def app_ok(self, app_id: str, *markings: Any) -> bool:
        aid = str(app_id)
        if aid not in self.apps:
            self.apps[aid] = _marked(self.conn, "legacy_applications", "project_id", aid)
        a = self.apps[aid]
        return a is not None and self.project_ok(a[0], a[1], *markings)

    def via_app_ok(self, table: str, item_id: str) -> bool:
        r = _marked(self.conn, table, "legacy_app_id", str(item_id))
        return r is not None and self.app_ok(r[0], r[1])


#: kind -> how one id is judged in a batch
_KINDS = {"legacy_app": lambda b, i: b.app_ok(i),
          "assessment": lambda b, i: b.via_app_ok("migration_assessments", i),
          "plan": lambda b, i: b.via_app_ok("migration_plans", i)}


def visible_ids(kind: str, ids, reader: dict | None) -> set[str]:
    """Which of ``ids`` (legacy applications, assessments or plans) ``reader`` may see. Fail closed: no reader, an
    unknown kind or any error is the empty set."""
    want = [str(i) for i in dict.fromkeys(ids or []) if i is not None]
    if not reader or kind not in _KINDS or not want:
        return set()
    conn = None
    try:
        conn = _core()
        b = _Batch(conn, reader)
        return {i for i in want if _KINDS[kind](b, i)}
    except Exception as exc:  # noqa: BLE001 — unreadable: nothing is visible
        logger.debug("visible %s: %s", kind, exc)
        return set()
    finally:
        if conn is not None:
            _close(conn)


def visible_mc_projects(ids, reader: dict | None) -> set[str]:
    """Which of ``ids`` (CAM projects) ``reader`` may see, by :func:`mc_project_visible`'s rule -- on ONE canvas
    connection and, for the projects that defer to their legacy application, one :func:`visible_ids` batch. The CAM
    project hub lists every project; judging each with :func:`mc_project_visible` opened two connections per row,
    which on a pool that has fallen back to direct connects is ~67ms each: 90 projects took 10-12s (qa-fail-
    ca036187adfa8ce1). Fail closed: no reader or any error is the empty set."""
    from tools.saas.auth.middleware import same_org

    want = [str(i) for i in dict.fromkeys(ids or []) if i is not None]
    if not reader or not want:
        return set()
    out: set[str] = set()
    via_app: dict[str, str] = {}  # CAM project id -> legacy application id
    mc = None
    try:
        from tools.migration_canvas.db.init_db import get_connection as mc_connection

        mc = mc_connection()
        for pid in want:
            r = _marked(mc, "mc_projects", "tenant_id", pid)
            if r is None or not _cleared(reader, r[1]):
                continue
            tenant = str(r[0] or "").strip()
            if not tenant and pid.startswith(MC_PROJECT_PREFIX):
                via_app[pid] = pid[len(MC_PROJECT_PREFIX):]
            elif same_org(reader, tenant):
                out.add(pid)
    except Exception as exc:  # noqa: BLE001 — unreadable: nothing is visible
        logger.debug("visible mc projects: %s", exc)
        return set()
    finally:
        if mc is not None:
            _close(mc)
    if via_app:
        apps = visible_ids("legacy_app", via_app.values(), reader)
        out.update(pid for pid, app in via_app.items() if app in apps)
    return out


def visible_app_keys(keys, reader: dict | None) -> set[str]:
    """Which application keys (an id, or a name that is exactly one application's) ``reader`` may see."""
    return {str(k) for k in dict.fromkeys(keys or []) if legacy_app_by_key_visible(str(k), reader)}


# ── a route that names a hidden item answers as an unknown one (icx-sec-03) ──

def stand_in(prefix: str = "mdz") -> str:
    """An id that names nothing: what a route is run on in place of an id the reader may not see."""
    import secrets

    return f"{prefix}-{secrets.token_hex(8)}"


def held(param: str, check, prefix: str = "mdz", reader_fn=None):
    """Run the route for an id the reader may see; for one they may not, run it on an id that does not exist and put
    their id back in the answer, so a hidden item answers byte for byte as an unknown one and has no effect (the
    pattern of ``tools/vulnresearch/blueprint._held``). ``check(id, reader)`` is one of the rules above; the reader
    is the signed-in person read fresh from their row (``governance.thread_reader``) unless ``reader_fn`` says."""
    import functools

    def deco(view):
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            import json

            from flask import make_response

            if reader_fn is not None:
                who = reader_fn()
            else:
                from tools.twin_core.governance import thread_reader

                who = thread_reader()
            real = str(kwargs.get(param) or "")
            if who and check(real, who):
                return view(*args, **kwargs)
            fake = stand_in(prefix)
            resp = make_response(view(*args, **{**kwargs, param: fake}))
            put = json.dumps(real)[1:-1] if resp.is_json else real
            resp.set_data(resp.get_data(as_text=True).replace(fake, put))
            return resp
        return wrapper
    return deco


def project_tenant(project_id: str) -> str | None:
    """A core project's recorded tenant (None: none recorded, or unreadable) -- what a CAM project made for one of its
    legacy applications is stamped with."""
    conn = None
    try:
        conn = _core()
        r = _one(conn, "SELECT p.tenant_id FROM projects p WHERE p.id = %s", (str(project_id),))
        return (str(r[0]).strip() or None) if r and r[0] else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("project tenant %s: %s", project_id, exc)
        return None
    finally:
        if conn is not None:
            _close(conn)


# ── AI-Ify ───────────────────────────────────────────────────────────────────

def _source_marking(source_type: str, source_id: str) -> tuple[bool, Any]:
    """(exists, marking) of an AI-Ify decision's source. A roadmap phase (``prd``: ``<roadmap>:<phase>``) has no
    marking column: its rows are the AI-Ify canvas's, CUI."""
    if source_type == "prd":
        roadmap = str(source_id).split(":", 1)[0]
        conn = None
        try:
            from tools.aiify.db.init_db import get_connection as aiify_connection

            conn = aiify_connection()
            return _one(conn, "SELECT roadmap_id FROM aiify_roadmaps WHERE roadmap_id = %s", (roadmap,)) is not None, \
                "CUI"
        finally:
            if conn is not None:
                _close(conn)
    table, col = AIIFY_SOURCES[source_type]
    conn = _core()
    try:
        try:
            r = _one(conn, f"SELECT classification FROM {table} WHERE {col} = %s",  # nosec B608 — fixed names
                     (str(source_id),))
            return r is not None, (r[0] if r else None)
        except Exception:  # noqa: BLE001 — a SQLite feed table with no classification column: CUI by default
            _close(conn)
            conn = _core()
            r = _one(conn, f"SELECT {col} FROM {table} WHERE {col} = %s", (str(source_id),))  # nosec B608
            return r is not None, "CUI"
    finally:
        _close(conn)


def person_org(actor_id: str) -> str:
    """The org a recorded actor is of: a person's tenant read from their row, mapped by ``item_org``. An actor that
    is no person (an agent, a service, a machine id) records no tenant, so it maps the same way."""
    from tools.saas.auth.middleware import item_org

    tenant = None
    try:
        from tools.dashboard.auth import get_user_by_id

        row = get_user_by_id(str(actor_id or "")) if actor_id else None
        tenant = dict(row).get("tenant_id") if row is not None else None
    except Exception as exc:  # noqa: BLE001 — unreadable: no tenant, mapped by item_org (no one's when shared)
        logger.debug("person org %s: %s", actor_id, exc)
    return item_org(tenant)


def aiify_visible(source_type: str, source_id: str, decider: str, reader: dict | None) -> bool:
    """An AI-Ify decision (or its declared step): its decider's org, for a reader cleared for its source's marking."""
    from tools.saas.auth.middleware import effective_org

    if not reader or source_type not in (*AIIFY_SOURCES, "prd"):
        return False
    try:
        exists, marking = _source_marking(source_type, source_id)
    except Exception as exc:  # noqa: BLE001
        logger.debug("aiify source %s:%s: %s", source_type, source_id, exc)
        return False
    org = effective_org(reader)
    return exists and _cleared(reader, marking) and bool(org) and org == person_org(decider)
