# CUI // SP-CTI
"""The Academy xAPI batch's classification comes from reviewed config, not a constant (icx-cop-02).

Owner decision (2026-12-01, "academy INTERNAL"): the batch is pseudonymous completion statements, and ICDEV[OS]
imports Academy data at ``internal`` (its ``args/cops.yaml`` ``academy.marking``), refusing any batch that claims
more. The batch's ``classification`` is ``xapi.classification`` in ``args/academy_cop_tracks.yaml``, set to
``INTERNAL``; a missing key or a value outside the vocabulary is refused (no silent default).

People here are labelled test persons (synthetic). All on the conftest SQLite platform DB.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PREPARER = {"id": "u-cop02-preparer", "role": "reviewer"}
PUBLISHER = {"id": "u-cop02-publisher", "role": "reviewer"}
LEARNER = {"id": "u-cop02-learner", "role": "developer"}
AT = "2026-12-01T12:00:00Z"
#: ICDEV[OS]'s marking ladder (its icdev_domain.yaml ``order``) and the marking it imports Academy data at.
ICOS_LADDER = ["public", "internal", "cui", "cui_sp_cti"]
ICOS_ACADEMY_MARKING = "internal"


def _t():
    from tools.idp import cop_tracks

    return cop_tracks


def _good() -> dict:
    return yaml.safe_load((ROOT / _t().CONFIG_RELPATH).read_text(encoding="utf-8"))


def _icos_label(claim: str):
    """ICDEV[OS]'s ``icdev_os.cop.academy.claimed_label``: a claim as a ladder label, or None."""
    s = "_".join(re.split(r"[^a-z0-9]+", str(claim).casefold())).strip("_")
    return s if s in ICOS_LADDER else None


def _complete(path_id: str, who: dict) -> None:
    t = _t()
    cfg = t.load_config()
    for tr in cfg["tracks"]:
        if tr["id"] == path_id:
            for m in tr["missions"]:
                key = {q["id"]: q["answer"] for q in m["questions"]}
                assert t.attempt(m["id"], key, who)["passed"]


def test_the_reviewed_config_declares_internal():
    t = _t()
    assert _good()["xapi"]["classification"] == "INTERNAL", "owner 2026-12-01: academy INTERNAL"
    assert t.load_config()["xapi"]["classification"] == "INTERNAL"
    assert not hasattr(t, "CLASSIFICATION"), "no module constant: the batch's classification is the config's"


def test_the_batch_carries_the_classification_from_config(wf_db):
    t = _t()
    assert t.build(at=AT)["classification"] == "INTERNAL"
    cfg = t.load_config()
    pub = json.loads(json.dumps({k: v for k, v in cfg.items() if k != "_sha256"}))
    pub["xapi"]["classification"] = "PUBLIC"
    assert t.build(at=AT, cfg=pub, rows=[])["classification"] == "PUBLIC", "read from config, never a constant"


@pytest.mark.parametrize("value", [None, "", "  ", "SECRET", "internal-ish", "CUI//SP-PRVCY", 3, ["INTERNAL"]])
def test_a_missing_or_unknown_classification_is_refused(tmp_path, value):
    t = _t()
    bad = _good()
    if value is None:
        bad["xapi"].pop("classification")
    else:
        bad["xapi"]["classification"] = value
    probs = " ".join(t.config_problems(bad))
    assert "xapi.classification" in probs, value
    p = tmp_path / "tracks.yaml"
    p.write_text(yaml.safe_dump(bad), encoding="utf-8")
    with pytest.raises(t.CopRefused) as exc:
        t.load_config(p)
    assert exc.value.code == "config"
    # build() never falls back to a default either
    with pytest.raises(t.CopRefused) as exc:
        t.build(at=AT, cfg=bad, rows=[])
    assert exc.value.code == "config"


def test_every_value_in_the_vocabulary_is_on_icos_ladder():
    t = _t()
    assert "INTERNAL" in t.CLASSIFICATIONS
    for c in t.CLASSIFICATIONS:
        assert _icos_label(c) is not None, f"{c} is no ICDEV[OS] ladder label: it would be refused unread"


def test_an_internal_batch_is_one_icos_imports_and_verifies_against_the_pinned_schemas(wf_db):
    t = _t()
    _complete("cop-engineering-foundations", LEARNER)
    b = t.build(at=AT)
    assert t.validate(b) == []
    lab = _icos_label(b["classification"])
    assert lab == ICOS_ACADEMY_MARKING
    assert ICOS_LADDER.index(lab) <= ICOS_LADDER.index(ICOS_ACADEMY_MARKING), "not above what ICDEV[OS] imports at"
    p = t.prepare(PREPARER, note="cop02 test")
    out = t.publish(decision="publish", reason="INTERNAL (synthetic).", read_digest=p["content_digest"],
                    actor=PUBLISHER)
    pub = out["published"]
    assert pub["batch"]["classification"] == "INTERNAL"
    v = t.verify(pub["batch"], pub["publication"], t.read_events())
    assert v["ok"], v["errors"]


def test_a_batch_claiming_outside_the_vocabulary_does_not_validate(wf_db):
    t = _t()
    b = t.build(at=AT, rows=[])
    b["classification"] = "SECRET"
    b["content_digest"] = t.content_digest(b)
    assert any("classification" in e for e in t.validate(b))
