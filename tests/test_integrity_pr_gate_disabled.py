# [TEMPLATE: CUI // SP-CTI]
"""A disabled SIPA gate reports "not run", never a pass (T1-11).

With ICDEV_INTEGRITY_ENABLED off, `tools/integrity/pr_gates.py` printed verdict
`allow`, risk 0.0, and exited GATE_OK even with `--gate`: a gate that never looked
at the change reported the same result as one that looked and found it clean.

Now the payload's verdict is `not_run` (with the reason), in every mode. Exiting
non-zero in gate mode is new blocking, so it is behind
``ICDEV_SIPA_DISABLED_GATE_MODE`` (ground rule 4): ``enforce`` exits GATE_NOT_RUN (3);
``report`` (default) exits 0 and says the gate would have failed.
"""
from __future__ import annotations

import json

import pytest

from tools.integrity import engine, pr_gates


def _run(monkeypatch, capsys, *argv):
    monkeypatch.delenv("ICDEV_INTEGRITY_ENABLED", raising=False)
    monkeypatch.setattr(pr_gates, "assess_changed_files",
                        lambda **kw: pytest.fail("a disabled gate must not assess"))
    with pytest.raises(SystemExit) as exc:
        pr_gates.main(list(argv))
    return exc.value.code, capsys.readouterr()


@pytest.mark.parametrize("mode", [None, "report", "enforce"])
def test_disabled_payload_says_not_run_never_allow(monkeypatch, capsys, mode):
    if mode:
        monkeypatch.setenv(pr_gates.DISABLED_GATE_MODE_ENV, mode)
    else:
        monkeypatch.delenv(pr_gates.DISABLED_GATE_MODE_ENV, raising=False)
    _code, out = _run(monkeypatch, capsys, "--gate", "--json")
    payload = json.loads(out.out)
    assert payload["verdict"] == "not_run"
    assert payload["skipped"] is True
    assert "ICDEV_INTEGRITY_ENABLED" in payload["reason"]


def test_enforce_mode_fails_the_gate_when_disabled(monkeypatch, capsys):
    monkeypatch.setenv(pr_gates.DISABLED_GATE_MODE_ENV, "enforce")
    code, out = _run(monkeypatch, capsys, "--gate")
    assert code == pr_gates.GATE_NOT_RUN == 3
    assert "NOT RUN" in out.out + out.err


def test_report_mode_exits_zero_and_says_it_would_fail(monkeypatch, capsys):
    monkeypatch.delenv(pr_gates.DISABLED_GATE_MODE_ENV, raising=False)
    code, out = _run(monkeypatch, capsys, "--gate")
    assert code == engine.GATE_OK
    assert "WOULD HAVE FAILED" in out.err


def test_without_gate_flag_a_disabled_run_exits_zero_in_any_mode(monkeypatch, capsys):
    monkeypatch.setenv(pr_gates.DISABLED_GATE_MODE_ENV, "enforce")
    code, _out = _run(monkeypatch, capsys, "--json")
    assert code == engine.GATE_OK
