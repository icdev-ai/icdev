# CUI // SP-CTI
"""Terminate stale ``idle in transaction`` PostgreSQL backends (svc-core-02).

A previous unclean shutdown can leave backends holding a transaction open, and
with it an ACCESS SHARE lock -- the ``kanban_tasks`` lock storm. This ran as a
heredoc inside ``.claude/commands/start.md``, so a host with no Claude Code had
no way to run it. It is the same conservative rule, now a command:

  * only ``idle in transaction`` / ``idle in transaction (aborted)`` backends,
  * whose transaction started more than ``--min-age`` seconds ago (default 30),
  * in ICDEV's database (when it is named), never this session's own backend.

Active queries and other sessions' fresh transactions are never touched.

    python -m tools.ops.pg_stale_cleanup [--dry-run] [--min-age 30] [--json]

On SQLite, or when PostgreSQL cannot be reached, it reports ``skipped`` and
exits 0: there is nothing to clean, and a start must not fail on it.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, Optional

QUERY = ("SELECT pid FROM pg_stat_activity WHERE pid <> pg_backend_pid() "
         "AND state IN ('idle in transaction', 'idle in transaction (aborted)') "
         "AND (xact_start IS NULL OR xact_start < now() - make_interval(secs => %s))")


def _connect():
    """(connection, dbname or None) from ICDEV_DATABASE_URL or ICDEV_PG_*."""
    import psycopg2

    url = os.environ.get("ICDEV_DATABASE_URL", "").strip()
    if url:
        return psycopg2.connect(url, connect_timeout=5), None
    host = os.environ.get("ICDEV_PG_HOST", "127.0.0.1")
    dbname = os.environ.get("ICDEV_PG_DB", "icdev")
    conn = psycopg2.connect(
        host="127.0.0.1" if host == "localhost" else host,  # avoid the IPv6 connect penalty
        port=int(os.environ.get("ICDEV_PG_PORT", "5432")),
        dbname=dbname,
        user=os.environ.get("ICDEV_PG_USER", "icdev"),
        password=os.environ.get("ICDEV_PG_PASSWORD", ""),
        connect_timeout=5,
    )
    return conn, dbname


def cleanup(dry_run: bool = False, min_age: float = 30.0, connect=_connect) -> Dict[str, Any]:
    backend = os.environ.get("ICDEV_STORAGE_BACKEND", "").strip().lower()
    if backend == "sqlite":
        return {"status": "skipped", "reason": "storage backend is sqlite", "terminated": []}
    try:
        conn, dbname = connect()
    except Exception as exc:  # noqa: BLE001 -- unreachable PG is not a failed start
        return {"status": "skipped", "reason": f"postgresql unreachable: {exc}", "terminated": []}
    try:
        conn.autocommit = True
        cur = conn.cursor()
        if dbname:
            cur.execute(QUERY + " AND datname = %s", (min_age, dbname))
        else:
            cur.execute(QUERY, (min_age,))
        pids = [row[0] for row in cur.fetchall()]
        terminated, failed = [], []
        for pid in pids:
            if dry_run:
                continue
            try:
                cur.execute("SELECT pg_terminate_backend(%s)", (pid,))
                terminated.append(pid)
            except Exception:  # noqa: BLE001 -- the backend may have ended on its own
                failed.append(pid)
        return {"status": "dry_run" if dry_run else "ok", "database": dbname, "stale": pids,
                "terminated": terminated, "failed": failed}
    finally:
        conn.close()


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="list the stale backends; terminate nothing")
    ap.add_argument("--min-age", type=float, default=30.0, help="seconds a transaction must be open (default 30)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = cleanup(args.dry_run, args.min_age)
    if args.json:
        print(json.dumps(result, indent=2))
    elif result["status"] == "skipped":
        print(f"PG cleanup skipped ({result['reason']})")
    elif result["status"] == "dry_run":
        print(f"PG cleanup (dry run): {len(result['stale'])} stale idle-in-transaction backend(s): {result['stale']}")
    else:
        print(f"PG cleanup: terminated {len(result['terminated'])} stale idle-in-transaction backend(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
