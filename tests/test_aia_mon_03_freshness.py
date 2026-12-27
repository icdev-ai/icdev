# CUI // SP-CTI
"""aia-mon-03: stored cATO freshness can never overstate currency.

(a) ``compute_cato_readiness`` excludes evidence whose ``expires_at`` has passed
    even when the stored row still says ``current`` / ``is_fresh = 1``.
(b) the ``cato_monitor`` reflex run invokes the freshness/expiry sweep and the
    AI reassessment overdue check, and reports the counts.
(c) ``args/genesis_config.yaml`` actually enables that reflex, and the daemon
    dispatches it from ``REFLEX_NAMES``.

Tables are built from the shipped DDL in ``tools/db/init_icdev_db.py`` and the
scheduler's own ``_ensure_table`` -- never a narrower hand-written copy.
"""
from __future__ import annotations

import importlib
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
import yaml

from icdev.core.paths import repo_root

cm = importlib.import_module("tools.compliance.cato_monitor")
ars = importlib.import_module("tools.compliance.ai_reassessment_scheduler")
reflex = importlib.import_module("tools.genesis.reflexes.cato_monitor")


def _shipped_ddl(table: str) -> str:
    # SCHEMA_SQL, not the file text: audit_trail's CHECK list is substituted in.
    source = importlib.import_module("tools.db.init_icdev_db").SCHEMA_SQL
    match = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL)
    assert match, f"shipped DDL for {table} not found"
    return match.group(0)


def _iso(delta_days: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=delta_days)).isoformat()


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "icdev.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(
        _shipped_ddl("projects") + "\n" + _shipped_ddl("audit_trail") + "\n" + _shipped_ddl("cato_evidence")
    )
    conn.execute("INSERT INTO projects (id, name, type, directory_path) VALUES ('p1', 'Project One', 'webapp', '/srv/p1')")
    rows = [
        # control, source, collected, expires, status, is_fresh, freq
        # Expired two months ago, never re-swept: the stored flag still says fresh.
        ("AC-2", "scan-a", _iso(-67), _iso(-65), "current", 1, "daily"),
        # Genuinely current.
        ("AU-6", "scan-b", _iso(-1), _iso(13), "current", 1, "weekly"),
    ]
    for control, source, collected, expires, status, fresh, freq in rows:
        conn.execute(
            """INSERT INTO cato_evidence (project_id, control_id, evidence_type, evidence_source,
                   collected_at, expires_at, is_fresh, status, automation_frequency)
               VALUES ('p1', ?, 'scan_result', ?, ?, ?, ?, ?, ?)""",
            (control, source, collected, expires, fresh, status, freq),
        )
    conn.commit()
    conn.close()
    return path


def _evidence(db):
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        return {r["control_id"]: dict(r) for r in conn.execute("SELECT * FROM cato_evidence")}
    finally:
        conn.close()


def test_expired_but_flagged_fresh_evidence_is_not_counted(db):
    # The row really is stored as fresh -- the defect is trusting that.
    assert _evidence(db)["AC-2"]["is_fresh"] == 1
    assert _evidence(db)["AC-2"]["status"] == "current"

    result = cm.compute_cato_readiness("p1", db_path=str(db))

    assert result["controls_with_evidence"] == 2
    assert result["controls_with_fresh_evidence"] == 1
    assert result["readiness_pct"] == 50.0
    assert result["expired_but_flagged_fresh"] == 1


def test_unparseable_expiry_is_not_fresh():
    now = datetime.now(timezone.utc)
    assert cm._is_fresh_now("current", 1, "not-a-date", now) is False
    assert cm._is_fresh_now("current", 1, None, now) is False
    # A naive timestamp is read as UTC instead of raising.
    future_naive = (now + timedelta(days=2)).replace(tzinfo=None).isoformat()
    assert cm._is_fresh_now("current", 1, future_naive, now) is True


def test_reflex_runs_freshness_and_overdue_checks_and_reports_counts(db, monkeypatch):
    # An overdue AI reassessment, created through the scheduler's own DDL.
    ars.create_schedule("p1", "chat-assistant", "annual", next_due="2026-01-01", db_path=db)
    ars.create_schedule("p1", "summarizer", "annual", next_due="2999-01-01", db_path=db)

    calls = []
    for mod, name in ((cm, "expire_old_evidence"), (cm, "check_evidence_freshness"), (ars, "check_overdue")):
        real = getattr(mod, name)

        def _spy(*a, _real=real, _name=name, **kw):
            calls.append(_name)
            return _real(*a, **kw)

        monkeypatch.setattr(mod, name, _spy)
    # Isolate the IQE half of the reflex; this test is about the sweep.
    monkeypatch.setattr(reflex, "_collect_iqe_files", lambda: [])

    result = reflex.run({"db_path": str(db), "violation_threshold": 1}, None)

    assert result["success"] is True
    assert {"expire_old_evidence", "check_evidence_freshness", "check_overdue"} <= set(calls)
    sweep = result["details"]["evidence_freshness"]
    assert sweep["errors"] == []
    assert sweep["projects_swept"] == 1
    assert sweep["expired"] == 1
    assert sweep["newly_expired"] == 1
    assert sweep["current"] == 1
    assert sweep["stale"] == 0
    assert sweep["reassessment_projects"] == 1
    assert sweep["overdue_reassessments"] == 1

    # The stored flags are now recomputed, not left overstating currency.
    rows = _evidence(db)
    assert rows["AC-2"]["status"] == "expired" and rows["AC-2"]["is_fresh"] == 0
    assert rows["AU-6"]["status"] == "current" and rows["AU-6"]["is_fresh"] == 1


def test_genesis_config_enables_the_sweep_and_daemon_dispatches_it():
    cfg = yaml.safe_load((repo_root() / "args/genesis_config.yaml").read_text(encoding="utf-8"))
    entry = cfg["reflexes"]["cato_monitor"]
    assert entry["enabled"] is True
    assert entry.get("freshness_sweep", True) is True
    assert entry["interval"] <= 6 * 3600

    daemon = importlib.import_module("tools.genesis.daemon")
    assert "cato_monitor" in daemon.REFLEX_NAMES
