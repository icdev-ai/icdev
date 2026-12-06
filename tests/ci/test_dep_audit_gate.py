# [TEMPLATE: CUI // SP-CTI]
"""pip-audit can block, through a reviewed ignore list (T1-10).

icdev-ci.yml ran `pip-audit --skip-editable -q` with `continue-on-error: true`, so a
known-vulnerable dependency could never turn the build red. `tools/ci/dep_audit_gate.py`
now runs pip-audit and decides: any vulnerability not covered by an unexpired entry in
`args/pip_audit_ignore.yaml` is blocking. Every entry needs an id, a package, a reason
and an expiry date; an expired entry stops covering its vulnerability. Blocking is new,
so the CI step ships with ICDEV_DEP_AUDIT_MODE=report (ground rule 4). pip-audit output
that is not a report exits 2 in both modes.

Bandit's threshold was surveyed in the same change (2026-12-05, tools/, 4,357 files):
0 HIGH-severity findings at ANY confidence, so the confidence floor is lowered from
`high` to `low` at no cost; MEDIUM severity is 1,384 pre-existing findings (1,232 B608)
and is NOT armed here.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from tools.ci import dep_audit_gate as gate

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "icdev-ci.yml"
TODAY = date(2026, 12, 5)


def _audit(*vulns):
    deps = {}
    for pkg, vid in vulns:
        deps.setdefault(pkg, {"name": pkg, "version": "1.0", "vulns": []})["vulns"].append(
            {"id": vid, "fix_versions": ["1.1"], "aliases": []})
    return json.dumps({"dependencies": list(deps.values())})


def _ignore(*entries):
    return {"ignores": [dict(zip(("id", "package", "reason", "expires"), e)) for e in entries]}


def test_an_unreviewed_vulnerability_blocks_in_enforce_and_would_in_report():
    for mode, code in (("enforce", 1), ("report", 0)):
        d = gate.decide(_audit(("requests", "PYSEC-1")), _ignore(), mode, today=TODAY)
        assert d["would_block"] is True and d["exit_code"] == code
        assert [b["id"] for b in d["blocking"]] == ["PYSEC-1"]


def test_an_unexpired_reviewed_ignore_covers_it():
    ign = _ignore(("PYSEC-1", "requests", "no fix; not reachable", "2027-01-31"))
    d = gate.decide(_audit(("requests", "PYSEC-1")), ign, "enforce", today=TODAY)
    assert d["would_block"] is False and d["exit_code"] == 0
    assert [i["id"] for i in d["ignored"]] == ["PYSEC-1"]


def test_an_expired_ignore_stops_covering():
    ign = _ignore(("PYSEC-1", "requests", "no fix yet", "2026-11-30"))
    d = gate.decide(_audit(("requests", "PYSEC-1")), ign, "enforce", today=TODAY)
    assert d["would_block"] is True
    assert d["blocking"][0]["expired_ignore"] == "2026-11-30"


@pytest.mark.parametrize("entry", [
    ("PYSEC-1", "requests", "", "2027-01-01"),
    ("PYSEC-1", "requests", "reason", ""),
    ("PYSEC-1", "requests", "reason", "someday"),
    ("", "requests", "reason", "2027-01-01"),
])
def test_an_ignore_entry_without_id_reason_or_valid_expiry_is_refused(entry):
    with pytest.raises(gate.ConfigError):
        gate.decide(_audit(), _ignore(entry), "enforce", today=TODAY)


@pytest.mark.parametrize("mode", gate.MODES)
@pytest.mark.parametrize("stdout", ["", "pip-audit: error", "{}"])
def test_output_that_is_not_a_report_could_not_run(mode, stdout):
    assert gate.decide(stdout, _ignore(), mode, today=TODAY)["exit_code"] == gate.EXIT_COULD_NOT_RUN


def test_the_committed_ignore_list_is_valid():
    gate.decide(_audit(), gate.load_ignores(), "enforce", today=TODAY)


# ── wiring ──────────────────────────────────────────────────────────────────

def _security_steps():
    return yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["security"]["steps"]


def test_dependency_audit_goes_through_the_gate_and_cannot_be_green_by_shell():
    steps = [s for s in _security_steps() if "pip-audit" in str(s.get("run", "")) or "dep_audit_gate" in str(s.get("run", ""))]
    assert steps, "the security job no longer audits dependencies"
    for s in steps:
        assert not s.get("continue-on-error"), s.get("name")
        assert "|| true" not in str(s.get("run", "")), s.get("name")
    assert any("tools.ci.dep_audit_gate" in str(s.get("run", "")) for s in steps)
    assert any((s.get("env") or {}).get(gate.MODE_ENV) in gate.MODES for s in steps)


def test_bandit_threshold_is_the_surveyed_one():
    run = " ".join(str(s.get("run", "")) for s in _security_steps() if "bandit -r" in str(s.get("run", "")))
    assert "--severity-level high" in run and "--confidence-level low" in run
