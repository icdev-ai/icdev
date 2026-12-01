# CUI // SP-CTI
"""A new assessment never stages INTO a leftover ``<quarantine>/<id>/`` tree.

qa-fail-653cd60257d2991c: the live database was rebuilt, assessment ids
restarted at 1, and the old ``.tmp/integrity_quarantine/<id>/`` trees stayed on
disk. ``stage`` copied with ``dirs_exist_ok=True``, so the 2-file E2E backdoor
fixture was merged into a stale 4,419-file tree: every scanner assessed both,
``POST /api/integrity/assess`` ran past its 120s budget, and the verdict
described an artifact nobody submitted. These tests pin that the staged tree
holds ONLY the submitted artifact and that the stale tree is moved aside, not
deleted.
"""
from pathlib import Path

import pytest

from tools.integrity import ingest


@pytest.fixture
def quarantine(icdev_db, tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_DB_PATH", str(icdev_db))
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    base = tmp_path / "quarantine"
    monkeypatch.setenv("ICDEV_INTEGRITY_QUARANTINE_DIR", str(base))
    return base


def _target(tmp_path: Path) -> Path:
    src = tmp_path / "submitted_pkg"
    src.mkdir()
    (src / "main.py").write_text("print('hello')\n", encoding="utf-8")
    return src


def _plant_stale_tree(base: Path, assessment_id: int) -> Path:
    stale = base / str(assessment_id)
    (stale / "leftover").mkdir(parents=True)
    (stale / "leftover" / "old.py").write_text("x = 1\n", encoding="utf-8")
    return stale


def test_stage_does_not_merge_into_a_leftover_tree(quarantine, tmp_path):
    src = _target(tmp_path)
    # The next id SQLite will issue on an empty table is 1 -- plant a leftover there,
    # exactly as a rebuilt database leaves one behind.
    _plant_stale_tree(quarantine, 1)

    result = ingest.stage(str(src))

    assert result["assessment_id"] == 1
    staged = Path(result["staged_path"])
    files = sorted(p.relative_to(staged).as_posix() for p in staged.rglob("*") if p.is_file())
    assert files == ["main.py"], f"staged tree must hold only the submitted artifact, got {files}"


def test_stale_tree_is_moved_aside_not_deleted(quarantine, tmp_path):
    src = _target(tmp_path)
    _plant_stale_tree(quarantine, 1)

    ingest.stage(str(src))

    aside = list((quarantine / ".superseded").glob("1-*"))
    assert len(aside) == 1
    assert (aside[0] / "leftover" / "old.py").read_text(encoding="utf-8") == "x = 1\n"


def test_digest_covers_only_the_submitted_artifact(quarantine, tmp_path):
    src = _target(tmp_path)
    clean = ingest.stage(str(src))["dir_digest"]

    # Second assessment (id 2) lands on a leftover tree; same artifact -> same digest.
    _plant_stale_tree(quarantine, 2)
    again = ingest.stage(str(src))

    assert again["assessment_id"] == 2
    assert again["dir_digest"] == clean
