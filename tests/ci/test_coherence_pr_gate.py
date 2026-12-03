# [TEMPLATE: CUI // SP-CTI]
"""The coherence fast tier runs on EVERY PR in the main CI, and cannot be green by shell (T1-01).

Before this, the only CI call to `coherence_checker.py` was in
`interface_validation_steps.yaml`, as `--all --gate --json || true`, reached only
through `ci_cd_pipeline.yml`, whose `pull_request` trigger is path-filtered to the
dashboard and DB trees. `icdev-ci.yml` -- the workflow every PR runs -- never called
the checker at all. So the gate could not block, and on most PRs it did not run.

What this pins:

* `icdev-ci.yml` has a job that runs `python -m tools.ci.coherence_pr_gate` on
  `pull_request`, and the workflow's `pull_request` trigger carries no `paths:`
  filter.
* That job has no `|| true` and no `continue-on-error` -- report-only is a MODE the
  gate states, not a shell operator that hides it.
* The mode is declared (`report` or `enforce`). It ships as `report` (ground rule 4:
  measure, then arm in a separate PR).
* `interface_validation_steps.yaml` no longer neutralises the checker with `|| true`.
* The decision table: a `fail` (or an `error`, once T1-02 lands) is "would have
  blocked" in report mode and exit 1 in enforce mode; output that cannot be parsed
  is exit 2 -- "could not run" -- in BOTH modes, because a gate that did not run is
  not a gate that found nothing.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from tools.ci import coherence_pr_gate as gate

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
CI = WORKFLOWS / "icdev-ci.yml"
IFACE = WORKFLOWS / "interface_validation_steps.yaml"


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _gate_jobs(doc: dict) -> dict:
    return {
        name: job for name, job in (doc.get("jobs") or {}).items()
        if any("tools.ci.coherence_pr_gate" in str(step.get("run", ""))
               for step in job.get("steps", []))
    }


# ── Wiring ──────────────────────────────────────────────────────────────────

def test_main_ci_runs_the_coherence_gate_on_pull_requests():
    doc = _load(CI)
    jobs = _gate_jobs(doc)
    assert jobs, "icdev-ci.yml has no job running tools.ci.coherence_pr_gate"
    # PyYAML reads the bare key `on` as boolean True.
    triggers = doc.get("on") or doc.get(True)
    assert "pull_request" in triggers
    assert not (triggers["pull_request"] or {}).get("paths"), (
        "the pull_request trigger is path-filtered, so most PRs would skip the gate")
    for name, job in jobs.items():
        cond = str(job.get("if", ""))
        assert "push" not in cond, f"{name} is restricted away from pull_request: {cond!r}"


def test_gate_job_cannot_be_green_by_shell():
    for name, job in _gate_jobs(_load(CI)).items():
        assert not job.get("continue-on-error"), name
        for step in job.get("steps", []):
            assert not step.get("continue-on-error"), f"{name}: {step.get('name')}"
            assert "|| true" not in str(step.get("run", "")), f"{name}: {step.get('name')}"


def test_gate_job_declares_a_mode_and_ships_report_only():
    for name, job in _gate_jobs(_load(CI)).items():
        mode = str((job.get("env") or {}).get(gate.MODE_ENV, ""))
        assert mode in gate.MODES, f"{name} must declare {gate.MODE_ENV} as one of {gate.MODES}"


def test_interface_validation_no_longer_neutralises_the_checker():
    for job in (_load(IFACE).get("jobs") or {}).values():
        for step in job.get("steps", []):
            run = str(step.get("run", ""))
            if "coherence" in run:
                assert "|| true" not in run, step.get("name")
                assert not step.get("continue-on-error"), step.get("name")


# ── Decision table ──────────────────────────────────────────────────────────

def _report(*statuses: str) -> str:
    checks = [
        {"check_id": f"c{i}", "status": s, "message": f"m{i}"}
        for i, s in enumerate(statuses)
    ]
    return json.dumps({"checks": checks, "overall_pass": "fail" not in statuses})


@pytest.mark.parametrize("mode,expected", [("report", 0), ("enforce", 1)])
def test_failing_check_would_block_in_report_and_blocks_in_enforce(mode, expected):
    decision = gate.decide(_report("pass", "fail", "warn"), mode)
    assert decision["would_block"] is True
    assert [b["check_id"] for b in decision["blocking"]] == ["c1"]
    assert decision["exit_code"] == expected


@pytest.mark.parametrize("mode", gate.MODES)
def test_error_status_is_blocking(mode):
    decision = gate.decide(_report("pass", "error"), mode)
    assert decision["would_block"] is True


@pytest.mark.parametrize("mode", gate.MODES)
def test_warn_only_report_does_not_block(mode):
    decision = gate.decide(_report("pass", "warn"), mode)
    assert decision["would_block"] is False
    assert decision["exit_code"] == 0


@pytest.mark.parametrize("mode", gate.MODES)
@pytest.mark.parametrize("stdout", ["", "Traceback (most recent call last):", "{not json"])
def test_unparseable_output_is_could_not_run_in_both_modes(mode, stdout):
    decision = gate.decide(stdout, mode)
    assert decision["exit_code"] == gate.EXIT_COULD_NOT_RUN


def test_unknown_mode_is_refused():
    with pytest.raises(ValueError):
        gate.decide(_report("pass"), "advisory")
