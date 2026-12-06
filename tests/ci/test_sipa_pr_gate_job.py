# [TEMPLATE: CUI // SP-CTI]
"""SIPA runs on every PR in CI, report-only until armed (T1-09).

A blocking `sipa-gate` job was added to icdev-ci.yml in 0b5d4bc03 and deleted in
864af404b ("chore: auto-commit from Claude Code session") and 772141c51 ("fix(ace):
pre-insert pending row ..."), two commits about other things. Since then nothing on the
merge path ran SIPA: the pre-PR preflight is best-effort and the pre-commit hook skips it.

Pinned here:
* icdev-ci.yml has a job running `tools/integrity/pr_gates.py --gate` on pull_request,
  with full history (the diff is `<base>...HEAD`) and ICDEV_INTEGRITY_ENABLED=true
  (with the flag off the CLI no-ops to a pass -- T1-11);
* no `|| true` and no `continue-on-error` anywhere in that job;
* the job declares ICDEV_SIPA_PR_GATE_MODE, and pr_gates honours it: `report` turns a
  blocking verdict into "WOULD HAVE BLOCKED" + exit 0, `enforce` (the default, so local
  callers are unchanged) exits 1.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tools.integrity import engine, pr_gates

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "icdev-ci.yml"


def _jobs():
    doc = yaml.safe_load(CI.read_text(encoding="utf-8"))
    return {
        name: job for name, job in doc["jobs"].items()
        if any("tools/integrity/pr_gates.py" in str(s.get("run", "")) for s in job.get("steps", []))
    }


def test_ci_has_a_sipa_pr_gate_job_on_pull_requests():
    jobs = _jobs()
    assert jobs, "icdev-ci.yml has no job running tools/integrity/pr_gates.py"
    for name, job in jobs.items():
        assert "pull_request" in str(job.get("if", "pull_request")), name
        run = " ".join(str(s.get("run", "")) for s in job["steps"])
        assert "--gate" in run, name
        assert str((job.get("env") or {}).get("ICDEV_INTEGRITY_ENABLED", "")).lower() == "true", name
        depths = [((s.get("with") or {}).get("fetch-depth")) for s in job["steps"]
                  if str(s.get("uses", "")).startswith("actions/checkout")]
        assert depths == [0], f"{name}: needs fetch-depth: 0 for <base>...HEAD"


def test_sipa_job_cannot_be_green_by_shell():
    for name, job in _jobs().items():
        assert not job.get("continue-on-error"), name
        for step in job["steps"]:
            assert not step.get("continue-on-error"), f"{name}: {step.get('name')}"
            assert "|| true" not in str(step.get("run", "")), f"{name}: {step.get('name')}"


def test_sipa_job_declares_its_mode():
    for name, job in _jobs().items():
        assert (job.get("env") or {}).get(pr_gates.PR_GATE_MODE_ENV) in pr_gates.PR_GATE_MODES, name


# ── pr_gates honours the mode ───────────────────────────────────────────────

def _quarantine(monkeypatch):
    monkeypatch.setenv("ICDEV_INTEGRITY_ENABLED", "true")
    monkeypatch.setattr(pr_gates, "assess_changed_files", lambda **kw: {
        "assessment_id": 1, "verdict": "quarantine", "risk_score": 90.0,
        "findings": [], "files_assessed": ["x.py"], "mode": "provenance_blind",
    })


def _gate():
    with pytest.raises(SystemExit) as exc:
        pr_gates.main(["--gate"])
    return exc.value.code


def test_report_mode_would_block_and_exits_zero(monkeypatch, capsys):
    _quarantine(monkeypatch)
    monkeypatch.setenv(pr_gates.PR_GATE_MODE_ENV, "report")
    assert _gate() == engine.GATE_OK
    assert "WOULD HAVE BLOCKED" in capsys.readouterr().err


@pytest.mark.parametrize("mode", ["enforce", None])
def test_enforce_and_default_still_block(monkeypatch, mode):
    _quarantine(monkeypatch)
    if mode:
        monkeypatch.setenv(pr_gates.PR_GATE_MODE_ENV, mode)
    else:
        monkeypatch.delenv(pr_gates.PR_GATE_MODE_ENV, raising=False)
    assert _gate() == engine.GATE_BLOCK
