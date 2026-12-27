# [TEMPLATE: CUI // SP-CTI]
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

"""Tests for tools.db.migration_runner.MigrationRunner."""

import json
import sqlite3

import pytest

from tools.db.migration_runner import MigrationRunner


@pytest.fixture
def runner(tmp_path):
    """Create a MigrationRunner with temp DB and migrations dir."""
    db = tmp_path / "test.db"
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    return MigrationRunner(db_path=db, migrations_dir=migrations_dir, engine="sqlite")


@pytest.fixture
def runner_with_db(runner):
    """Runner with an initialized database (empty, but file exists)."""
    conn = sqlite3.connect(str(runner.db_path))
    conn.execute("CREATE TABLE IF NOT EXISTS placeholder (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()
    return runner


def _create_sql_migration(migrations_dir: Path, version: str, name: str, up_sql: str, down_sql: str = "-- rollback"):
    """Helper to create a migration directory with up.sql, down.sql, and meta.json."""
    dir_name = f"{version}_{name}"
    mdir = migrations_dir / dir_name
    mdir.mkdir(parents=True, exist_ok=True)
    (mdir / "up.sql").write_text(up_sql, encoding="utf-8")
    (mdir / "down.sql").write_text(down_sql, encoding="utf-8")
    (mdir / "meta.json").write_text(
        json.dumps(
            {
                "description": name,
                "date": "2026-01-01",
                "author": "test",
                "reversible": True,
            }
        ),
        encoding="utf-8",
    )
    return mdir


def _create_py_migration(migrations_dir: Path, version: str, name: str, up_body: str):
    """Helper to create a migration directory with up.py."""
    dir_name = f"{version}_{name}"
    mdir = migrations_dir / dir_name
    mdir.mkdir(parents=True, exist_ok=True)
    (mdir / "up.py").write_text(
        f"# CUI // SP-CTI\ndef up(conn):\n{up_body}\n",
        encoding="utf-8",
    )
    (mdir / "meta.json").write_text(
        json.dumps(
            {
                "description": name,
                "date": "2026-01-01",
                "author": "test",
            }
        ),
        encoding="utf-8",
    )
    return mdir


class TestEnsureMigrationsTable:
    """Tests for migrations table creation."""

    def test_ensure_migrations_table_creates_table(self, runner):
        """ensure_migrations_table should create schema_migrations in a new DB."""
        runner.ensure_migrations_table()
        conn = sqlite3.connect(str(runner.db_path))
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone()
        conn.close()
        assert row is not None

    def test_has_migrations_table_false_for_new_db(self, runner):
        """has_migrations_table should return False when the DB does not exist."""
        assert runner.has_migrations_table() is False

    def test_has_migrations_table_true_after_ensure(self, runner):
        """has_migrations_table should return True after ensure_migrations_table."""
        runner.ensure_migrations_table()
        assert runner.has_migrations_table() is True


class TestDiscoverMigrations:
    """Tests for migration discovery."""

    def test_discover_migrations_finds_matching_dirs(self, runner):
        """discover_migrations should find NNN_description directories."""
        _create_sql_migration(runner.migrations_dir, "001", "baseline", "CREATE TABLE test1 (id INTEGER PRIMARY KEY);")
        _create_sql_migration(
            runner.migrations_dir, "002", "add_users", "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT);"
        )
        migrations = runner.discover_migrations()
        assert len(migrations) == 2
        assert migrations[0]["version"] == "001"
        assert migrations[0]["name"] == "baseline"
        assert migrations[1]["version"] == "002"
        assert migrations[1]["name"] == "add_users"

    def test_discover_migrations_ignores_non_matching_dirs(self, runner):
        """Directories not matching NNN_description pattern should be ignored."""
        _create_sql_migration(runner.migrations_dir, "001", "baseline", "CREATE TABLE t (id INTEGER PRIMARY KEY);")
        # Create non-matching dirs
        (runner.migrations_dir / "readme").mkdir()
        (runner.migrations_dir / "no_version_prefix").mkdir()
        (runner.migrations_dir / ".hidden").mkdir()

        migrations = runner.discover_migrations()
        assert len(migrations) == 1

    def test_discover_migrations_sorts_by_version(self, runner):
        """Migrations should be returned sorted by version number."""
        # Create out of order
        _create_sql_migration(runner.migrations_dir, "003", "third", "SELECT 1;")
        _create_sql_migration(runner.migrations_dir, "001", "first", "SELECT 1;")
        _create_sql_migration(runner.migrations_dir, "002", "second", "SELECT 1;")

        migrations = runner.discover_migrations()
        versions = [m["version"] for m in migrations]
        assert versions == ["001", "002", "003"]


class TestGetAppliedMigrations:
    """Tests for tracking applied migrations."""

    def test_get_applied_migrations_empty_on_new_db(self, runner):
        """Should return empty list when no migrations have been applied."""
        result = runner.get_applied_migrations()
        assert result == []


class TestApplyMigration:
    """Tests for applying migrations."""

    def test_apply_migration_records_in_schema_migrations(self, runner):
        """apply_migration should record the version in schema_migrations."""
        runner.ensure_migrations_table()
        _create_sql_migration(
            runner.migrations_dir, "001", "baseline", "CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT);"
        )
        migrations = runner.discover_migrations()
        result = runner.apply_migration(migrations[0])

        assert result["success"] is True
        assert result["version"] == "001"

        applied = runner.get_applied_migrations()
        assert len(applied) == 1
        assert applied[0]["version"] == "001"

    def test_apply_sql_migration_creates_table(self, runner):
        """An up.sql migration should execute and create the specified table."""
        runner.ensure_migrations_table()
        _create_sql_migration(
            runner.migrations_dir, "001", "create_items", "CREATE TABLE items (id INTEGER PRIMARY KEY, value TEXT);"
        )
        migrations = runner.discover_migrations()
        runner.apply_migration(migrations[0])

        conn = sqlite3.connect(str(runner.db_path))
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='items'").fetchone()
        conn.close()
        assert row is not None

    def test_apply_python_migration(self, runner):
        """An up.py migration should be loaded and its up() function called."""
        runner.ensure_migrations_table()
        _create_py_migration(
            runner.migrations_dir,
            "001",
            "py_migration",
            "    conn.execute('CREATE TABLE py_test (id INTEGER PRIMARY KEY, data TEXT)')\n    conn.commit()",
        )
        migrations = runner.discover_migrations()
        result = runner.apply_migration(migrations[0])
        assert result["success"] is True

        conn = sqlite3.connect(str(runner.db_path))
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='py_test'").fetchone()
        conn.close()
        assert row is not None


class TestRollbackMigration:
    """Tests for rollback."""

    def test_rollback_migration_marks_rolled_back_at(self, runner):
        """rollback_migration should set rolled_back_at on the schema_migrations row."""
        runner.ensure_migrations_table()
        _create_sql_migration(
            runner.migrations_dir,
            "001",
            "rollback_test",
            "CREATE TABLE rollback_t (id INTEGER PRIMARY KEY);",
            down_sql="DROP TABLE IF EXISTS rollback_t;",
        )
        migrations = runner.discover_migrations()
        runner.apply_migration(migrations[0])

        # Verify applied
        applied = runner.get_applied_migrations()
        assert len(applied) == 1

        # Rollback
        result = runner.rollback_migration(migrations[0])
        assert result["success"] is True

        # After rollback, get_applied_migrations should exclude rolled back
        applied_after = runner.get_applied_migrations()
        assert len(applied_after) == 0

        # But the row should still exist with rolled_back_at set
        conn = sqlite3.connect(str(runner.db_path))
        row = conn.execute("SELECT rolled_back_at FROM schema_migrations WHERE version = '001'").fetchone()
        conn.close()
        assert row is not None
        assert row[0] is not None  # rolled_back_at is set


class TestMigrateUp:
    """Tests for bulk migrate_up."""

    def test_migrate_up_applies_all_pending(self, runner):
        """migrate_up should apply all pending migrations."""
        _create_sql_migration(runner.migrations_dir, "001", "first", "CREATE TABLE t1 (id INTEGER PRIMARY KEY);")
        _create_sql_migration(runner.migrations_dir, "002", "second", "CREATE TABLE t2 (id INTEGER PRIMARY KEY);")

        results = runner.migrate_up()
        assert len(results) == 2
        assert all(r["success"] for r in results)

    def test_migrate_up_stops_on_failure(self, runner):
        """migrate_up should stop processing when a migration fails."""
        _create_sql_migration(runner.migrations_dir, "001", "good", "CREATE TABLE good_t (id INTEGER PRIMARY KEY);")
        _create_sql_migration(runner.migrations_dir, "002", "bad", "THIS IS NOT VALID SQL AT ALL!!!")
        _create_sql_migration(
            runner.migrations_dir, "003", "never_reached", "CREATE TABLE never_t (id INTEGER PRIMARY KEY);"
        )

        results = runner.migrate_up()
        assert len(results) == 2  # 001 succeeded, 002 failed, 003 never attempted
        assert results[0]["success"] is True
        assert results[1]["success"] is False


class TestValidateChecksums:
    """Tests for checksum validation."""

    def test_validate_checksums_detects_modified_files(self, runner):
        """validate_checksums should detect when a migration file has changed."""
        _create_sql_migration(runner.migrations_dir, "001", "original", "CREATE TABLE orig (id INTEGER PRIMARY KEY);")
        runner.migrate_up()

        # Modify the migration file after it was applied
        up_sql = runner.migrations_dir / "001_original" / "up.sql"
        up_sql.write_text("-- MODIFIED CONTENT\nSELECT 1;", encoding="utf-8")

        issues = runner.validate_checksums()
        assert len(issues) == 1
        assert issues[0]["issue"] == "checksum_mismatch"
        assert issues[0]["version"] == "001"


class TestMarkApplied:
    """Tests for marking a migration as applied without executing."""

    def test_mark_applied_records_version(self, runner):
        """mark_applied should record the version without running the SQL."""
        _create_sql_migration(
            runner.migrations_dir, "001", "baseline", "CREATE TABLE should_not_run (id INTEGER PRIMARY KEY);"
        )
        runner.mark_applied("001")

        applied = runner.get_applied_migrations()
        assert len(applied) == 1
        assert applied[0]["version"] == "001"

        # The table should NOT have been created (mark_applied doesn't execute)
        conn = sqlite3.connect(str(runner.db_path))
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='should_not_run'").fetchone()
        conn.close()
        assert row is None


class TestCreateMigration:
    """Tests for scaffolding new migrations."""

    def test_create_migration_scaffolds_directory(self, runner):
        """create_migration should create a directory with up.sql, down.sql, meta.json."""
        result_path = runner.create_migration("Add new feature")
        mdir = Path(result_path)

        assert mdir.exists()
        assert mdir.is_dir()
        assert (mdir / "up.sql").exists()
        assert (mdir / "down.sql").exists()
        assert (mdir / "meta.json").exists()

        # Verify meta.json content
        meta = json.loads((mdir / "meta.json").read_text(encoding="utf-8"))
        assert meta["description"] == "Add new feature"
        assert "date" in meta


class TestFilterSql:
    """Tests for SQL engine directive filtering."""

    def test_filter_sql_sqlite_only(self, runner):
        """@sqlite-only blocks should be included for sqlite engine."""
        sql = """-- @sqlite-only
CREATE TABLE sqlite_only_t (id INTEGER);
-- @all
CREATE TABLE common_t (id INTEGER);
"""
        filtered = runner._filter_sql(sql)
        assert "sqlite_only_t" in filtered
        assert "common_t" in filtered

    def test_filter_sql_pg_only_excluded_for_sqlite(self, runner):
        """@pg-only blocks should be excluded when engine is sqlite."""
        sql = """-- @pg-only
CREATE TABLE pg_only_t (id SERIAL);
-- @all
CREATE TABLE common_t (id INTEGER);
"""
        filtered = runner._filter_sql(sql)
        assert "pg_only_t" not in filtered
        assert "common_t" in filtered

    def test_filter_sql_all_directive_resets(self, runner):
        """@all should reset inclusion to True after a directive block."""
        sql = """-- @pg-only
CREATE TABLE pg_t (id SERIAL);
-- @all
CREATE TABLE both_t (id INTEGER);
"""
        filtered = runner._filter_sql(sql)
        assert "pg_t" not in filtered
        assert "both_t" in filtered


class TestValidateChecksumsReportsOnlyRealDrift:
    """svc-fu-05: 53 issues on a live database, none of them a changed schema."""

    def _applied(self, runner, version, name, body, recorded=None):
        _create_sql_migration(runner.migrations_dir, version, name, body)
        runner.mark_applied(version)
        if recorded is not None:
            conn = sqlite3.connect(str(runner.db_path))
            conn.execute("UPDATE schema_migrations SET checksum = ? WHERE version = ?", (recorded, version))
            conn.commit()
            conn.close()

    def _ledger(self, runner, tmp_path, text):
        path = tmp_path / "ledger.yaml"
        path.write_text(text, encoding="utf-8")
        runner.ledger_path = path

    def test_a_colliding_version_is_checked_against_the_sibling_that_ran(self, runner):
        import hashlib

        body = "CREATE TABLE a (id INTEGER);"
        self._applied(runner, "184", "the_one_that_ran", body)
        _create_sql_migration(runner.migrations_dir, "184", "zz_discovered_last", "CREATE TABLE b (id INTEGER);")
        assert runner.validate_checksums() == []
        assert hashlib.sha256(body.encode()).hexdigest()[:16] == runner.get_applied_migrations()[0]["checksum"]

    def test_line_endings_the_old_full_length_sha_and_an_empty_checksum_are_not_drift(self, runner):
        import hashlib

        self._applied(runner, "001", "crlf", "SELECT 1;\nSELECT 2;\n",
                      recorded=hashlib.sha256(b"SELECT 1;\r\nSELECT 2;\r\n").hexdigest()[:16])
        self._applied(runner, "002", "fullsha", "SELECT 3;\n", recorded=hashlib.sha256(b"SELECT 3;\n").hexdigest())
        self._applied(runner, "003", "bootstrap_marked", "SELECT 4;\n", recorded="")
        assert runner.validate_checksums() == []

    def test_a_real_edit_is_still_reported(self, runner, tmp_path):
        self._applied(runner, "001", "edited", "SELECT 1;")
        (runner.migrations_dir / "001_edited" / "up.sql").write_text("SELECT 2;", encoding="utf-8")
        self._ledger(runner, tmp_path, "reviewed_drift: []\n")
        assert [i["issue"] for i in runner.validate_checksums()] == ["checksum_mismatch"]

    def test_reviewed_drift_is_pinned_to_both_checksums(self, runner, tmp_path):
        self._applied(runner, "001", "edited", "SELECT 1;")
        recorded = runner.get_applied_migrations()[0]["checksum"]
        up = runner.migrations_dir / "001_edited" / "up.sql"
        up.write_text("SELECT 1; -- reviewed comment", encoding="utf-8")
        current = runner.discover_migrations()[0]["checksum"]
        self._ledger(runner, tmp_path, f"reviewed_drift:\n  - {{version: '001', recorded: {recorded}, current: {current}, reason: r}}\n")
        assert runner.validate_checksums() == []
        up.write_text("SELECT 1; DROP TABLE x;", encoding="utf-8")  # edited again after review
        assert [i["issue"] for i in runner.validate_checksums()] == ["checksum_mismatch"]

    def test_a_sibling_parents_and_a_retired_version_are_accounted_for_not_deleted(self, runner, tmp_path):
        self._applied(runner, "500", "from_ft", "SELECT 1;")
        self._applied(runner, "501", "retired", "SELECT 1;")
        self._applied(runner, "502", "vanished", "SELECT 1;")
        for v, n in (("500", "from_ft"), ("501", "retired"), ("502", "vanished")):
            for f in (runner.migrations_dir / f"{v}_{n}").iterdir():
                f.unlink()
            (runner.migrations_dir / f"{v}_{n}").rmdir()
        self._ledger(runner, tmp_path, "foreign:\n  ft:\n    versions: ['500']\nretired:\n  - {version: '501', reason: r}\n")
        assert [(i["version"], i["issue"]) for i in runner.validate_checksums()] == [("502", "migration_files_missing")]
        assert len(runner.get_applied_migrations()) == 3  # rows are never removed


def test_the_reconcile_migration_creates_what_213_214_293_declare_once(tmp_path):
    """20261225232746: objects recorded applied but absent are created; present ones are left alone."""
    import importlib.util

    up = Path(__file__).resolve().parent.parent / "tools/db/migrations/20261225232746_reconcile_recorded_but_absent/up.py"
    spec = importlib.util.spec_from_file_location("reconcile", up)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    conn = sqlite3.connect(str(tmp_path / "t.db"))
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE tenants (id TEXT PRIMARY KEY, name TEXT NOT NULL, slug TEXT NOT NULL)")
    mod._is_pg = lambda c: False
    assert set(mod.up(conn)["created"]) == {"usage_daily_rollup", "divergence_idea_scores", "tenants.billing_status"}
    assert conn.execute("SELECT billing_status FROM tenants").fetchall() == []
    assert mod.up(conn)["created"] == []  # idempotent


def test_the_ft_drop_migration_removes_only_icdev_ft_tables_and_records(tmp_path):
    """20261226125428 (xit-rm-05): ICDEV[FT]'s tables and migration rows go; core tables and rows stay."""
    import importlib.util

    up = Path(__file__).resolve().parent.parent / "tools/db/migrations/20261226125428_drop_ft_tables/up.py"
    spec = importlib.util.spec_from_file_location("drop_ft", up)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    conn = sqlite3.connect(str(tmp_path / "t.db"))
    from tools.db.migration_runner import SCHEMA_MIGRATIONS_DDL

    conn.executescript(SCHEMA_MIGRATIONS_DDL)
    for table in ("ad_users", "kb_papers", "fin_kill_switch_events", "kg_nodes", "kanban_tasks"):
        conn.execute(f"CREATE TABLE {table} (id TEXT)")
    conn.executemany("INSERT INTO schema_migrations (version, name, checksum) VALUES (?, ?, ?)",
                     [(v, v, "x") for v in ("20260821101500", "20260828140000", "001", "20261225232746")])
    assert mod.up(conn)["status"] == "applied"
    left = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
    assert left == {"schema_migrations", "kg_nodes", "kanban_tasks"}, "kg_* is core: created by both parents"
    assert {r[0] for r in conn.execute("SELECT version FROM schema_migrations")} == {"001", "20261225232746"}
    assert mod.up(conn)["status"] == "applied"  # idempotent: every drop is IF EXISTS
    assert "kg_nodes" not in mod.FATHOMDESK_TABLES + mod.FT_MIGRATION_TABLES


def test_the_ft_drop_migration_drops_every_table_in_one_statement_on_pg(monkeypatch):
    """xit-rm-06: 15 FKs run between the dropped tables; one DROP per table refused on PostgreSQL."""
    import importlib.util

    up = Path(__file__).resolve().parent.parent / "tools/db/migrations/20261226125428_drop_ft_tables/up.py"
    spec = importlib.util.spec_from_file_location("drop_ft_pg", up)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    import tools.db.storage as storage
    monkeypatch.setattr(storage, "is_pg", lambda c: True)

    class Recorder:
        def __init__(self):
            self.sql = []

        def execute(self, sql, params=None):
            self.sql.append(sql)

        def commit(self):
            pass

    conn = Recorder()
    mod.up(conn)
    drops = [s for s in conn.sql if s.startswith("DROP")]
    assert len(drops) == 1, "a per-table DROP fails at the first parent another dropped table references"
    assert "CASCADE" not in drops[0]
    for table in ("fin_currencies", "fin_instruments", "ad_users"):
        assert f'"{table}"' in drops[0]



def test_the_stamped_check_values_migration_rebuilds_only_what_lacks_them(monkeypatch):
    """svc-fu-11: 248/223 were stamped, never run, so live PG refused 'invalid_citation' and 'msgraph'."""
    import importlib.util

    import tools.db.storage as storage
    from tools.second_brain.constants import INTEGRATION_SERVICES

    migrations = Path(__file__).resolve().parent.parent / "tools/db/migrations"
    up = migrations / "20261227000641_restore_stamped_check_values" / "up.py"
    spec = importlib.util.spec_from_file_location("restore_checks", up)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(storage, "is_pg", lambda c: True)

    class Conn:
        def __init__(self, defs):
            self.defs, self.sql = defs, []

        def execute(self, sql, params=None):
            self.sql.append(sql)
            name = (params or (None, None))[-1]
            value = self.defs.get(name)

            class R:
                def fetchone(_):
                    return {"def": value} if value is not None else (1 if "information_schema" in sql else None)
            return R()

        def commit(self):
            pass

    stale = Conn({"proposal_review_findings_finding_type_check": "CHECK ((finding_type = ANY (ARRAY['other'::text])))",
                  "user_integrations_service_check": "CHECK ((service = ANY (ARRAY['gmail'::text])))"})
    mod.up(stale)
    added = [s for s in stale.sql if "ADD CONSTRAINT" in s]
    assert len(added) == 2 and "'invalid_citation'::text" in added[0]
    assert all(f"'{svc}'::text" in added[1] for svc in INTEGRATION_SERVICES), "the list IS the constant"

    current = Conn({"proposal_review_findings_finding_type_check": " ".join(f"'{t}'" for t in mod.FINDING_TYPES),
                    "user_integrations_service_check": " ".join(f"'{s}'" for s in INTEGRATION_SERVICES)})
    assert mod.up(current)["actions"] == ["proposal_review_findings.finding_type: already current",
                                          "user_integrations.service: already current"]
    assert not [s for s in current.sql if "ALTER TABLE" in s]


def test_sqlite_treats_an_existing_column_as_the_goal_of_add_column(tmp_path):
    """svc-fu-12: ADD COLUMN IF NOT EXISTS (a SQLite syntax error) and a duplicate plain ADD COLUMN
    both meant "make sure the column exists"; every other error still raises."""
    import sqlite3

    from tools.db.storage import StorageConnection

    runner = MigrationRunner(db_path=tmp_path / "x.db", migrations_dir=tmp_path, engine="sqlite")
    conn = StorageConnection(sqlite3.connect(str(tmp_path / "x.db")), "sqlite")
    conn.execute("CREATE TABLE t (id TEXT, a TEXT)")
    runner._executescript(conn, """
        -- a comment line
        ALTER TABLE t ADD COLUMN IF NOT EXISTS a TEXT;
        ALTER TABLE t ADD COLUMN IF NOT EXISTS b TEXT DEFAULT 'x';
        ALTER TABLE t ADD COLUMN a TEXT;
        CREATE TABLE IF NOT EXISTS u (id TEXT);
    """)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(t)").fetchall()]
    assert cols == ["id", "a", "b"]
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'u'").fetchone()
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        runner._executescript(conn, "ALTER TABLE nowhere ADD COLUMN IF NOT EXISTS c TEXT;")


def test_a_python_migration_that_opens_its_own_connection_reaches_the_target(tmp_path, monkeypatch):
    """svc-fu-12: 143 migrations call get_connection() inside up() (many overwrite the conn they are
    given). On SQLite that was ICDEV_DB_PATH -- the default database -- not the one being migrated."""
    import os
    import sqlite3

    mig = tmp_path / "migrations" / "900_own_connection"
    mig.mkdir(parents=True)
    (mig / "up.py").write_text(
        "from tools.db.storage import get_connection\n"
        "def up(conn=None):\n"
        "    conn = get_connection()\n"
        "    conn.execute('CREATE TABLE reached (id TEXT)')\n"
        "    conn.commit()\n", encoding="utf-8")
    decoy = tmp_path / "decoy.db"
    monkeypatch.setenv("ICDEV_DB_PATH", str(decoy))
    target = tmp_path / "target.db"
    runner = MigrationRunner(db_path=target, migrations_dir=tmp_path / "migrations", engine="sqlite")
    runner.ensure_migrations_table()
    assert runner.apply_migration(runner.discover_migrations()[0])["success"]
    assert sqlite3.connect(str(target)).execute("SELECT name FROM sqlite_master WHERE name='reached'").fetchone()
    assert not decoy.exists() or not sqlite3.connect(str(decoy)).execute(
        "SELECT name FROM sqlite_master WHERE name='reached'").fetchone()
    assert os.environ["ICDEV_DB_PATH"] == str(decoy), "restored after the call"
