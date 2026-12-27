#!/usr/bin/env python3
# CUI // SP-CTI
"""LLM calls that go around the router, and so around the egress proxy (rpx-egr-05).

Every LLM call ICDEV makes, to SaaS and internal providers alike, must leave through
the egress proxy. ``LLMRouter`` does that: it pins each provider's client to the
proxy and refuses when egress requires one (docs/ops/reverse-proxy.md). A module
that builds its OWN SDK client (``openai.OpenAI(...)``, ``anthropic.Anthropic(...)``,
a ``bedrock-runtime`` boto3 client) or POSTs to Ollama/vLLM by hand gets none of
that -- and in fail-closed mode a fallback like that is precisely the direct path
the proxy exists to forbid.

A site is one such call, keyed ``<file>::<kind>#<n>`` (n counts that kind within
the file). It is NOT a site when the same statement is pinned through one of the
``direct_llm_*`` helpers in tools/llm/proxy_resolver.py (client kwargs, request
kwargs, urlopen), which route it through the proxy and refuse when one is required
but absent -- or when the statement says ``# not-llm-egress: <reason>`` (a call to
ICDEV's own routes that happens to share an Ollama path). A URL assigned to a
variable is pinned when that variable reaches a pinned call later in the same
function, directly or through one assignment (``req = Request(url)``) -- rpx-egr-07.

``args/llm_bypass_census.txt`` enumerates the sites that existed at adoption. It may
only SHRINK (tools/ci/census_growth.py): convert a site to the router or pin it,
then ``--write`` to drop its line. ``--check`` fails on a site the census does not
name.

    python tools/ci/llm_bypass_census.py --check
    python tools/ci/llm_bypass_census.py --write     # after converting a site
    python tools/ci/llm_bypass_census.py --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# kax-conflict-05: run by path, sys.path[0] is this file's own directory -- bootstrap the import root first.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from icdev.core.paths import repo_root  # noqa: E402

ROOT = repo_root(__file__)
CENSUS = "args/llm_bypass_census.txt"
SCAN = "tools"
#: Directories whose job IS to make the call: the router layer, and the governed
#: OpenAI-compatible endpoint that sits in front of it.
EXCLUDED_PREFIXES = ("tools/llm/", "tools/saas/openai_compat", "tools/ci/llm_bypass_census.py")
PINNED = ("direct_llm_client_kwargs", "direct_llm_request_kwargs", "direct_llm_urlopen", "direct_llm_proxy",
          "direct_llm_boto_kwargs")
#: An explicit, reasoned exemption: the URL is one of ICDEV's own routes, not an LLM.
NOT_LLM = re.compile(r"#[ \t]*not-llm-egress:[ \t]*\S")

KINDS = (
    ("anthropic_client", re.compile(r"\banthropic\.Anthropic\(")),
    ("openai_client", re.compile(r"\b(?:openai\.)?OpenAI\(\s*(?:api_key|base_url|\*\*|\))")),
    ("azure_openai_client", re.compile(r"\bAzureOpenAI\(")),
    ("bedrock_client", re.compile(r"boto3\.client\(\s*['\"]bedrock-runtime")),
    # the exact Ollama path, closed by the quote: ICDEV's own routes (/api/chat/<id>,
    # /api/generate/section) continue with "/" and are not LLM egress
    ("ollama_http", re.compile(r"/api/(?:generate|chat|embed|embeddings)['\"]")),
    ("openai_http", re.compile(r"/v1/(?:chat/completions|completions|embeddings)['\"]")),
    # the probes that find or list an LLM's models go to the same host (rpx-egr-09)
    ("ollama_probe", re.compile(r"/api/(?:tags|ps|version|show)['\"]")),
    ("openai_probe", re.compile(r"/v1/models['\"]")),
)
_ROUTE = re.compile(r"^\s*@[\w.]*route\(|\.add_url_rule\(|\burl_prefix\s*=")


def _call_text(lines: list, i: int, start: int) -> str:
    """The text of the call opened at ``lines[i][start:]``, to its closing parenthesis.

    Exactly the call's own arguments: a fixed look-ahead window would let the NEXT
    statement's ``direct_llm_client_kwargs()`` mark an unpinned call as pinned.
    """
    text, depth, opened = "", 0, False
    for j in range(i, min(i + 20, len(lines))):
        chunk = lines[j][start:] if j == i else lines[j]
        for k, ch in enumerate(chunk):
            if ch == "(":
                depth, opened = depth + 1, True
            elif ch == ")":
                depth -= 1
                if opened and depth == 0:
                    return text + chunk[:k + 1]
        text += chunk + "\n"
    return text


def _enclosing_call_start(line: str, pos: int) -> int:
    """Where the call containing ``pos`` starts -- its callee's name, so a pinned helper
    called WITH the URL (``direct_llm_urlopen(url, 3)``) is seen -- else 0."""
    depth = 0
    for k in range(pos - 1, -1, -1):
        if line[k] == ")":
            depth += 1
        elif line[k] == "(":
            if depth == 0:
                j = k
                while j > 0 and (line[j - 1].isalnum() or line[j - 1] in "_."):
                    j -= 1
                return j
            depth -= 1
    return 0


_ASSIGN = re.compile(r"^\s*(\w+)\s*=(?!=)")


def _statement_start(lines: list, j: int) -> int:
    """The line opening the statement that contains ``lines[j]`` (the first unclosed '(' above)."""
    depth = 0
    for k in range(j, max(-1, j - 20), -1):
        depth += lines[k].count(")") - lines[k].count("(")
        if depth < 0:
            return k
    return j


def _reaches_pin(lines: list, i: int, name: str) -> bool:
    """Does the URL assigned to ``name`` on line ``i`` reach a pinned call in the same function?

    Followed exactly, not by a line window: a later statement must USE ``name`` (or the
    one variable built from it, e.g. ``req = Request(url, ...)``), and that statement
    must itself be a pinned call. Leaving the function ends the search.
    """
    indent = len(lines[i]) - len(lines[i].lstrip())
    names = {name}
    for j in range(i + 1, min(i + 120, len(lines))):
        stripped = lines[j].strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith(("def ", "async def ", "class ")) and \
                len(lines[j]) - len(lines[j].lstrip()) < indent:
            return False
        # a use of the variable, not a string that spells it ("url": ... is a dict key)
        if not any(re.search(rf"(?<![\w\"']){re.escape(n)}(?![\w\"'])", lines[j]) for n in names):
            continue
        k = _statement_start(lines, j)
        if any(pin in _call_text(lines, k, 0) for pin in PINNED):
            return True
        built = _ASSIGN.match(lines[k])
        if built and len(names) < 2 and built.group(1) not in names:
            names.add(built.group(1))
    return False


#: ``boto3.client(`` with the service name on the NEXT line -- the one-line pattern missed it.
_BOTO_OPEN = re.compile(r"\bboto3\.client\(\s*$")
_BEDROCK_NEXT = re.compile(r"^\s*['\"]bedrock-runtime['\"]")


def _in_triple_quotes(lines: list) -> list:
    """Per line: does it START inside a triple-quoted string (a docstring, or a template
    of code ICDEV generates for someone else to run -- text, not a call ICDEV makes)?"""
    out, open_q = [], None
    for line in lines:
        out.append(open_q is not None)
        k = 0
        while True:
            hits = [(line.find(q, k), q) for q in ('"""', "'''") if (open_q in (None, q))]
            hits = [(at, q) for at, q in hits if at >= 0]
            if not hits:
                break
            at, q = min(hits)
            open_q = None if open_q == q else q
            k = at + 3
    return out


def scan_file(rel: str, text: str) -> list:
    lines = text.splitlines()
    quoted = _in_triple_quotes(lines)
    counts: dict = {}
    sites = []
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith("#") or _ROUTE.search(line) or quoted[i]:
            continue
        if _BOTO_OPEN.search(line) and i + 1 < len(lines) and _BEDROCK_NEXT.match(lines[i + 1]):
            if not any(pin in _call_text(lines, i, _BOTO_OPEN.search(line).start()) for pin in PINNED):
                counts["bedrock_client"] = counts.get("bedrock_client", 0) + 1
                sites.append(f"{rel}::bedrock_client#{counts['bedrock_client']}")
            continue
        for kind, pattern in KINDS:
            m = pattern.search(line)
            if not m:
                continue
            # a client constructor: its own (...); a URL literal: the call it is an argument of
            start = m.start() if kind.endswith("_client") else _enclosing_call_start(line, m.start())
            first = i
            if start == 0 and not kind.endswith("_client"):
                # the URL on its own line inside a multi-line call: the statement opens above
                first = _statement_start(lines, i)
            call = _call_text(lines, first, start if first == i else 0)
            if any(pin in call for pin in PINNED) or NOT_LLM.search(call):
                continue
            assigned = _ASSIGN.match(lines[first])  # url = "...", or req = Request("...")
            if assigned and _reaches_pin(lines, first, assigned.group(1)):
                continue
            counts[kind] = counts.get(kind, 0) + 1
            sites.append(f"{rel}::{kind}#{counts[kind]}")
    return sites


def scan(root: Path = ROOT) -> list:
    out = []
    for path in sorted((root / SCAN).rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel.startswith(EXCLUDED_PREFIXES) or "/tests/" in rel or path.name.startswith("test_"):
            continue
        try:
            out.extend(scan_file(rel, path.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return out


def registered(root: Path = ROOT) -> set:
    path = root / CENSUS
    if not path.exists():
        return set()
    return {ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")}


HEADER = """\
# CUI // SP-CTI
# LLM calls that bypass LLMRouter -- and so the egress proxy (rpx-egr-05).
#
# Enumerated at adoption (2026-12-25). This file may only SHRINK
# (tools/ci/census_growth.py): route the call through LLMRouter, or pin a client
# with tools.llm.proxy_resolver.direct_llm_client_kwargs(), then run
# `python tools/ci/llm_bypass_census.py --write` to drop its line. Never add one
# to get a commit through -- a new line is a new direct path around the proxy.
#
# One site per line: <file>::<kind>#<n>
"""


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="exit 1 on a site the census does not name")
    mode.add_argument("--write", action="store_true", help="rewrite the census to the sites that exist now")
    mode.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    sites = scan()
    known = registered()
    new = sorted(set(sites) - known)
    stale = sorted(known - set(sites))
    if args.json:
        print(json.dumps({"sites": len(sites), "registered": len(known), "new": new, "stale": stale}, indent=2))
        return 0
    if args.write:
        (ROOT / CENSUS).write_text(HEADER + "".join(f"{s}\n" for s in sites), encoding="utf-8")
        print(f"LLM bypass census: wrote {len(sites)} site(s) to {CENSUS}")
        return 0
    print(f"LLM bypass census: {len(sites)} site(s), {len(known)} registered, {len(new)} new, {len(stale)} stale")
    for name in new:
        print(f"  NEW   {name}")
    for name in stale:
        print(f"  stale {name}  (converted? run --write to drop it)")
    if new:
        print("A new direct LLM client bypasses the egress proxy. Use LLMRouter, or pin it with "
              "tools.llm.proxy_resolver.direct_llm_client_kwargs().")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
