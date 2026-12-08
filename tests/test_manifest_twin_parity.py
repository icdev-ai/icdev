# CUI // SP-CTI
"""Every tools/manifest shard equals its icdev/ twin -- no exceptions -- and every packaged
shard has a parent, except an enumerated, closed list.

tools/manifest/quality.md drifted from icdev/tools/manifest/quality.md when #2752 added
its row to the parent only; nothing checked shard twins, and 13 shards had drifted.
#2779-#2785 synced every one (per-line verdicts), so the drift allowlist is gone: any
difference is now a failure (round 20).

The other direction: three shards existed ONLY in the package (review round 20).
mission-canvas.md was a live shard whose parent was missing -- restored. The two
FathomDesk shards (dead trading-domain residue: 158/159 and 12/14 of their tools gone)
were deleted (round 21), so PACKAGED_ONLY is empty and closed: every packaged shard
needs a parent.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT / "tools" / "manifest"
TWIN = ROOT / "icdev" / "tools" / "manifest"

#: Packaged shards with no parent, each with why. Closed: shrink-only.
PACKAGED_ONLY: dict = {}  # the two FathomDesk shards were deleted (round 21): none remain

PAIRED = sorted(p.name for p in PARENT.glob("*.md"))


@pytest.mark.parametrize("name", PAIRED)
def test_each_shard_matches_its_packaged_twin(name):
    twin = TWIN / name
    assert twin.is_file(), f"no packaged twin for {name}"
    assert (PARENT / name).read_text(encoding="utf-8") == twin.read_text(encoding="utf-8"), (
        f"{name} differs from icdev/tools/manifest/{name}: sync it with "
        f"`python tools/dx/mirror_parity.py --files tools/manifest/{name} --fix`")


def test_every_packaged_shard_has_a_parent_or_a_reason():
    orphans = sorted(p.name for p in TWIN.glob("*.md") if not (PARENT / p.name).exists())
    assert set(orphans) <= set(PACKAGED_ONLY), f"packaged-only shards with no reason: {sorted(set(orphans) - set(PACKAGED_ONLY))}"
    stale = sorted(set(PACKAGED_ONLY) - set(orphans))
    assert not stale, f"these now have a parent (or are gone) -- remove them from PACKAGED_ONLY: {stale}"


def test_the_packaged_only_list_is_closed():
    assert PACKAGED_ONLY == {}  # closed AND empty: a packaged shard needs a parent


def test_the_index_matches_its_twin():
    assert (ROOT / "tools/manifest.md").read_text(encoding="utf-8") == \
        (ROOT / "icdev/tools/manifest.md").read_text(encoding="utf-8")
