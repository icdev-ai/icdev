# CUI // SP-CTI
"""ndc-fix-04 — nc_traffic_flows schema-drift regression guard.

TrafficFlowEngine writes ``src_zone`` / ``dst_zone`` / ``app_type`` but the
init_db.py DDL historically created the table with
``source_zone`` / ``destination_zone`` / ``application_type``. On any database where
init_db created the table first, ``POST .../traffic-flows`` returned HTTP 500
(UndefinedColumn / no such column). Confirmed live on PG by ndc-e2e-01 (PR #378).

These tests create ``nc_traffic_flows`` via the REAL init_db DDL (rendered SCHEMA),
then exercise the engine against it — proving the DDL and the engine agree. The
pre-existing traffic-flow tests hand-roll their own schema, so they never caught
the drift; these deliberately do not.
"""
from __future__ import annotations

import re

from tools.network.db import init_db as m
from tools.network.traffic_flow import TrafficFlowEngine


def _init_sqlite_db(tmp_path, monkeypatch):
    """Build a fresh network_canvas DB from the real DDL and return a connection."""
    db = tmp_path / "nc_tfw_reconcile.db"
    monkeypatch.setattr(m, "DB_PATH", db)
    monkeypatch.setattr(m, "_NC_BACKEND", "sqlite")
    m.init_db()
    return m.get_connection()


def _legacy_ddl():
    """The canonical nc_traffic_flows DDL with the OLD DDL's column names: exactly what
    a table created before ndc-fix-04 looks like, and nothing else different."""
    block = re.search(r"CREATE TABLE IF NOT EXISTS nc_traffic_flows\b.*?\);", m.SCHEMA, re.S).group(0)
    for new, old in (("src_zone", "source_zone"), ("dst_zone", "destination_zone"), ("app_type", "application_type")):
        block = re.sub(rf"\b{new}\b", old, block)
    return block


class TestDDLEngineAgreement:
    def test_schema_uses_engine_column_names(self):
        """The rendered DDL must expose the engine's column names, not the drifted set."""
        # Isolate the nc_traffic_flows CREATE TABLE block.
        block = re.search(
            r"CREATE TABLE IF NOT EXISTS nc_traffic_flows\b.*?\);",
            m.SCHEMA,
            re.DOTALL,
        )
        assert block, "nc_traffic_flows CREATE TABLE not found in SCHEMA"
        ddl = block.group(0)
        for col in ("src_zone", "dst_zone", "app_type"):
            assert re.search(rf"\b{col}\b", ddl), f"{col} missing from DDL"
        for legacy in ("source_zone", "destination_zone", "application_type"):
            assert not re.search(rf"\b{legacy}\b", ddl), f"legacy column {legacy} still in DDL"

    def test_check_constraint_renders_on_app_type(self):
        """@@CK9@@ must render CHECK(app_type IN (...)) so the parity reconciler tracks it."""
        assert "CHECK(app_type IN (" in m.SCHEMA
        assert "CHECK(application_type IN (" not in m.SCHEMA

    def test_engine_write_read_round_trip_against_real_ddl(self, tmp_path, monkeypatch):
        """Engine create_flow + list_flows must round-trip on an init_db-created table.

        This is the core regression: before the fix the INSERT hit
        source_zone/destination_zone/application_type columns and failed.
        """
        conn = _init_sqlite_db(tmp_path, monkeypatch)
        try:
            engine = TrafficFlowEngine()
            flow_id = engine.create_flow(
                topology_id="topo-1",
                name="E2E SSO Flow",
                src_zone="user",
                dst_zone="server",
                app_type="sso_saml",
                classification="NIPR",
                conn=conn,
            )
            assert flow_id

            flows = engine.list_flows("topo-1", conn)
            assert len(flows) == 1
            row = flows[0]
            assert row["src_zone"] == "user"
            assert row["dst_zone"] == "server"
            assert row["app_type"] == "sso_saml"
            assert row["classification"] == "NIPR"
        finally:
            conn.close()

    def test_generate_walkthrough_reads_flow_columns(self, tmp_path, monkeypatch):
        """generate_walkthrough reads flow['src_zone'/'dst_zone'/'app_type'] — must not KeyError."""
        conn = _init_sqlite_db(tmp_path, monkeypatch)
        try:
            engine = TrafficFlowEngine()
            flow_id = engine.create_flow(
                topology_id="topo-1",
                name="Walkthrough Flow",
                src_zone="user",
                dst_zone="server",
                app_type="sso_saml",
                classification="NIPR",
                conn=conn,
            )
            # No topology graph rows -> falls back to [src, dst] two-step walkthrough,
            # which still exercises every flow[...] column read on the engine's path.
            steps = engine.generate_walkthrough(flow_id, conn)
            assert len(steps) == 2
            assert steps[0]["node_id"] == "user"
            assert steps[1]["node_id"] == "server"
        finally:
            conn.close()


class TestLegacyTableIsReconciled:
    """The LIVE table was created by the old DDL (source_zone / destination_zone /
    application_type) and CREATE TABLE IF NOT EXISTS never alters it. Migration
    tools/network/db/migrations/224 was written to rename the columns, but nothing
    applies that directory -- so swp-scan-01 bent the engine's INSERT to the old names,
    which broke every FRESH database. init_db now performs the rename itself."""

    def test_init_db_renames_the_legacy_columns_and_keeps_the_rows(self, tmp_path, monkeypatch):
        import sqlite3

        db = tmp_path / "legacy.db"
        with sqlite3.connect(db) as c:
            c.executescript(_legacy_ddl())
            c.execute("INSERT INTO nc_traffic_flows (id, topology_id, name, source_zone, destination_zone, "
                      "application_type) VALUES ('f0', 'topo-1', 'old', 'user', 'server', 'sso_saml')")
        monkeypatch.setattr(m, "DB_PATH", db)
        monkeypatch.setattr(m, "_NC_BACKEND", "sqlite")
        m.init_db()
        with sqlite3.connect(db) as c:
            cols = {r[1] for r in c.execute("PRAGMA table_info(nc_traffic_flows)")}
        assert {"src_zone", "dst_zone", "app_type"} <= cols
        assert not cols & {"source_zone", "destination_zone", "application_type"}
        conn = m.get_connection()
        try:
            engine = TrafficFlowEngine()
            engine.create_flow(topology_id="topo-1", name="new", src_zone="user", dst_zone="server",
                               app_type="sso_saml", classification="NIPR", conn=conn)
            names = sorted(f["name"] for f in engine.list_flows("topo-1", conn))
        finally:
            conn.close()
        assert names == ["new", "old"]  # the legacy row survived the rename


class TestReconcileRound24:
    """Review round 24: no DDL on a reconciled table (an unconditional ALTER locked
    every PostgreSQL startup); constraints restored in the same init; a failure never
    escapes init_db."""

    # The empty twins, added the way init_db's ADD COLUMN loop gave them to live tables.
    _TWINS = ("ALTER TABLE nc_traffic_flows ADD COLUMN src_zone TEXT DEFAULT ''",
              "ALTER TABLE nc_traffic_flows ADD COLUMN dst_zone TEXT DEFAULT ''",
              "ALTER TABLE nc_traffic_flows ADD COLUMN app_type TEXT DEFAULT 'custom'")

    def _init(self, db, monkeypatch):
        monkeypatch.setattr(m, "DB_PATH", db)
        monkeypatch.setattr(m, "_NC_BACKEND", "sqlite")
        m.init_db()

    def test_both_sets_legacy_value_wins_constraints_restored_children_kept(self, tmp_path, monkeypatch):
        import sqlite3

        db = tmp_path / "both.db"
        with sqlite3.connect(db) as c:
            c.executescript(_legacy_ddl())
            for stmt in self._TWINS:
                c.execute(stmt)
            c.execute("INSERT INTO nc_traffic_flows (id, topology_id, name, source_zone, destination_zone, "
                      "application_type) VALUES ('f0', 't1', 'old', 'user', 'server', 'ssh')")
            # The child table from the canonical DDL itself.
            child = re.search(r"CREATE TABLE IF NOT EXISTS nc_flow_walkthrough_steps\b.*?\);", m.SCHEMA, re.S)
            c.executescript(child.group(0))
            c.execute("INSERT INTO nc_flow_walkthrough_steps (id, flow_id, step_number, action_type) "
                      "VALUES ('w1', 'f0', 1, 'originate')")
        # Foreign keys ON, so a careless DROP TABLE during the rebuild WOULD cascade.
        from tools.db.storage import StorageConnection

        def fk_on():
            # The same translating wrapper m.get_connection returns on SQLite.
            raw = sqlite3.connect(str(m.DB_PATH))
            raw.row_factory = sqlite3.Row
            raw.execute("PRAGMA foreign_keys=ON")
            return StorageConnection(raw, "sqlite")
        monkeypatch.setattr(m, "get_connection", fk_on)
        self._init(db, monkeypatch)
        with sqlite3.connect(db) as c:
            row = c.execute("SELECT src_zone, dst_zone, app_type FROM nc_traffic_flows WHERE id='f0'").fetchone()
            ddl = c.execute("SELECT sql FROM sqlite_master WHERE name='nc_traffic_flows'").fetchone()[0]
            kept = c.execute("SELECT COUNT(*) FROM nc_flow_walkthrough_steps").fetchone()[0]
        assert row == ("user", "server", "ssh")  # the legacy value won over the twin's default
        assert kept == 1  # the child row survived the rebuild
        assert "src_zone            TEXT NOT NULL" in ddl and "CHECK(app_type IN" in ddl.replace(" (", "(")
        with sqlite3.connect(db) as c:
            with __import__("pytest").raises(sqlite3.IntegrityError):
                c.execute("INSERT INTO nc_traffic_flows (id, topology_id, name, src_zone, dst_zone, app_type) "
                          "VALUES ('f1', 't1', 'n', 'a', 'b', 'not-an-app')")

    def test_a_reconciled_table_gets_no_ddl_even_with_an_open_reader(self, tmp_path, monkeypatch):
        import sqlite3

        db = tmp_path / "fresh.db"
        self._init(db, monkeypatch)
        reader = sqlite3.connect(db, timeout=0.1)
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM nc_traffic_flows").fetchone()  # holds a read lock
        seen = []
        conn = m.get_connection()
        real = conn.execute
        monkeypatch.setattr(conn, "execute", lambda sql, *a, **k: (seen.append(str(sql)), real(sql, *a, **k))[1])
        try:
            m._reconcile_traffic_flow_zones(conn)
        finally:
            conn.close()
            reader.rollback()
            reader.close()
        assert not [s for s in seen if s.lstrip().upper().startswith(("ALTER", "DROP", "UPDATE", "CREATE"))]


class _FakePg:
    """Records statements; raises on the ones named in `fail`."""

    def __init__(self, constraints=(), fail=()):
        self.sql, self.constraints, self.fail, self.rolled_back = [], set(constraints), fail, 0

    def execute(self, sql, params=()):
        self.sql.append(sql)
        if any(f in sql for f in self.fail):
            raise RuntimeError("LockNotAvailable: canceling statement due to lock timeout")
        rows = [(c,) for c in self.constraints] if "pg_constraint" in sql else [(0,)]

        class _R:
            def fetchone(_s):
                return rows[0] if rows else None

            def fetchall(_s):
                return rows
        return _R()

    def commit(self):
        pass

    def rollback(self):
        self.rolled_back += 1


def _as_pg_with(monkeypatch, columns):
    import tools.db.storage as st
    monkeypatch.setattr(st, "is_pg", lambda conn=None: True)
    monkeypatch.setattr(st, "table_exists", lambda conn, t: True)
    monkeypatch.setattr(st, "column_exists", lambda conn, t, c: c in columns)


def test_pg_reconciled_table_issues_no_statement(monkeypatch):
    _as_pg_with(monkeypatch, {"src_zone", "dst_zone", "app_type"})
    conn = _FakePg(constraints={"nc_traffic_flows_application_type_check"})
    m._reconcile_traffic_flow_zones(conn)
    assert conn.sql == []  # no catalog probe, no ALTER: nothing to lock


def test_pg_a_lock_timeout_is_reported_not_raised(monkeypatch):
    _as_pg_with(monkeypatch, {"source_zone", "destination_zone", "application_type"})
    conn = _FakePg(fail=("RENAME COLUMN",))
    m._reconcile_traffic_flow_zones(conn)  # must not raise
    assert conn.rolled_back == 3 and not any("CONSTRAINT" in s for s in conn.sql)


def test_pg_after_a_rename_the_old_check_goes_and_the_canonical_one_comes_now(monkeypatch):
    _as_pg_with(monkeypatch, {"source_zone", "destination_zone", "application_type"})
    conn = _FakePg(constraints={"nc_traffic_flows_application_type_check"})
    m._reconcile_traffic_flow_zones(conn)
    joined = "\n".join(conn.sql)
    assert "DROP CONSTRAINT nc_traffic_flows_application_type_check" in joined
    assert "ADD CONSTRAINT nc_traffic_flows_app_type_check CHECK (app_type IN (" in joined
    assert joined.count("SET NOT NULL") == 3
