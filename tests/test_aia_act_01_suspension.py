# CUI // SP-CTI
"""aia-act-01: a named person with authority can suspend ONE AI system, and the router obeys.

The only lever before was the global autonomy kill switch: no actor, no RBAC, no tie to
any AI system. Now an authorised user (or the use case's owner) appends a suspend row to
ai_system_suspensions, an audit_trail event is written with it, and LLMRouter refuses the
use case's llm functions -- while every other function still works -- until a resume row.

Tables are built from shipped DDL (init_icdev_db.py and the module's SCHEMA_SQL, which the
migration executes). The provider is stubbed; no model is called.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sus = importlib.import_module("tools.compliance.ai_suspension")
router_mod = importlib.import_module("tools.llm.router")
audit_logger = importlib.import_module("tools.audit.audit_logger")
auth = importlib.import_module("tools.dashboard.auth")
from tools.llm.provider import LLMRequest  # noqa: E402


def _ddl(table: str) -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    block = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)
    if table == "audit_trail":
        # init_icdev_db generates the event_type CHECK from VALID_EVENT_TYPES at build time.
        block = block.replace("@@AUDIT_EVENT_TYPES@@", ", ".join(f"'{t}'" for t in audit_logger.VALID_EVENT_TYPES))
    return block


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(";\n".join([
        _ddl("projects"), _ddl("dashboard_users"), _ddl("ai_use_case_inventory"), _ddl("audit_trail"),
    ]) + ";\n" + sus.SCHEMA_SQL)
    users = [("u-ao", "ao@x", "AO", "ao", "active"), ("u-isso", "isso@x", "ISSO", "isso", "active"),
             ("u-dev", "dev@x", "Dev", "developer", "active"), ("u-owner", "own@x", "Owner", "pm", "active"),
             ("u-gone", "gone@x", "Gone", "ao", "suspended")]
    conn.executemany("INSERT INTO dashboard_users (id, email, display_name, role, status) VALUES (?, ?, ?, ?, ?)",
                     users)
    conn.execute("INSERT INTO projects (id, name, type, directory_path) VALUES ('p1', 'Project One', 'webapp', '/p1')")
    conn.execute("INSERT INTO ai_use_case_inventory (project_id, name, owner_user_id, llm_functions_json) "
                 "VALUES ('p1', 'triage', 'u-owner', ?)", (json.dumps(["claims_triage", "claims_summary"]),))
    conn.execute("INSERT INTO ai_use_case_inventory (project_id, name, llm_functions_json) "
                 "VALUES ('p1', 'chatbot', ?)", (json.dumps(["chat_reply"]),))
    conn.commit()
    conn.close()
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    sus.invalidate_cache()
    monkeypatch.setitem(sus._cache, "last_good", {})
    yield path
    sus.invalidate_cache()


def _rows(path, sql, params=()):
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


# ── authority ────────────────────────────────────────────────────────────


def test_authority_roles_are_real_dashboard_roles():
    assert set(sus.AUTHORITY_ROLES) <= set(auth.VALID_DASHBOARD_ROLES)
    assert "caio" not in sus.AUTHORITY_ROLES


@pytest.mark.parametrize("actor", ["u-ao", "u-isso"])
def test_authorised_role_can_suspend(db, actor):
    result = sus.suspend("p1", "triage", actor, "eval pass rate fell below threshold")
    assert result["authority"] == "role"
    assert sus.is_suspended("p1", "triage")


def test_owner_can_suspend_their_own_system(db):
    result = sus.suspend("p1", "triage", "u-owner", "my system is drifting")
    assert (result["actor_role"], result["authority"]) == ("pm", "owner")
    assert sus.is_suspended("p1", "triage")


@pytest.mark.parametrize("actor, why", [
    ("u-dev", "requires a role"),          # active, wrong role, not the owner
    ("u-owner-of-nothing", "not a dashboard user"),
    ("u-gone", "not active"),               # an AO whose account is suspended
])
def test_unauthorised_actor_is_refused(db, actor, why):
    with pytest.raises(sus.SuspensionError, match=why):
        sus.suspend("p1", "triage", actor, "reason")
    assert not sus.is_suspended("p1", "triage")
    assert _rows(db, "SELECT * FROM ai_system_suspensions") == []


def test_owner_of_one_system_cannot_suspend_another(db):
    with pytest.raises(sus.SuspensionError, match="requires a role"):
        sus.suspend("p1", "chatbot", "u-owner", "not mine")


@pytest.mark.parametrize("reason", ["", "   ", None])
def test_reason_is_required(db, reason):
    with pytest.raises(sus.SuspensionError, match="reason is required"):
        sus.suspend("p1", "triage", "u-ao", reason)


def test_unknown_use_case_is_refused(db):
    with pytest.raises(sus.SuspensionError, match="no ai_use_case_inventory row"):
        sus.suspend("p1", "typo", "u-ao", "reason")


# ── ledger ───────────────────────────────────────────────────────────────


def test_append_only_latest_row_wins_and_history_is_kept(db):
    sus.suspend("p1", "triage", "u-ao", "first")
    sus.resume("p1", "triage", "u-isso", "fixed")
    sus.suspend("p1", "triage", "u-owner", "again")
    hist = sus.history("p1", "triage")
    assert [h["action"] for h in hist] == ["suspend", "resume", "suspend"]
    assert sus.current_state("p1", "triage")["actor_user_id"] == "u-owner"
    assert sus.is_suspended("p1", "triage")


def test_double_suspend_and_resume_without_suspend_are_refused(db):
    with pytest.raises(sus.SuspensionError, match="not suspended"):
        sus.resume("p1", "triage", "u-ao", "nothing to do")
    sus.suspend("p1", "triage", "u-ao", "x")
    with pytest.raises(sus.SuspensionError, match="already suspended"):
        sus.suspend("p1", "triage", "u-ao", "x")


def test_audit_event_written_for_each_act(db):
    sus.suspend("p1", "triage", "u-ao", "unfit")
    sus.resume("p1", "triage", "u-ao", "refit")
    events = _rows(db, "SELECT * FROM audit_trail WHERE event_type = ? ORDER BY id", (sus.AUDIT_EVENT_TYPE,))
    assert [e["action"] for e in events] == ["ai_system.suspend", "ai_system.resume"]
    assert events[0]["actor"] == "u-ao" and events[0]["project_id"] == "p1"
    details = json.loads(events[0]["details"])
    assert details["use_case"] == "triage" and details["reason"] == "unfit"
    assert details["llm_functions"] == ["claims_triage", "claims_summary"]


def test_ledger_row_does_not_stand_without_its_audit_row(db, monkeypatch):
    def broken(**kw):
        raise RuntimeError("audit store down")
    monkeypatch.setattr(audit_logger, "log_event", broken)
    with pytest.raises(RuntimeError, match="audit store down"):
        sus.suspend("p1", "triage", "u-ao", "unfit")
    assert _rows(db, "SELECT * FROM ai_system_suspensions") == []


def test_inventory_project_outside_projects_table_is_still_audited(db):
    conn = sqlite3.connect(str(db))
    conn.execute("INSERT INTO ai_use_case_inventory (project_id, name, llm_functions_json) "
                 "VALUES ('p-unregistered', 'ocr', '[\"ocr_extract\"]')")
    conn.commit()
    conn.close()
    sus.suspend("p-unregistered", "ocr", "u-ao", "unfit")
    event = _rows(db, "SELECT * FROM audit_trail WHERE event_type = ?", (sus.AUDIT_EVENT_TYPE,))[0]
    assert event["project_id"] is None
    assert json.loads(event["details"])["project_id"] == "p-unregistered"


def test_audit_event_type_is_admitted():
    assert sus.AUDIT_EVENT_TYPE in audit_logger.VALID_EVENT_TYPES


# ── router enforcement ───────────────────────────────────────────────────


class FakeProvider:
    def invoke_streaming(self, request, model_id, model_config):
        yield {"type": "text", "text": "ok"}
        yield {"type": "message_stop", "model_id": "fake-1", "duration_ms": 1}


class Reached(Exception):
    """The call got past the suspension gate."""


@pytest.fixture
def router(monkeypatch):
    r = router_mod.LLMRouter.__new__(router_mod.LLMRouter)  # skip provider discovery
    r._config = {"routing": {}, "redaction": {}}
    r._availability_cache = {}
    monkeypatch.setattr(r, "is_no_llm_mode", lambda: False, raising=False)
    monkeypatch.setattr(r, "_get_chain_for_function", lambda f: ["m"], raising=False)
    monkeypatch.setattr(r, "get_effort", lambda f: "medium", raising=False)
    monkeypatch.setattr(r, "_get_model_config", lambda m: {"provider": "fake", "model_id": "fake-1"}, raising=False)
    monkeypatch.setattr(r, "_get_provider", lambda name: FakeProvider(), raising=False)
    monkeypatch.setattr(r, "_pre_invoke_redaction", lambda f, req: None, raising=False)
    monkeypatch.setattr(r, "_log_telemetry", lambda **kw: None, raising=False)
    monkeypatch.setattr(r, "_provider_invoke_streaming",
                        lambda provider, request, model_id, model_cfg, function="": provider.invoke_streaming(
                            request, model_id, model_cfg), raising=False)
    return r


def _req():
    return LLMRequest(messages=[{"role": "user", "content": "hi"}])


def _stream_text(r, function):
    return "".join(e.get("text", "") for e in r.invoke_streaming(function, _req()) if e.get("type") == "text")


def test_router_refuses_suspended_function_and_serves_others(db, router, monkeypatch):
    sus.suspend("p1", "triage", "u-isso", "hallucinating citations")

    with pytest.raises(router_mod.AISystemSuspendedError) as exc:
        router.invoke("claims_triage", _req())
    err = exc.value
    assert isinstance(err, router_mod.LLMUnavailableError)
    assert (err.use_case, err.project_id, err.actor_role, err.function) == ("triage", "p1", "isso", "claims_triage")
    assert "SUSPENDED by isso" in str(err)

    with pytest.raises(router_mod.AISystemSuspendedError):
        list(router.invoke_streaming("claims_summary", _req()))
    with pytest.raises(router_mod.AISystemSuspendedError):
        router.invoke_for_role("cot_reasoner", "claims_triage", _req())

    # A function of an unsuspended use case is served (real streaming chain walk) ...
    monkeypatch.setattr(router, "_apply_prompt_layers", lambda f, req: req, raising=False)
    assert _stream_text(router, "chat_reply") == "ok"

    # ... and invoke() lets it past the gate to the next step.
    def reached(f, req):
        raise Reached(f)
    monkeypatch.setattr(router, "_apply_prompt_layers", reached, raising=False)
    with pytest.raises(Reached):
        router.invoke("chat_reply", _req())


def test_resume_restores_the_function(db, router, monkeypatch):
    monkeypatch.setattr(router, "_apply_prompt_layers", lambda f, req: req, raising=False)
    sus.suspend("p1", "triage", "u-ao", "unfit")
    with pytest.raises(router_mod.AISystemSuspendedError):
        _stream_text(router, "claims_triage")
    sus.resume("p1", "triage", "u-ao", "re-evaluated, fit")
    assert _stream_text(router, "claims_triage") == "ok"


# ── cache and fail mode ──────────────────────────────────────────────────


def test_cache_serves_within_ttl_and_is_invalidated_by_acts(db, monkeypatch):
    calls = []
    real = sus._read_suspended_function_map

    def counting(db_path=None):
        calls.append(1)
        return real(db_path=db_path)
    monkeypatch.setattr(sus, "_read_suspended_function_map", counting)

    assert sus.suspended_functions() == set()
    assert sus.suspended_functions() == set()
    assert len(calls) == 1  # second lookup served from cache

    sus.suspend("p1", "triage", "u-ao", "unfit")  # invalidates in-process
    assert sus.suspended_functions() == {"claims_triage", "claims_summary"}
    assert len(calls) == 2

    monkeypatch.setattr(sus, "CACHE_TTL_SECONDS", 0.0)  # TTL expiry re-reads
    sus.suspended_functions()
    assert len(calls) == 3


def test_absent_table_fails_open(tmp_path, monkeypatch):
    path = tmp_path / "fresh.db"
    sqlite3.connect(str(path)).close()
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    sus.invalidate_cache()
    monkeypatch.setitem(sus._cache, "last_good", {"stale_fn": {"use_case": "x"}})
    assert sus.suspended_functions() == set()
    sus.invalidate_cache()


def test_read_error_keeps_last_known_suspensions_enforced(db, monkeypatch):
    sus.suspend("p1", "triage", "u-ao", "unfit")
    assert "claims_triage" in sus.suspended_functions()  # a successful read

    def broken(db_path=None):
        raise sus.SuspensionLookupError("database unreachable")
    monkeypatch.setattr(sus, "_read_suspended_function_map", broken)
    sus.invalidate_cache()
    # Fail closed for what was known suspended; nothing else is blocked.
    assert sus.suspended_functions() == {"claims_triage", "claims_summary"}
    assert sus._cache["degraded"] is True


def test_schema_check_derives_from_constants():
    for value in sus.SUSPENSION_ACTIONS + sus.AUTHORITY_BASES:
        assert f"'{value}'" in sus.SCHEMA_SQL


def test_cli_suspend_status_resume(db, capsys):
    assert sus.main(["--suspend", "--project-id", "p1", "--use-case", "triage", "--actor", "u-ao",
                     "--reason", "unfit", "--json"]) == 0
    assert sus.main(["--status", "--project-id", "p1", "--use-case", "triage", "--json"]) == 0
    out = capsys.readouterr().out
    assert '"suspended": true' in out
    assert sus.main(["--resume", "--project-id", "p1", "--use-case", "triage", "--actor", "u-dev",
                     "--reason", "x"]) == 1
