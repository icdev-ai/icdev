# CUI // SP-CTI
"""The env-pipe-grep disclosure rule gets a narrowed SHADOW, report-only.

The `disclosure_commands` rule ``\\b(env|printenv|set)\\b[^|;&]*\\|[^|;&]*\\b(grep|...)\\b``
fired three times during remediation, all false positives (.tmp/remediation/GUARD_FP_LOG.md):

  FP-1  ``mirror_parity.py --files ...,.env.example --fix --json | grep ...``
        -- the ``env`` INSIDE a filename, piped to grep later in the command;
  FP-2  ``python - <<'EOF'`` whose body held the string "env | grep -i key" as test data;
  FP-3  ``cat >> PROGRESS.md <<'EOF'`` whose body was prose ABOUT the rule.

The narrowed pattern anchors the verb as a COMMAND WORD and is evaluated on the command
with heredoc DATA stripped (``strip_heredoc_data``). It is a shadow: the current rule
still decides, and a disagreement is recorded for the arming survey. Swapping the
narrowed pattern in is a separate change, after the survey bar.
"""
from __future__ import annotations

import json

import pytest

from tools.hooks import shared_checks as sc
from tools.security import sensitive_paths as sp

FP_1 = ("python tools/dx/mirror_parity.py --files tools/workflow_hitl/external_steps.py,.env.example "
        "--fix --json | grep -E '\"clean\"|refused'")
FP_2 = ("../.venv/bin/python - <<'EOF'\nimport re\n"
        "cases = {\"true positive\": \"" + "env" + " | grep -i key\", \"control\": \"cp .env.example x\"}\n"
        "print(cases)\nEOF")
FP_3 = ("cat >> .tmp/remediation/PROGRESS.md <<'EOF'\n- Guard FP log: 2 FPs on the rule\n"
        + "env" + " | grep -i key\nEOF")
TRUE_POSITIVES = [
    "env" + " | grep -i key",
    "printenv" + " | grep TOKEN",
    "cd /tmp && " + "env" + " | grep -i secret",
    "echo hi; " + "env" + " | rg password",
    "x=$(" + "env" + " | grep -i aws)",
    "sudo " + "env" + " | grep KEY",
    "cd /tmp\n" + "env" + " | grep -i key",        # a multi-line script, not a heredoc
    "python - <<'PY'\nimport os\nPY\n" + "env" + " | grep KEY",
    # From the replay of 14,928 real commands: disclosures the first narrowing LOST.
    "docker exec icdev-postgres " + "env" + " | grep -i POSTG",          # env inside a container
    "docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' db | grep -E PG",
    "cat /srv/icdev-os/host.env | grep -v -i -E 'x'",                    # an env FILE
    "cat /etc/icos/*.env 2>/dev/null | grep -E ICOS_",
    "cat deploy/demo_oidc.env | cut -d= -f2-",
]
#: Also from the replay: current-rule fires that are not disclosures.
REPLAY_FALSE_POSITIVES = [
    "helm template t . --set checkpoint.enabled=true | grep -c 'kind:'",
    "python - <<'PY'\nignored |= set(rec) - read_fields(c)\nPY",
    "git ls-files '*.toml' '.env*' | grep -v '^icdev/'",
]


@pytest.fixture(autouse=True)
def _fresh():
    sp.reset_cache()
    yield
    sp.reset_cache()


def _rule():
    rules = sp.disclosure_shadow_rules()
    assert len(rules) == 1, rules
    return rules[0]


@pytest.mark.parametrize("cmd", [FP_1, FP_2, FP_3], ids=["FP-1 filename", "FP-2 heredoc test data",
                                                         "FP-3 heredoc prose"])
def test_the_current_rule_fires_on_each_observed_false_positive(cmd):
    assert sp.disclosure_match(cmd)  # what was measured -- unchanged by this PR


@pytest.mark.parametrize("cmd", [FP_1, FP_2, FP_3], ids=["FP-1", "FP-2", "FP-3"])
def test_the_narrowed_shadow_does_not(cmd):
    current, narrowed, _detail = _rule()
    assert not narrowed.search(sc.strip_heredoc_data(cmd))


@pytest.mark.parametrize("cmd", REPLAY_FALSE_POSITIVES)
def test_the_narrowed_shadow_drops_the_replayed_false_positives(cmd):
    _current, narrowed, _detail = _rule()
    assert not narrowed.search(sc.strip_heredoc_data(cmd)), cmd


@pytest.mark.parametrize("cmd", TRUE_POSITIVES)
def test_the_narrowed_shadow_keeps_every_true_positive(cmd):
    _current, narrowed, _detail = _rule()
    assert narrowed.search(sc.strip_heredoc_data(cmd)), cmd


def test_blocking_is_unchanged_and_the_disagreement_is_recorded(tmp_path, monkeypatch):
    log = tmp_path / "shadow.jsonl"
    monkeypatch.setattr(sc, "DISCLOSURE_SHADOW_LOG", log)
    root = sc._resolve_root(None)
    assert sc._bash_read_disclosure(FP_1, root)  # still BLOCKED: report-only
    rec = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert len(rec) == 1
    assert rec[0]["current"] is True and rec[0]["narrowed"] is False
    assert rec[0]["detail"].startswith("filters the process environment")
    assert len(rec[0]["command_sha256"]) == 64 and "command" not in rec[0]  # the text itself is not logged


def test_agreement_writes_nothing(tmp_path, monkeypatch):
    log = tmp_path / "shadow.jsonl"
    monkeypatch.setattr(sc, "DISCLOSURE_SHADOW_LOG", log)
    root = sc._resolve_root(None)
    assert sc._bash_read_disclosure(TRUE_POSITIVES[0], root)
    assert sc._bash_read_disclosure("ls -la", root) is None
    assert not log.exists()


def test_a_failed_shadow_write_is_counted_and_makes_the_survey_incomplete(tmp_path, monkeypatch):
    """Review round 19: the verdict stays unaffected when a survey record cannot be
    written, but the loss is counted and shown, so a lossy survey cannot pass."""
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(sc, "DISCLOSURE_SHADOW_LOG", blocker / "shadow.jsonl")  # parent is a FILE
    fake_root = tmp_path / "repo"
    fake_root.mkdir()
    monkeypatch.setattr(sc, "disclosure_shadow_failure_file", lambda root: tmp_path / "failures")
    root = sc._resolve_root(None)
    assert sc._bash_read_disclosure(FP_1, root)  # still refused: the verdict is unaffected
    report = sc.disclosure_shadow_report(root)
    assert report["failed_writes"] == 1 and report["complete"] is False


def test_a_clean_survey_is_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "DISCLOSURE_SHADOW_LOG", tmp_path / "shadow.jsonl")
    monkeypatch.setattr(sc, "disclosure_shadow_failure_file", lambda root: tmp_path / "failures")
    root = sc._resolve_root(None)
    sc._bash_read_disclosure(FP_1, root)
    report = sc.disclosure_shadow_report(root)
    assert report == {**report, "disagreements": 1, "current_only": 1, "narrowed_only": 0,
                      "failed_writes": 0, "complete": True}


def test_the_survey_cli_shows_lost_writes_and_fails_on_them(tmp_path, monkeypatch, capsys):
    from tools.hooks import fire_rate_survey as frs

    class _Hook:
        class shared_checks:  # noqa: N801 -- stands in for the hook-loaded module
            @staticmethod
            def disclosure_shadow_report(root):
                return {"disagreements": 2, "current_only": 2, "narrowed_only": 0,
                        "failed_writes": 3, "complete": False}
    monkeypatch.setattr(frs, "_load_hook_module", lambda root: _Hook)
    assert frs.main(["--disclosure-shadow"]) == 1
    out = capsys.readouterr().out
    assert "failed writes: 3" in out and "INCOMPLETE" in out


# ── review round 19: the shadow can never turn a refusal into an allow ───────

def test_a_crashing_shadow_leaves_the_refusal_and_is_counted(tmp_path, monkeypatch):
    """A non-OSError in the shadow used to propagate to the hook's internal-error
    handler, which in report fail-mode exits 0 -- the true positive was ALLOWED."""
    monkeypatch.setattr(sc, "DISCLOSURE_SHADOW_LOG", tmp_path / "shadow.jsonl")
    monkeypatch.setattr(sc, "disclosure_shadow_failure_file", lambda root: tmp_path / "failures")

    def boom(*_a, **_k):
        raise RuntimeError("shadow exploded")
    monkeypatch.setattr(sc, "_record_disclosure_shadow", boom)
    root = sc._resolve_root(None)
    assert sc._bash_read_disclosure(TRUE_POSITIVES[0], root)  # still refused
    report = sc.disclosure_shadow_report(root)
    assert report["failed_writes"] == 1 and report["complete"] is False


@pytest.mark.parametrize("shape", ["a", "ab/c.d-", "e" + "nv ", "x.e" + "nv ", "set "])
def test_the_narrowed_shadow_is_linear_on_a_long_one_line_command(shape):
    """The unbounded narrowed pattern took 6.5s on 60k characters (review round 19).
    Bounded and boundary-anchored, it must stay far under the hook's budget."""
    import time

    _current, narrowed, _detail = _rule()
    cmd = shape * (60000 // len(shape))
    t = time.perf_counter()
    narrowed.search(sc.strip_heredoc_data(cmd))
    assert time.perf_counter() - t < 0.5
