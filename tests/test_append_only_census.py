# CUI // SP-CTI
"""Audit-like tables with no DB-level guard are enumerated, and the list only shrinks
(append-only shape (a), report-only)."""
from __future__ import annotations

import pytest

from tools.ci import append_only_census as aoc


def _tree(tmp_path, ddl, cfg="mode: report\njustified: {}\nopen_max: 0\nopen: []\n"):
    (tmp_path / "tools" / "db").mkdir(parents=True)
    (tmp_path / "tools" / "db" / "init_icdev_db.py").write_text(f'SCHEMA = """{ddl}"""\n', encoding="utf-8")
    (tmp_path / "args").mkdir()
    (tmp_path / "args" / "append_only_census.yaml").write_text(cfg, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("guard", [
    "CREATE TRIGGER t_no_update BEFORE UPDATE ON foo_audit BEGIN SELECT RAISE(ABORT,'x'); END;",
    "CREATE OR REPLACE TRIGGER t BEFORE DELETE ON public.foo_audit FOR EACH ROW EXECUTE FUNCTION f();",
    "REVOKE UPDATE, DELETE ON TABLE foo_audit FROM app;",
])
def test_a_trigger_or_revoke_guards_the_table(tmp_path, guard):
    root = _tree(tmp_path, f"CREATE TABLE IF NOT EXISTS foo_audit (id INT); {guard}")
    r = aoc.census(root)
    assert r["guarded"] == ["foo_audit"] and r["new"] == []


def test_an_unguarded_audit_table_is_new(tmp_path):
    root = _tree(tmp_path, "CREATE TABLE foo_history (id INT); CREATE TABLE plain (id INT);")
    assert aoc.census(root)["new"] == ["foo_history"]


def test_report_mode_never_fails_and_enforce_fails_on_new(tmp_path, monkeypatch):
    root = _tree(tmp_path, "CREATE TABLE foo_ledger (id INT);")
    monkeypatch.setattr(aoc, "ROOT", root)
    assert aoc.main(["--check"]) == 0
    (root / "args" / "append_only_census.yaml").write_text("mode: enforce\nopen: []\n", encoding="utf-8")
    assert aoc.main(["--check"]) == 1
    (root / "args" / "append_only_census.yaml").write_text("mode: enforce\nopen: [foo_ledger]\n", encoding="utf-8")
    assert aoc.main(["--check"]) == 0


def test_the_repo_census_ships_report_only_and_never_fails_ci(monkeypatch):
    """Review round 17: this test asserted new == [] -- a gated test enforcing
    what --check only reports. Report mode means a new unguarded table is a
    warning, here as in CI; arming is mode: enforce, at the operator's bar."""
    cfg = aoc.load_config()
    assert cfg["mode"] == "report"
    assert aoc.main(["--check"]) == 0
    assert all(str(v).strip() for v in cfg["justified"].values())


def test_the_census_is_closed_against_growth():
    """open_max bounds a COUNT: a stale entry's slot could be reused for a new table
    without raising it (review round 17). The names are ratcheted by census_growth,
    which refuses any name the base did not have -- in open: or in justified:."""
    from tools.ci import census_growth as cg
    reg = {c.path: c for c in cg.CENSUSES}
    assert "args/append_only_census.yaml" in reg
    read = reg["args/append_only_census.yaml"].reader
    assert read("open: [a_audit]\njustified: {b_history: why}\n") == ["a_audit", "justified:b_history"]


def test_the_open_list_only_shrinks():
    cfg = aoc.load_config()
    assert len(cfg["open"]) <= cfg["open_max"]


def test_its_growth_check_is_report_only_until_armed(tmp_path, monkeypatch):
    """Review round 17 (owner rule): a new gate is report-only, then armed after the
    survey bar -- blocking growth is arming. Growth here is a warning; an armed
    census's growth still fails."""
    from tools.ci import census_growth as cg
    reg = {c.path: c for c in cg.CENSUSES}
    assert reg["args/append_only_census.yaml"].mode == "report"
    assert reg["args/ci_test_backlog.txt"].mode == "enforce"
    import subprocess
    run = lambda *a: subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True,  # noqa: E731
                                    env={**__import__("os").environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                                         "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    (tmp_path / "args").mkdir()
    f = tmp_path / "args" / "append_only_census.yaml"
    f.write_text("open: [a_audit]\n", encoding="utf-8")
    run("init", "-q", "-b", "main")
    run("add", "-A")
    run("commit", "-q", "-m", "base")
    f.write_text("open: [a_audit, b_audit]\n", encoding="utf-8")
    report_only = cg.compare(tmp_path, "main", reg["args/append_only_census.yaml"])
    assert report_only.added == ["b_audit"] and report_only.grew and report_only.ok
    import dataclasses
    armed = cg.compare(tmp_path, "main", dataclasses.replace(reg["args/append_only_census.yaml"], mode="enforce"))
    assert not armed.ok
