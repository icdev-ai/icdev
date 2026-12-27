# CUI // SP-CTI
"""Replay one recorded LLM call from its ai_telemetry row (aia-rec-04).

    python -m tools.llm.replay --telemetry-id <id> [--json] [--dry-run]

An ``ai_telemetry`` row records HASHES of a call's content (``prompt_hash``,
``system_prompt_hash``, ``response_hash``, the tools/output-schema digests inside
``params_json``) plus the settings it ran with (aia-rec-01). It never records the
content itself. So replay needs the content from somewhere else, and the only
content this tool will accept is content that HASHES to what the row recorded --
anything else would be replaying a different call and calling it this one.

Content sources, today:

* ``agent_loop_checkpoints.messages_json`` (``tools/llm/session_store.py``): the
  agent loop's full message history at the end of its latest turn. A call made
  earlier in that run sent a PREFIX of it, so every prefix is hashed the way
  ``LLMRouter._log_telemetry`` hashes a prompt. A checkpoint holds no system
  prompt and no tool definitions, so a row that recorded either is not
  replayable from it -- and every agent-loop call has a system prompt.

Not sources, and why: ``runtime_invocations.arg_values`` (``ICDEV_OBS_REPLAY``)
holds MCP tool ARGUMENTS, not LLM prompts; ``llm_response_cache`` holds
responses keyed by request, not prompts.

Verdicts: ``unreplayable`` (with the reason), ``dry_run`` (request rebuilt, no
model called), ``exact_match`` (the new response hashes to ``response_hash``),
``diff`` (it does not -- reported as lengths and hashes, never content) and
``error`` (the router raised). Every report also says whether the row's
``config_hash`` still matches the current ``llm_config`` entry for its
``logical_model`` and whether that entry still resolves to ``requested_model``:
a replay under a changed config is reported as one.

The response cache is bypassed for the replay invocation, so a cached copy of
the original answer cannot pose as a reproduction.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from typing import Any, Callable, Dict, Iterable, List, Optional

UNREPLAYABLE = "unreplayable"
DRY_RUN = "dry_run"
EXACT_MATCH = "exact_match"
DIFF = "diff"
ERROR = "error"


def _h32(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:32]


def prompt_hash_of(messages: List[Any]) -> Optional[str]:
    """Hash *messages* exactly as ``LLMRouter._log_telemetry`` does.

    None when a message's content is not a string: the router's join would have
    raised on it, so no row can carry a hash of such a list.
    """
    parts = [m.get("content", "") for m in messages if isinstance(m, dict)]
    if not all(isinstance(p, str) for p in parts):
        return None
    return _h32(" ".join(parts))


def _digest(value: Any) -> Optional[str]:
    """``LLMRouter._call_record``'s digest: None for empty, else sha256[:32]."""
    if not value:
        return None
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return _h32(text)


def _rows(cursor) -> List[Dict[str, Any]]:
    cols = [d[0] for d in (cursor.description or [])]
    out = []
    for r in cursor.fetchall():
        out.append(dict(r) if hasattr(r, "keys") else dict(zip(cols, r)))
    return out


def load_row(conn, telemetry_id: str) -> Optional[Dict[str, Any]]:
    rows = _rows(conn.execute("SELECT * FROM ai_telemetry WHERE id = %s", (str(telemetry_id),)))
    return rows[0] if rows else None


# ---------------------------------------------------------------------------
# Content sources -- each yields candidates; only hash-verified ones are used
# ---------------------------------------------------------------------------

def checkpoint_candidates(conn, row: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    """Every message-list prefix of every agent-loop checkpoint.

    A checkpoint is overwritten at the end of each turn, so one written before
    the call cannot hold it; the scan starts at the row's own timestamp.
    """
    since = str(row.get("created_at") or row.get("logged_at") or "")[:19].replace("T", " ")
    try:
        ckpts = _rows(conn.execute(
            "SELECT session_id, messages_json, updated_at FROM agent_loop_checkpoints"
        ))
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return
    for ck in ckpts:
        if since and str(ck.get("updated_at") or "")[:19].replace("T", " ") < since:
            continue
        try:
            messages = json.loads(ck.get("messages_json") or "[]")
        except (TypeError, ValueError):
            continue
        if not isinstance(messages, list):
            continue
        for n in range(1, len(messages) + 1):
            yield {
                "source": f"agent_loop_checkpoints:{ck.get('session_id')}[:{n}]",
                "messages": messages[:n],
            }


DEFAULT_SOURCES: List[Callable] = [checkpoint_candidates]


def _params(row: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return json.loads(row.get("params_json") or "") or {}
    except (TypeError, ValueError):
        return {}


def find_content(conn, row: Dict[str, Any], sources: Optional[List[Callable]] = None) -> Dict[str, Any]:
    """Locate hash-verified content for *row*, or say why there is none.

    Returns ``{"content": {...} | None, "reason": str, "refused": int}`` where
    ``refused`` counts candidates whose message text hashed to the row's
    ``prompt_hash`` but whose system prompt or tools did not match.
    """
    if not row.get("params_json"):
        return {"content": None, "refused": 0,
                "reason": "row predates the call record (aia-rec-01): its system prompt "
                          "and generation settings were never recorded"}
    params = _params(row)
    for key, label in (("tools_digest", "tool definitions"), ("output_schema_digest", "output schema")):
        if params.get(key):
            return {"content": None, "refused": 0,
                    "reason": f"content not retained: the call used {label} and only their digest was recorded"}

    want_prompt = row.get("prompt_hash")
    want_system = row.get("system_prompt_hash")
    scanned = refused = 0
    for source in (sources if sources is not None else DEFAULT_SOURCES):
        for cand in source(conn, row):
            scanned += 1
            if prompt_hash_of(cand.get("messages") or []) != want_prompt:
                continue
            if _digest(cand.get("system_prompt", "")) != want_system:
                refused += 1
                continue
            return {"content": cand, "refused": refused, "reason": ""}
    if refused:
        reason = (f"content not retained: {refused} candidate(s) matched the prompt hash but not "
                  "the recorded system prompt hash")
    elif want_system:
        reason = ("content not retained: only hashes recorded, and no source holds a system prompt "
                  f"({scanned} candidate(s) scanned, none hash-matched)")
    else:
        reason = f"content not retained: only hashes recorded ({scanned} candidate(s) scanned, none hash-matched)"
    return {"content": None, "refused": refused, "reason": reason}


# ---------------------------------------------------------------------------
# Rebuild, config drift, replay
# ---------------------------------------------------------------------------

def rebuild_request(row: Dict[str, Any], content: Dict[str, Any]):
    from tools.llm.provider import LLMRequest

    p = _params(row)
    req = LLMRequest(
        messages=list(content.get("messages") or []),
        system_prompt=content.get("system_prompt", "") or "",
        model=row.get("logical_model") or "",
        correlation_id=f"replay:{row.get('id')}",
    )
    for key in ("temperature", "max_tokens", "effort", "stop_sequences", "chain_mode"):
        if p.get(key) is not None:
            setattr(req, key, p[key])
    return req


def request_params(req) -> Dict[str, Any]:
    """The rebuilt request's settings, in ``params_json``'s shape."""
    return {
        "temperature": req.temperature,
        "max_tokens": req.max_tokens,
        "effort": req.effort,
        "stop_sequences": req.stop_sequences,
        "chain_mode": req.chain_mode or None,
        "tools_digest": _digest(req.tools),
        "output_schema_digest": _digest(req.output_schema),
    }


def config_status(row: Dict[str, Any], router) -> Dict[str, Any]:
    """Does the current llm_config still describe the config that served *row*?"""
    from tools.llm.router import LLMRouter

    logical = row.get("logical_model")
    out: Dict[str, Any] = {"logical_model": logical, "recorded_config_hash": row.get("config_hash"),
                           "requested_model": row.get("requested_model")}
    if not logical:
        out.update(state="unknown", config_hash_matches=None, requested_model_matches=None,
                   reason="row has no logical_model")
        return out
    cfg = router._get_model_config(logical) if router is not None else {}
    if not cfg:
        out.update(state="removed", config_hash_matches=False, requested_model_matches=False,
                   current_config_hash=None, current_model_id=None)
        return out
    current = LLMRouter._chain_ctx(logical, 0, cfg)["config_hash"]
    hash_ok = current == row.get("config_hash")
    model_ok = (cfg.get("model_id") or None) == row.get("requested_model")
    out.update(state="unchanged" if hash_ok and model_ok else "changed",
               config_hash_matches=hash_ok, requested_model_matches=model_ok,
               current_config_hash=current, current_model_id=cfg.get("model_id"))
    return out


def replay(telemetry_id: str, *, conn=None, router=None, dry_run: bool = False,
           sources: Optional[List[Callable]] = None) -> Dict[str, Any]:
    if conn is None:
        from tools.db.storage import get_connection
        conn = get_connection()
    row = load_row(conn, telemetry_id)
    report: Dict[str, Any] = {"telemetry_id": str(telemetry_id)}
    if row is None:
        report.update(verdict=UNREPLAYABLE, reason="no ai_telemetry row with that id")
        return report
    report.update(function=row.get("function"), recorded_model_id=row.get("model_id"))

    found = find_content(conn, row, sources)
    if found["content"] is None:
        report.update(verdict=UNREPLAYABLE, reason=found["reason"], refused_candidates=found["refused"])
        return report

    if router is None:
        from tools.llm.router import LLMRouter
        router = LLMRouter()
    report["config"] = config_status(row, router)
    report["config_drift"] = report["config"].get("state") != "unchanged"

    req = rebuild_request(row, found["content"])
    report.update(content_source=found["content"]["source"], params=request_params(req))
    if dry_run:
        report["verdict"] = DRY_RUN
        return report

    router._cache_lookup = lambda *a, **k: None  # never let a cached answer pose as a replay
    try:
        resp = router.invoke(row.get("function") or "default", req)
    except Exception as exc:  # noqa: BLE001 -- reported, not raised
        report.update(verdict=ERROR, reason=f"{type(exc).__name__}: {exc}")
        return report
    content = getattr(resp, "content", "") or ""
    new_hash = _h32(content)
    report.update(
        replay_model_id=getattr(resp, "model_id", "") or None,
        served_by_same_model=(getattr(resp, "model_id", "") or None) == row.get("model_id"),
        response_hash=new_hash,
        recorded_response_hash=row.get("response_hash"),
    )
    if new_hash == row.get("response_hash"):
        report["verdict"] = EXACT_MATCH
    else:
        report.update(verdict=DIFF, diff={"replay_length": len(content), "replay_hash": new_hash,
                                          "recorded_hash": row.get("response_hash"),
                                          "recorded_output_tokens": row.get("output_tokens"),
                                          "replay_output_tokens": getattr(resp, "output_tokens", None)})
    return report


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Replay a recorded LLM call from its ai_telemetry row.")
    ap.add_argument("--telemetry-id", required=True)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="rebuild and report without calling a model")
    args = ap.parse_args(argv)
    report = replay(args.telemetry_id, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print(f"{report['telemetry_id']}: {report['verdict']}")
        for key in ("reason", "content_source", "config_drift", "diff"):
            if key in report:
                print(f"  {key}: {report[key]}")
    return 0 if report["verdict"] in (DRY_RUN, EXACT_MATCH, DIFF) else 1


if __name__ == "__main__":
    sys.exit(main())
