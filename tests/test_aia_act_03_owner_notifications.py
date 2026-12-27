# CUI // SP-CTI
"""aia-act-03: an AI system's named owner HEARS when it stops being fit.

Each trigger (breach, stale, drift, forecast) sends exactly one notification to the
owner through the notification gateway, writes one audit_trail event and one
append-only sent-log row; a persisting condition is not re-sent until the reminder
cadence; a cleared-then-returned condition is a new transition; an unowned use case
routes to the authority roles. The scheduled path (the cato_monitor reflex) runs the
sweep.

Tables are built from shipped DDL (init_icdev_db.py, the mission-measurements
migration, model_monitor's DDL and the module's SCHEMA_SQL, which the migration
executes). The gateway transport is a stub; nothing is delivered.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
import yaml

from icdev.core.paths import repo_root

aon = importlib.import_module("tools.compliance.ai_owner_notifications")
mm = importlib.import_module("tools.compliance.ai_mission_metrics")
audit_logger = importlib.import_module("tools.audit.audit_logger")
sus = importlib.import_module("tools.compliance.ai_suspension")
model_monitor = importlib.import_module("tools.llm.model_monitor")
reflex = importlib.import_module("tools.genesis.reflexes.cato_monitor")

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
MIGRATIONS = "tools/db/migrations"


def _ddl(table: str) -> str:
    source = (repo_root() / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    block = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)
    if table == "audit_trail":
        block = block.replace("@@AUDIT_EVENT_TYPES@@", ", ".join(f"'{t}'" for t in audit_logger.VALID_EVENT_TYPES))
    return block


def _measurements_ddl() -> str:
    path = next((repo_root() / MIGRATIONS).glob("*_ai_mission_measurements/up.sql"))
    return path.read_text(encoding="utf-8")


def _drift_ddl() -> str:
    return re.search(r"CREATE TABLE IF NOT EXISTS model_drift_events \(.*?\n\);",
                     (repo_root() / "tools/llm/model_monitor.py").read_text(encoding="utf-8"), re.DOTALL).group(0)


SPEC = {"project_id": "p1", "use_case": "triage", "metrics": [
    {"id": "accuracy", "kind": "custom", "direction": "higher_is_better", "threshold": 0.8,
     "evidence_max_age_days": 30},
]}


class StubGateway:
    def __init__(self):
        self.sent = []

    def send(self, event_type, severity="info", title="", body="", metadata=None):
        self.sent.append({"event_type": event_type, "severity": severity, "title": title, "body": body,
                          "metadata": metadata})
        return {"event_type": event_type, "deliveries": {"stub": {"status": "delivered"}}}


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(";\n".join([
        _ddl("projects"), _ddl("dashboard_users"), _ddl("ai_use_case_inventory"), _ddl("audit_trail"),
        _ddl("cato_evidence"), _drift_ddl(),
    ]) + ";\n" + _measurements_ddl() + "\n" + aon.SCHEMA_SQL)
    conn.executemany("INSERT INTO dashboard_users (id, email, display_name, role, status) VALUES (?, ?, ?, ?, ?)", [
        ("u-owner", "own@x", "Owner", "pm", "active"), ("u-ao", "ao@x", "AO", "ao", "active"),
        ("u-admin", "adm@x", "Admin", "admin", "active"), ("u-dev", "dev@x", "Dev", "developer", "active"),
        ("u-gone", "gone@x", "Gone", "issm", "suspended"),
    ])
    conn.execute("INSERT INTO projects (id, name, type, directory_path) VALUES ('p1', 'P1', 'webapp', '/p1')")
    conn.execute("INSERT INTO ai_use_case_inventory (project_id, name, risk_level, owner_user_id, llm_functions_json) "
                 "VALUES ('p1', 'triage', 'high_impact', 'u-owner', ?)", (json.dumps(["claims_triage"]),))
    conn.commit()
    conn.close()
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    monkeypatch.setattr(mm, "get_spec", lambda p, u, directory=None: SPEC if (p, u) == ("p1", "triage") else None)
    return path


def _exec(path, sql, params=()):
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _rows(path, sql, params=()):
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _measure(path, value, at):
    _exec(path, "INSERT INTO ai_mission_measurements (id, project_id, use_case, metric_id, kind, value, source, "
                "measured_at) VALUES (?, 'p1', 'triage', 'accuracy', 'custom', ?, 'test', ?)",
          (f"m-{at.isoformat()}-{value}", value, at.isoformat()))


def _sweep(path, gw, now=NOW, **kw):
    return aon.sweep(db_path=path, now=now, gateway=gw, **kw)


def _audits(path):
    return _rows(path, "SELECT * FROM audit_trail WHERE event_type = ?", (aon.AUDIT_EVENT_TYPE,))


# ── each trigger: exactly one notification to the owner, audited ─────────


def test_breach_notifies_owner_once_with_audit(db):
    _measure(db, 0.5, NOW - timedelta(days=1))
    gw = StubGateway()
    res = _sweep(db, gw)
    assert res["errors"] == []
    assert len(gw.sent) == 1
    msg = gw.sent[0]
    assert msg["event_type"] == aon.GATEWAY_EVENT_TYPE and msg["severity"] == "critical"
    assert msg["metadata"]["trigger"] == "breach" and msg["metadata"]["subject"] == "metric:accuracy"
    assert [r["user_id"] for r in msg["metadata"]["recipients"]] == ["u-owner"]
    audits = _audits(db)
    assert len(audits) == 1 and audits[0]["action"] == "ai_owner.notify.breach"
    assert json.loads(audits[0]["details"])["recipients"] == ["u-owner"]
    log = _rows(db, f"SELECT * FROM {aon.TABLE}")
    assert [(r["trigger_kind"], r["state"]) for r in log] == [("breach", "notified")]


def test_stale_metric_notifies_but_never_measured_does_not(db):
    gw = StubGateway()
    assert _sweep(db, gw)["sent"] == []  # never measured: a fitness gap, not stale evidence
    _measure(db, 0.95, NOW - timedelta(days=40))  # passing value, aged past the 30d window
    res = _sweep(db, gw)
    assert [(s["trigger"], s["subject"]) for s in res["sent"]] == [("stale", "metric:accuracy")]
    assert len(gw.sent) == 1 and len(_audits(db)) == 1


def test_expired_ai_cato_evidence_is_stale(db):
    _measure(db, 0.95, NOW - timedelta(days=1))
    _exec(db, "INSERT INTO cato_evidence (project_id, control_id, evidence_type, evidence_source, expires_at, status) "
              "VALUES ('p1', 'SA-11', 'test_result', 'ai_eval:triage:accuracy', ?, 'current')",
          ((NOW - timedelta(days=2)).isoformat(),))
    # Another use case's evidence is not this one's.
    _exec(db, "INSERT INTO cato_evidence (project_id, control_id, evidence_type, evidence_source, expires_at, status) "
              "VALUES ('p1', 'CA-8', 'scan_result', 'ai_red_team:other:rt', ?, 'expired')",
          ((NOW - timedelta(days=2)).isoformat(),))
    gw = StubGateway()
    res = _sweep(db, gw)
    assert [(s["trigger"], s["subject"]) for s in res["sent"]] == [("stale", "evidence:ai_eval:triage:accuracy")]
    assert len(gw.sent) == 1 and len(_audits(db)) == 1


def test_drift_on_a_used_function_notifies_once_and_is_never_reminded(db):
    _measure(db, 0.95, NOW - timedelta(days=1))
    insert = ("INSERT INTO model_drift_events (id, model_id, function_name, drift_type, baseline_value, current_value, "
              "deviation_pct, severity, created_at) VALUES (?, 'm1', ?, 'quality_degradation', 0.9, 0.7, -22.2, "
              "'critical', ?)")
    _exec(db, insert, ("d-1", "claims_triage", (NOW - timedelta(hours=3)).isoformat()))
    _exec(db, insert, ("d-2", "unrelated_fn", (NOW - timedelta(hours=3)).isoformat()))
    _exec(db, insert, ("d-3", "claims_triage", (NOW - timedelta(days=30)).isoformat()))  # outside lookback
    gw = StubGateway()
    res = _sweep(db, gw)
    assert [(s["trigger"], s["subject"]) for s in res["sent"]] == [("drift", "drift:d-1")]
    assert gw.sent[0]["severity"] == "critical"
    assert len(_audits(db)) == 1
    # Past the reminder cadence and still in the lookback: an occurrence is not reminded.
    assert _sweep(db, gw, now=NOW + timedelta(days=5), reminder_days=1)["sent"] == []
    assert len(gw.sent) == 1


def test_forecast_degrading_notifies_owner(db):
    # Passing today, but falling steadily toward 0.8: crossing projected inside the horizon.
    for i, v in enumerate([0.98, 0.96, 0.94, 0.92, 0.90]):
        _measure(db, v, NOW - timedelta(days=8 - 2 * i))
    gw = StubGateway()
    res = _sweep(db, gw)
    assert [(s["trigger"], s["subject"]) for s in res["sent"]] == [("forecast", "metric:accuracy")]
    assert gw.sent[0]["metadata"]["recipients"][0]["user_id"] == "u-owner"
    assert len(_audits(db)) == 1


# ── dedupe: no repeat while it persists; reminder cadence; new transition ──


def test_no_repeat_while_persisting_then_reminder_then_new_transition(db):
    _measure(db, 0.5, NOW - timedelta(days=1))
    gw = StubGateway()
    _sweep(db, gw)
    res = _sweep(db, gw, now=NOW + timedelta(hours=6))
    assert res["sent"] == [] and len(res["suppressed"]) == 1
    assert len(gw.sent) == 1

    # Reminder cadence (default 7 days).
    res = _sweep(db, gw, now=NOW + timedelta(days=7, hours=1))
    assert [s["state"] for s in res["sent"]] == ["reminded"]
    assert "(reminder)" in gw.sent[-1]["title"]
    assert len(gw.sent) == 2

    # Recovers: a cleared row, no notification.
    _measure(db, 0.95, NOW + timedelta(days=8))
    res = _sweep(db, gw, now=NOW + timedelta(days=8, hours=1))
    assert res["sent"] == [] and [c["trigger"] for c in res["cleared"]] == ["breach"]
    assert len(gw.sent) == 2

    # pass -> fail again: a new transition, sent at once.
    _measure(db, 0.4, NOW + timedelta(days=8, hours=2))
    res = _sweep(db, gw, now=NOW + timedelta(days=8, hours=3))
    assert [s["state"] for s in res["sent"]] == ["notified"]
    assert len(gw.sent) == 3
    assert len(_audits(db)) == 3
    states = [r["state"] for r in sorted(_rows(db, f"SELECT * FROM {aon.TABLE}"), key=lambda r: r["created_at"])]
    assert states == ["notified", "reminded", "cleared", "notified"]


def test_reminder_cadence_is_configurable(db):
    _measure(db, 0.5, NOW - timedelta(days=1))
    gw = StubGateway()
    _sweep(db, gw, reminder_days=2)
    assert _sweep(db, gw, now=NOW + timedelta(days=1), reminder_days=2)["sent"] == []
    assert len(_sweep(db, gw, now=NOW + timedelta(days=2), reminder_days=2)["sent"]) == 1


def test_sent_log_is_append_only_and_check_values_come_from_constants():
    hook = (repo_root() / ".claude/hooks/pre_tool_use.py").read_text(encoding="utf-8")
    assert f'"{aon.TABLE}"' in hook
    for value in aon.TRIGGERS + aon.LOG_STATES:
        assert f"'{value}'" in aon.SCHEMA_SQL
    assert aon.AUDIT_EVENT_TYPE in audit_logger.VALID_EVENT_TYPES
    assert "UPDATE" not in (repo_root() / "tools/compliance/ai_owner_notifications.py").read_text(encoding="utf-8")


def test_failed_send_is_not_logged_so_the_next_sweep_retries(db):
    _measure(db, 0.5, NOW - timedelta(days=1))

    class Broken:
        def send(self, **kw):
            raise ConnectionError("smtp down")

    res = _sweep(db, Broken())
    assert res["sent"] == [] and res["errors"][0]["stage"] == "send"
    assert _rows(db, f"SELECT * FROM {aon.TABLE}") == [] and _audits(db) == []
    gw = StubGateway()
    assert len(_sweep(db, gw)["sent"]) == 1


def test_dry_run_sends_and_writes_nothing(db):
    _measure(db, 0.5, NOW - timedelta(days=1))
    gw = StubGateway()
    res = _sweep(db, gw, dry_run=True)
    assert len(res["sent"]) == 1 and gw.sent == []
    assert _rows(db, f"SELECT * FROM {aon.TABLE}") == [] and _audits(db) == []


# ── unowned: authority roles, never nobody ───────────────────────────────


def test_unowned_use_case_notifies_authority_roles(db):
    _exec(db, "UPDATE ai_use_case_inventory SET owner_user_id = NULL")
    _measure(db, 0.5, NOW - timedelta(days=1))
    gw = StubGateway()
    res = _sweep(db, gw)
    assert res["unowned"] == 1
    triggers = sorted(s["trigger"] for s in res["sent"])
    assert triggers == ["breach", "unowned"]
    for msg in gw.sent:
        recipients = {r["user_id"] for r in msg["metadata"]["recipients"]}
        # Active authority roles only: not the developer, not the suspended issm.
        assert recipients == {"u-ao", "u-admin"}
        assert msg["title"].startswith("[UNOWNED]") and msg["metadata"]["unowned"] is True
    assert len(_audits(db)) == 2


def test_authority_recipients_follow_the_suspension_constant(db, monkeypatch):
    _exec(db, "UPDATE ai_use_case_inventory SET owner_user_id = NULL")
    monkeypatch.setattr(sus, "AUTHORITY_ROLES", ("admin",))
    gw = StubGateway()
    _sweep(db, gw)
    assert {r["user_id"] for r in gw.sent[0]["metadata"]["recipients"]} == {"u-admin"}


def test_inactive_owner_counts_as_unowned(db):
    _exec(db, "UPDATE ai_use_case_inventory SET owner_user_id = 'u-gone'")
    gw = StubGateway()
    res = _sweep(db, gw)
    assert [s["trigger"] for s in res["sent"]] == ["unowned"]
    assert {r["user_id"] for r in gw.sent[0]["metadata"]["recipients"]} == {"u-ao", "u-admin"}


def test_unowned_minimal_risk_system_raises_no_unowned_notice_but_breach_still_reaches_authority(db):
    _exec(db, "UPDATE ai_use_case_inventory SET owner_user_id = NULL, risk_level = 'minimal_risk'")
    assert _sweep(db, StubGateway())["sent"] == []
    _measure(db, 0.5, NOW - timedelta(days=1))
    gw = StubGateway()
    res = _sweep(db, gw)
    assert [s["trigger"] for s in res["sent"]] == ["breach"]
    assert {r["user_id"] for r in gw.sent[0]["metadata"]["recipients"]} == {"u-ao", "u-admin"}


def test_assigning_an_owner_clears_the_unowned_condition(db):
    _exec(db, "UPDATE ai_use_case_inventory SET owner_user_id = NULL")
    _sweep(db, StubGateway())
    _exec(db, "UPDATE ai_use_case_inventory SET owner_user_id = 'u-owner'")
    res = _sweep(db, StubGateway(), now=NOW + timedelta(hours=6))
    assert [c["trigger"] for c in res["cleared"]] == ["unowned"]


# ── the scheduled path ───────────────────────────────────────────────────


def test_cato_monitor_reflex_invokes_the_owner_notification_sweep(db, monkeypatch):
    _measure(db, 0.5, NOW - timedelta(days=1))
    gw = StubGateway()
    calls = []
    real = aon.sweep

    def _spy(*a, **kw):
        calls.append(kw)
        return real(*a, now=NOW, gateway=gw, **kw)

    monkeypatch.setattr(aon, "sweep", _spy)
    monkeypatch.setattr(reflex, "_collect_iqe_files", lambda: [])
    result = reflex.run({"db_path": str(db), "violation_threshold": 1, "owner_notification_reminder_days": 3}, None)
    assert result["success"] is True
    assert calls and calls[0]["reminder_days"] == 3 and calls[0]["db_path"] == str(db)
    notices = result["details"]["owner_notifications"]
    assert notices["sent"] == 1 and notices["errors"] == []
    assert len(gw.sent) == 1

    # Off by flag: no sweep.
    calls.clear()
    result = reflex.run({"db_path": str(db), "owner_notifications": False}, None)
    assert calls == [] and "owner_notifications" not in result["details"]


def test_genesis_config_enables_owner_notifications_on_cato_monitor():
    cfg = yaml.safe_load((repo_root() / "args/genesis_config.yaml").read_text(encoding="utf-8"))
    entry = cfg["reflexes"]["cato_monitor"]
    assert entry["enabled"] is True
    assert entry["owner_notifications"] is True
    assert entry["owner_notification_reminder_days"] == aon.DEFAULT_REMINDER_DAYS


def test_migration_executes_the_module_ddl():
    up = next((repo_root() / MIGRATIONS).glob("*_ai_owner_notifications/up.py")).read_text(encoding="utf-8")
    assert "ai_owner_notifications import SCHEMA_SQL" in up and "rebuild_event_type_constraint" in up
