# CUI // SP-CTI
"""svc-fu-26: nine tables that never existed on PostgreSQL are retired with the only code that used them.

Measured read-only on the live PostgreSQL database 2026-12-27: none of the nine exists there,
while schema_migrations stamps the versions that would have created them (085, 139, 184, 216,
286). Their only code -- tools/notifications/escalation.py and tools/api/webhook_engine.py --
was imported by nothing. A fresh SQLite build still runs the legacy migrations, so migration
20261227220034_retire_never_created_tables drops them there and the two backends converge.
"""
from __future__ import annotations

import importlib
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

RETIRED_TABLES = (
    "aadc_design_versions",
    "cwk_coworkers",
    "cwk_sessions",
    "disa_threat_signatures",
    "fisma_ir_incidents",
    "ir_notifications",
    "ir_tabletop_exercises",
    "notification_escalations",
    "webhook_deliveries",
)

RETIRED_MODULES = (
    "tools.notifications.escalation",
    "icdev.tools.notifications.escalation",
    "tools.api.webhook_engine",
    "icdev.tools.api.webhook_engine",
)

# Paths under tools/ (and the icdev/tools/ mirror) that may still NAME a retired table, each
# with the reason it is right to.
_ALLOWED = (
    # migration history: the legacy files that created the tables, the svc-fu-23 migration
    # whose comment explains why two of them were NOT restored, and the DROP itself.
    "db/migrations/",
    # generated ownership manifest: records every table any DDL in the tree names, dropped ones
    # included (tools/db/schema_ownership.py --regenerate).
    "db/schema/tables.yaml",
    # a seeded kanban card's description text; it creates nothing.
    "kanban/seed_aadc_enhancement.py",
)


def test_no_retired_table_survives_a_fresh_sqlite_build(tmp_path):
    db = tmp_path / "fresh.db"
    env = {k: v for k, v in os.environ.items() if k != "ICDEV_DATABASE_URL"}
    env["ICDEV_STORAGE_BACKEND"] = "sqlite"
    for argv in (["tools/db/init_icdev_db.py", "--db-path", str(db)],
                 ["tools/db/migrate.py", "--db-path", str(db), "--up", "--converge", "--json"]):
        subprocess.run([sys.executable, *argv], cwd=REPO_ROOT, env=env, capture_output=True,
                       text=True, timeout=600)
    conn = sqlite3.connect(str(db))
    try:
        present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        conn.close()
    assert "schema_migrations" in present, "the fresh build did not run"
    assert not present & set(RETIRED_TABLES), sorted(present & set(RETIRED_TABLES))


@pytest.mark.parametrize("module", RETIRED_MODULES)
def test_retired_module_is_not_importable(module):
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(module)


def test_nothing_in_tools_names_a_retired_table():
    pattern = re.compile(r"\b(" + "|".join(RETIRED_TABLES) + r")\b")
    offenders = []
    for root in (REPO_ROOT / "tools", REPO_ROOT / "icdev" / "tools"):
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in {".py", ".sql", ".yaml", ".yml", ".json", ".md", ".html"}:
                continue
            rel = path.relative_to(root).as_posix()
            if any(rel.startswith(a) or rel == a for a in _ALLOWED):
                continue
            if pattern.search(path.read_text(encoding="utf-8", errors="ignore")):
                offenders.append(path.relative_to(REPO_ROOT).as_posix())
    assert not offenders, offenders


def test_gdpr_eraser_skip_list_no_longer_names_a_retired_table():
    import tools.compliance.gdpr_eraser as gdpr_eraser

    assert not gdpr_eraser._SKIP_TABLES & set(RETIRED_TABLES)


def test_append_only_hook_no_longer_lists_a_retired_table():
    # svc-fu-29: deferred from svc-fu-26 while 14 stale PRs shared the hook's bootstrap copy.
    for rel in (".claude/hooks/pre_tool_use.py", "icdev/data/claude_bootstrap/claude/hooks/pre_tool_use.py"):
        assert '"cwk_sessions"' not in (REPO_ROOT / rel).read_text(encoding="utf-8"), rel


def test_integrity_allowlist_no_longer_names_a_retired_module():
    # svc-fu-29: tools/api/webhook_engine.py was deleted by svc-fu-26; its allowlist lines went with it here.
    for rel in ("args/integrity_config.yaml", "icdev/data/args/integrity_config.yaml"):
        assert "webhook_engine.py" not in (REPO_ROOT / rel).read_text(encoding="utf-8"), rel
