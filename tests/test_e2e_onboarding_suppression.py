# CUI // SP-CTI
"""The onboarding wizard is stubbed shut in EVERY browser context an E2E spec uses.

qa-fail-onb-backdrop-1796084426: 20 tests across 15 specs timed out on
``<div id="onb-backdrop"> intercepts pointer events``. A spec acting as a second
or fresh user opens ``browser.newContext({extraHTTPHeaders: {Authorization: ...}})``;
that user has no ``user_preferences`` row, so ``get_onboarding_state`` answers
``completed: false`` and the wizard's full-viewport backdrop opens on load.

The fix lives in ONE place every spec passes through -- ``fixtures/observed_calls.ts``
(``fixtures/auth.ts`` extends it) -- which already wraps ``browser.newContext``.
These checks pin that wiring statically, because the E2E job is the only place it
would otherwise be exercised and a regression there reads as 20 unrelated timeouts.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "e2e" / "fixtures"
OBSERVED = FIXTURES / "observed_calls.ts"
ONBOARDING = FIXTURES / "onboarding.ts"


def _src(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _new_context_wrapper(src: str) -> str:
    m = re.search(r"browser\.newContext\s*=\s*async[\s\S]*?\n\s*};", src)
    assert m, "observed_calls.ts no longer wraps browser.newContext"
    return m.group(0)


def test_context_level_suppressor_exists_and_stubs_only_get():
    src = _src(ONBOARDING)
    assert re.search(r"export async function suppressOnboardingInContext\(\s*ctx: BrowserContext", src)
    assert "ctx.route(ONBOARDING_STATE_ROUTE" in src
    body = src[src.index("async function answerOnboardingCompleted"):]
    body = body[: body.index("\n}\n")]
    # A PATCH must still reach the real server, or a broken write path hides.
    assert "method() !== 'GET'" in body and "route.continue()" in body
    assert "completed: true" in body


def test_default_context_is_suppressed():
    src = _src(OBSERVED)
    assert "from './onboarding'" in src
    fixture = src[src.index("observeCalls: ["):]
    head = fixture[: fixture.index("browser.newContext =")]
    assert "suppressOnboardingInContext(context)" in head


def test_every_new_context_is_suppressed():
    wrapper = _new_context_wrapper(_src(OBSERVED))
    assert "suppressOnboardingInContext(c)" in wrapper


def test_opt_out_is_an_explicit_option_defaulting_to_suppress():
    src = _src(OBSERVED)
    assert re.search(r"onboardingWizard:\s*\[\s*'suppress',\s*\{\s*option:\s*true\s*\}\s*\]", src)


def test_failing_specs_route_through_the_suppressing_fixture():
    """Each spec from the QA run imports ``test`` from a fixture that extends observed_calls."""
    specs = [
        "ace_event_dispatch", "chat_right_panels", "chat_use_case_flows", "coe_exemptions_adrs",
        "coe_golden_paths", "coe_journey", "coe_standards", "dic_workspace_decisions",
        "dic_workspace_two_reviewers", "feature_conformance_writes", "kanban_pipeline",
        "migration_network_config_map", "modernisation_writes", "store_publisher", "vuln_discovery",
    ]
    assert "from './observed_calls'" in _src(FIXTURES / "auth.ts")
    for name in specs:
        src = _src(ROOT / "tests" / "e2e" / f"{name}.spec.ts")
        assert re.search(r"import \{[^}]*\btest\b[^}]*\} from '\./fixtures/(observed_calls|auth)'", src), name
