# CUI // SP-CTI
"""Migration 20261227000641 -- CHECK values a stamped legacy migration never applied (svc-fu-11).

Legacy migrations up to 341 are STAMPED applied by bootstrap_pg.py and never run. Two of them
widened a CHECK that the PG snapshot still carries in its old form, so on every PostgreSQL
database built from the snapshot -- the reference database included, measured 2026-12-26 --
the code writes a value the constraint refuses:

* proposal_review_findings.finding_type lacks 'invalid_citation' (migration 248, ground-prop-02).
  tools/govcon/run_writeguard_on_drafts.py inserts exactly that for a draft citing solicitation
  structure that does not exist, so the citation guard's finding was refused.
* user_integrations.service lacks 'msgraph' (migration 223, cnr-me-03). tools/second_brain
  persists Microsoft Graph tokens under it, so connecting Microsoft Graph was refused.

Each CHECK is rebuilt from the list the code uses: the service list IS
tools.second_brain.constants.INTEGRATION_SERVICES; the finding types are the list
tools/db/init_icdev_db.py and migration 248 both declare. Idempotent: a CHECK already carrying
every value is left alone. PostgreSQL only -- SQLite takes both from its CREATE TABLE.
"""
from __future__ import annotations

FINDING_TYPES = (
    "compliance_gap", "content_weakness", "competitive_risk",
    "formatting", "pricing_concern", "technical_error",
    "missing_content", "invalid_citation", "other",
)


def _rebuild_check(conn, table: str, name: str, column: str, values) -> str:
    row = conn.execute(
        "SELECT pg_get_constraintdef(c.oid) AS def FROM pg_constraint c "
        "JOIN pg_class t ON c.conrelid = t.oid WHERE t.relname = %s AND c.conname = %s",
        (table, name),
    ).fetchone()
    if row is None and not conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = %s",
        (table,),
    ).fetchone():
        return f"{table}: absent"
    current = (dict(row).get("def") or "") if row else ""
    if current and all(f"'{v}'" in current for v in values):
        return f"{table}.{column}: already current"
    conn.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
    listed = ", ".join(f"'{v}'::text" for v in values)
    conn.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({column} = ANY (ARRAY[{listed}]))")
    return f"{table}.{column}: rebuilt"


def up(conn) -> dict:
    from tools.db.storage import is_pg
    from tools.second_brain.constants import INTEGRATION_SERVICES

    if not is_pg(conn):
        return {"status": "skipped", "reason": "SQLite takes both CHECKs from its CREATE TABLE"}
    actions = [
        _rebuild_check(conn, "proposal_review_findings", "proposal_review_findings_finding_type_check",
                       "finding_type", FINDING_TYPES),
        _rebuild_check(conn, "user_integrations", "user_integrations_service_check",
                       "service", tuple(INTEGRATION_SERVICES)),
    ]
    conn.commit()
    print(f"[20261227000641_restore_stamped_check_values] {'; '.join(actions)}")
    return {"status": "applied", "actions": actions}
