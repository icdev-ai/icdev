# [TEMPLATE: CUI // SP-CTI]
"""The child's build goal is verifiably stripped, and never silently copied raw (T2-04).

`goal_adapter.strip_fitness_step` removed the parent's "Step 0: Agentic Fitness"
section with a regex and returned whatever was left without checking: reword the
heading and it became a silent no-op. And if `goal_adapter` could not be imported,
`child_app_generator.step_06_goals_and_hardprompts` fell back to copying the parent's
`build_app.md` unchanged -- fitness step included -- and reported success.

Now the strip verifies its result (no `agentic_fitness` / "Agentic Fitness" mention may
remain, or it raises), and an import failure in step 6 is an error.
"""
from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest

ga = importlib.import_module("tools.builder.goal_adapter")
cag = importlib.import_module("tools.builder.child_app_generator")

ROOT = Path(__file__).resolve().parents[1]
MENTION = re.compile(r"agentic[\s_-]*fitness", re.IGNORECASE)


def test_the_real_build_goal_is_fully_stripped():
    stripped = ga.strip_fitness_step((ROOT / "goals" / "build_app.md").read_text(encoding="utf-8"))
    assert not MENTION.search(stripped)


def test_a_reworded_heading_is_an_error_not_a_silent_no_op():
    doc = (
        "## Phase 1\n\n### Step 0: Fitness check (renamed)\n\n"
        "Score the app with the agentic fitness rubric first.\n\n### Step 1: Design\n"
    )
    with pytest.raises(ValueError, match="fitness"):
        ga.strip_fitness_step(doc)


def test_a_clean_document_passes_through():
    doc = "## Phase 1\n\n### Step 1: Design\n\nDo the design.\n"
    assert ga.strip_fitness_step(doc) == doc


def test_step_6_import_failure_is_an_error_not_a_raw_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(cag, "_import_sister", lambda module, func: None)
    with pytest.raises(ImportError, match="goal_adapter"):
        cag.step_06_goals_and_hardprompts(tmp_path, {"app_name": "demo", "goals_config": ["build_app"]}, ROOT)
    assert not (tmp_path / "goals" / "build_app.md").exists()
