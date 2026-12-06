# [TEMPLATE: CUI // SP-CTI]
"""goals/manifest.md and the goals/ folder agree, both ways (T2-07).

The manifest is "the master index of goal workflows" CLAUDE.md tells every session to
read first. It had drifted: three rows pointed at files that did not exist
(universal_compliance.md and osint_streaming_ingestion.md were never written;
autonomous_capability_foundry.md was deleted by 772141c51, a commit titled
"fix(ace): pre-insert pending row ..."), and 13 goal files had no row at all. The one
existing check (production_audit.check_goals_manifest) looked in one direction only,
passed at 80% coverage, and could only warn.

Pinned here: every `goals/<name>.md` named in a manifest table row exists, every
goals/*.md (except the manifest) is named in a row, and the packaged copy matches.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOALS = ROOT / "goals"
MANIFEST = GOALS / "manifest.md"
PACKAGED = ROOT / "icdev" / "data" / "goals" / "manifest.md"


def _listed() -> set:
    rows = [ln for ln in MANIFEST.read_text(encoding="utf-8").splitlines() if ln.lstrip().startswith("|")]
    return {m for ln in rows for m in re.findall(r"goals/([\w\-]+\.md)", ln)}


def _on_disk() -> set:
    return {p.name for p in GOALS.glob("*.md") if p.name != "manifest.md"}


def test_every_listed_goal_exists():
    missing = sorted(_listed() - _on_disk())
    assert not missing, f"goals/manifest.md lists files that do not exist: {missing}"


def test_every_goal_file_is_listed():
    unlisted = sorted(_on_disk() - _listed())
    assert not unlisted, f"goal files with no row in goals/manifest.md: {unlisted}"


def test_packaged_manifest_matches():
    assert PACKAGED.read_bytes() == MANIFEST.read_bytes()
