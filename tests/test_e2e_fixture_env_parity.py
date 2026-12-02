# CUI // SP-CTI
"""A fixture path the CI e2e server reads must reach the LOCAL e2e server too (qa-fail-b51009045c4f96df).

The CI e2e job points the dashboard at files the e2e seeds write under ``tests/`` (delivery sources, a throwaway
signing key, a test role). ``playwright.config.ts`` is the local twin of that env: a variable set in CI and missing
there makes the local server grade something else, so the spec fails locally while CI is green -- which is how
``coe_conformance.spec.ts`` timed out on ``#cf-digest`` in the QA sweep.
"""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _ci_fixture_env() -> dict:
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "icdev-ci.yml").read_text(encoding="utf-8"))
    out = {}
    for job in (wf.get("jobs") or {}).values():
        for key, value in ((job or {}).get("env") or {}).items():
            # A repo-relative value ("tests/e2e/...") is a fixture path too (qa-fail-973b8c0b322036b3: the
            # census matched only "/tests/", so ICDEV_DISCOVERY_SOURCES_E2E was missing locally unobserved).
            if "/tests/" in str(value) or str(value).startswith("tests/"):
                out[key] = str(value)
    return out


def test_ci_declares_fixture_env():
    # The census below is only meaningful while CI still declares such variables.
    assert "ICDEV_COE_SOURCES_DIR" in _ci_fixture_env()


def test_census_sees_a_repo_relative_fixture_path():
    # osx-cap-02's declaration is written relative to the checkout, with no leading "/tests/".
    assert "ICDEV_DISCOVERY_SOURCES_E2E" in _ci_fixture_env()


def test_every_ci_fixture_env_reaches_the_local_server():
    config = (ROOT / "playwright.config.ts").read_text(encoding="utf-8")
    missing = sorted(k for k in _ci_fixture_env() if f"{k}:" not in config)
    assert missing == [], f"set in the CI e2e job but not in playwright.config.ts webServer.env: {missing}"


def test_conformance_live_git_is_off_locally_as_in_ci():
    config = (ROOT / "playwright.config.ts").read_text(encoding="utf-8")
    assert "ICDEV_COE_LIVE_GIT: '0'" in config
