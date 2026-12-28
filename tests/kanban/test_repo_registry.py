# CUI // SP-CTI
"""Tests for repo-aware kanban dispatch resolution (tools/kanban/repo_registry.py).

Default (unmatched id / missing registry) always resolves to ICDev, so an empty
registry is a no-op and existing tasks are byte-unchanged.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from tools.kanban import repo_registry as rr


@pytest.fixture
def registry(tmp_path):
    p = tmp_path / "kanban_external_repos.yaml"
    p.write_text(textwrap.dedent("""
        repos:
          compass:  { base_branch: main,     root_env: TEST_KANBAN_COMPASS }
          idea_lab: { base_branch: develop,  root_env: TEST_KANBAN_IDEALAB }
        prefixes:
          prem-cpmp: compass
          prem-ideal: idea_lab
          prem: compass
    """), encoding="utf-8")
    return p


def test_unmatched_id_is_icdev_default(registry):
    t = rr.resolve_task_repo("ctx-core-01", config_path=registry)
    assert t.is_external is False
    assert t.name == "icdev"
    assert t.base_branch == "main"
    assert t.root is not None and t.dispatchable is True


def test_missing_registry_is_icdev(tmp_path):
    t = rr.resolve_task_repo("prem-cpmp-01", config_path=tmp_path / "nope.yaml")
    assert t.is_external is False and t.name == "icdev"


def test_external_match_unconfigured_root_is_not_dispatchable(registry, monkeypatch):
    monkeypatch.delenv("TEST_KANBAN_COMPASS", raising=False)
    t = rr.resolve_task_repo("prem-cpmp-03", config_path=registry)
    assert t.is_external is True
    assert t.name == "compass"
    assert t.root is None
    assert t.dispatchable is False  # root env unset -> must be skipped, not built in ICDev


def test_external_match_configured_root_is_dispatchable(registry, monkeypatch, tmp_path):
    root = tmp_path / "compass"
    root.mkdir()
    monkeypatch.setenv("TEST_KANBAN_COMPASS", str(root))
    t = rr.resolve_task_repo("prem-cpmp-03", config_path=registry)
    assert t.is_external is True and t.dispatchable is True
    assert str(t.root) == str(root)
    assert t.base_branch == "main"


def test_longest_prefix_wins(registry, monkeypatch):
    monkeypatch.setenv("TEST_KANBAN_IDEALAB", "/x")
    monkeypatch.setenv("TEST_KANBAN_COMPASS", "/y")
    # 'prem-ideal' (idea_lab) must beat the broader 'prem' (compass).
    t = rr.resolve_task_repo("prem-ideal-02", config_path=registry)
    assert t.name == "idea_lab"
    assert t.base_branch == "develop"
    # 'prem-msr' matches only the broad 'prem' -> compass.
    t2 = rr.resolve_task_repo("prem-msr-01", config_path=registry)
    assert t2.name == "compass"


def test_broken_registry_degrades_to_icdev(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("{{{ not yaml", encoding="utf-8")
    t = rr.resolve_task_repo("prem-cpmp-01", config_path=bad)
    assert t.is_external is False and t.name == "icdev"


def test_is_external_task_helper(registry, monkeypatch):
    monkeypatch.delenv("TEST_KANBAN_COMPASS", raising=False)
    assert rr.is_external_task("prem-cpmp-01", config_path=registry) is True
    assert rr.is_external_task("ctx-core-01", config_path=registry) is False


def test_shipped_registry_marks_prem_external():
    # The checked-in args/kanban_external_repos.yaml must classify prem-* streams
    # as external (default resolution, no config_path override).
    for tid in ("prem-cpmp-02", "prem-msr-03", "prem-lcatq-01-d1",
                "prem-recomp-01", "prem-ricoas-01", "prem-ideal-02"):
        assert rr.resolve_task_repo(tid).is_external is True, tid
    # A normal ICDev task stays ICDev.
    assert rr.resolve_task_repo("ctx-core-01").is_external is False


def test_shipped_registry_parks_parent_split_streams(monkeypatch):
    # xit-reg-01: the ICDEV[domain] split registers its two sibling repos BEFORE
    # they exist (the CONCORD precedent). With their root env vars unset an
    # xcore-/xft- task must resolve EXTERNAL and NOT dispatchable, so the
    # dispatcher parks it instead of building core-extraction or trading-system
    # work inside this checkout. xit- genuinely builds here and stays ICDev.
    monkeypatch.delenv("ICDEV_KANBAN_REPO_CORE", raising=False)
    monkeypatch.delenv("ICDEV_KANBAN_REPO_FT", raising=False)
    for tid, repo in (("xcore-boot-01", "icdev_core"), ("xft-ing-01", "retired:xft"),
                      ("xft-safe-01-d2", "retired:xft")):
        t = rr.resolve_task_repo(tid)
        assert t.is_external is True, tid
        assert t.name == repo, tid
        assert t.dispatchable is False, tid
    assert rr.resolve_task_repo("xit-decl-01").is_external is False


def test_every_ft_domain_stream_on_the_board_is_external(monkeypatch):
    """The guard above named `xft-`, and the live streams are `ftl-` and `fdx-`.

    THE DEFECT THIS CATCHES (xit-reg-02). `ftl-` -- 53 cards, the ICDEV[FT]
    autonomous-trading loop -- was absent from args/kanban_external_repos.yaml and so
    fell through to the ICDev default: external=False, root=<this checkout>. This repo
    is PUBLIC. Releasing ftl-gate-00, which xit-rm-04 explicitly contemplates, would
    have had the dispatcher build trading work here -- the xit-leak-01 class reached
    through the dispatcher instead of through a commit.

    A prefix-by-prefix assertion could not catch it, because the missing prefix is
    exactly the one nobody thought to list. This reads the SHIPPED registry instead and
    asserts the property for every FT-domain stream, so a new one cannot be added
    without landing here too -- the discipline ked-reg-01 applied to the prem-* streams.

    Registering a stream does NOT enable it: with the root env unset the resolution is
    external + not dispatchable, i.e. PARKED.
    """
    # xit-rm-07: ICDEV[FT] is decoupled and its streams are RETIRED -- parked even
    # when the old root env var is set, because nothing here builds FT any more.
    monkeypatch.setenv("ICDEV_KANBAN_REPO_FT", str(Path(__file__).resolve().parent))
    for stream in ("ftl", "fdx", "xft", "ftp", "fni", "ftatm"):   # ftatm: seeded unregistered, 2026-10-15
        t = rr.resolve_task_repo(f"{stream}-zzz-01")
        assert t.is_external is True, f"{stream}- must not build in the public checkout"
        assert t.name == f"retired:{stream}", f"{stream}- resolved to {t.name}"
        assert t.dispatchable is False, f"{stream}- must never dispatch"


def test_a_retired_prefix_never_dispatches_whatever_the_environment_says(tmp_path, monkeypatch):
    """xit-rm-07: `retired:` is checked before `prefixes` and ignores every root env var."""
    p = tmp_path / "kanban_external_repos.yaml"
    p.write_text(textwrap.dedent("""
        repos:
          gone: { base_branch: main, root_env: TEST_KANBAN_GONE }
        prefixes:
          old: gone
        retired:
          old: decoupled
    """), encoding="utf-8")
    monkeypatch.setenv("TEST_KANBAN_GONE", str(tmp_path))
    t = rr.resolve_task_repo("old-work-01", p)
    assert (t.name, t.is_external, t.dispatchable) == ("retired:old", True, False)
    assert rr.resolve_task_repo("older-work-01", p).is_external is False  # segment boundary holds


def test_a_prefix_naming_an_unregistered_repo_is_parked_not_built_here(tmp_path):
    """xit-rm-07: deleting a repo entry used to send its prefixes to the ICDev default."""
    p = tmp_path / "kanban_external_repos.yaml"
    p.write_text("repos: {}\nprefixes:\n  orphan: nowhere\n", encoding="utf-8")
    t = rr.resolve_task_repo("orphan-x-01", p)
    assert (t.name, t.is_external, t.dispatchable) == ("nowhere", True, False)


class TestPrefixBoundaryMatching:
    """A registered prefix claims a task id only at an id-SEGMENT boundary.

    The resolver matched with a bare ``str.startswith``, so registering the
    ICDEV[RT] stream as ``rt`` also claimed every ``rted-`` task (the live DIC
    Real-Time Collaborative Editing card) and parked all 12 of them: external,
    root_env unset, never dispatched, with nothing going red.

    Surveyed before changing the predicate, over the live board 2026-08-30:
    3,704 rows, and ZERO of them match any of the 18 registered prefixes
    without a boundary. The rule is therefore behaviour-preserving for every
    existing stream and changes only the collision it was written for. This is
    the same boundary discipline ``tools/kanban/landed_check.py`` already
    applies so ``ctx-perf-02`` does not match ``ctx-perf-021``.
    """

    def test_sibling_prefix_is_not_captured(self, tmp_path):
        cfg = tmp_path / "reg.yaml"
        cfg.write_text(
            "repos:\n"
            "  icdev_rt:\n"
            "    base_branch: main\n"
            "    root_env: ICDEV_KANBAN_REPO_RT\n"
            "prefixes:\n"
            "  rt: icdev_rt\n",
            encoding="utf-8",
        )
        # The stream itself resolves external.
        assert rr.resolve_task_repo("rt-boot-01", cfg).name == "icdev_rt"
        # A DIFFERENT stream that merely starts with the same letters does not.
        target = rr.resolve_task_repo("rted-arch-01", cfg)
        assert target.name == "icdev"
        assert target.is_external is False

    def test_bare_prefix_id_still_matches(self, tmp_path):
        cfg = tmp_path / "reg.yaml"
        cfg.write_text(
            "repos:\n  icdev_rt:\n    base_branch: main\n"
            "prefixes:\n  rt: icdev_rt\n",
            encoding="utf-8",
        )
        assert rr.resolve_task_repo("rt", cfg).name == "icdev_rt"

    def test_longest_prefix_still_wins_at_a_boundary(self, tmp_path):
        cfg = tmp_path / "reg.yaml"
        cfg.write_text(
            "repos:\n"
            "  broad:\n    base_branch: main\n"
            "  narrow:\n    base_branch: main\n"
            "prefixes:\n"
            "  prem: broad\n"
            "  prem-cpmp: narrow\n",
            encoding="utf-8",
        )
        assert rr.resolve_task_repo("prem-cpmp-01", cfg).name == "narrow"
        assert rr.resolve_task_repo("prem-other-01", cfg).name == "broad"

    def test_a_prefix_written_with_a_trailing_hyphen_still_claims(self, tmp_path):
        """Both spellings are accepted, and the boundary rule applies to both.

        The committed registry omits the hyphen (``ftp``, ``xft``); callers in
        tests/kanban/test_done_verification.py pass it (``ext-``). Neither
        spelling may capture a sibling stream.
        """
        cfg = tmp_path / "reg.yaml"
        cfg.write_text(
            "repos:\n  extrepo:\n    base_branch: trunk\n"
            "prefixes:\n  ext-: extrepo\n",
            encoding="utf-8",
        )
        assert rr.resolve_task_repo("ext-thing-01", cfg).name == "extrepo"
        assert rr.resolve_task_repo("extra-thing-01", cfg).name == "icdev"
