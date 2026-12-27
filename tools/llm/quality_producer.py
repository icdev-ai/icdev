#!/usr/bin/env python3
# CUI // SP-CTI
"""Producer of model quality scores for the drift detector (aia-mon-01).

``tools/llm/model_monitor.py`` runs a Welch t-test over ``model_quality_scores`` and
nothing ever wrote a row there: ``record_quality_score`` had no caller outside its own
CLI and MCP tool, so ``detect_drift`` always had nothing to compare and the /ops/llm
card could only say "unknown". This module is that caller, from two sources:

1. **Golden-set evals** -- ``tools/compliance/ai_evidence.py`` runs a use case's eval
   spec and keeps the report. :func:`record_eval_report` reads that report and records
   one score per model that answered: the model's pass rate on the golden set, with its
   mean latency and token count. The model is taken from the report itself (each run
   carries the provider-returned ``model_id``, else the logical model name the eval
   asked for), so it is exact, not inferred from telemetry timing. The function key is
   ``eval:<project>/<use_case>/<metric>`` -- an eval invokes a named model directly,
   bypassing the router, so no router function served it, and a pass rate must not be
   mixed into the same series as production attribution scores (a different measure
   on a different scale; mixing them would make a change in the sampling mix look
   like drift).

2. **Sampled production calls** -- surfaces that already compute citation-grounding
   attribution (``citation_grounding.compute_attribution_score``) on a live LLM answer
   call :func:`record_grounding_score` with the score they just computed; nothing is
   re-read and no content is stored. A configurable share (``args/quality_producer.yaml``,
   default 5%) is recorded. The model comes from :func:`note_response`, which the
   surface calls with the router's response right after the call; a score with no
   noted model is skipped (counted as ``skipped_no_model``) rather than keyed to a
   guess.

Both paths are best-effort: every public function swallows its own failures, logs
them, and counts them -- a quality score must never fail the user-facing call.
Observability: :func:`stats` returns this process's counters and, with a database,
the number of rows each producer has written (``--stats`` on the CLI).

Usage:
    python -m tools.llm.quality_producer --stats [--json]
"""
from __future__ import annotations

import argparse
import contextvars
import json
import random
import statistics
import sys
import threading
from pathlib import Path
from typing import Dict, List, Optional

from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.llm.quality_producer")

#: ``model_quality_scores.evaluator`` values this producer writes.
EVALUATOR_EVAL = "eval_runner"
EVALUATOR_GROUNDING = "citation_grounding"
DEFAULT_CONFIG = {"enabled": True, "production_sample_rate": 0.05, "eval_enabled": True}

_COUNTER_KEYS = ("eval_recorded", "production_recorded", "production_sampled_out",
                 "skipped_no_model", "errors")
_counts: Dict[str, int] = dict.fromkeys(_COUNTER_KEYS, 0)
_lock = threading.Lock()
_rng = random.Random()
_config: Optional[dict] = None
#: The last router response a surface noted, per execution context: (function, model, latency, tokens).
_served: contextvars.ContextVar = contextvars.ContextVar("aia_mon_01_served", default=None)


def _bump(key: str, n: int = 1) -> None:
    with _lock:
        _counts[key] += n


def config_path() -> Path:
    """args/quality_producer.yaml -- the packaged copy when installed from the wheel."""
    from icdev.core.paths import data_path

    return data_path("args", __file__) / "quality_producer.yaml"


def load_config(reload: bool = False) -> dict:
    """The producer's settings, read once per process. Missing or broken -> defaults."""
    global _config
    if _config is not None and not reload:
        return _config
    cfg = dict(DEFAULT_CONFIG)
    try:
        import yaml

        raw = yaml.safe_load(config_path().read_text(encoding="utf-8")) or {}
        cfg.update({k: raw[k] for k in DEFAULT_CONFIG if k in raw})
        cfg["production_sample_rate"] = min(1.0, max(0.0, float(cfg["production_sample_rate"])))
    except Exception as exc:  # noqa: BLE001 - a missing config means defaults, not a failed call
        logger.debug("quality_producer: using defaults (%s)", exc)
    _config = cfg
    return cfg


def note_response(function: str, response) -> None:
    """Remember which model answered ``function`` so the next grounding score is keyed to it."""
    try:
        model = getattr(response, "model_id", "") or ""
        tokens = (getattr(response, "input_tokens", 0) or 0) + (getattr(response, "output_tokens", 0) or 0)
        _served.set((function, model, getattr(response, "duration_ms", None) or None, tokens or None))
    except Exception:  # noqa: BLE001 - never fail the caller over bookkeeping
        _bump("errors")


def record_grounding_score(function: str, score: float, *, surface: str, model_id: Optional[str] = None,
                           metadata: Optional[dict] = None, rng: Optional[random.Random] = None,
                           db_path=None) -> Optional[dict]:
    """Record a sampled production attribution score. Never raises; returns the row or None."""
    try:
        served = _served.get()
        _served.set(None)  # consumed: a later call must not inherit this model
        cfg = load_config()
        if not cfg["enabled"]:
            return None
        if (rng or _rng).random() >= cfg["production_sample_rate"]:
            _bump("production_sampled_out")
            return None
        latency = tokens = None
        if served and served[0] == function:
            model_id = model_id or served[1]
            latency, tokens = served[2], served[3]
        if not model_id:
            _bump("skipped_no_model")
            return None
        from tools.llm.model_monitor import record_quality_score

        row = record_quality_score(
            model_id, function, max(0.0, min(1.0, float(score))), response_time_ms=latency,
            token_count=tokens, method="automated", evaluator=EVALUATOR_GROUNDING,
            metadata={"source": "production_sample", "surface": surface,
                      "sample_rate": cfg["production_sample_rate"], **(metadata or {})},
            db_path=db_path,
        )
        _bump("production_recorded")
        return row
    except Exception as exc:  # noqa: BLE001 - a quality score must never fail the user-facing call
        _bump("errors")
        logger.warning("quality_producer: grounding score not recorded for %s: %s", function, exc)
        return None


def eval_function_key(project_id: str, use_case: str, metric_id: str) -> str:
    return f"eval:{project_id}/{use_case}/{metric_id}"


def record_eval_report(project_id: str, use_case: str, metric_id: str, report_path, *,
                       measurement_id: Optional[str] = None, db_path=None) -> List[dict]:
    """One quality score per model in an eval_runner JSON report. Never raises."""
    try:
        if not load_config()["eval_enabled"] or not report_path:
            return []
        data = json.loads(Path(report_path).read_text(encoding="utf-8"))
        by_model: Dict[str, list] = {}
        for run in data.get("runs") or []:
            model = run.get("model_id") or run.get("model")
            if model:
                by_model.setdefault(model, []).append(run)
        if not by_model:
            return []
        from tools.llm.model_monitor import record_quality_score

        function = eval_function_key(project_id, use_case, metric_id)
        rows = []
        for model, runs in sorted(by_model.items()):
            durations = [r["duration_ms"] for r in runs if r.get("duration_ms")]
            tokens = [(r.get("input_tokens") or 0) + (r.get("output_tokens") or 0) for r in runs if r.get("ok")]
            rows.append(record_quality_score(
                model, function, sum(1 for r in runs if r.get("passed")) / len(runs),
                response_time_ms=int(statistics.mean(durations)) if durations else None,
                token_count=int(statistics.mean(tokens)) if any(tokens) else None,
                method="automated", evaluator=EVALUATOR_EVAL,
                metadata={"source": "golden_set_eval", "project_id": project_id, "use_case": use_case,
                          "metric_id": metric_id, "eval": data.get("name"), "runs": len(runs),
                          "logical_model": runs[0].get("model"), "measurement_id": measurement_id},
                db_path=db_path,
            ))
        _bump("eval_recorded", len(rows))
        return rows
    except Exception as exc:  # noqa: BLE001 - the eval measurement stands without its quality score
        _bump("errors")
        logger.warning("quality_producer: eval scores not recorded for %s/%s: %s", use_case, metric_id, exc)
        return []


def grounding_mean(functions: List[str], days: int, db_path=None) -> Optional[float]:
    """Mean sampled attribution score for ``functions`` over the last ``days``; None if none."""
    if not functions:
        return None
    from datetime import datetime, timedelta, timezone

    from tools.db.storage import get_connection

    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    conn = get_connection(db_path=str(db_path)) if db_path else get_connection()
    try:
        rows = conn.execute(
            "SELECT function_name, quality_score FROM model_quality_scores "
            "WHERE evaluator = %s AND created_at >= %s", (EVALUATOR_GROUNDING, since),
        ).fetchall()
    except Exception:  # noqa: BLE001 - no table yet means nothing sampled yet
        return None
    finally:
        conn.close()
    values = [float(dict(r)["quality_score"]) for r in rows if dict(r)["function_name"] in functions]
    return round(statistics.mean(values), 4) if values else None


def stats(db_path=None, with_db: bool = True) -> dict:
    """This process's counters, plus rows written per producer when a database is reachable."""
    with _lock:
        out = {"process": dict(_counts), "config": load_config()}
    if with_db:
        try:
            from tools.db.storage import get_connection

            conn = get_connection(db_path=str(db_path)) if db_path else get_connection()
            try:
                rows = conn.execute(
                    "SELECT evaluator, COUNT(*) AS n FROM model_quality_scores GROUP BY evaluator"
                ).fetchall()
            finally:
                conn.close()
            by = {dict(r)["evaluator"]: int(dict(r)["n"]) for r in rows}
            out["recorded"] = {EVALUATOR_EVAL: by.get(EVALUATOR_EVAL, 0),
                               EVALUATOR_GROUNDING: by.get(EVALUATOR_GROUNDING, 0),
                               "other": sum(v for k, v in by.items()
                                            if k not in (EVALUATOR_EVAL, EVALUATOR_GROUNDING))}
        except Exception as exc:  # noqa: BLE001 - say why the count is missing rather than report 0
            out["recorded"] = {"unavailable": str(exc)[:200]}
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Model quality score producer (aia-mon-01)")
    ap.add_argument("--stats", action="store_true", help="rows recorded per producer + settings")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.stats:
        ap.print_help()
        return 2
    out = stats()
    print(json.dumps(out, indent=2, default=str) if args.json else
          f"recorded: {out.get('recorded')}  sample_rate: {out['config']['production_sample_rate']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
