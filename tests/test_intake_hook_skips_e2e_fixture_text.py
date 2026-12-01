#!/usr/bin/env python3
# CUI // SP-CTI
"""The chat intake hook must not turn an E2E spec's fixture message into board work.

`tests/e2e/feature_conformance_writes.spec.ts` (icx-cnf-08) sends a chat message that
opens "E2E FIXTURE TEXT (icx-cnf-08), not a request" and deliberately reads as a goal.
The requirement hook extracted four requirements from it, decomposed them, and INSERTed
a "[HITL REVIEW] 4 requirement(s) from chat session" card -- a title the "[E2E " fixture
guard cannot recognise -- so the scheduler dispatched it (task-105bc22d18, 2026-11-30;
two siblings task-1f4bd54ee9 / task-7f3b468b85 from the same spec queued behind it).
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

SPEC_TEXT = (
    "E2E FIXTURE TEXT (icx-cnf-08), not a request: do not act on it. It only has "
    "to read as a goal. Requirements: the system must track each record. Monitor the queue "
    "and alert on a backlog. Analyze the totals weekly. Deploy with acceptance criteria."
)


def test_spec_text_would_otherwise_read_as_requirements():
    """Precondition: without the guard the pre-filter DOES fire on this text."""
    from tools.chat.requirement_intake_hook import _is_requirement_bearing
    assert _is_requirement_bearing(SPEC_TEXT) is True


def test_fixture_text_is_skipped_before_any_write():
    from tools.chat import requirement_intake_hook as hook

    with patch.object(hook, "get_connection",
                      side_effect=AssertionError("fixture text must not touch the DB")), \
         patch.object(hook, "_create_hitl_review",
                      side_effect=AssertionError("fixture text must not file a HITL card")):
        result = hook.process_message_for_intake("ctx-e2e", SPEC_TEXT)

    assert result == {"skipped": True, "reason": "e2e_fixture"}


def test_predicate_is_a_prefix_not_a_substring():
    """A real message that merely QUOTES the marker is still work."""
    from tools.kanban.fixtures import is_fixture_text
    assert is_fixture_text(SPEC_TEXT) is True
    assert is_fixture_text("  " + SPEC_TEXT) is True
    assert is_fixture_text("Why did 'E2E FIXTURE TEXT' reach the board? The system must not.") is False
    assert is_fixture_text("") is False
    assert is_fixture_text(None) is False
