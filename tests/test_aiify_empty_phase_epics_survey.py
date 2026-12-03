"""The empty-phase epic survey lists open AI-ify epics seeded with 0 opportunities.

aiify-rm-0646f-p3-epic was seeded before send-to-kanban stopped creating epics
for empty phases; a session dispatched on it had nothing to build. The survey
is how such leftovers are found.
"""
from __future__ import annotations

import json

from tools.aiify.empty_phase_epics import find_empty_phase_epics, main


def _row(task_id, status="backlog", **desc):
    return {"id": task_id, "status": status, "description": json.dumps(desc)}


def test_lists_open_epic_with_zero_opportunities():
    rows = [
        _row("aiify-rm-0646f-p3-epic", opportunity_count=0, total_effort_days=0),
        _row("aiify-rm-0646f-p2-epic", opportunity_count=4),
    ]
    assert find_empty_phase_epics(rows) == ["aiify-rm-0646f-p3-epic"]


def test_skips_terminal_status_and_non_epic_ids():
    rows = [
        _row("aiify-rm-adfa7-p1-epic", status="done", opportunity_count=0),
        _row("aiify-rm-adfa7-p2-epic", status="failed", opportunity_count=0),
        _row("aiify-rm-0646f-p3-epic-d1", opportunity_count=0),
        _row("aiify-other-p3-epic", opportunity_count=0),
    ]
    assert find_empty_phase_epics(rows) == []


def test_absent_or_unparseable_count_is_not_zero():
    rows = [
        {"id": "aiify-rm-a-p1-epic", "status": "backlog", "description": "not json"},
        {"id": "aiify-rm-b-p1-epic", "status": "backlog", "description": None},
        _row("aiify-rm-c-p1-epic", total_effort_days=0),
        _row("aiify-rm-d-p1-epic", opportunity_count=False),
    ]
    assert find_empty_phase_epics(rows) == []


def test_survey_cli_reads_board_and_writes_nothing(monkeypatch, capsys):
    import tools.aiify.empty_phase_epics as mod

    monkeypatch.setattr(mod, "_read_rows", lambda: [
        _row("aiify-rm-0646f-p3-epic", status="in_progress", opportunity_count=0),
    ])
    assert main(["--survey", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"count": 1, "epics": ["aiify-rm-0646f-p3-epic"]}
