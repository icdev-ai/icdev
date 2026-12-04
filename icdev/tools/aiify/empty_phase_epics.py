"""Survey board epics seeded for an AI-ify roadmap phase with zero opportunities.

send-to-kanban and prd-dry-run no longer create an epic for an empty phase
(tools/aiify/blueprint.py, pinned by tests/test_aiify_empty_phase_epic.py).
Epics seeded BEFORE that fix are still on the board: their description is
``{"opportunity_count": 0, ...}``, so a session dispatched on one has nothing
to build, makes no commits, and the task is parked for a human
(aiify-rm-0646f-p3-epic). This lists those leftovers so a human can retire
them. It is read-only: it never moves, edits or deletes a task.

    python -m tools.aiify.empty_phase_epics --survey [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any, Iterable, Mapping

#: The id send-to-kanban gives a phase epic: aiify-<roadmap short id>-p<N>-epic.
EPIC_ID_RE = re.compile(r"^aiify-rm-[^\s]+-p\d+-epic$")

#: A task in one of these states will never be dispatched again.
TERMINAL_STATUSES = frozenset({"done", "failed", "decomposed", "cancelled", "superseded"})


def _opportunity_count(description: Any) -> Any:
    if isinstance(description, Mapping):
        data = description
    else:
        try:
            data = json.loads(description)
        except (TypeError, ValueError):
            return None
    if not isinstance(data, Mapping):
        return None
    return data.get("opportunity_count")


def find_empty_phase_epics(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """Ids of open AI-ify phase epics whose description says 0 opportunities.

    ``rows`` are kanban_tasks rows as dicts with ``id``, ``status`` and
    ``description``. A description that is not JSON, or that has no
    ``opportunity_count``, is NOT reported: absence is not zero.
    """
    found: list[str] = []
    for row in rows:
        task_id = str(row.get("id") or "")
        if not EPIC_ID_RE.match(task_id):
            continue
        if str(row.get("status") or "").lower() in TERMINAL_STATUSES:
            continue
        count = _opportunity_count(row.get("description"))
        if isinstance(count, bool) or count != 0:
            continue
        found.append(task_id)
    return sorted(found)


def _read_rows() -> list[dict[str, Any]]:
    from icdev.tools.db.storage import get_connection

    conn = get_connection()
    try:
        cur = conn.cursor()
        # LIKE narrows the scan; the exact id shape is checked in Python.
        # %s is PG-native; storage translates it to ? on the SQLite fallback.
        cur.execute(
            "SELECT id, status, description FROM kanban_tasks WHERE id LIKE %s",
            ("aiify-rm-%-epic",),
        )
        return [{"id": r[0], "status": r[1], "description": r[2]} for r in cur.fetchall()]
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - closing is best-effort on a read
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.aiify.empty_phase_epics",
        description="List open AI-ify phase epics seeded with opportunity_count 0 (read-only).",
    )
    parser.add_argument("--survey", action="store_true", help="read the board and list the epics")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args(argv)
    if not args.survey:
        parser.print_help()
        return 2

    ids = find_empty_phase_epics(_read_rows())
    if args.json:
        print(json.dumps({"count": len(ids), "epics": ids}, indent=2))
    else:
        if not ids:
            print("No open AI-ify phase epic has opportunity_count 0.")
        for task_id in ids:
            print(task_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
