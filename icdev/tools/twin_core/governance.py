# CUI // SP-CTI — Twin Core governance twin: record, replay, thread (icx-cnf-03)
"""Governance twins: observe a governed subsystem, record the evidence, replay it.

The canvas twins in ``tools/twin_core/adapters`` freeze a design and simulate a
delta. A governance twin has no design to freeze. It observes how a governed
subsystem behaved — Cortex's TRUST chain, ACE's runs and checkpoints, the
Co-Workers roster, the conformance audit — and judges it.

Every governance adapter splits the work in two:

* ``collect()`` reads the subsystem and returns EVIDENCE: plain JSON, the clock
  reading it was taken at, and the policy (thresholds) it will be judged by.
* ``judge(evidence)`` is pure. Same evidence in, same verdict out. It reads no
  clock, no database and no config; ages are computed against the evidence's own
  ``observed_at``.

:func:`observe` runs both, records the evidence and the verdict's digest in
``twin_governance_observations`` (append-only), and returns the canonical
envelope from :mod:`tools.twin_core.schema`. :func:`replay` reloads the recorded
evidence, checks its digest, re-judges it and compares the verdict digest. A
replay that does not match is a finding in its own right.

Three rules hold everywhere:

1. **Nothing observed is never a pass.** A source that cannot be read is an
   UNVERIFIED check: it lowers ``coverage_score`` and appears as a low-severity
   violation saying what was not read. A verdict is ``pass`` only when every
   check was verified and nothing was found; with no finding and any check
   unverified it is ``unknown``.
2. **Every violation carries a thread.** ``thread_id`` names the record the
   finding rests on (``cortex_audit:<id>``, ``ace_audit:<id>``, ...).
   :func:`resolve_thread` follows it to that record and, where the record names
   one, on to its ``source_citation_registry`` provenance row -- for a reader who
   may see the item the record belongs to (icx-sec-01). For anyone else the
   answer is exactly what an id that does not exist gets: no existence oracle.
3. **The schema module is not touched.** :func:`tools.twin_core.schema.twin_verdict`
   builds the envelope; ``thread_id`` is added to each canonical violation after,
   in order, because the vendored schema keeps only its own fields.

CLI::

    python -m tools.twin_core.governance --observe [--canvas cortex] --json
    python -m tools.twin_core.governance --list [--canvas ace] --json
    python -m tools.twin_core.governance --replay <observation_id> --json
    python -m tools.twin_core.governance --thread cortex_audit:cgov-... --json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from icdev.core.paths import repo_root

from tools.logging.icdev_logger import get_logger
from tools.twin_core.registry import TwinAdapter, TwinRegistry
from tools.twin_core.schema import normalize_severity

BASE_DIR = repo_root(__file__)

logger = get_logger("icdev.twin_core.governance")

TABLE = "twin_governance_observations"
CONFIG_PATH = BASE_DIR / "args" / "twin_governance.yaml"

#: Bumped when a judge changes what it concludes from the same evidence. A
#: replay under a newer judge version is reported as such, never as tampering.
JUDGE_VERSION = "1"

CHECK_VERIFIED = "verified"
CHECK_UNVERIFIED = "unverified"

#: Severities that move a verdict. ``low`` is advisory (an abort a person chose,
#: a check that could not be read) and never turns a verdict to warn or fail.
_FAIL = ("blocker", "critical")
_WARN = ("high", "medium")

# PostgreSQL DDL is canonical; SQLite reads the same text (TEXT/REAL/INTEGER).
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    id               TEXT PRIMARY KEY,
    canvas           TEXT NOT NULL,
    target_id        TEXT NOT NULL DEFAULT 'fleet',
    verdict          TEXT NOT NULL
        CHECK (verdict IN ('pass', 'warn', 'fail', 'unknown')),
    coverage_score   REAL,
    violation_count  INTEGER NOT NULL DEFAULT 0,
    counts_json      TEXT NOT NULL DEFAULT '{{}}',
    evidence_json    TEXT NOT NULL,
    evidence_digest  TEXT NOT NULL,
    verdict_digest   TEXT NOT NULL,
    judge_version    TEXT NOT NULL,
    observed_at      TEXT NOT NULL,
    created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_twin_gov_obs_canvas ON {TABLE}(canvas, observed_at);
"""

SQLITE_TRIGGERS = f"""
CREATE TRIGGER IF NOT EXISTS {TABLE}_no_update
    BEFORE UPDATE ON {TABLE}
    BEGIN
        SELECT RAISE(ABORT, 'Twin observations are immutable — NIST AU-9');
    END;
CREATE TRIGGER IF NOT EXISTS {TABLE}_no_delete
    BEFORE DELETE ON {TABLE}
    BEGIN
        SELECT RAISE(ABORT, 'Twin observations cannot be deleted — NIST AU-9');
    END;
"""

# One statement each: executescript's ';' split would cut the $$ body in two.
PG_TRIGGER_STATEMENTS = (
    f"""CREATE OR REPLACE FUNCTION {TABLE}_immutable()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Twin observations are immutable — NIST AU-9';
END;
$$ LANGUAGE plpgsql""",
    f"DROP TRIGGER IF EXISTS {TABLE}_no_update ON {TABLE}",
    f"""CREATE TRIGGER {TABLE}_no_update
    BEFORE UPDATE ON {TABLE}
    FOR EACH ROW EXECUTE FUNCTION {TABLE}_immutable()""",
    f"DROP TRIGGER IF EXISTS {TABLE}_no_delete ON {TABLE}",
    f"""CREATE TRIGGER {TABLE}_no_delete
    BEFORE DELETE ON {TABLE}
    FOR EACH ROW EXECUTE FUNCTION {TABLE}_immutable()""",
)

_SCHEMA_ENSURED = False


# ── small helpers shared by the adapters ─────────────────────────────────────


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_ts(value: Any) -> Optional[datetime]:
    """Parse a DB timestamp (ISO text, SQLite ``YYYY-MM-DD HH:MM:SS`` or datetime)."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def ts_text(value: Any) -> str:
    """A timestamp as stable ISO text for evidence (``""`` when absent)."""
    dt = parse_ts(value)
    return dt.isoformat(timespec="seconds") if dt else ""


def age_hours(then: Any, observed_at: str) -> Optional[float]:
    """Hours from ``then`` to the evidence's own clock reading (never ``now``)."""
    start, end = parse_ts(then), parse_ts(observed_at)
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() / 3600.0, 2)


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def rows_as_dicts(cursor, columns: Iterable[str]) -> list[dict]:
    """Rows as dicts whether the driver returns tuples or mappings."""
    cols = tuple(columns)
    out = []
    for row in cursor.fetchall():
        if hasattr(row, "keys"):
            out.append({c: row[c] for c in cols})
        else:
            out.append(dict(zip(cols, row)))
    return out


def close_quietly(conn) -> None:
    if conn is None:
        return
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001
        pass
    try:
        conn.close()
    except Exception:  # noqa: BLE001
        pass


def check(check_id: str, label: str, verified: bool, reason: str = "") -> dict:
    """One evidence check: ``verified`` (it was read) or ``unverified`` (and why)."""
    return {
        "id": check_id,
        "label": label,
        "status": CHECK_VERIFIED if verified else CHECK_UNVERIFIED,
        "reason": "" if verified else (reason or "not read"),
    }


def finding(rule_id: str, severity: str, title: str, *, thread_id: str,
            detail: str = "", recommendation: str = "",
            category: str = "compliance") -> dict:
    """One violation, with the thread it rests on. ``thread_id`` is mandatory."""
    if not thread_id:
        raise ValueError(f"finding {rule_id} has no thread_id")
    return {
        "rule_id": rule_id,
        "severity": normalize_severity(severity),
        "category": category,
        "title": title,
        "detail": detail,
        "recommendation": recommendation or title,
        "thread_id": thread_id,
    }


def unverified_findings(canvas: str, checks: list[dict], evidence_digest: str) -> list[dict]:
    """Each unverified check, stated as a low-severity violation.

    Its thread is the observation itself (``twin_obs:<id>#<check>``): the record
    of what was attempted and why it could not be read.
    """
    obs_id = observation_id(canvas, evidence_digest)
    return [
        finding(f"{c['id']}.unverified", "low", f"Not verified: {c['label']}",
                thread_id=f"twin_obs:{obs_id}#{c['id']}", detail=c["reason"],
                recommendation="Make the source readable; until then this check counts "
                               "for nothing (coverage_score falls).")
        for c in checks if c["status"] == CHECK_UNVERIFIED
    ]


def conclude(checks: list[dict], findings: list[dict]) -> tuple[str, float]:
    """Verdict and coverage from checks and findings. Never ``pass`` on nothing."""
    verified = sum(1 for c in checks if c["status"] == CHECK_VERIFIED)
    coverage = round(verified / len(checks), 4) if checks else 0.0
    severities = {f["severity"] for f in findings}
    if severities & set(_FAIL):
        return "fail", coverage
    if severities & set(_WARN):
        return "warn", coverage
    if not checks or verified < len(checks):
        return "unknown", coverage
    return "pass", coverage


def observation_id(canvas: str, evidence_digest: str) -> str:
    """Deterministic: the same canvas and evidence name the same observation."""
    return "tgo-" + hashlib.sha256(f"{canvas}|{evidence_digest}".encode()).hexdigest()[:20]


def load_policy(section: str, path: Optional[Path] = None) -> dict:
    """``args/twin_governance.yaml`` section (thresholds). Copied into evidence."""
    import yaml

    try:
        data = yaml.safe_load((path or CONFIG_PATH).read_text(encoding="utf-8")) or {}
    except (OSError, ValueError) as exc:
        logger.warning("twin_governance config unreadable: %s", exc)
        data = {}
    block = data.get(section) or {}
    out = {"window_hours": int(data.get("window_hours") or 168),
           "max_findings": int(data.get("max_findings") or 50)}
    out.update(block if isinstance(block, dict) else {})
    return out


# ── the adapter base ─────────────────────────────────────────────────────────


class GovernanceTwinAdapter(TwinAdapter):
    """Base for governance twins: ``collect`` + pure ``judge``, recorded and replayable.

    Subclasses set ``canvas_key`` and implement ``collect()`` and ``judge()``,
    and define ``replay()`` (delegating to :func:`replay`), so the conformance
    audit, which reads each adapter class without importing it, sees it there.
    """

    method = "governance-observed"
    supports_snapshots = True
    supports_simulation = False
    #: Observations are this twin's snapshots; the observer reads freshness here.
    snapshot_table = TABLE
    snapshot_time_col = "observed_at"
    #: Feature keys this twin observes (the conformance audit reads it).
    observes: tuple[str, ...] = ()

    def collect(self) -> dict:  # pragma: no cover — abstract
        raise NotImplementedError

    def judge(self, evidence: dict) -> dict:  # pragma: no cover — abstract
        """Return ``{"checks", "findings", "summary"}``. Pure."""
        raise NotImplementedError

    def obs_thread(self, evidence: dict, check_id: str) -> str:
        """Thread to this observation's own record of a check (``twin_obs:<id>#<check>``)."""
        return f"twin_obs:{observation_id(self.canvas_key, digest(evidence))}#{check_id}"

    # -- envelope ------------------------------------------------------------

    def envelope(self, evidence: dict, *, observation: Optional[str] = None) -> dict:
        """Judge ``evidence`` and wrap it in the canonical schema envelope."""
        ev_digest = digest(evidence)
        judged = self.judge(evidence)
        checks = judged["checks"]
        findings = list(judged["findings"]) + unverified_findings(
            self.canvas_key, checks, ev_digest)
        verdict, coverage = conclude(checks, findings)
        core = {"verdict": verdict, "coverage_score": coverage, "checks": checks,
                "findings": findings, "summary": judged.get("summary") or {}}
        obs_id = observation or observation_id(self.canvas_key, ev_digest)
        env = self._wrap(
            evidence.get("target_id") or "fleet", verdict, findings,
            snapshot_id=obs_id, coverage_score=coverage,
            extra={
                "observation_id": obs_id,
                "observed_at": evidence.get("observed_at"),
                "evidence_digest": ev_digest,
                "verdict_digest": digest(core),
                "judge_version": JUDGE_VERSION,
                "checks": checks,
                "summary": core["summary"],
                "observes": list(self.observes),
            },
        )
        # twin_verdict keeps only the schema's own fields; carry each finding's
        # thread (and nothing else) onto its canonical violation, in order.
        for violation, src in zip(env["violations"], findings):
            violation["thread_id"] = src["thread_id"]
        return env

    # -- TwinAdapter surface -------------------------------------------------

    def take_snapshot(self, target_id: str = "fleet", label: str | None = None, **kwargs) -> dict:
        return observe(self, record=bool(kwargs.get("record", True)))

    def list_snapshots(self, target_id: str = "fleet", **kwargs) -> list[dict]:
        return list_observations(self.canvas_key, limit=int(kwargs.get("limit", 20)))

    def latest_status(self, target_id: str = "fleet", **kwargs) -> dict:
        rows = list_observations(self.canvas_key, limit=1)
        latest = rows[0] if rows else None
        return {
            "canvas": self.canvas_key,
            "target_id": target_id,
            # No recorded observation: nothing observed, so not a pass.
            "verdict": latest["verdict"] if latest else "unknown",
            "snapshot_count": len(rows),
            "latest_snapshot": latest,
            "method": self.method,
        }

    def fleet_health(self, window_hours: int = 24) -> dict:
        """Observation freshness, verdicts in the window, the latest violation counts."""
        from datetime import timedelta

        out = {"available": False, "snapshot_count": None, "latest_snapshot_at": None,
               "verdicts": {}, "violation_counts": {}}
        conn = None
        try:
            conn = _connection()
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=window_hours)).isoformat(
                timespec="seconds")
            row = conn.execute(
                f"SELECT COUNT(*), MAX(observed_at) FROM {TABLE} WHERE canvas = %s",  # nosec B608
                (self.canvas_key,),
            ).fetchone()
            out["available"] = True
            out["snapshot_count"] = int(row[0] or 0)
            out["latest_snapshot_at"] = row[1]
            rows = conn.execute(
                f"SELECT verdict, COUNT(*) FROM {TABLE} "  # nosec B608 — constant table
                "WHERE canvas = %s AND observed_at >= %s GROUP BY verdict",
                (self.canvas_key, cutoff),
            ).fetchall()
            out["verdicts"] = {str(r[0]): int(r[1] or 0) for r in rows}
            latest = list_observations(self.canvas_key, limit=1, conn=conn)
            if latest:
                out["violation_counts"] = dict(latest[0]["counts"])
        except Exception as exc:  # noqa: BLE001 — a fresh DB has no observations yet
            logger.debug("governance fleet_health %s: %s", self.canvas_key, exc)
        finally:
            close_quietly(conn)
        return out

    def describe(self) -> dict:
        out = super().describe()
        out["governance"] = True
        out["observes"] = list(self.observes)
        return out


# ── storage ──────────────────────────────────────────────────────────────────


def _connection(create: bool = False):
    """Platform database, RLS off: this table has no tenant columns (a canvas table).

    Only a write creates the table; a read of a database that never recorded an
    observation finds nothing, and says so.
    """
    from tools.db.storage import get_canvas_connection

    conn = get_canvas_connection()
    if create:
        ensure_schema(conn)
    return conn


def ensure_schema(conn) -> None:
    """Create the observation table and its immutability triggers (idempotent)."""
    global _SCHEMA_ENSURED
    if _SCHEMA_ENSURED and getattr(conn, "_backend", "sqlite") == "postgresql":
        return
    conn.executescript(SCHEMA)
    if getattr(conn, "_backend", "sqlite") == "postgresql":
        try:
            for stmt in PG_TRIGGER_STATEMENTS:
                conn.execute(stmt)
        except Exception as exc:  # noqa: BLE001 — never block a read on trigger DDL
            conn.rollback()
            logger.warning("%s immutability triggers not installed: %s", TABLE, exc)
    else:
        conn.executescript(SQLITE_TRIGGERS)
    conn.commit()
    _SCHEMA_ENSURED = True


def record_observation(env: dict, evidence: dict, canvas: str, conn=None) -> str:
    """Append one observation. Idempotent on its deterministic id."""
    extra = env["extra"]
    own = conn is None
    conn = conn or _connection(create=True)
    try:
        exists = conn.execute(
            f"SELECT 1 FROM {TABLE} WHERE id = %s", (extra["observation_id"],)  # nosec B608
        ).fetchone()
        if not exists:
            conn.execute(
                f"INSERT INTO {TABLE} (id, canvas, target_id, verdict, coverage_score, "  # nosec B608
                "violation_count, counts_json, evidence_json, evidence_digest, verdict_digest, "
                "judge_version, observed_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (extra["observation_id"], canvas, env["target_id"], env["verdict"],
                 env["coverage_score"], len(env["violations"]), canonical_json(env["counts"]),
                 canonical_json(evidence),
                 extra["evidence_digest"], extra["verdict_digest"], extra["judge_version"],
                 extra["observed_at"]),
            )
            conn.commit()
        return extra["observation_id"]
    finally:
        if own:
            close_quietly(conn)


_LIST_COLS = ("id", "canvas", "target_id", "verdict", "coverage_score", "violation_count",
              "counts_json", "evidence_digest", "verdict_digest", "judge_version", "observed_at")


def list_observations(canvas: Optional[str] = None, limit: int = 20, conn=None) -> list[dict]:
    """Recorded observations, newest first, without their evidence blobs."""
    own = conn is None
    try:
        conn = conn or _connection()
        sql = f"SELECT {', '.join(_LIST_COLS)} FROM {TABLE}"  # nosec B608 — constants
        params: list = []
        if canvas:
            sql += " WHERE canvas = %s"
            params.append(canvas)
        sql += " ORDER BY observed_at DESC, id DESC LIMIT %s"
        params.append(max(1, min(int(limit), 500)))
        rows = rows_as_dicts(conn.execute(sql, tuple(params)), _LIST_COLS)
    except Exception as exc:  # noqa: BLE001
        logger.debug("list_observations: %s", exc)
        return []
    finally:
        if own:
            close_quietly(conn)
    for r in rows:
        try:
            r["counts"] = json.loads(r.pop("counts_json") or "{}")
        except ValueError:
            r["counts"] = {}
    return rows


def load_observation(obs_id: str, conn=None) -> Optional[dict]:
    own = conn is None
    cols = _LIST_COLS + ("evidence_json",)
    try:
        conn = conn or _connection()
        rows = rows_as_dicts(conn.execute(
            f"SELECT {', '.join(cols)} FROM {TABLE} WHERE id = %s", (obs_id,)),  # nosec B608
            cols)
    except Exception as exc:  # noqa: BLE001 — no table yet: no such observation
        logger.debug("load_observation %s: %s", obs_id, exc)
        return None
    finally:
        if own:
            close_quietly(conn)
    return rows[0] if rows else None


# ── observe / replay ─────────────────────────────────────────────────────────


def adapter_for(canvas: str) -> GovernanceTwinAdapter:
    adapter = TwinRegistry.get(canvas)
    if not isinstance(adapter, GovernanceTwinAdapter):
        raise LookupError(f"no governance twin registered for {canvas!r}")
    return adapter


def governance_adapters() -> dict[str, GovernanceTwinAdapter]:
    return {k: a for k, a in sorted(TwinRegistry.all().items())
            if isinstance(a, GovernanceTwinAdapter)}


def observe(adapter: GovernanceTwinAdapter, *, record: bool = True) -> dict:
    """Collect, judge and (by default) record one observation. Returns the envelope."""
    evidence = adapter.collect()
    env = adapter.envelope(evidence)
    env["extra"]["recorded"] = False
    if record:
        try:
            record_observation(env, evidence, adapter.canvas_key)
            env["extra"]["recorded"] = True
        except Exception as exc:  # noqa: BLE001 — an unrecordable observation says so
            logger.warning("governance twin %s: record failed: %s", adapter.canvas_key, exc)
            env["extra"]["record_error"] = str(exc)
    return env


def replay(adapter: GovernanceTwinAdapter, obs_id: str) -> dict:
    """Re-judge a recorded observation from its evidence and compare digests.

    ``match`` is true only when the evidence still hashes to its recorded digest
    AND the recomputed verdict digest equals the recorded one. A different
    judge version is reported, not hidden.
    """
    row = load_observation(obs_id)
    if row is None:
        return {"observation_id": obs_id, "found": False, "match": False,
                "reason": "no such observation"}
    if row["canvas"] != adapter.canvas_key:
        return {"observation_id": obs_id, "found": True, "match": False,
                "reason": f"observation belongs to {row['canvas']!r}"}
    evidence = json.loads(row["evidence_json"])
    intact = digest(evidence) == row["evidence_digest"]
    env = adapter.envelope(evidence, observation=obs_id)
    same_judge = row["judge_version"] == JUDGE_VERSION
    match = intact and env["extra"]["verdict_digest"] == row["verdict_digest"]
    reason = ""
    if not intact:
        reason = "recorded evidence no longer hashes to its digest"
    elif not match:
        reason = ("judge version changed since recording" if not same_judge
                  else "recomputed verdict differs from the recorded one")
    return {
        "observation_id": obs_id,
        "found": True,
        "canvas": row["canvas"],
        "observed_at": row["observed_at"],
        "evidence_intact": intact,
        "judge_version": {"recorded": row["judge_version"], "current": JUDGE_VERSION},
        "recorded": {"verdict": row["verdict"], "verdict_digest": row["verdict_digest"]},
        "recomputed": {"verdict": env["verdict"],
                       "verdict_digest": env["extra"]["verdict_digest"]},
        "match": match,
        "reason": reason,
        "envelope": env,
    }


def replay_any(obs_id: str) -> dict:
    """Replay by id alone: find the canvas, then its adapter."""
    row = load_observation(obs_id)
    if row is None:
        return {"observation_id": obs_id, "found": False, "match": False,
                "reason": "no such observation"}
    return replay(adapter_for(row["canvas"]), obs_id)


#: ``reader`` default of the functions below: an in-process caller, which sees every finding.
ALL_FINDINGS = object()


def held_envelope(env: dict | None, reader: Any) -> dict | None:
    """A recorded platform envelope as ``reader`` may see it (icx-sec-03).

    A finding whose thread names an item held to its owner (a tenant row, a modernisation record, a vulnerability
    target, a factory build, a declared step ...) is shown only when the reader may follow that thread
    (:func:`resolve_thread`); any other is dropped and only counted (``extra.held_back``), with no message, id or
    thread. The verdict, the coverage and the checks are the platform's and stay as recorded. A finding on an open
    kind (the observation itself, a config file, a platform register) is unchanged."""
    if env is None or reader is ALL_FINDINGS:
        return env
    held = set(_TENANT_ROWS) | set(_HELD_ROWS) | set(_ITEM_ROWS) | set(_MARKED_ROWS) | {"wf_step"}
    seen: dict[str, bool] = {}

    def ok(thread: str) -> bool:
        kind = str(thread or "").partition(":")[0]
        if kind not in held:
            return True
        if thread not in seen:
            try:
                seen[thread] = bool(reader) and bool(resolve_thread(thread, reader=reader).get("resolved"))
            except Exception as exc:  # noqa: BLE001 — a thread that cannot be followed is not shown
                logger.debug("held envelope %s: %s", thread, exc)
                seen[thread] = False
        return seen[thread]

    out = dict(env)
    kept = [v for v in env.get("violations") or [] if ok(str(v.get("thread_id") or ""))]
    out["violations"] = kept
    out["extra"] = {**(env.get("extra") or {}),
                    "held_back": len(env.get("violations") or []) - len(kept)}
    return out


def latest_envelopes(reader: Any = ALL_FINDINGS) -> list[dict]:
    """For each governance twin, its latest recorded observation re-judged (or none). With ``reader``, each
    envelope holds only the findings that reader may follow (:func:`held_envelope`)."""
    out = []
    for key, adapter in governance_adapters().items():
        rows = list_observations(key, limit=1)
        item = {"canvas": key, "display_name": adapter.display_name,
                "observes": list(adapter.observes), "observation": None, "envelope": None}
        if rows:
            item["observation"] = rows[0]
            result = replay(adapter, rows[0]["id"])
            item["envelope"] = held_envelope(result.get("envelope"), reader)
            item["replay"] = {k: result.get(k) for k in ("match", "reason", "evidence_intact")}
        out.append(item)
    return out


# ── threads ──────────────────────────────────────────────────────────────────

# kind -> (connection kind, table, id column, columns)
_THREAD_TABLES = {
    "cortex_audit": ("rls", "cortex_audit", "id",
                     ("id", "session_id", "function", "agent_id", "outcome", "blocked",
                      "provenance_id", "created_at")),
    "cortex_finding": ("rls", "cortex_entity_findings", "finding_id",
                       ("finding_id", "finding_type", "entity_label", "conflict_kind",
                        "provenance_id", "first_seen_at", "last_seen_at", "seen_count")),
    "ace_audit": ("ace", "ace_audit_log", "id",
                  ("id", "instance_id", "coworker_id", "action", "detail", "actor",
                   "created_at")),
    "ace_instance": ("ace", "ace_instances", "id",
                     ("id", "name", "role_id", "state", "created_at", "updated_at",
                      "completed_at")),
    "ace_trust": ("rls", "ace_trust_ledger", "id",
                  ("id", "role_id", "delta", "reason", "new_score", "source_task_id",
                   "recorded_at")),
    # icx-ace-01: an ACE event, and an auto-dispatch grant (its log rows).
    "ace_event": ("ace", "ace_events", "id",
                  ("id", "topic", "source_canvas", "source_id", "processed", "created_at")),
    "ace_grant": ("ace", "ace_dispatch_grants", "grant_id",
                  ("grant_id", "event", "role_id", "topic", "expires_at", "max_per_day",
                   "reason", "actor", "step_id", "created_at")),
    # icx-mdz-01: application modernisation (tools/twin_core/adapters/modernisation.py).
    "mdz_assessment": ("core", "migration_assessments", "id",
                       ("id", "legacy_app_id", "recommended_strategy", "assessment_scope",
                        "assessed_at")),
    "migration_plan": ("core", "migration_plans", "id",
                       ("id", "legacy_app_id", "plan_name", "strategy", "status", "created_at")),
    "studio_workflow": ("core", "studio_workflows", "workflow_id",
                        ("workflow_id", "name", "category", "created_by", "created_at",
                         "updated_at")),
    "mc_refactor_job": ("mc", "mc_refactor_jobs", "id",
                        ("id", "project_id", "component_name", "refactor_type", "status",
                         "output_path", "completed_at")),
    "aiify_decision": ("aiify", "aiify_hitl_decisions", "id",
                       ("id", "source_type", "source_id", "phase_id", "decision", "reason",
                        "actor", "decided_at")),
    # icx-mdz-03: an application whose bundle the twin previewed (its features, processes, missing parts).
    "legacy_app": ("core", "legacy_applications", "id",
                   ("id", "project_id", "name", "primary_language", "framework", "analysis_status")),
    # icx-mdz-02: a plan refused for want of ICDEV[OS]'s may-plan (tools/modernization/plan_gate.py).
    "audit_trail": ("core", "audit_trail", "id",
                    ("id", "event_type", "actor", "action", "details", "created_at", "hash")),
    # icx-coe-01: one event in an engineering standard's life (tools/idp/standards.py).
    "coe_standard": ("core", "coe_standard_events", "event_id",
                     ("event_id", "standard_id", "version", "event", "actor", "actor_kind",
                      "step_id", "reason", "entry_digest", "row_hash", "created_at")),
    # icx-coe-02: one row of a scorecard exemption's log, and one event in an ADR's life.
    "idp_exemption": ("rls", "idp_rule_exemptions", "id",
                      ("id", "exemption_key", "event", "status", "expires_on", "requested_by",
                       "decided_by", "decision_reason", "step_id", "actor", "actor_kind",
                       "row_hash", "recorded_at")),
    "coe_adr": ("core", "coe_adr_events", "event_id",
                ("event_id", "adr_id", "version", "event", "actor", "actor_kind", "step_id",
                 "reason", "entry_digest", "row_hash", "created_at")),
    # icx-ent-03: one event of a target's signed factory builds (prepared, published, refused). The artefact stays
    # in payload_json, never in a thread, and this generic resolver names no target, person, reason or step: the
    # console's /factory-builds/api/twin?thread= resolves the whole row. icx-sec-01: either way only for a reader
    # who may see its target (_ITEM_ROWS).
    "factory_builds": ("core", "fb_events", "event_id",
                       ("event_id", "event", "actor_kind", "content_digest", "row_hash", "created_at")),
    # icx-coe-03: one event in a repo's conformance bundles (prepared, published, refused).
    # icx-ent-02: one event of a customer system's objective-evidence reports (prepared, published,
    # refused), on the system's hash chain. The observations stay in payload_json, never in a thread, and this
    # generic resolver names no system, person, reason or step: the console's /evidence-collectors/api/twin?thread=
    # resolves the whole row. icx-sec-01: either way only for a reader who may see its system (_ITEM_ROWS).
    "evidence_collectors": ("core", "ec_events", "event_id",
                            ("event_id", "event", "actor_kind", "content_digest", "row_hash", "created_at")),
    "coe_conformance": ("core", "coe_conformance_events", "event_id",
                        ("event_id", "repo", "event", "actor", "actor_kind", "actor_role", "step_id",
                         "reason", "content_digest", "row_hash", "created_at")),
    # osx-cap-02: one event in a source's data discovery bundles (prepared, published, refused).
    "data_discovery": ("core", "data_discovery_export_events", "event_id",
                       ("event_id", "source", "event", "actor", "actor_kind", "actor_role", "step_id",
                        "reason", "content_digest", "row_hash", "created_at")),
    # osx-cop-02: one event in ICDEV[IT]'s AI-BOM export (prepared, published, refused).
    "aibom": ("core", "aibom_export_events", "event_id",
              ("event_id", "system", "event", "actor", "actor_kind", "actor_role", "step_id",
               "reason", "content_digest", "row_hash", "created_at")),
    # icx-coe-04: one event in a golden path's life (seeded, proposed, drift-checked, published,
    # refused, retired, kept).
    "coe_golden_path": ("core", "coe_golden_path_events", "event_id",
                        ("event_id", "path_id", "version", "event", "actor", "actor_kind", "actor_role",
                         "step_id", "reason", "entry_digest", "row_hash", "created_at")),
    # icx-cop-01: one event in the FORGE Academy CoP ledger (a learner's attempt or completion, or an
    # xAPI batch prepared, published or refused).
    "cop_academy": ("core", "cop_academy_events", "event_id",
                    ("event_id", "scope", "event", "actor", "actor_kind", "actor_role", "learner", "path_id",
                     "mission_id", "step_id", "reason", "content_digest", "row_hash", "created_at")),
    # icx-ent-01: one event of AI-assisted vulnerability discovery (a target, a run, a measurement, a patch,
    # a findings bundle), on its stream's hash chain.
    "vulnresearch": ("core", "vr_events", "event_id",
                     ("event_id", "stream", "event", "subject", "actor", "actor_kind", "actor_role", "step_id",
                      "reason", "content_digest", "row_hash", "created_at")),
    # icx-coe-04: one declared decision step (its rows in wf_decision_steps), the thread a service
    # scaffolded on a golden path gives its findings. icx-sec-01: held to its workflow item's visibility
    # (tools/workflow_hitl/item_rules, the rule its template declares); an undeclared one resolves for no one.
    "wf_step": ("rls", "wf_decision_steps", "step_id",
                ("event_id", "step_id", "event", "template_id", "surface", "subject", "actor", "actor_role",
                 "decision", "reason", "created_at")),
    # osx-cop-05: one event in the FOCUS cost bundles (prepared, published, refused).
    "finops_focus": ("core", "finops_focus_events", "event_id",
                     ("event_id", "period", "event", "actor", "actor_kind", "actor_role", "step_id",
                      "reason", "content_digest", "row_hash", "created_at")),
}
#: Thread kinds whose ref is an integer row id.
_INT_REFS = ("ace_audit", "ace_event", "aiify_decision", "audit_trail")


# ── who may follow a thread (icx-sec-01) ─────────────────────────────────────
#
# A thread names a record; knowing its id is not a right to read it. A reader is ``{id, role, clearance, org}`` (the
# shape every module console uses; an agent through MCP is in no org). Each kind below is followed only for a reader
# who may see the item its record belongs to, and for anyone else -- including no reader at all -- the answer is the
# one an id that does not exist gets, byte for byte. A kind in none of these is open to any observer:
#
#   * platform registers, open by design: coe_standard, coe_adr, coe_golden_path, coe_conformance,
#     twin_obs, config, conformance;
#   * NOT HELD YET (they still resolve for anyone holding an id): ace_instance, ace_trust, ace_event, ace_grant (the
#     ACE engine has no tenant of its own yet). audit_trail is held to its marking only, not to a project's tenant.
#
# icx-sec-02 holds the modernisation kinds to their project's tenant (legacy_app, mdz_assessment, migration_plan,
# mc_refactor_job: tools/modernization/visibility), an AI-Ify decision to its decider's org, vulnresearch to its
# target's org, and every wf_step to the item rule its template declares (tools/workflow_hitl/item_rules).

def _exemption_is_platform(row: dict) -> bool:
    """An exemption with no tenant is the platform's only when it was the platform's FROM THE START: its first row
    was written by a bootstrap identity (``actor_kind: bootstrap``, ``requested_by`` a ``bootstrap:`` id). A
    bootstrap row appended later -- ``migrate_legacy`` gives a PERSON's legacy approved exemption an expiry -- carries
    that person's exemption and is not (review M1). Unreadable: not the platform's."""
    conn = None
    try:
        conn = _thread_conn("rls")
        first = conn.execute(
            "SELECT actor_kind, requested_by FROM idp_rule_exemptions WHERE exemption_key = %s AND event_index = 1",
            (str(row.get("exemption_key") or ""),)).fetchall()
    except Exception as exc:  # noqa: BLE001
        logger.debug("exemption first row %s: %s", row.get("exemption_key"), exc)
        return False
    finally:
        close_quietly(conn)
    if len(first) != 1:
        return False
    kind, requested_by = tuple(first[0])
    return str(kind or "") == "bootstrap" and str(requested_by or "").startswith("bootstrap:")


#: Rows that carry their own tenant and marking: a reader of that tenant, cleared for it. A row with NO tenant fails
#: closed, unless the kind can tell it is the platform's (its platform test; for an exemption: platform from its first
#: row, never from a later bootstrap row); then any reader cleared for it.
#: kind -> (tenant column, marking column, platform test or None)
_TENANT_ROWS = {
    "cortex_audit": ("tenant_id", "classification", None),
    "cortex_finding": ("tenant_id", "classification", None),
    "idp_exemption": ("tenant_id", "classification", _exemption_is_platform),
    "studio_workflow": ("tenant_id", "classification", None),
}
#: Rows that carry a marking and no tenant: a reader cleared for it.
_MARKED_ROWS = {"audit_trail": "classification", "ace_audit": "classification"}
#: Rows of an item with its own visibility rule: the owning module resolves the row for a reader
#: (``thread_record(event_id, reader)``, None for a row that does not exist and one the reader may not see alike).
_ITEM_ROWS = {"factory_builds": "tools.factory_builds.service",
              "evidence_collectors": "tools.evidence_collectors.service"}


def _held_by_id(name: str):
    def check(ref: str, _row: dict, reader: dict | None) -> bool:
        from tools.modernization import visibility

        return getattr(visibility, name)(ref, reader)
    return check


def _aiify_row(_ref: str, row: dict, reader: dict | None) -> bool:
    from tools.modernization.visibility import aiify_visible

    return aiify_visible(str(row.get("source_type") or ""), str(row.get("source_id") or ""),
                         str(row.get("actor") or ""), reader)


def _vr_row(_ref: str, row: dict, reader: dict | None) -> bool:
    from tools.vulnresearch.targets import visible_id

    return visible_id(str(row.get("subject") or ""), reader)


#: Rows of an item held elsewhere (icx-sec-02): kind -> check(ref, row, reader). A modernisation record is its
#: project's (the project's tenant and marking, the row's own marking); an AI-Ify decision is its decider's org's, for
#: a reader cleared for its source; a vulnerability-discovery event is its target's org's.
_HELD_ROWS = {
    "legacy_app": _held_by_id("legacy_app_visible"),
    "mdz_assessment": _held_by_id("assessment_visible"),
    "migration_plan": _held_by_id("plan_visible"),
    "mc_refactor_job": _held_by_id("refactor_job_visible"),
    "aiify_decision": _aiify_row,
    "vulnresearch": _vr_row,
}


#: A declared step's visibility is the item rule its TEMPLATE declares (``item:`` in args/workflow_hitl_templates/;
#: tools/workflow_hitl/item_rules.py, icx-sec-02). One rule for this resolver, /decisions and MCP alike.


def thread_reader() -> dict | None:
    """The signed-in person as a thread reader, org and clearance read fresh from their own row; None for no request,
    a service key or an unreadable row (fail closed). The strict reader the module consoles already share."""
    from tools.store_publisher.service import current_reader

    return current_reader()


def agent_reader(agent: str) -> dict:
    """An agent through MCP: cleared to the MCP results' marking, in no org (it sees synthetic items only)."""
    from tools.store_publisher.service import mcp_reader

    return mcp_reader(agent)


def _cleared_for(reader: dict | None, label: Any) -> bool:
    """Bell-LaPadula read-down over ICDEV's labels (``security_context``). An unknown clearance or label, or none,
    fails closed; ``CUI // <category>`` is CUI."""
    from tools.security.security_context import _CLASSIFICATION_LABELS, classifications_dominated_by

    clearance = " ".join(str((reader or {}).get("clearance") or "").upper().split())
    lab = " ".join(str(label or "").upper().split())
    if clearance not in _CLASSIFICATION_LABELS or not lab:
        return False
    held = classifications_dominated_by(clearance)
    if lab in held:
        return True
    return lab.replace(" ", "").startswith("CUI//") and "CUI" in held


def _of_tenant(reader: dict | None, row: dict, kind: str) -> bool:
    """A row of a tenant is its tenant's only (the reader's org through ``effective_org``: a person with no tenant on
    a single-tenant install is in ``default``). A row with NO tenant is the platform's only when identifiably so, and
    then only for a reader at all; otherwise it fails closed."""
    from tools.saas.auth.middleware import effective_org

    if not reader:
        return False
    tcol, _, is_platform = _TENANT_ROWS[kind]
    tenant = str(row.get(tcol) or "").strip()
    if not tenant:
        return is_platform is not None and bool(is_platform(row))
    org = effective_org(reader)
    return bool(org) and org == tenant


#: Bell-LaPadula read-down over ICDEV's labels, for the item rules outside this module (icx-sec-02).
cleared_for = _cleared_for


def _step_visible(rows: list[dict], reader: dict | None) -> bool:
    """A step is visible when its item is, by the rule its template declares (tools/workflow_hitl/item_rules)."""
    from tools.workflow_hitl.item_rules import step_visible

    return step_visible(rows, reader)


def tenant_row_visible(kind: str, ref: str, reader: dict | None) -> bool:
    """Every row of a tenant-row item (``idp_exemption`` by its exemption key, ``studio_workflow`` by its id) is of
    the reader's tenant and within their clearance: the rule its own thread follows, for a step about that item."""
    table, key = {"idp_exemption": ("idp_rule_exemptions", "exemption_key"),
                  "studio_workflow": ("studio_workflows", "workflow_id")}[kind]
    tcol, mcol, _ = _TENANT_ROWS[kind]
    cols = (key, tcol, mcol)
    conn = None
    try:
        conn = _thread_conn("rls" if kind == "idp_exemption" else "core")
        rows = rows_as_dicts(conn.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE {key} = %s",  # nosec B608
                                          (str(ref),)), cols)
    except Exception as exc:  # noqa: BLE001 — unreadable: not visible
        logger.debug("%s %s: %s", kind, ref, exc)
        return False
    finally:
        close_quietly(conn)
    if kind == "idp_exemption":
        rows = [{**r, "exemption_key": r[key]} for r in rows]
    return bool(rows) and all(_of_tenant(reader, r, kind) and _cleared_for(reader, r.get(mcol)) for r in rows)


def _thread_conn(kind: str):
    from tools.db.storage import get_canvas_connection, get_connection

    if kind == "ace":
        return get_canvas_connection("ICDEV_ACE_DB_URL")
    if kind == "core":  # platform tables with no tenant columns (icx-mdz-01)
        return get_canvas_connection()
    if kind == "mc":
        from tools.migration_canvas.db.init_db import get_connection as mc_connection

        return mc_connection()
    if kind == "aiify":
        from tools.aiify.db.init_db import get_connection as aiify_connection

        return aiify_connection()
    return get_connection()


def _provenance(provenance_id: str) -> Optional[dict]:
    """The ``source_citation_registry`` row a record names (tools/provenance)."""
    if not provenance_id:
        return None
    from tools.db.storage import get_connection

    cols = ("id", "citation_type", "source_table", "source_record_id", "source_hash",
            "classification", "created_at")
    conn = None
    try:
        conn = get_connection()
        rows = rows_as_dicts(conn.execute(
            f"SELECT {', '.join(cols)} FROM source_citation_registry WHERE id = %s",
            (provenance_id,)), cols)
        return rows[0] if rows else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("provenance lookup %s: %s", provenance_id, exc)
        return None
    finally:
        close_quietly(conn)


def resolve_thread(thread_id: str, reader: dict | None = None) -> dict:
    """Follow a violation's thread to the record it rests on, for ``reader``.

    ``resolved`` is false when the record is gone or unreadable; that is itself
    worth seeing, and never hidden behind an empty 200. A record of an item the
    reader may not see (another org, a higher marking, an agent, no reader) reads
    exactly as one that does not exist (icx-sec-01).
    """
    kind, _, ref = str(thread_id or "").partition(":")
    out: dict[str, Any] = {"thread_id": thread_id, "kind": kind, "resolved": False,
                           "record": None, "provenance": None}
    if not ref:
        out["reason"] = "malformed thread id (want <kind>:<ref>)"
        return out
    if kind in _THREAD_TABLES:
        conn_kind, table, id_col, cols = _THREAD_TABLES[kind]
        gate = tuple((_TENANT_ROWS.get(kind) or ())[:2]) or ((_MARKED_ROWS[kind],) if kind in _MARKED_ROWS else ())
        select = tuple(cols) + tuple(c for c in gate if c not in cols)
        conn = None
        try:
            if kind in _ITEM_ROWS:
                import importlib

                rec = importlib.import_module(_ITEM_ROWS[kind]).thread_record(ref, reader)
                rows = [] if rec is None else [{c: rec.get(c) for c in cols}]
            else:
                conn = _thread_conn(conn_kind)
                rows = rows_as_dicts(conn.execute(
                    f"SELECT {', '.join(select)} FROM {table} WHERE {id_col} = %s",  # nosec B608
                    (int(ref) if kind in _INT_REFS and ref.isdigit() else ref,)), select)
        except Exception as exc:  # noqa: BLE001
            out["reason"] = f"{table} unreadable: {exc}"
            return out
        finally:
            close_quietly(conn)
        if kind in _TENANT_ROWS:
            mcol = _TENANT_ROWS[kind][1]
            rows = [r for r in rows if _of_tenant(reader, r, kind) and _cleared_for(reader, r.get(mcol))]
        elif kind in _MARKED_ROWS:
            rows = [r for r in rows if _cleared_for(reader, r.get(_MARKED_ROWS[kind]))]
        elif kind in _HELD_ROWS:
            rows = [r for r in rows if _HELD_ROWS[kind](ref, r, reader)]
        elif kind == "wf_step" and rows and not _step_visible(rows, reader):
            rows = []
        rows = [{c: r.get(c) for c in cols} for r in rows]
        if not rows:
            # The ref is in thread_id already; the reason does not echo it, so a hidden row's answer and an unknown
            # one's are the same apart from the id the caller sent.
            out["reason"] = f"no {table} row with that id"
            return out
        if table == "ace_dispatch_grants":  # the grant itself, then what followed
            rows.sort(key=lambda r: (r["event"] != "granted", str(r["created_at"])))
            out["events"] = [r["event"] for r in rows]
        out.update(resolved=True, record=rows[0], source=table)
        out["provenance"] = _provenance(str(rows[0].get("provenance_id") or ""))
        return out
    if kind == "twin_obs":
        obs_id, _, check_id = ref.partition("#")
        row = load_observation(obs_id)
        if row is None:
            out["reason"] = f"no observation {obs_id}"
            return out
        evidence = json.loads(row.pop("evidence_json"))
        try:
            checks = adapter_for(row["canvas"]).envelope(evidence)["extra"]["checks"]
        except LookupError:
            checks = []
        out.update(resolved=True, source=TABLE, record=row,
                   check=next((c for c in checks if c["id"] == check_id), None))
        return out
    if kind == "config":
        rel, _, want = ref.partition("@")
        path = BASE_DIR / rel
        try:
            have = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            out["reason"] = f"{rel} unreadable: {exc}"
            return out
        out.update(resolved=True, source="file", record={"path": rel, "sha256": have},
                   unchanged=have.startswith(want) if want else None)
        return out
    if kind == "conformance":
        try:
            from tools.conformance.feature_audit import load_snapshot

            report = load_snapshot()
        except Exception as exc:  # noqa: BLE001
            out["reason"] = f"conformance snapshot unreadable: {exc}"
            return out
        match = [f for f in report.get("features", []) if f.get("key") == ref]
        if ref == "census":
            out.update(resolved=True, source="args/feature_conformance_census.txt",
                       record={"summary": report.get("summary")})
        elif match:
            out.update(resolved=True, source=report["source"]["snapshot"], record=match[0])
        else:
            out["reason"] = f"no feature {ref} in the snapshot"
        return out
    out["reason"] = f"unknown thread kind {kind!r}"
    return out


# ── CLI ──────────────────────────────────────────────────────────────────────


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Governance twins: observe, list, replay, thread.")
    ap.add_argument("--observe", action="store_true", help="Observe and record (all or --canvas)")
    ap.add_argument("--no-record", action="store_true", help="With --observe: do not record")
    ap.add_argument("--list", action="store_true", help="List recorded observations")
    ap.add_argument("--replay", metavar="OBSERVATION_ID", help="Re-judge a recorded observation")
    ap.add_argument("--thread", metavar="THREAD_ID", help="Resolve a violation's thread")
    ap.add_argument("--canvas", help="Restrict to one governance twin (cortex, ace, cwk, ...)")
    ap.add_argument("--json", action="store_true", help="JSON output (the default)")
    args = ap.parse_args(argv)

    if args.observe:
        keys = [args.canvas] if args.canvas else list(governance_adapters())
        out: Any = [observe(adapter_for(k), record=not args.no_record) for k in keys]
    elif args.list:
        out = list_observations(args.canvas, limit=50)
    elif args.replay:
        out = replay_any(args.replay)
        out.pop("envelope", None)
    elif args.thread:
        out = resolve_thread(args.thread)
    else:
        out = [a.describe() for a in governance_adapters().values()]
    print(json.dumps(out, indent=2, default=str))
    if args.replay and not out.get("match"):
        return 1
    return 0


if __name__ == "__main__":
    # Run the imported module's main: the adapters subclass ITS base class, and
    # under ``-m`` this file is ``__main__``, a second copy they never saw.
    from tools.twin_core import governance as _governance

    raise SystemExit(_governance.main())
