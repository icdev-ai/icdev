# CUI // SP-CTI
"""The domain leak gate also reads manifest shards -- REPORT-ONLY until armed (round 21).

icdev/tools/manifest/fathomdesk-trading-engine.md documented 159 tools of the removed
trading domain (158 gone) and shipped in the public wheel; the gate scanned paths, data
files and credential shapes, never manifest TEXT. manifest_scan reports a denied-path
prefix or a domain term in any manifest shard. Owner rule: a new gate starts as a
report; `manifest_scan.mode: enforce` arms it after the survey bar.

Adoption survey (2026-12-07): 45 references per side (parent shards and identical
twins). After the FathomDesk residue removal (#2790, six plan schedulers): 39 -- 36
name tools that no longer exist (true positives), and 3 are false-positive candidates
(schema_ownership, the NAV readiness seed, this gate's own manifest row), recorded in
args/domain_leak_gate.yaml for the arming survey.
"""
from __future__ import annotations


from tools.ci import domain_leak_gate as g


def _repo(tmp_path, shard_text, mode="report"):
    (tmp_path / "tools" / "manifest").mkdir(parents=True)
    (tmp_path / "tools" / "manifest" / "x.md").write_text(shard_text, encoding="utf-8")
    (tmp_path / "args").mkdir()
    (tmp_path / "args" / "domain_leak_gate.yaml").write_text(
        "domain_leak_gate:\n"
        "  paths:\n    mode: enforce\n    deny:\n      - tools/trading/**\n"
        f"  manifest_scan:\n    mode: {mode}\n    files:\n      - tools/manifest/*.md\n"
        "    terms:\n      - '(?i)\\bfathomdesk\\b'\n"
        "  patterns:\n    mode: enforce\n    categories: []\n", encoding="utf-8")
    return tmp_path


def test_a_denied_path_or_a_term_in_a_shard_is_found(tmp_path):
    repo = _repo(tmp_path, "| A | tools/trading/engine.py | x |\n| B | tools/ok.py | FathomDesk x |\n| C | tools/ok.py | fine |\n")
    found = g.manifest_scan(repo, g.load_gate(repo / "args" / "domain_leak_gate.yaml"))
    assert [(f["line"], f["rule"].split()[0]) for f in found] == [(1, "denied"), (2, "term")]


def test_report_mode_never_fails_and_enforce_does(tmp_path, monkeypatch):
    for mode, expected in (("report", 0), ("enforce", 1)):
        repo = _repo(tmp_path / mode, "| A | tools/trading/engine.py | x |\n", mode=mode)
        monkeypatch.setattr(g, "_tracked_files", lambda r: [])
        assert g.main(["--check", "--root", str(repo)]) == expected


def test_the_repo_ships_it_report_only():
    """The MODE is what is pinned, not a finding count: cleaning up residue must not
    break this test (round 21). The scan itself is exercised on a planted shard above."""
    cfg = g.load_gate(g.gate_file(g.REPO))
    assert cfg["manifest_scan"]["mode"] == "report"
    assert all(isinstance(f, dict) for f in g.manifest_scan(g.REPO, cfg))


def test_a_malformed_term_is_reported_not_a_crash(tmp_path, monkeypatch):
    repo = _repo(tmp_path, "| A | tools/ok.py | fine |\n")
    gate = repo / "args" / "domain_leak_gate.yaml"
    gate.write_text(gate.read_text(encoding="utf-8").replace("'(?i)\\bfathomdesk\\b'", "'(unclosed'"),
                    encoding="utf-8")
    found = g.manifest_scan(repo, g.load_gate(gate))
    assert [f["rule"].split()[0] for f in found] == ["MALFORMED"]
    monkeypatch.setattr(g, "_tracked_files", lambda r: [])
    assert g.main(["--check", "--root", str(repo)]) == 0  # report mode: reported, not fatal
