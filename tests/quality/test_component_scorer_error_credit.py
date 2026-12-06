# [TEMPLATE: CUI // SP-CTI]
"""A coherence check that crashed earns 0 in the component score (T1-02 follow-up).

T1-02 (#2676) gave a raising, timed-out or unimportable coherence check its own
``error`` status; before, it was ``warn`` and ``extract_coherence`` credited it 0.5.
``_COHERENCE_CREDIT`` had no ``error`` entry, so a crashed check that names the
component silently dropped out of the score instead. Decision (review of #2676):
a crash proves nothing about the component, and it is not half a pass -- it earns 0
and is listed among the failing checks.
"""
from __future__ import annotations

from tools.quality.component_scorer import ASSESSED, extract_coherence

CANVAS = {
    "key": "network",
    "display_name": "Network",
    "kind": "canvas",
    "url_prefix": "/network",
    "module": "tools.network.blueprint",
}


def _check(check_id, status, path):
    return {"check_id": check_id, "status": status,
            "expected": [path], "actual": [], "missing": [], "extra": []}


def test_an_errored_check_is_counted_and_earns_zero():
    report = {"checks": [
        _check("relevant_pass", "pass", "tools/network/blueprint.py"),
        _check("relevant_error", "error", "tools/network/db/init_db.py"),
    ]}
    result = extract_coherence(CANVAS, report=report)
    assert result.status == ASSESSED
    assert result.evidence_count == 2, "an errored check must be counted, not skipped"
    assert result.score == 50.0
    assert "relevant_error" in result.detail["failing_checks"]


def test_an_errored_check_scores_below_a_warn():
    def score(status):
        return extract_coherence(CANVAS, report={"checks": [
            _check("c", status, "tools/network/blueprint.py")]}).score
    assert score("error") == 0.0 < score("warn") == 50.0
