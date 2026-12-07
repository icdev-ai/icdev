# CUI // SP-CTI
"""Item 5: a per-check kill switch (ICDEV_<CHECK>_GUARD=0) is honoured only with a
reason and an unexpired expiry. Hook tests that exercise a kill switch keep meaning
"the switch stands its check down" by running with a justification present. It
disables nothing on its own -- a check is off only when its own switch is "0" -- and
tests/test_guard_override_governance.py covers the refusals (no reason, no expiry,
expired) with this justification absent.
"""
from datetime import date, timedelta

import pytest


@pytest.fixture(autouse=True)
def _justified_guard_override(monkeypatch):
    monkeypatch.setenv("ICDEV_GUARD_OVERRIDE_REASON", "test: exercising a kill switch")
    monkeypatch.setenv("ICDEV_GUARD_OVERRIDE_EXPIRES", (date.today() + timedelta(days=7)).isoformat())
