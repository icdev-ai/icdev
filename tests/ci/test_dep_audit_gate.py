# [TEMPLATE: CUI // SP-CTI]
"""pip-audit can block, through a reviewed ignore list (T1-10).

icdev-ci.yml ran `pip-audit --skip-editable -q` with `continue-on-error: true`, so a
known-vulnerable dependency could never turn the build red. `tools/ci/dep_audit_gate.py`
now runs pip-audit and decides: any vulnerability not covered by an unexpired entry in
`args/pip_audit_ignore.yaml` is blocking. Every entry needs an id, a package, a reason
and an expiry date; an expired entry stops covering its vulnerability. Blocking is new,
so the CI step ships with ICDEV_DEP_AUDIT_MODE=report (ground rule 4). "Could not run"
(the requirements did not install, pip-audit produced no report, or the ignore list is
invalid) is reported loudly in both modes, but only `enforce` turns it red (exit 2):
the Security Scan check is required, and a report-only gate must not start blocking it
through its failure path either (owner review of #2686, 2026-12-06).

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


@pytest.mark.parametrize("mode,code", [("enforce", 2), ("report", 0)])
@pytest.mark.parametrize("stdout", ["", "pip-audit: error", "{}"])
def test_output_that_is_not_a_report_could_not_run(mode, code, stdout):
    d = gate.decide(stdout, _ignore(), mode, today=TODAY)
    assert d["could_not_run"] is True and d["exit_code"] == code


def _main(monkeypatch, tmp_path, mode, *, ignore_text=None, install_rc=0, audit_stdout=None):
    calls = []
    if ignore_text is not None:
        bad = tmp_path / "pip_audit_ignore.yaml"
        bad.write_text(ignore_text, encoding="utf-8")
        monkeypatch.setattr(gate, "IGNORE_FILE", bad)

    def fake_run(argv, **kw):
        calls.append(argv)
        if "install" in argv:
            return gate.subprocess.CompletedProcess(argv, install_rc, "", "network unreachable")
        return gate.subprocess.CompletedProcess(argv, 1, audit_stdout if audit_stdout is not None else _audit(), "")

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    out = tmp_path / "decision.json"
    rc = gate.main(["--mode", mode, "--requirements", "requirements.txt", "--out", str(out)])
    return rc, json.loads(out.read_text(encoding="utf-8")), calls


@pytest.mark.parametrize("mode,code", [("enforce", 2), ("report", 0)])
def test_requirements_that_do_not_install_could_not_run(monkeypatch, tmp_path, mode, code, capsys):
    rc, decision, calls = _main(monkeypatch, tmp_path, mode, install_rc=1)
    assert rc == code and decision["could_not_run"] is True
    assert not any("pip_audit" in a for a in calls), "pip-audit must not run over a half-installed env"
    assert "could not run" in capsys.readouterr().out


@pytest.mark.parametrize("mode,code", [("enforce", 2), ("report", 0)])
def test_an_invalid_ignore_list_could_not_run(monkeypatch, tmp_path, mode, code):
    rc, decision, _ = _main(monkeypatch, tmp_path, mode, ignore_text="ignores:\n  - id: X\n")
    assert rc == code and decision["could_not_run"] is True


# Round-2 review of #2686: a malformed SHAPE escaped as AttributeError (exit 1 in
# report mode, turning the required Security Scan red). Each shape is a ConfigError.
MALFORMED = {
    "entry_is_a_string": "ignores:\n  - foo\n",
    "ignores_is_a_string": "ignores: foo\n",
    "top_level_is_a_list": "- id: X\n",
}


@pytest.mark.parametrize("text", MALFORMED.values(), ids=MALFORMED.keys())
def test_a_malformed_ignore_list_is_a_config_error(text):
    with pytest.raises(gate.ConfigError):
        gate.decide(_audit(), yaml.safe_load(text), "enforce", today=TODAY)


@pytest.mark.parametrize("mode,code", [("enforce", 2), ("report", 0)])
@pytest.mark.parametrize("text", MALFORMED.values(), ids=MALFORMED.keys())
def test_a_malformed_ignore_list_could_not_run(monkeypatch, tmp_path, mode, code, text):
    rc, decision, calls = _main(monkeypatch, tmp_path, mode, ignore_text=text)
    assert rc == code and decision["could_not_run"] is True
    assert calls == [], "nothing is installed or audited against an invalid ignore list"


@pytest.mark.parametrize("mode,code", [("enforce", 2), ("report", 0)])
@pytest.mark.parametrize("step,exc", [
    ("install", FileNotFoundError("no python")),
    ("pip_audit", gate.subprocess.SubprocessError("killed")),
])
def test_a_subprocess_that_cannot_start_could_not_run(monkeypatch, tmp_path, mode, code, step, exc):
    def fake_run(argv, **kw):
        if step in argv:
            raise exc
        return gate.subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    out = tmp_path / "decision.json"
    rc = gate.main(["--mode", mode, "--requirements", "requirements.txt", "--out", str(out)])
    decision = json.loads(out.read_text(encoding="utf-8"))
    assert rc == code and decision["could_not_run"] is True
    assert str(exc) in decision["reason"]


_BLOCK_IMPORT = (
    "import runpy, sys; sys.modules[{mod!r}] = None; "
    "sys.argv = ['dep_audit_gate', '--mode', {mode!r}]; "
    "runpy.run_module('tools.ci.dep_audit_gate', run_name='__main__')"
)


@pytest.mark.parametrize("mode,code", [("enforce", 2), ("report", 0)])
@pytest.mark.parametrize("mod", ["yaml", "tools.ci.isolation_run"])
def test_a_missing_import_could_not_run(mode, code, mod):
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-c", _BLOCK_IMPORT.format(mod=mod, mode=mode)],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120, check=False,
    )
    assert proc.returncode == code, proc.stdout + proc.stderr
    assert "could not run" in proc.stdout and "Traceback" not in proc.stderr


def test_a_clean_audit_installs_then_audits(monkeypatch, tmp_path):
    rc, decision, calls = _main(monkeypatch, tmp_path, "enforce")
    assert rc == 0 and decision["could_not_run"] is False
    assert "install" in calls[0] and "pip_audit" in calls[1]


def test_the_ignore_list_has_its_packaged_twin():
    twin = ROOT / "icdev" / "data" / "args" / "pip_audit_ignore.yaml"
    assert twin.read_bytes() == (ROOT / "args" / "pip_audit_ignore.yaml").read_bytes()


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
    # The install is the gate's, so its failure is a could-not-run the mode decides,
    # not a bare shell failure that is red whatever the mode says.
    gate_step = next(s for s in steps if "tools.ci.dep_audit_gate" in str(s.get("run", "")))
    assert "--requirements requirements.txt" in gate_step["run"]
    assert "pip install -r requirements.txt" not in gate_step["run"]
    assert any((s.get("env") or {}).get(gate.MODE_ENV) in gate.MODES for s in steps)


def test_bandit_threshold_is_the_surveyed_one():
    run = " ".join(str(s.get("run", "")) for s in _security_steps() if "bandit -r" in str(s.get("run", "")))
    assert "--severity-level high" in run and "--confidence-level low" in run
