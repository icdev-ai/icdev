#!/usr/bin/env python3
# CUI // SP-CTI
"""PROV-AGENT Provenance Recorder — W3C PROV standard (D287).

Records Entity/Activity/Relation provenance data (PostgreSQL, or SQLite).

What populates it automatically (aia-rec-03). There is no span completion
callback; earlier text here claimed one and nothing implemented it, so no
``llm_call`` activity was ever written. The two writers that exist:

* Every served LLM call. ``LLMRouter._log_telemetry`` (tools/llm/router.py), after
  it writes the ``ai_telemetry`` row, calls :func:`record_llm_call`. That writes an
  ``llm_call`` activity whose id is ``llm_call:<ai_telemetry.id>`` and whose
  ``trace_id`` is the call's correlation id. It is ``wasAssociatedWith`` a ``model``
  entity (provider + model id + config hash). It ``used`` a ``prompt`` entity
  (prompt hash, system prompt hash, prompt-registry versions). A ``response``
  entity (response hash) ``wasGeneratedBy`` it.
* Every registered citation made while a correlation id is in scope.
  ``tools.provenance.registry.register_citation`` calls
  :func:`link_artifact_to_calls`. The artifact entity (``<source_table>:<source_record_id>``)
  ``wasGeneratedBy`` each ``llm_call`` with that correlation id, and
  ``wasDerivedFrom`` that call's response. :func:`calls_for_artifact` resolves an
  artifact back to its ``ai_telemetry`` rows.

Both writers are best-effort. A missing prov table is skipped quietly, and any
other failure is logged. A served call or a citation never fails on provenance.

Entity types: prompt, response, model, document, code, report, artifact
Activity types: tool_invocation, llm_call, decision, review, generation
Relation types: wasGeneratedBy, used, wasAssociatedWith, wasInformedBy, wasDerivedFrom, wasAttributedTo

Usage:
    from tools.observability.provenance.prov_recorder import ProvRecorder
    recorder = ProvRecorder()

    entity_id = recorder.record_entity("prompt", "User query", content_hash="abc...")
    activity_id = recorder.record_activity("llm_call", "Claude Opus invocation")
    recorder.record_relation("wasGeneratedBy", entity_id, activity_id)
"""

import hashlib
import json
import os
import sqlite3
import uuid
from tools.db.storage import get_connection, is_pg
from tools.logging.icdev_logger import get_logger
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = get_logger("icdev.observability.provenance")

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
DB_PATH = BASE_DIR / "data" / "icdev.db"

# Backend-appropriate DB error tuple. Writes route through get_connection,
# which targets PostgreSQL by default; PG raises psycopg2.Error subclasses
# that sqlite3.Error does not cover.
try:  # pragma: no cover - import guard
    import psycopg2

    _DB_ERRORS: tuple = (sqlite3.Error, psycopg2.Error)
except ImportError:  # sqlite-only install
    _DB_ERRORS = (sqlite3.Error,)


def _db_file_missing(db_path: Path) -> bool:
    """Whether the SQLite file gate should short-circuit I/O.

    Only meaningful when the effective backend is SQLite. Under the
    PG-primary runtime, I/O goes through get_connection (PostgreSQL) and the
    .db path is ignored, so the file-existence gate must NOT apply — otherwise
    provenance writes silently no-op on a clean PG deployment (data loss).
    """
    return not is_pg() and not db_path.exists()


class ProvRecorder:
    """W3C PROV-AGENT provenance recorder (D287).

    Records entities, activities, and relations in append-only SQLite tables.
    Follows NIST AI RMF MEASURE 2.5 (provenance).
    """

    def __init__(
        self,
        db_path: Optional[Path] = None,
        agent_id: Optional[str] = None,
        project_id: Optional[str] = None,
        classification: str = "CUI",
    ):
        self._db_path = db_path or DB_PATH
        self._agent_id = agent_id
        self._project_id = project_id
        self._classification = classification

    def _content_tracing_enabled(self) -> bool:
        return os.environ.get("ICDEV_CONTENT_TRACING_ENABLED", "").lower() in ("true", "1", "yes")

    def record_entity(
        self,
        entity_type: str,
        label: str,
        content: Optional[str] = None,
        content_hash: Optional[str] = None,
        attributes: Optional[Dict[str, Any]] = None,
        trace_id: Optional[str] = None,
        span_id: Optional[str] = None,
    ) -> Optional[str]:
        """Record a provenance entity (D287).

        Args:
            entity_type: prompt, response, document, code, report, artifact.
            label: Human-readable label.
            content: Entity content (only stored if content tracing enabled).
            content_hash: SHA-256 hash (computed from content if not provided).
            attributes: Additional metadata.
            trace_id: Associated trace ID.
            span_id: Associated span ID.

        Returns:
            Entity ID or None if DB unavailable.
        """
        entity_id = str(uuid.uuid4())

        if content and not content_hash:
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()

        stored_content = content if self._content_tracing_enabled() else None

        if _db_file_missing(self._db_path):
            return None

        try:
            conn = get_connection(db_path=str(self._db_path))
            conn.execute(
                """INSERT INTO prov_entities
                   (id, entity_type, label, content_hash, content, attributes,
                    trace_id, span_id, agent_id, project_id, classification)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    entity_id,
                    entity_type,
                    label,
                    content_hash,
                    stored_content,
                    json.dumps(attributes or {}),
                    trace_id,
                    span_id,
                    self._agent_id,
                    self._project_id,
                    self._classification,
                ),
            )
            conn.commit()
            conn.close()
            return entity_id
        except _DB_ERRORS as e:
            logger.error("Failed to record entity: %s", e)
            return None

    def record_activity(
        self,
        activity_type: str,
        label: str,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        attributes: Optional[Dict[str, Any]] = None,
        trace_id: Optional[str] = None,
        span_id: Optional[str] = None,
    ) -> Optional[str]:
        """Record a provenance activity (D287).

        Args:
            activity_type: tool_invocation, llm_call, decision, review, generation.
            label: Human-readable label.
            start_time: ISO format start time.
            end_time: ISO format end time.
            attributes: Additional metadata.
            trace_id: Associated trace ID.
            span_id: Associated span ID.

        Returns:
            Activity ID or None.
        """
        activity_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        if _db_file_missing(self._db_path):
            return None

        try:
            conn = get_connection(db_path=str(self._db_path))
            conn.execute(
                """INSERT INTO prov_activities
                   (id, activity_type, label, start_time, end_time, attributes,
                    trace_id, span_id, agent_id, project_id, classification)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    activity_id,
                    activity_type,
                    label,
                    start_time or now,
                    end_time,
                    json.dumps(attributes or {}),
                    trace_id,
                    span_id,
                    self._agent_id,
                    self._project_id,
                    self._classification,
                ),
            )
            conn.commit()
            conn.close()
            return activity_id
        except _DB_ERRORS as e:
            logger.error("Failed to record activity: %s", e)
            return None

    def record_relation(
        self,
        relation_type: str,
        subject_id: str,
        object_id: str,
        attributes: Optional[Dict[str, Any]] = None,
        trace_id: Optional[str] = None,
    ) -> bool:
        """Record a provenance relation (D287).

        Args:
            relation_type: wasGeneratedBy, used, wasInformedBy, wasDerivedFrom, wasAttributedTo.
            subject_id: Source entity/activity ID.
            object_id: Target entity/activity ID.
            attributes: Additional metadata.
            trace_id: Associated trace ID.

        Returns:
            True if recorded, False on failure.
        """
        if _db_file_missing(self._db_path):
            return False

        try:
            conn = get_connection(db_path=str(self._db_path))
            conn.execute(
                """INSERT INTO prov_relations
                   (relation_type, subject_id, object_id, attributes,
                    trace_id, project_id, classification)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (
                    relation_type,
                    subject_id,
                    object_id,
                    json.dumps(attributes or {}),
                    trace_id,
                    self._project_id,
                    self._classification,
                ),
            )
            conn.commit()
            conn.close()
            return True
        except _DB_ERRORS as e:
            logger.error("Failed to record relation: %s", e)
            return False

    def get_lineage(
        self,
        entity_id: str,
        direction: str = "backward",
        max_depth: int = 50,
    ) -> List[Dict]:
        """Query provenance lineage for an entity.

        Args:
            entity_id: Starting entity ID.
            direction: "backward" (what produced this?) or "forward" (what did this produce?).
            max_depth: Maximum traversal depth.

        Returns:
            List of relation dicts forming the lineage chain.
        """
        if _db_file_missing(self._db_path):
            return []

        results = []
        visited = set()
        queue = [entity_id]

        try:
            conn = get_connection(db_path=str(self._db_path))

            depth = 0
            while queue and depth < max_depth:
                current = queue.pop(0)
                if current in visited:
                    continue
                visited.add(current)

                if direction == "backward":
                    rows = conn.execute(
                        "SELECT * FROM prov_relations WHERE subject_id = %s",
                        (current,),
                    ).fetchall()
                    for row in rows:
                        results.append(dict(row))
                        queue.append(row["object_id"])
                else:
                    rows = conn.execute(
                        "SELECT * FROM prov_relations WHERE object_id = %s",
                        (current,),
                    ).fetchall()
                    for row in rows:
                        results.append(dict(row))
                        queue.append(row["subject_id"])

                depth += 1

            conn.close()
        except _DB_ERRORS as e:
            logger.error("Lineage query error: %s", e)

        return results

    def export_prov_json(self, project_id: Optional[str] = None) -> Dict:
        """Export provenance data in PROV-JSON format.

        Args:
            project_id: Filter by project. Defaults to recorder's project_id.

        Returns:
            PROV-JSON dictionary.
        """
        pid = project_id or self._project_id
        if _db_file_missing(self._db_path):
            return {"entity": {}, "activity": {}, "relation": []}

        try:
            conn = get_connection(db_path=str(self._db_path))

            where = "WHERE project_id = ?" if pid else ""
            params = (pid,) if pid else ()

            entities = conn.execute(f"SELECT * FROM prov_entities {where}", params).fetchall()  # nosec B608 -- table/column names are internal constants, not user input
            activities = conn.execute(f"SELECT * FROM prov_activities {where}", params).fetchall()  # nosec B608 -- table/column names are internal constants, not user input
            relations = conn.execute(f"SELECT * FROM prov_relations {where}", params).fetchall()  # nosec B608 -- table/column names are internal constants, not user input
            conn.close()

            return {
                "prefix": {"prov": "http://www.w3.org/ns/prov#", "icdev": "urn:icdev:"},
                "entity": {
                    e["id"]: {
                        "prov:type": e["entity_type"],
                        "prov:label": e["label"],
                        "icdev:content_hash": e["content_hash"],
                    }
                    for e in entities
                },
                "activity": {
                    a["id"]: {
                        "prov:type": a["activity_type"],
                        "prov:label": a["label"],
                        "prov:startTime": a["start_time"],
                        "prov:endTime": a["end_time"],
                    }
                    for a in activities
                },
                "relation": [
                    {
                        "prov:type": r["relation_type"],
                        "prov:subject": r["subject_id"],
                        "prov:object": r["object_id"],
                    }
                    for r in relations
                ],
            }
        except _DB_ERRORS as e:
            logger.error("PROV-JSON export error: %s", e)
            return {"entity": {}, "activity": {}, "relation": []}


# ---------------------------------------------------------------------------
# aia-rec-03: LLM call provenance and artifact -> call links
# ---------------------------------------------------------------------------
LLM_CALL = "llm_call"

_INSERT_ENTITY = (
    "INSERT INTO prov_entities (id, entity_type, label, content_hash, attributes, "
    "trace_id, project_id, classification) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (id) DO NOTHING"
)
_INSERT_RELATION = (
    "INSERT INTO prov_relations (relation_type, subject_id, object_id, attributes, "
    "trace_id, project_id, classification) VALUES (%s, %s, %s, %s, %s, %s, %s)"
)


def _stable_id(kind: str, *parts: Any) -> str:
    """A deterministic entity id, so one model or prompt is one entity across calls."""
    blob = "|".join("" if p is None else str(p) for p in parts)
    return f"{kind}:" + hashlib.sha256(blob.encode("utf-8", errors="replace")).hexdigest()[:24]


def artifact_ref(source_table: str, source_record_id: str) -> str:
    """The reference an artifact is known by in PROV: ``<source_table>:<source_record_id>``."""
    return f"{source_table}:{source_record_id}"


def _prov_tables_absent(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return "prov_" in msg and ("no such table" in msg or "does not exist" in msg)


def _log_failure(what: str, exc: BaseException) -> None:
    if _prov_tables_absent(exc):
        logger.debug("%s skipped: prov tables absent (%s)", what, exc)
    else:
        logger.warning("%s failed: %s", what, exc)


def _connect(db_path: Optional[Any]):
    return get_connection(db_path=str(db_path)) if db_path else get_connection()


def _quietly(fn) -> None:
    try:
        fn()
    except Exception:  # noqa: BLE001 -- cleanup on an already-failed path
        pass


def record_llm_call(
    telemetry_id: str,
    *,
    provider: str,
    model_id: str,
    prompt_hash: Optional[str],
    response_hash: Optional[str],
    call_record: Optional[Dict[str, Any]] = None,
    function: str = "",
    latency_ms: float = 0.0,
    project_id: Optional[str] = None,
    classification: str = "CUI",
    db_path: Optional[Any] = None,
) -> Optional[str]:
    """Record one served LLM call as PROV, in one transaction. Never raises.

    Called by ``LLMRouter._log_telemetry`` with the id of the ``ai_telemetry`` row it
    just wrote. Returns the activity id (``llm_call:<telemetry_id>``), or None when
    nothing was recorded (no id, prov tables absent, or a database error).
    """
    if not telemetry_id:
        return None
    rec = call_record or {}
    correlation_id = rec.get("correlation_id") or None
    config_hash = rec.get("config_hash")
    try:
        versions = json.loads(rec.get("prompt_versions_json") or "null")
    except (TypeError, ValueError):
        versions = None

    activity_id = f"{LLM_CALL}:{telemetry_id}"
    model_ent = _stable_id("model", provider, model_id, config_hash)
    prompt_ent = _stable_id("prompt", prompt_hash, rec.get("system_prompt_hash"), rec.get("prompt_versions_json"))
    response_ent = f"response:{telemetry_id}"
    end = datetime.now(timezone.utc)
    start = datetime.fromtimestamp(end.timestamp() - float(latency_ms or 0) / 1000.0, tz=timezone.utc)
    activity_attrs = {
        "telemetry_id": telemetry_id,
        "function": function,
        "provider": provider,
        "model_id": model_id,
        "requested_model": rec.get("requested_model"),
        "logical_model": rec.get("logical_model"),
        "fallback_index": rec.get("fallback_index"),
        "config_hash": config_hash,
        "correlation_id": correlation_id,
        "latency_ms": latency_ms,
    }
    entities = (
        (model_ent, "model", f"{provider}/{model_id}", config_hash,
         {"provider": provider, "model_id": model_id, "config_hash": config_hash,
          "logical_model": rec.get("logical_model")}),
        (prompt_ent, "prompt", f"prompt {prompt_hash or ''}".strip(), prompt_hash,
         {"prompt_hash": prompt_hash, "system_prompt_hash": rec.get("system_prompt_hash"),
          "prompt_versions": versions}),
        (response_ent, "response", f"response to {activity_id}", response_hash,
         {"response_hash": response_hash, "telemetry_id": telemetry_id}),
    )
    relations = (
        ("wasAssociatedWith", activity_id, model_ent),
        ("used", activity_id, prompt_ent),
        ("wasGeneratedBy", response_ent, activity_id),
    )

    conn = None
    try:
        conn = _connect(db_path)
        conn.execute(
            """INSERT INTO prov_activities
               (id, activity_type, label, start_time, end_time, attributes,
                trace_id, project_id, classification)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (activity_id, LLM_CALL, f"{function or 'llm'} via {provider}/{model_id}",
             start.isoformat(), end.isoformat(), json.dumps(activity_attrs, default=str),
             correlation_id, project_id, classification),
        )
        for ent_id, ent_type, label, chash, attrs in entities:
            conn.execute(_INSERT_ENTITY, (ent_id, ent_type, label, chash, json.dumps(attrs, default=str),
                                          correlation_id, project_id, classification))
        for rel_type, subject, obj in relations:
            conn.execute(_INSERT_RELATION, (rel_type, subject, obj, "{}", correlation_id,
                                            project_id, classification))
        conn.commit()
        return activity_id
    except Exception as exc:  # noqa: BLE001 -- best-effort, never fails the served call
        if conn is not None:
            _quietly(conn.rollback)
        _log_failure("PROV llm_call record", exc)
        return None
    finally:
        if conn is not None:
            _quietly(conn.close)


def link_artifact_to_calls(
    ref: str,
    correlation_id: Optional[str],
    *,
    project_id: Optional[str] = None,
    classification: str = "CUI",
    conn=None,
    db_path: Optional[Any] = None,
) -> int:
    """Link artifact *ref* to every ``llm_call`` that shares *correlation_id*. Never raises.

    Writes an ``artifact`` entity, plus ``wasGeneratedBy`` (artifact -> call) and
    ``wasDerivedFrom`` (artifact -> that call's response) for each call not yet
    linked. With ``conn`` the work runs inside a SAVEPOINT on it, so a failure here
    (a missing prov table aborts a PostgreSQL transaction) never spoils the
    caller's transaction; the caller still owns the commit. Returns the number of
    calls newly linked.
    """
    if not ref or not correlation_id:
        return 0
    own = conn is None
    try:
        if own:
            conn = _connect(db_path)
        else:
            conn.execute("SAVEPOINT prov_link")
        calls = [
            r["id"] for r in conn.execute(
                "SELECT id FROM prov_activities WHERE activity_type = %s AND trace_id = %s",
                (LLM_CALL, correlation_id),
            ).fetchall()
        ]
        linked = 0
        if calls:
            ent_id = _stable_id("artifact", ref)
            conn.execute(_INSERT_ENTITY, (ent_id, "artifact", ref, None,
                                          json.dumps({"artifact_ref": ref}), correlation_id,
                                          project_id, classification))
            seen = {
                r["object_id"] for r in conn.execute(
                    "SELECT object_id FROM prov_relations WHERE subject_id = %s AND relation_type = %s",
                    (ent_id, "wasGeneratedBy"),
                ).fetchall()
            }
            for act_id in calls:
                if act_id in seen:
                    continue
                attrs = json.dumps({"correlation_id": correlation_id})
                conn.execute(_INSERT_RELATION, ("wasGeneratedBy", ent_id, act_id, attrs,
                                                correlation_id, project_id, classification))
                conn.execute(_INSERT_RELATION, ("wasDerivedFrom", ent_id,
                                                "response:" + act_id.split(":", 1)[1], attrs,
                                                correlation_id, project_id, classification))
                linked += 1
        if own:
            conn.commit()
        else:
            conn.execute("RELEASE SAVEPOINT prov_link")
        return linked
    except Exception as exc:  # noqa: BLE001 -- best-effort, never fails the citation
        if conn is not None:
            if own:
                _quietly(conn.rollback)
            else:
                _quietly(lambda: conn.execute("ROLLBACK TO SAVEPOINT prov_link"))
                _quietly(lambda: conn.execute("RELEASE SAVEPOINT prov_link"))
        _log_failure("PROV artifact link", exc)
        return 0
    finally:
        if own and conn is not None:
            _quietly(conn.close)


def calls_for_artifact(ref: str, db_path: Optional[Any] = None) -> List[Dict[str, Any]]:
    """The ``ai_telemetry`` rows of the LLM calls that produced artifact *ref*.

    Follows ``wasGeneratedBy`` from the artifact entity to its ``llm_call``
    activities. Returns ``[]`` when there are none or the tables are absent.
    """
    if not ref:
        return []
    conn = None
    try:
        conn = _connect(db_path)
        acts = [
            r["object_id"] for r in conn.execute(
                "SELECT object_id FROM prov_relations WHERE subject_id = %s AND relation_type = %s",
                (_stable_id("artifact", ref), "wasGeneratedBy"),
            ).fetchall()
        ]
        ids = [a.split(":", 1)[1] for a in acts if a.startswith(LLM_CALL + ":")]
        if not ids:
            return []
        marks = ", ".join(["%s"] * len(ids))
        rows = conn.execute(
            f"SELECT * FROM ai_telemetry WHERE id IN ({marks}) ORDER BY logged_at",  # nosec B608 -- placeholders only
            tuple(ids),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:  # noqa: BLE001 -- a read; report empty rather than raise
        _log_failure("PROV artifact resolve", exc)
        return []
    finally:
        if conn is not None:
            _quietly(conn.close)
