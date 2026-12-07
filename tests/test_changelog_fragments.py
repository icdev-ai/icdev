# CUI // SP-CTI
"""Unreleased changelog entries are fragments, so two PRs cannot conflict on CHANGELOG.md."""
from __future__ import annotations

from tools.release import assemble_changelog as ac

BASE = "# Changelog\n\n## [Unreleased]\n\n### Fixed\n- old\n\n## [1.0.0]\n- shipped\n"


def _frag(tmp_path, name, text):
    d = tmp_path / "changelog.d"
    d.mkdir(exist_ok=True)
    (d / name).write_text(text, encoding="utf-8")


def test_the_repo_fragments_are_valid():
    _found, problems = ac.fragments()
    assert problems == []


def test_fragments_are_grouped_by_section_under_unreleased(tmp_path):
    _frag(tmp_path, "r2.security.md", "- **B.** two")
    _frag(tmp_path, "r1.security.md", "- **A.** one")
    _frag(tmp_path, "x.fixed.md", "- **C.** three")
    found, problems = ac.fragments(tmp_path)
    assert problems == []
    out = ac.assemble(BASE, found)
    head = out.split("## [1.0.0]")[0]
    assert head.index("### Security") < head.index("- **A.** one") < head.index("- **B.** two")
    assert head.index("### Fixed\n- **C.** three") < head.index("- old")
    assert out.endswith("## [1.0.0]\n- shipped\n")


def test_bad_names_and_bodies_are_reported(tmp_path):
    _frag(tmp_path, "nosection.md", "- x")
    _frag(tmp_path, "r1.misc.md", "- x")
    _frag(tmp_path, "r2.fixed.md", "prose, not a bullet")
    _found, problems = ac.fragments(tmp_path)
    assert len(problems) == 3


def test_the_changelog_says_where_entries_go():
    from pathlib import Path
    text = (Path(ac.ROOT) / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "changelog.d/" in text.split("## [Unreleased]")[0]
