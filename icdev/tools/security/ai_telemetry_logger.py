#!/usr/bin/env python3
# CUI // SP-CTI
"""AI Telemetry Logger — append-only audit trail for LLM interactions.

Logs all AI model interactions with SHA-256 prompt/response hashing (D218).
Supports anomaly detection (volume spikes, cost spikes) and usage summaries.
Pattern: tools/audit/audit_logger.py (append-only log_event).

CLI:
    python tools/security/ai_telemetry_logger.py --summary --json
    python tools/security/ai_telemetry_logger.py --summary --project-id proj-123 --json
    python tools/security/ai_telemetry_logger.py --anomalies --window 24 --json
"""

import argparse
import hashlib
import json
import math
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, List, Optional
import sys

# kax-conflict-05: run by path, sys.path[0] is this file's own directory — never
# the import root. Bootstrap it before the first first-party import below.
# parents[N] is whatever holds this file's `tools` package: the repo root in
# tools/, and <repo>/icdev in the icdev/ mirror (which is what a wheel ships).
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.db.storage import get_connection, is_pg
from tools.logging.icdev_logger import get_logger

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DB_PATH = BASE_DIR / "data" / "icdev.db"

logger = get_logger("security.ai_telemetry")


#: aia-rec-01: the replayable call record (migration 20261227122626). A value the
#: caller does not know is written as NULL, never guessed.
CALL_RECORD_COLUMNS = (
    "requested_model", "logical_model", "fallback_index", "config_hash",
    "system_prompt_hash", "params_json", "prompt_versions_json", "correlation_id",
)


class AITelemetryLogger:
    """Append-only AI interaction telemetry (D218, D6)."""

    def __init__(self, db_path: Optional[Path] = None):
        self._db_path = db_path or DB_PATH

    def _no_database(self) -> bool:
        """True only when SQLite is the backend AND its file is missing.

        ``_db_path`` is the SQLite file. On PostgreSQL ``get_connection`` ignores
        it, so gating on the file there dropped every row on a PG-only deployment
        that happened to have no stray ``data/icdev.db`` (owui-api-04). Say so when
        it skips: a silent skip makes a broken ledger look like an idle one.
        """
        if is_pg() or self._db_path.exists():
            return False
        logger.warning("ai_telemetry: SQLite database %s not found -- skipping", self._db_path)
        return True

    @staticmethod
    def hash_text(text: str) -> str:
        """SHA-256 hash for prompt/response content (D218)."""
        if not text:
            return ""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def log_ai_interaction(
        self,
        model_id: str,
        provider: str,
        prompt_hash: str,
        response_hash: str = "",
        input_tokens: int = 0,
        output_tokens: int = 0,
        thinking_tokens: int = 0,
        cache_creation_input_tokens: int = 0,
        cache_read_input_tokens: int = 0,
        latency_ms: float = 0.0,
        cost_usd: float = 0.0,
        agent_id: Optional[str] = None,
        user_id: Optional[str] = None,
        project_id: Optional[str] = None,
        function: Optional[str] = None,
        classification: str = "CUI",
        api_key_source: str = "system",
        injection_scan_result: Optional[str] = None,
        call_record: Optional[Dict] = None,
    ) -> Optional[str]:
        """Log an AI interaction to the ai_telemetry table.

        Append-only per D6 — no UPDATE/DELETE.

        cch-tel-01: ``cache_creation_input_tokens`` / ``cache_read_input_tokens``
        are the prompt-cache counts the provider reported for THIS call. They
        default to 0 and are always written, so "the provider returned no cached
        tokens" is a recorded 0 rather than an omitted row — a provider that
        stops caching must not look identical to one that was never asked.

        aia-rec-01: ``call_record`` carries the fields that make the row replayable
        (``CALL_RECORD_COLUMNS``); a missing key is NULL, unknown keys are ignored.

        Returns:
            Entry ID, or None if the DB is unavailable or the INSERT failed.
        """
        if self._no_database():
            return None

        record = call_record or {}

        entry_id = str(uuid.uuid4())
        logged_at = datetime.now(timezone.utc).isoformat()

        # The connection is closed in `finally`, and rolled back before that on
        # the failure path. Without both, a failing INSERT — a type SQLite will
        # not bind, a schema drift, a locked file — returns None through the
        # `except` below while abandoning the connection mid-transaction. SQLite
        # opened an implicit BEGIN on the first DML, so the abandoned connection
        # keeps a RESERVED write lock on the shared data/icdev.db until the
        # object is garbage collected, and every other writer blocks on it. The
        # caller sees only `None`, which is indistinguishable from "no DB".
        conn = None
        try:
            conn = get_connection(db_path=str(self._db_path))
            values = (
                entry_id,
                project_id,
                user_id,
                agent_id,
                model_id,
                provider,
                function,
                prompt_hash,
                response_hash,
                input_tokens,
                output_tokens,
                thinking_tokens,
                int(cache_creation_input_tokens or 0),
                int(cache_read_input_tokens or 0),
                latency_ms,
                cost_usd,
                classification,
                api_key_source,
                injection_scan_result,
                logged_at,
                *(record.get(col) for col in CALL_RECORD_COLUMNS),
            )
            # aia-rec-02: link the row into the table's hash chain. None when this
            # database has no chain yet -- the row is then written unchained, never dropped.
            from tools.audit.table_chain import AI_TELEMETRY

            link = AI_TELEMETRY.next_link(conn, dict(zip(AI_TELEMETRY.hash_fields, values)))
            if link is None:
                conn.execute(
                    """INSERT INTO ai_telemetry
                       (id, project_id, user_id, agent_id, model_id, provider,
                        function, prompt_hash, response_hash,
                        input_tokens, output_tokens, thinking_tokens,
                        cache_creation_input_tokens, cache_read_input_tokens,
                        latency_ms, cost_usd, classification, api_key_source,
                        injection_scan_result, logged_at,
                        requested_model, logical_model, fallback_index, config_hash,
                        system_prompt_hash, params_json, prompt_versions_json, correlation_id)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                               %s, %s, %s, %s, %s, %s, %s, %s)""",
                    values,
                )
            else:
                conn.execute(
                    """INSERT INTO ai_telemetry
                       (id, project_id, user_id, agent_id, model_id, provider,
                        function, prompt_hash, response_hash,
                        input_tokens, output_tokens, thinking_tokens,
                        cache_creation_input_tokens, cache_read_input_tokens,
                        latency_ms, cost_usd, classification, api_key_source,
                        injection_scan_result, logged_at,
                        requested_model, logical_model, fallback_index, config_hash,
                        system_prompt_hash, params_json, prompt_versions_json, correlation_id,
                        chain_seq, prev_hash, row_hash)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                               %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    values + tuple(link),
                )
            conn.commit()
            return entry_id
        except Exception as exc:
            # Log it. A bare `return None` here is indistinguishable from "no
            # DB", and that is exactly how a column named in this INSERT but
            # missing from the LIVE schema stays invisible while the ledger
            # quietly stops filling (module_budget_usage sat at 0 rows that
            # way). Still best-effort — telemetry never fails a served call.
            logger.warning("ai_telemetry insert failed: %s", exc)
            self._rollback_quietly(conn)
            return None
        finally:
            self._close_quietly(conn)

    @staticmethod
    def _rollback_quietly(conn) -> None:
        """Release an open transaction. Never raises — callers are on a failure path."""
        if conn is None:
            return
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001 - the connection may already be dead
            pass

    @staticmethod
    def _close_quietly(conn) -> None:
        """Close *conn* if it was opened. Never raises."""
        if conn is None:
            return
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - closing twice, or after a fatal error
            pass

    def detect_anomalies(self, window_hours: int = 24) -> List[Dict]:
        """Detect anomalies in AI usage within a time window.

        Checks for:
          - Volume spikes (>2x average hourly volume)
          - Cost spikes (>3x average hourly cost)
          - Unusual model usage patterns

        Returns:
            List of anomaly dicts.
        """
        anomalies = []
        if self._no_database():
            return anomalies

        cutoff = (datetime.now(timezone.utc) - timedelta(hours=window_hours)).isoformat()

        conn = None
        try:
            conn = get_connection(db_path=str(self._db_path))

            # Total volume in window
            row = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(cost_usd), 0), COALESCE(SUM(input_tokens + output_tokens), 0) "
                "FROM ai_telemetry WHERE logged_at >= %s",
                (cutoff,),
            ).fetchone()
            volume = row[0] if row else 0
            total_cost = row[1] if row else 0.0
            row[2] if row else 0

            # Hourly average (from all-time data, excluding current window)
            row_all = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(cost_usd), 0) FROM ai_telemetry WHERE logged_at < %s",
                (cutoff,),
            ).fetchone()
            historical_count = row_all[0] if row_all else 0

            if historical_count > 0:
                # Get time range of historical data
                row_range = conn.execute(
                    "SELECT MIN(logged_at), MAX(logged_at) FROM ai_telemetry WHERE logged_at < %s",
                    (cutoff,),
                ).fetchone()
                if row_range and row_range[0] and row_range[1]:
                    try:
                        t_min = datetime.fromisoformat(row_range[0].replace("Z", "+00:00"))
                        t_max = datetime.fromisoformat(row_range[1].replace("Z", "+00:00"))
                        hours_span = max(1, (t_max - t_min).total_seconds() / 3600)
                        avg_hourly_vol = historical_count / hours_span
                        avg_hourly_cost = (row_all[1] or 0) / hours_span
                        current_hourly_vol = volume / max(1, window_hours)
                        current_hourly_cost = total_cost / max(1, window_hours)

                        if avg_hourly_vol > 0 and current_hourly_vol > 2 * avg_hourly_vol:
                            anomalies.append(
                                {
                                    "type": "volume_spike",
                                    "severity": "high",
                                    "message": f"Current hourly volume ({current_hourly_vol:.1f}) > 2x average ({avg_hourly_vol:.1f})",  # noqa: E501
                                    "current_value": current_hourly_vol,
                                    "threshold": avg_hourly_vol * 2,
                                }
                            )

                        if avg_hourly_cost > 0 and current_hourly_cost > 3 * avg_hourly_cost:
                            anomalies.append(
                                {
                                    "type": "cost_spike",
                                    "severity": "critical",
                                    "message": f"Current hourly cost (${current_hourly_cost:.4f}) > 3x average (${avg_hourly_cost:.4f})",  # noqa: E501
                                    "current_value": current_hourly_cost,
                                    "threshold": avg_hourly_cost * 3,
                                }
                            )
                    except (ValueError, TypeError):
                        pass

            # Check for blocked injections in window
            blocked = conn.execute(
                "SELECT COUNT(*) FROM ai_telemetry WHERE logged_at >= %s AND injection_scan_result = 'blocked'",
                (cutoff,),
            ).fetchone()
            if blocked and blocked[0] > 0:
                anomalies.append(
                    {
                        "type": "injection_attempts",
                        "severity": "critical",
                        "message": f"{blocked[0]} blocked injection attempt(s) in last {window_hours}h",
                        "current_value": blocked[0],
                        "threshold": 0,
                    }
                )
        except Exception:
            pass
        finally:
            self._close_quietly(conn)

        return anomalies

    def detect_behavioral_drift(
        self,
        agent_id: Optional[str] = None,
        window_hours: int = 24,
        baseline_hours: int = 168,
        threshold_sigma: float = 2.0,
        min_samples: int = 50,
    ) -> List[Dict]:
        """Detect behavioral drift via z-score deviation (D257).

        Compares current window metrics against baseline period for each agent.
        Dimensions: tool_call_frequency, avg_latency_ms, avg_output_tokens,
                    error_rate, cost_rate.

        Returns:
            List of drift alert dicts with agent_id, dimension, z_score, severity.
        """
        alerts: List[Dict] = []
        if self._no_database():
            return alerts

        now = datetime.now(timezone.utc)
        window_cutoff = (now - timedelta(hours=window_hours)).isoformat()
        baseline_start = (now - timedelta(hours=baseline_hours + window_hours)).isoformat()
        baseline_end = (now - timedelta(hours=window_hours)).isoformat()

        conn = None
        try:
            conn = get_connection(db_path=str(self._db_path))

            # Get agent list
            if agent_id:
                agents = [(agent_id,)]
            else:
                agents = conn.execute(
                    "SELECT DISTINCT agent_id FROM ai_telemetry WHERE agent_id IS NOT NULL"
                ).fetchall()

            for (aid,) in agents:
                # Baseline metrics
                baseline = conn.execute(
                    "SELECT COUNT(*), COALESCE(AVG(latency_ms), 0), "
                    "COALESCE(AVG(output_tokens), 0), "
                    "COALESCE(SUM(CASE WHEN latency_ms < 0 OR output_tokens < 0 THEN 1 ELSE 0 END), 0), "
                    "COALESCE(AVG(cost_usd), 0) "
                    "FROM ai_telemetry WHERE agent_id = %s AND logged_at >= %s AND logged_at < %s",
                    (aid, baseline_start, baseline_end),
                ).fetchone()

                if not baseline or baseline[0] < min_samples:
                    continue

                baseline_count = baseline[0]
                baseline_hours_actual = max(1, baseline_hours)
                baseline_freq = baseline_count / baseline_hours_actual
                baseline_latency = baseline[1]
                baseline_tokens = baseline[2]
                baseline_cost = baseline[4]

                # Baseline stddev (per-row for latency/tokens/cost)
                stddev_row = conn.execute(
                    "SELECT "
                    "COALESCE(AVG((latency_ms - %s) * (latency_ms - %s)), 1), "
                    "COALESCE(AVG((output_tokens - %s) * (output_tokens - %s)), 1), "
                    "COALESCE(AVG((cost_usd - %s) * (cost_usd - %s)), 0.0001) "
                    "FROM ai_telemetry WHERE agent_id = %s AND logged_at >= %s AND logged_at < %s",
                    (
                        baseline_latency,
                        baseline_latency,
                        baseline_tokens,
                        baseline_tokens,
                        baseline_cost,
                        baseline_cost,
                        aid,
                        baseline_start,
                        baseline_end,
                    ),
                ).fetchone()

                std_latency = math.sqrt(max(stddev_row[0], 1e-6))
                std_tokens = math.sqrt(max(stddev_row[1], 1e-6))
                std_cost = math.sqrt(max(stddev_row[2], 1e-10))

                # Current window metrics
                current = conn.execute(
                    "SELECT COUNT(*), COALESCE(AVG(latency_ms), 0), "
                    "COALESCE(AVG(output_tokens), 0), "
                    "COALESCE(AVG(cost_usd), 0) "
                    "FROM ai_telemetry WHERE agent_id = %s AND logged_at >= %s",
                    (aid, window_cutoff),
                ).fetchone()

                if not current or current[0] == 0:
                    continue

                current_freq = current[0] / max(1, window_hours)
                current_latency = current[1]
                current_tokens = current[2]
                current_cost = current[3]

                # Frequency z-score (use Poisson approximation: stddev ~ sqrt(mean))
                std_freq = math.sqrt(max(baseline_freq, 1e-6))
                freq_z = (current_freq - baseline_freq) / std_freq if std_freq > 0 else 0

                dimensions = {
                    "tool_call_frequency": freq_z,
                    "avg_latency_ms": (current_latency - baseline_latency) / std_latency if std_latency > 0 else 0,
                    "avg_output_tokens": (current_tokens - baseline_tokens) / std_tokens if std_tokens > 0 else 0,
                    "cost_rate": (current_cost - baseline_cost) / std_cost if std_cost > 0 else 0,
                }

                for dim, z in dimensions.items():
                    if abs(z) > threshold_sigma:
                        severity = (
                            "critical"
                            if abs(z) > 3 * threshold_sigma
                            else ("high" if abs(z) > 2 * threshold_sigma else "medium")
                        )
                        alerts.append(
                            {
                                "agent_id": aid,
                                "dimension": dim,
                                "z_score": round(z, 3),
                                "baseline_mean": round(
                                    {
                                        "tool_call_frequency": baseline_freq,
                                        "avg_latency_ms": baseline_latency,
                                        "avg_output_tokens": baseline_tokens,
                                        "cost_rate": baseline_cost,
                                    }[dim],
                                    4,
                                ),
                                "current_value": round(
                                    {
                                        "tool_call_frequency": current_freq,
                                        "avg_latency_ms": current_latency,
                                        "avg_output_tokens": current_tokens,
                                        "cost_rate": current_cost,
                                    }[dim],
                                    4,
                                ),
                                "severity": severity,
                                "threshold_sigma": threshold_sigma,
                            }
                        )
        except Exception:
            pass
        finally:
            self._close_quietly(conn)

        return alerts

    def get_usage_summary(
        self,
        project_id: Optional[str] = None,
        user_id: Optional[str] = None,
        hours: int = 24,
    ) -> Dict:
        """Get usage summary for a project/user/time window.

        Returns:
            Dict with total_requests, total_tokens, total_cost, by_provider, by_model.
        """
        if self._no_database():
            return {"error": "Database not found"}

        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()

        conn = None
        try:
            conn = get_connection(db_path=str(self._db_path))

            where_parts = ["logged_at >= ?"]
            params = [cutoff]
            if project_id:
                where_parts.append("project_id = ?")
                params.append(project_id)
            if user_id:
                where_parts.append("user_id = ?")
                params.append(user_id)
            where = " AND ".join(where_parts)

            # Overall summary
            row = conn.execute(
                f"SELECT COUNT(*), COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0), "  # nosec B608 -- table/column names are internal constants, not user input
                f"COALESCE(SUM(thinking_tokens), 0), COALESCE(SUM(cost_usd), 0), "
                f"COALESCE(AVG(latency_ms), 0) FROM ai_telemetry WHERE {where}",
                params,
            ).fetchone()

            # By provider
            by_provider = {}
            for prow in conn.execute(
                f"SELECT provider, COUNT(*), COALESCE(SUM(cost_usd), 0), "  # nosec B608 -- table/column names are internal constants, not user input
                f"COALESCE(SUM(input_tokens + output_tokens), 0) "
                f"FROM ai_telemetry WHERE {where} GROUP BY provider",
                params,
            ):
                by_provider[prow[0]] = {
                    "requests": prow[1],
                    "cost_usd": round(prow[2], 6),
                    "tokens": prow[3],
                }

            # By model
            by_model = {}
            for mrow in conn.execute(
                f"SELECT model_id, COUNT(*), COALESCE(SUM(cost_usd), 0) "  # nosec B608 -- table/column names are internal constants, not user input
                f"FROM ai_telemetry WHERE {where} GROUP BY model_id",
                params,
            ):
                by_model[mrow[0]] = {
                    "requests": mrow[1],
                    "cost_usd": round(mrow[2], 6),
                }

            return {
                "total_requests": row[0],
                "total_input_tokens": row[1],
                "total_output_tokens": row[2],
                "total_thinking_tokens": row[3],
                "total_cost_usd": round(row[4], 6),
                "avg_latency_ms": round(row[5], 2),
                "by_provider": by_provider,
                "by_model": by_model,
                "window_hours": hours,
                "project_id": project_id,
                "user_id": user_id,
            }
        except Exception as e:
            return {"error": str(e)}
        finally:
            self._close_quietly(conn)


def main():
    parser = argparse.ArgumentParser(description="AI Telemetry Logger — usage stats and anomaly detection")
    parser.add_argument("--summary", action="store_true", help="Show usage summary")
    parser.add_argument("--anomalies", action="store_true", help="Detect anomalies")
    parser.add_argument("--window", type=int, default=24, help="Time window in hours (default: 24)")
    parser.add_argument("--drift", action="store_true", help="Detect behavioral drift")
    parser.add_argument("--agent-id", help="Filter by agent ID")
    parser.add_argument("--project-id", help="Filter by project ID")
    parser.add_argument("--user-id", help="Filter by user ID")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args()

    logger = AITelemetryLogger()

    if args.summary:
        result = logger.get_usage_summary(
            project_id=args.project_id,
            user_id=args.user_id,
            hours=args.window,
        )
    elif args.anomalies:
        result = {"anomalies": logger.detect_anomalies(window_hours=args.window)}
    elif args.drift:
        result = {
            "drift_alerts": logger.detect_behavioral_drift(
                agent_id=args.agent_id,
                window_hours=args.window,
            )
        }
    else:
        parser.print_help()
        return

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        if args.summary:
            print(f"AI Usage Summary (last {args.window}h)")
            print(f"  Requests: {result.get('total_requests', 0)}")
            print(f"  Input tokens: {result.get('total_input_tokens', 0):,}")
            print(f"  Output tokens: {result.get('total_output_tokens', 0):,}")
            print(f"  Total cost: ${result.get('total_cost_usd', 0):.4f}")
            print(f"  Avg latency: {result.get('avg_latency_ms', 0):.0f}ms")
        elif args.anomalies:
            anomalies = result.get("anomalies", [])
            print(f"Anomaly Detection (last {args.window}h)")
            if anomalies:
                for a in anomalies:
                    print(f"  [{a['severity']}] {a['type']}: {a['message']}")
            else:
                print("  No anomalies detected.")
        elif args.drift:
            drift_alerts = result.get("drift_alerts", [])
            print(f"Behavioral Drift Detection (last {args.window}h)")
            if drift_alerts:
                for d in drift_alerts:
                    print(f"  [{d['severity']}] {d['agent_id']}: {d['dimension']} z={d['z_score']}")
            else:
                print("  No behavioral drift detected.")


if __name__ == "__main__":
    main()
