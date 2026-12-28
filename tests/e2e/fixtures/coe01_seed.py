# CUI // SP-CTI
"""Seed what the engineering standards e2e needs (icx-coe-01).

* Two FRESH, card-named test people (synthetic), each with its own dashboard API key so the
  spec signs each into its own browser context: ``coe01-author`` and ``coe01-steward``, both
  role reviewer, which holds the review, adopt and deprecate steps. The author holds the role on
  purpose: what stops the author signing their own standard on the page is separation of duties
  (``separate_from: builders``), not a missing role. Their emails carry the run id, so every run has new people and a re-run
  never reuses one.
* The register's declared seeds, recorded by the labelled bootstrap identity
  (``standards.seed``, idempotent), so the page has standards on it.

Everything goes through the product's own functions (``auth.create_user``,
``auth.create_api_key_for_user``, ``standards.seed``), never a hand-written INSERT. The server
must be on a throwaway database (globalSetup asserts it). Prints one JSON line: the run id,
each person's id and raw key (a throwaway key on a throwaway database; the spec only uses it
to sign in), and what was seeded.

``--cleanup <run> --by <id>``: the spec's clean-up. The steward deprecates the run's standard
(``ENG-COE01-E2E-<RUN>``, a declared step) if a journey that failed after adopting it left it in
force; each one applies to every service, so a leftover puts the golden paths behind for every later
spec (qa-fail-16b64ab814fb6413).
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def person(name: str, role: str, run: str) -> dict:
    from tools.dashboard.auth import create_api_key_for_user, create_user

    user = create_user(f"{name}+{run}@e2e.icdev.invalid", name, role=role,
                       created_by="icx-coe-01-e2e-seed")
    key = create_api_key_for_user(user["id"], label=f"icx-coe-01 e2e {run}",
                                  created_by="icx-coe-01-e2e-seed")
    return {"id": user["id"], "name": name, "role": role, "key": key["raw_key"]}


def cleanup(run: str, steward: str) -> int:
    from tools.idp import standards

    sid = f"ENG-COE01-E2E-{run.upper()}"
    out = {"deprecated": None}
    try:
        v = standards.standard_view(sid)
        if v.get("in_force"):
            standards.deprecate(sid, v["in_force"], reason="Synthetic (icx-coe-01 e2e): clean-up.",
                                read_digest=v["entry_digest"], actor={"id": steward, "role": "reviewer"})
            out["deprecated"] = sid
    except standards.StandardRefused:
        pass
    print(json.dumps(out))
    return 0


def main() -> int:
    from tools.idp import standards

    a = sys.argv[1:]
    if len(a) == 4 and a[0] == "--cleanup" and a[2] == "--by":
        return cleanup(a[1], a[3])
    run = uuid.uuid4().hex[:8]
    out = {
        "run": run,
        "author": person("coe01-author", "reviewer", run),
        "steward": person("coe01-steward", "reviewer", run),
        "seeded": standards.seed(),
    }
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
