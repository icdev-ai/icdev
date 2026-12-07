# CUI // SP-CTI
"""Every tools/manifest shard equals its icdev/ twin, except an enumerated, shrinking list.

tools/manifest/quality.md drifted from icdev/tools/manifest/quality.md when #2752
added its row to the parent only; nothing checked shard twins, so main carried the
mismatch. Measured on main at 90b8d080: 13 of the shards differed. quality.md is
synced here; the other 12 predate this and are enumerated BY NAME -- a shard may
leave the list (once synced; a stale entry fails) and never join it.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

#: Pre-existing drift at adoption (2026-12-07). Shrink-only.
KNOWN_DRIFT = {
    "agent-adapters.md", "aiify-canvas.md", "analyzer-contract.md", "application-modernization.md",
    "cross-language-translation.md", "dx-companion-universal-ai-coding-tool-support.md",
    "external-integration.md", "iv-v.md", "kanban.md", "llm-providers.md", "saas.md",
    "workflow-forms-canvas.md",
}

SHARDS = sorted(p.name for p in (ROOT / "tools" / "manifest").glob("*.md"))


@pytest.mark.parametrize("name", SHARDS)
def test_each_shard_matches_its_packaged_twin(name):
    parent = (ROOT / "tools" / "manifest" / name).read_text(encoding="utf-8")
    twin_path = ROOT / "icdev" / "tools" / "manifest" / name
    assert twin_path.is_file(), f"no packaged twin for {name}"
    same = parent == twin_path.read_text(encoding="utf-8")
    if name in KNOWN_DRIFT:
        assert not same, f"{name} is in sync now -- remove it from KNOWN_DRIFT"
    else:
        assert same, (f"{name} differs from icdev/tools/manifest/{name}: sync it with "
                      f"`python tools/dx/mirror_parity.py --files tools/manifest/{name} --fix`")


def test_the_index_matches_its_twin():
    assert (ROOT / "tools/manifest.md").read_text(encoding="utf-8") == \
        (ROOT / "icdev/tools/manifest.md").read_text(encoding="utf-8")
