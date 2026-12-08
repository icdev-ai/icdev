#!/usr/bin/env python3
# CUI // SP-CTI
"""Assemble ``changelog.d/`` fragments into CHANGELOG.md's ``## [Unreleased]``.

Every PR edited the same lines at the top of CHANGELOG.md, so each merge made
every other open PR conflict -- and GitHub's update-branch cannot resolve it
(GitHub ignores ``merge=union``). A fragment per change cannot conflict.
See ``changelog.d/README.md`` for the naming rule.

    python tools/release/assemble_changelog.py --check    # validate fragments (exit 1 on a bad one)
    python tools/release/assemble_changelog.py --write    # fold them in at release, then remove them
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Run by path, sys.path[0] is this file's directory, never the import root.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from icdev.core.paths import repo_root  # noqa: E402

ROOT = repo_root(__file__)
SECTIONS = ("security", "added", "changed", "deprecated", "removed", "fixed")
_NAME = re.compile(rf"^(?P<id>[a-z0-9][a-z0-9._-]*)\.(?P<section>{'|'.join(SECTIONS)})\.md$")


def fragments(root: Path = ROOT) -> tuple:
    """``([(id, section, text, path)], [problems])``."""
    found, problems = [], []
    d = root / "changelog.d"
    for p in sorted(d.glob("*.md")) if d.is_dir() else []:
        if p.name == "README.md":
            continue
        m = _NAME.match(p.name)
        if not m:
            problems.append(f"{p.name}: name must be <id>.<{'|'.join(SECTIONS)}>.md")
            continue
        text = p.read_text(encoding="utf-8").strip()
        if not text.startswith("- "):
            problems.append(f"{p.name}: must hold Markdown bullets starting with '- '")
            continue
        found.append((m["id"], m["section"], text, p))
    return found, problems


def assemble(changelog: str, found: list) -> str:
    """CHANGELOG text with the fragments under the FIRST ``## [Unreleased]``."""
    marker = "## [Unreleased]\n"
    if marker not in changelog:
        raise ValueError("CHANGELOG.md has no '## [Unreleased]' heading")
    block = ""
    for section in SECTIONS:
        items = [text for _id, sec, text, _p in sorted(found) if sec == section]
        if items:
            block += f"\n### {section.capitalize()}\n" + "\n".join(items) + "\n"
    head, tail = changelog.split(marker, 1)
    return head + marker + block + tail


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="changelog.d fragments -> CHANGELOG.md")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    found, problems = fragments()
    for p in problems:
        print(f"changelog.d: {p}")
    if args.write and not problems:
        path = ROOT / "CHANGELOG.md"
        path.write_text(assemble(path.read_text(encoding="utf-8"), found), encoding="utf-8")
        for *_rest, p in found:
            p.unlink()
        print(f"assembled {len(found)} fragment(s) into CHANGELOG.md")
    elif not args.write:
        print(f"changelog.d: {len(found)} fragment(s), {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
