"""Calls that were guarded imports of names that did not exist (tokopt-llm-09, group A).

Each test drives the real call site against a throwaway SQLite database; only
the LLM and the upstream data feeds are replaced.
"""

import importlib
import importlib.util
import json
import shutil
import sys
from types import SimpleNamespace

import pytest

DRAFT = (
    "The the system was designed by the team.  it is very very good. "
    "A lot of reports are reviewed by analysts every week. "
    "At the end of the day, this is a game changer."
)


def _mod(name):
    return importlib.import_module(name)


@pytest.fixture(scope="module")
def _template_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("imports_a") / "template.db"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
        mp.setenv("ICDEV_DB_PATH", str(path))
        _mod("tools.db.init_icdev_db").init_db(str(path))
    return path


@pytest.fixture
def db(_template_db, tmp_path, monkeypatch):
    path = tmp_path / "icdev.db"
    shutil.copy(_template_db, path)
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_DB_PATH", str(path))
    # Other tests in the shard leave this module pointed at their own database.
    monkeypatch.setattr(_mod("tools.memory.memory_write"), "DB_PATH", path)

    def query(sql):
        conn = _mod("tools.db.storage").get_connection()
        try:
            return [dict(r) for r in conn.execute(sql).fetchall()]
        finally:
            conn.close()

    return query


def _scheduler(monkeypatch):
    # The drafter needs python-slugify, which not every test environment has;
    # nothing under test calls it, and a skip would leave these unmeasured.
    if importlib.util.find_spec("slugify") is None:
        monkeypatch.setitem(sys.modules, "slugify", SimpleNamespace(slugify=str))
    return _mod("tools.pulse.engine.scheduler")


def _memories(db):
    return db("SELECT content, type, source, user_id, tenant_id FROM memory_entries")


# ── memory writes ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "module, keys, marker",
    [
        (
            "tools.genesis.reflexes.pma_credential_monitor",
            ("credentials_checked", "alerts_inserted", "kanban_tasks_seeded",
             "spof_persons_checked", "risk_entries_created"),
            "PMA Credential Monitor",
        ),
        (
            "tools.genesis.reflexes.pma_int_gap_monitor",
            ("gaps_found", "requirements_inserted", "kanban_tasks_seeded",
             "compliance_risks_created"),
            "PMA INT Gap Monitor",
        ),
    ],
)
def test_pma_reflexes_record_a_memory(db, module, keys, marker):
    _mod(module)._write_memory_log(dict.fromkeys(keys, 1))
    (row,) = _memories(db)
    assert marker in row["content"] and (row["type"], row["source"]) == ("event", "auto")


def test_option_tracker_records_a_memory_and_no_phantom_escalation(db, monkeypatch):
    reflex = _mod("tools.genesis.reflexes.pmo_option_tracker")
    portfolio = _mod("tools.govcon.option_period_tracker")
    option = {"risk_tier": "critical", "days_to_deadline": 10, "contract_number": "C-1",
              "option_number": 2, "id": "opt-1", "contract_id": "c1", "ceiling_value": 5}
    monkeypatch.setattr(portfolio, "get_portfolio_countdown", lambda: {"options": [option]})
    # The reflex names the checkout's own database file; keep it on the throwaway.
    storage = _mod("tools.db.storage")
    _mod("tools.kanban.init_db").init_kanban_tables()
    # The live (PostgreSQL) board has `tags`; the SQLite initializer does not yet.
    conn = storage.get_connection()
    conn.execute("ALTER TABLE kanban_tasks ADD COLUMN tags TEXT")
    conn.commit()
    conn.close()
    real = storage.get_connection
    monkeypatch.setattr(storage, "get_connection", lambda db_path=None: real())

    result = reflex.run({}, None)

    assert result["success"], result
    assert result["details"]["alerts_created"] == 1 and not result["details"]["errors"]
    assert any("PMO Option Tracker" in r["content"] for r in _memories(db))


def test_weekly_report_records_a_memory(db, monkeypatch, tmp_path):
    reflex = _mod("tools.genesis.reflexes.pmo_weekly_report")
    monkeypatch.setattr(reflex, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(reflex, "_gather_portfolio_snapshot", lambda: {"total_contracts": 3})
    monkeypatch.setattr(reflex, "_generate_narrative", lambda snapshot, config: "n")
    monkeypatch.setattr(reflex, "_render_html_report", lambda *a: "<html></html>")
    monkeypatch.setattr(reflex, "_push_kanban_task", lambda *a: "pmo-rpt-test")

    assert reflex.run({}, None)["success"]
    (row,) = _memories(db)
    assert "PMO Weekly Report" in row["content"] and "3 contracts" in row["content"]


def test_migration_artifact_is_remembered_with_its_session(db):
    _mod("tools.migration_canvas.network_migration")._index_to_rag("topology built", "build_topology", "s1")
    (row,) = _memories(db)
    assert row["content"] == "[network_migration session:s1 build_topology] topology built"


def test_personal_knowledge_stays_out_of_shared_memory(db):
    _mod("tools.second_brain.personal_rag")._index_item("i1", "alice", "my note body", "Note", "acme")
    assert _memories(db) == []


# ── LLM, quality and spec checks ────────────────────────────────────────────


def test_evolve_reaches_the_router(monkeypatch):
    evolve = _mod("tools.genesis.reflexes.evolve")
    router = _mod("tools.llm.router")
    seen = []

    def invoke(self, function, request, **kwargs):
        seen.append((function, request))
        if function == "code_analysis":
            return SimpleNamespace(content='x {"improvement": "split", "risk": "low"}')
        return SimpleNamespace(content='{"approved": true, "risk_assessment": "reject"}')

    monkeypatch.setattr(router.LLMRouter, "invoke", invoke)

    assert evolve._analyze_with_llm("a.py", "def f(): pass", {})["improvement"] == "split"
    review = evolve._peer_review_mutation(
        {"peer_review": {"enabled": True}}, "a.py", "def f(): pass", {}
    )
    assert review["approved"] is False and review["skipped"] is False
    assert [f for f, _ in seen] == ["code_analysis", "wg_coherence_check"]
    assert seen[0][1].max_tokens == 2000 and "def f()" in seen[0][1].messages[0]["content"]


def test_publish_scores_a_draft(db):
    result = _mod("tools.genesis.reflexes.publish")._run_writeguard(DRAFT)
    assert 0 < result["score"] <= 100


def test_publish_fails_closed_when_a_checker_crashed(monkeypatch):
    writeguard = _mod("tools.pulse.writeguard")
    monkeypatch.setattr(
        writeguard, "run_full_quality_check",
        lambda body: {"overall_score": 99, "checker_errored": True},
    )
    assert _mod("tools.genesis.reflexes.publish")._run_writeguard("x")["score"] == 0


def test_solution_spec_is_quality_scored(db):
    conn = _mod("tools.db.storage").get_connection()
    conn.execute(
        "INSERT INTO innovation_signals (id, source, source_type, title, description, "
        "category, status, content_hash, discovered_at) VALUES "
        "('sig-1', 'github', 'issue', 'Add a check', 'Needs a check', 'developer_experience', "
        "'approved', 'h', '2027-01-01T00:00:00Z')"
    )
    conn.commit()
    conn.close()

    result = _mod("tools.innovation.solution_generator").generate_solution_spec("sig-1")

    assert 0 < result["spec_quality_score"] <= 100, result
    (row,) = db("SELECT spec_quality_score FROM innovation_solutions")
    assert row["spec_quality_score"] == result["spec_quality_score"]


# ── WriteGuard persistence and deterministic fixes ──────────────────────────


def _wg_rows(db):
    rows = db("SELECT id, document_name, opportunity_id, overall_quality_score FROM wg_analysis_results")
    findings = db("SELECT result_id FROM wg_analysis_findings")
    assert findings and {f["result_id"] for f in findings} <= {r["id"] for r in rows}
    return rows


def test_proposal_analysis_reaches_writeguard_history(db):
    out = _mod("tools.proposal_genesis.reflexes.polish")._run_writeguard(DRAFT, "opp-1")
    assert out["writeguard_available"]
    (row,) = _wg_rows(db)
    assert (row["document_name"], row["opportunity_id"]) == ("proposal:opp-1", "opp-1")
    assert row["overall_quality_score"] > 0


def test_pulse_analysis_reaches_writeguard_history(db, monkeypatch):
    scheduler = _scheduler(monkeypatch)
    monkeypatch.setattr(scheduler, "update_row", lambda *a: None)
    scheduler._run_quality_check("run", "p1", DRAFT)
    (row,) = _wg_rows(db)
    assert row["document_name"] == "pulse:p1"


def test_markdown_fixes_leave_code_and_indentation_alone():
    writeguard = _mod("tools.pulse.writeguard")
    text = "- top\n  - the the item\n```\nthe the  code\n```\nuse `the the` here here  \n    the the block"
    fixed, changes = writeguard.apply_fixes_to_markdown(text)
    assert fixed == "- top\n  - the item\n```\nthe the  code\n```\nuse `the the` here  \n    the the block"
    assert changes

    out = writeguard.rewrite_content(
        "the the item", {"details": {"grammar": {"findings": [{"message": "m", "severity": "high"}]}}}
    )
    assert out["rewritten_text"] == "the item"
    assert all(isinstance(c, str) for c in out["changes_made"])
    json.dumps(out)


def test_auto_rewrite_sends_fixed_text_to_the_model(monkeypatch):
    scheduler = _scheduler(monkeypatch)
    sent = []
    monkeypatch.setattr(scheduler, "_extract_findings", lambda quality: [{"message": "m"}])
    monkeypatch.setattr(
        scheduler, "rewrite_article_via_llm",
        lambda body, findings: sent.append(body) or {"status": "failed"},
    )
    scheduler._auto_rewrite("run", "p1", "the the draft", {})
    assert sent == ["the draft"]
