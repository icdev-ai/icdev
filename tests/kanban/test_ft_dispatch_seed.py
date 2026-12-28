# CUI // SP-CTI
"""The generalised dispatch-probe seeder (xit-rm-04), after ICDEV[FT] left (xit-rm-07).

xit-rm-04 added ``--seed-file`` and an ICDEV[FT] dispatch-proof seed. ICDEV[FT] is now
decoupled from this board: its seed is gone and its prefixes are RETIRED in
args/kanban_external_repos.yaml. The property that still matters is the routing
cross-check -- the seeder refuses unless the resolver independently agrees where a task
builds -- and that a task claiming the private sibling can never be seeded here, because
this repository is PUBLIC.
"""
from __future__ import annotations

import pathlib

import pytest

from tools.kanban.repo_registry import resolve_task_repo
from tools.kanban.seed_compass_dispatch_probe import check_routing, load_seed

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPASS_SEED = REPO_ROOT / "args" / "kanban_seed_compass_dispatch.yaml"


def test_the_ft_seed_left_with_ft():
    assert not (REPO_ROOT / "args" / "kanban_seed_ft_dispatch.yaml").exists()
    assert not (REPO_ROOT / "icdev" / "data" / "args" / "kanban_seed_ft_dispatch.yaml").exists()


@pytest.mark.parametrize("task_id", ["ftl-live-01", "fdx-quant-09", "xft-vfy-01", "ftatm-risk-01"])
def test_every_ft_stream_is_retired_and_never_dispatches(task_id, monkeypatch):
    monkeypatch.setenv("ICDEV_KANBAN_REPO_FT", str(REPO_ROOT))
    target = resolve_task_repo(task_id)
    assert target.is_external, f"{task_id} would build in this PUBLIC tree"
    assert target.name.startswith("retired:")
    assert target.dispatchable is False


def test_a_seed_claiming_the_retired_ft_repo_is_refused():
    task = dict(load_seed(COMPASS_SEED))
    task["id"] = "xft-vfy-01"
    task["target_repo"] = "icdev-ai/icdev_ft"
    with pytest.raises(ValueError, match="resolves to repo 'retired:xft'"):
        check_routing(task)


def test_a_claim_the_resolver_disagrees_with_is_refused():
    task = dict(load_seed(COMPASS_SEED))
    task["registry_repo"] = "idea_lab"
    with pytest.raises(ValueError, match="resolves to repo"):
        check_routing(task)


def test_an_unregistered_prefix_is_refused_rather_than_built_here():
    task = dict(load_seed(COMPASS_SEED))
    task["id"] = "definitely-not-registered-01"
    with pytest.raises(ValueError, match="resolves to ICDev"):
        check_routing(task)


def test_registry_repo_is_honoured_when_it_differs_from_target_repo():
    """The registry's logical name need not equal the forge repo name."""
    task = dict(load_seed(COMPASS_SEED))
    task["registry_repo"] = "compass"
    task["target_repo"] = "icdev-ai/some-other-name"
    assert check_routing(task)["repo"] == "compass"


def test_the_compass_seed_still_loads_by_default():
    """`--seed-file` is additive: the no-argument path must be unchanged."""
    assert load_seed()["id"] == load_seed(COMPASS_SEED)["id"]
    assert check_routing(load_seed())["repo"] == "compass"


def test_the_seed_file_flag_is_offered():
    import contextlib
    import io

    from tools.kanban import seed_compass_dispatch_probe as mod

    buf = io.StringIO()
    with contextlib.suppress(SystemExit), contextlib.redirect_stdout(buf):
        mod.main(["--help"])
    assert "--seed-file" in buf.getvalue()
