# [TEMPLATE: CUI // SP-CTI]
"""The list of coherence checks is generated from the registry, and drift fails (T2-13).

The checker's module docstring hand-listed 32 numbered checks against 70 registered
(and skipped number 26); args/genesis_config.yaml still said "full 49-check tier" and a
manifest shard said the sweep "runs all 49 checks". Each count was right once.

Now docs/reference/coherence-checks.md is GENERATED from CHECK_REGISTRY by
tools/workflow/coherence_docs.py (one row per check: id, tier, the first line of its
docstring), the module docstring points there instead of enumerating, and live config
and manifest text no longer state a count that can go stale.
"""
from __future__ import annotations

import importlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "reference" / "coherence-checks.md"

cc = importlib.import_module("tools.workflow.coherence_checker")


def test_generated_doc_is_current():
    docs = importlib.import_module("tools.workflow.coherence_docs")
    assert DOC.read_text(encoding="utf-8") == docs.render(), (
        "docs/reference/coherence-checks.md is stale: run "
        "`python -m tools.workflow.coherence_docs --write`"
    )


def test_doc_lists_exactly_the_registered_checks():
    listed = re.findall(r"^\| `([a-z0-9_]+)` \|", DOC.read_text(encoding="utf-8"), re.MULTILINE)
    assert listed == list(cc.CHECK_REGISTRY)


def test_module_docstring_no_longer_enumerates_checks():
    numbered = re.findall(r"^\s*\d+b?\.\s+[a-z_]+\s+—", cc.__doc__ or "", re.MULTILINE)
    assert not numbered, f"hand-kept check list is back in the docstring: {numbered[:3]}"
    assert "coherence-checks.md" in (cc.__doc__ or "")


def test_live_text_does_not_claim_a_check_count():
    for rel in ("args/genesis_config.yaml", "tools/manifest/genesis-v2-0-autonomous-research-lab.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        claims = re.findall(r"\b(\d+)[- ]check tier\b|\ball (\d+) checks\b", text)
        assert not claims, f"{rel} states a check count that will go stale: {claims}"
