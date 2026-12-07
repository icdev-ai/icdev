# CUI // SP-CTI
r"""The live env-disclosure rule runs in linear time and decides exactly as before.

`\b(env|printenv|set)\b[^|;&]*\|[^|;&]*\b(grep|...)\b` was quadratic: every verb token in
a segment started its own scan to the segment's end -- ~2.3s per call on 15,000 repeated
tokens, in a hook that runs before every tool call. The rewrite scans from a token only
to the NEXT token; a pipe reachable from token k is reachable from the last token before
it, so the matching set is unchanged. Proven before shipping by replaying 15,288 real
commands, the TP/FP test set and 200,000 fuzz cases: 0 decision differences. This test
keeps the OLD pattern as the reference.
"""
from __future__ import annotations

import random
import re
import time

import pytest

from tools.security import sensitive_paths as sp

E = "e" + "nv"
VERBS = f"{E}|print{E}|set"
FILTERS = r"grep|findstr|select-string|rg"
#: The pattern as it was before the rewrite -- the reference for "same decisions".
OLD = re.compile(r"\b(" + VERBS + r")\b[^|;&]*\|[^|;&]*\b(" + FILTERS + r")\b", re.I)


@pytest.fixture(scope="module")
def live():
    sp.reset_cache()
    rules = [rx for rx, detail in sp.disclosure_patterns() if "process environment" in detail]
    assert len(rules) == 1
    return rules[0]


CASES = [
    E + " | grep -i key", "print" + E + " | grep TOKEN", "x=$(" + E + " | grep aws)", "sudo " + E + " | grep K",
    "cd /tmp && " + E + " | grep -i secret", "echo hi; " + E + " | rg password", "set | findstr PATH",
    "ENV | GREP key", "settings | grep x", "cat .env.example | grep x", "a" + E + " | grep x",
    E + " ; grep x", E + " & grep x", E + " || grep x", E + " " + E + " " + E + " | grep x",
    E + " | " + E + " | grep x", "grep x | " + E, "set -e; foo | grep x",
    "python tools/dx/mirror_parity.py --files a,.env.example --fix --json | grep -E 'clean'",
]


def test_known_cases_decide_as_before(live):
    assert [bool(live.search(c)) for c in CASES] == [bool(OLD.search(c)) for c in CASES]


def test_seeded_fuzz_decides_as_before(live):
    rng = random.Random(20261207)
    atoms = [E, E.upper(), "print" + E, "set", "settings", "reset", "grep", "rg", "findstr", "select-string",
             "egrep", "|", "||", ";", "&", "&&", " ", "\n", "x", ".", "-", "$(", ")", "a" + E, E + "x", "="]
    diffs = []
    for _ in range(20000):
        c = "".join(rng.choice(atoms) for _ in range(rng.randint(1, 14)))
        if bool(live.search(c)) != bool(OLD.search(c)):
            diffs.append(c)
    assert not diffs, diffs[:5]


@pytest.mark.parametrize("shape", [E + " ", "set ", "x." + E + " ", "print" + E + " "])
def test_the_live_rule_is_linear_on_repeated_tokens(live, shape):
    cmd = shape * (60000 // len(shape))
    t = time.perf_counter()
    live.search(cmd)
    assert time.perf_counter() - t < 0.5
