# CUI // SP-CTI
"""aia-act-02: a named official accepts an AI system's risk for a limited time, and it lapses on its own.

The alternative to suspending an unfit AI use case (aia-act-01) is a time-boxed risk
acceptance: an authorised user appends an `accept` row to ai_risk_acceptances with a
rationale and an expiry (capped), a POA&M item tracks the risk to closure, an audit_trail
event is written with it, and the acceptance stops being active once expires_at passes
-- or when revoked.

Tables are built from shipped DDL (init_icdev_db.py and the module's SCHEMA_SQL, which
the migration executes).
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
ra = importlib.import_module("tools.compliance.ai_risk_acceptance")
sus = importlib.import_module("tools.compliance.ai_suspension")
audit_logger = importlib.import_module("tools.audit.audit_logger")

T0 = datetime(2027, 1, 10, 12, 0, tzinfo=timezone.utc)


def _ddl(table: str) -> str:
    source = (REPO_ROOT / "tools/db/init_icdev_db.py").read_text(encoding="utf-8")
    block = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \(.*?\n\);", source, re.DOTALL).group(0)
    if table == "audit_trail":
        block = block.replace("@@AUDIT_EVENT_TYPES@@", ", ".join(f"'{t}'" for t in audit_logger.VALID_EVENT_TYPES))
    return block


def _build(path, with_poam=True):
    tables = ["projects", "dashboard_users", "ai_use_case_inventory", "audit_trail"]
    if with_poam:
        tables += ["compliance_controls", "poam_items"]
    conn = sqlite3.connect(str(path))
    conn.executescript(";\n".join(_ddl(t) for t in tables) + ";\n" + ra.SCHEMA_SQL)
    conn.executemany("INSERT INTO dashboard_users (id, email, display_name, role, status) VALUES (?, ?, ?, ?, ?)",
                     [("u-ao", "ao@x", "AO", "ao", "active"), ("u-dev", "dev@x", "Dev", "developer", "active"),
                      ("u-owner", "own@x", "Owner", "pm", "active"), ("u-gone", "gone@x", "Gone", "ao", "suspended")])
    conn.execute("INSERT INTO projects (id, name, type, directory_path) VALUES ('p1', 'Project One', 'webapp', '/p1')")
    conn.execute("INSERT INTO ai_use_case_inventory (project_id, name, owner_user_id, llm_functions_json) "
                 "VALUES ('p1', 'triage', 'u-owner', ?)", (json.dumps(["claims_triage"]),))
    conn.commit()
    conn.close()


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    _build(path)
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    return path


def _rows(path, sql, params=()):
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _accept(scope="mission_metric:grounding_rate", actor="u-ao", days=30, **kw):
    return ra.accept("p1", "triage", scope, actor, kw.pop("rationale", "mission need outweighs a 2pt dip"),
                     expires_at=T0 + timedelta(days=days), now=T0, **kw)


# ── accept / authority ───────────────────────────────────────────────────


@pytest.mark.parametrize("actor, basis", [("u-ao", "role"), ("u-owner", "owner")])
def test_authorised_accept_is_active(db, actor, basis):
    result = _accept(actor=actor)
    assert result["authority"] == basis
    active = ra.active_acceptances("p1", "triage", now=T0 + timedelta(days=1))
    assert [a["id"] for a in active] == [result["id"]]
    assert set(active[0]) == set(ra.ACTIVE_FIELDS)
    assert active[0]["expires_at"] == (T0 + timedelta(days=30)).isoformat()
    assert ra.is_accepted("p1", "triage", "mission_metric:grounding_rate", now=T0 + timedelta(days=1))
    assert not ra.is_accepted("p1", "triage", "drift", now=T0 + timedelta(days=1))


@pytest.mark.parametrize("actor, why", [("u-dev", "requires a role"), ("u-nobody", "not a dashboard user"),
                                        ("u-gone", "not active")])
def test_unauthorised_accept_is_refused(db, actor, why):
    with pytest.raises(ra.RiskAcceptanceError, match=why):
        _accept(actor=actor)
    assert _rows(db, "SELECT * FROM ai_risk_acceptances") == []


def test_refusal_names_the_act(db):
    with pytest.raises(ra.RiskAcceptanceError, match="may not accept risk for"):
        _accept(actor="u-dev")


@pytest.mark.parametrize("rationale", ["", "   ", None])
def test_rationale_is_required(db, rationale):
    with pytest.raises(ra.RiskAcceptanceError, match="rationale is required"):
        _accept(rationale=rationale)


@pytest.mark.parametrize("expires", [None, ""])
def test_expiry_is_required(db, expires):
    with pytest.raises(ra.RiskAcceptanceError, match="without an end is refused"):
        ra.accept("p1", "triage", "drift", "u-ao", "why", expires_at=expires, now=T0)


def test_expiry_beyond_cap_is_refused(db):
    with pytest.raises(ra.RiskAcceptanceError, match="maximum"):
        _accept(days=ra.MAX_ACCEPTANCE_DAYS + 1)
    assert _accept(days=ra.MAX_ACCEPTANCE_DAYS)["action"] == "accept"


def test_expiry_in_the_past_is_refused(db):
    with pytest.raises(ra.RiskAcceptanceError, match="not in the future"):
        _accept(days=-1)


@pytest.mark.parametrize("scope", ["", "vibes", "mission_metric:", "everything:x"])
def test_scope_must_come_from_the_constant(db, scope):
    with pytest.raises(ra.RiskAcceptanceError, match="scope"):
        _accept(scope=scope)


def test_same_scope_cannot_be_accepted_twice_while_active(db):
    _accept()
    with pytest.raises(ra.RiskAcceptanceError, match="already accepted"):
        _accept()
    _accept(scope="predeploy_gate")  # a different scope is independent


# ── expiry / revoke / ledger ─────────────────────────────────────────────


def test_expired_acceptance_is_not_active(db):
    _accept(days=30)
    assert ra.is_accepted("p1", "triage", "mission_metric:grounding_rate", now=T0 + timedelta(days=29))
    later = T0 + timedelta(days=30, seconds=1)
    assert not ra.is_accepted("p1", "triage", "mission_metric:grounding_rate", now=later)
    assert ra.active_acceptances("p1", "triage", now=later) == []
    # and once lapsed it may be accepted afresh
    ra.accept("p1", "triage", "mission_metric:grounding_rate", "u-ao", "renewed",
              expires_at=later + timedelta(days=10), now=later)
    assert ra.is_accepted("p1", "triage", "mission_metric:grounding_rate", now=later + timedelta(days=1))


def test_revoke_ends_it_and_history_is_append_only(db):
    first = _accept()
    revoked = ra.revoke("p1", "triage", "mission_metric:grounding_rate", "u-owner", "metric recovered",
                        now=T0 + timedelta(days=2))
    assert revoked["revokes_id"] == first["id"] and revoked["poam_ref"] == first["poam_ref"]
    assert not ra.is_accepted("p1", "triage", "mission_metric:grounding_rate", now=T0 + timedelta(days=3))
    with pytest.raises(ra.RiskAcceptanceError, match="nothing to revoke"):
        ra.revoke("p1", "triage", "mission_metric:grounding_rate", "u-ao", "again", now=T0 + timedelta(days=3))
    hist = ra.history("p1", "triage")
    assert [(h["action"], h["id"]) for h in hist] == [("accept", first["id"]), ("revoke", revoked["id"])]
    assert hist[0]["expires_at"] == first["expires_at"]  # the accept row was never rewritten


def test_revoke_requires_authority(db):
    _accept()
    with pytest.raises(ra.RiskAcceptanceError, match="may not revoke risk acceptance for"):
        ra.revoke("p1", "triage", "mission_metric:grounding_rate", "u-dev", "no", now=T0)


def test_audit_event_written_for_accept_and_revoke(db):
    a = _accept()
    ra.revoke("p1", "triage", "mission_metric:grounding_rate", "u-ao", "done", now=T0 + timedelta(days=1))
    events = _rows(db, "SELECT * FROM audit_trail WHERE event_type = ? ORDER BY id", (ra.AUDIT_EVENT_TYPE,))
    assert [e["action"] for e in events] == ["ai_risk.accept", "ai_risk.revoke"]
    details = json.loads(events[0]["details"])
    assert details["acceptance_id"] == a["id"] and details["expires_at"] == a["expires_at"]
    assert ra.AUDIT_EVENT_TYPE in audit_logger.VALID_EVENT_TYPES


def test_ledger_row_does_not_stand_without_its_audit_row(db, monkeypatch):
    def broken(**kwargs):
        raise RuntimeError("audit store down")
    monkeypatch.setattr(audit_logger, "log_event", broken)
    with pytest.raises(RuntimeError, match="audit store down"):
        _accept()
    assert _rows(db, "SELECT * FROM ai_risk_acceptances") == []
    assert _rows(db, "SELECT * FROM poam_items") == []


# ── POA&M link ───────────────────────────────────────────────────────────


def test_accept_creates_poam_item_tracked_to_the_expiry(db):
    a = _accept(severity="high")
    assert a["poam"]["status"] == "created"
    item = _rows(db, "SELECT * FROM poam_items WHERE id = ?", (int(a["poam_ref"]),))[0]
    assert item["status"] == "open"  # not 'accepted_risk': that status never lapses
    assert item["severity"] == "high"
    assert item["milestone_date"] == (T0 + timedelta(days=30)).date().isoformat()
    assert item["source"] == f"{ra.POAM_SOURCE}:mission_metric:grounding_rate"
    assert _rows(db, "SELECT poam_ref FROM ai_risk_acceptances")[0]["poam_ref"] == a["poam_ref"]


def test_accept_references_an_existing_poam_item(db):
    conn = sqlite3.connect(str(db))
    conn.execute("INSERT INTO poam_items (project_id, weakness_id, weakness_description, severity, source) "
                 "VALUES ('p1', 'W-7', 'grounding below threshold', 'moderate', 'manual')")
    conn.commit()
    conn.close()
    a = _accept(poam_ref="W-7")
    assert a["poam"]["status"] == "referenced"
    assert len(_rows(db, "SELECT * FROM poam_items")) == 1
    with pytest.raises(ra.RiskAcceptanceError, match="no poam_items row"):
        _accept(scope="drift", poam_ref="W-404")


def test_poam_unavailable_is_reported_not_silent(tmp_path, monkeypatch):
    path = tmp_path / "nopoam.db"
    _build(path, with_poam=False)
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    a = _accept()
    assert a["poam_ref"] is None
    assert a["poam"]["status"] == "unavailable" and "poam_items" in a["poam"]["reason"]
    assert ra.is_accepted("p1", "triage", "mission_metric:grounding_rate", now=T0 + timedelta(days=1))
    event = _rows(path, "SELECT details FROM audit_trail WHERE event_type = ?", (ra.AUDIT_EVENT_TYPE,))[0]
    assert json.loads(event["details"])["poam"]["status"] == "unavailable"


def test_poam_insert_failure_is_reported_and_acceptance_still_lands(db, monkeypatch):
    gen = importlib.import_module("tools.compliance.poam_auto_generator")

    def refuse(conn, item):
        raise RuntimeError("poam store refused")
    monkeypatch.setattr(gen, "_insert_poam_item", refuse)
    a = _accept()
    assert a["poam"]["status"] == "unavailable" and "poam store refused" in a["poam"]["reason"]
    assert len(_rows(db, "SELECT * FROM ai_risk_acceptances")) == 1


# ── schema / CLI ─────────────────────────────────────────────────────────


def test_schema_checks_derive_from_constants(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "s.db"))
    conn.executescript(ra.SCHEMA_SQL)
    base = ("x", "p", "u", "accept", "drift", "drift", "why", "a", "ao", "role", "2027-01-01", None, None, "t")
    sql = "INSERT INTO ai_risk_acceptances (id, project_id, use_case, action, scope, scope_kind, rationale, " \
          "actor_user_id, actor_role, authority, expires_at, poam_ref, revokes_id, created_at) " \
          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
    for i, bad in [(3, "extend"), (5, "vibes"), (9, "boss"), (10, None), (6, "  ")]:
        row = list(base)
        row[i] = bad
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql, row)
    conn.execute(sql, base)
    conn.rollback()
    conn.close()


def test_cli_accept_list_revoke(db, capsys):
    assert ra.main(["--accept", "--project-id", "p1", "--use-case", "triage", "--scope", "predeploy_gate",
                    "--actor", "u-ao", "--rationale", "mission deadline", "--days", "14", "--json"]) == 0
    capsys.readouterr()
    assert ra.main(["--list", "--project-id", "p1", "--use-case", "triage", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [a["scope"] for a in listed] == ["predeploy_gate"]
    assert ra.main(["--accept", "--project-id", "p1", "--use-case", "triage", "--scope", "drift",
                    "--actor", "u-ao", "--rationale", "x", "--days", "365"]) == 1
    assert ra.main(["--revoke", "--project-id", "p1", "--use-case", "triage", "--scope", "predeploy_gate",
                    "--actor", "u-ao", "--reason", "gate passes now", "--json"]) == 0
    capsys.readouterr()
    ra.main(["--list", "--json"])
    assert json.loads(capsys.readouterr().out) == []
