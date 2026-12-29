# Phase 2 — aiify-rm-ec2cf-p2-epic (determination)

**Roadmap:** `rm-ec2cf3ed17` (scan_id 7) — "Phase 2 — Core Modernization"
**Payload:** `{"opportunity_count": 0, "total_effort_days": 0}`

## Determination: empty phase epic, nothing to coordinate

This card is an **epic for a phase with zero opportunities**. It has no child
opportunities, no effort and no target module, so there is no code to change.
It was seeded before the two fixes below. After them, send-to-kanban no longer
creates an epic like this:

- `453a06802` (aiify-rm-adfa7-p1-epic) — `send-to-kanban` skips a phase whose
  `opportunity_count` is 0, so new roadmaps no longer seed this card shape.
- `9454cb03d` (aiify-rm-0646f-p2-epic) — `/api/prd-dry-run` no longer previews
  an epic for such a phase, so the preview matches what the seeder does.

## Verification at HEAD (`d5d5a70aa`)

- `453a06802` and `9454cb03d` are both ancestors of HEAD. ✓
- `python -m pytest tests/test_aiify_empty_phase_epic.py -q` → 3 passed. ✓

No code change is needed. Cards seeded before `453a06802` (like this one) are
leftover board rows, not a defect in the code. Retire them rather than
dispatching them. Each dispatch produces a session with nothing to commit,
which then fails verification as `no_commits`.
