# CUI // SP-CTI
"""get_cloud_instances_advanced no longer splices a filters key into SQL as a column name.

Found by the B608 review (#2771): ``where.append(f"{col}=%s")`` for each key of
``filters``. Its only caller (the advanced cloud-catalog route) passes no filters,
so this was latent -- but the first route that forwarded request args would have
handed the caller the WHERE clause. Keys are now checked against the columns an
equality filter may name, and anything else is refused before a connection opens.
"""
from __future__ import annotations

import pytest

from tools.migration_canvas import server_migration as sm


class _Conn:
    def __init__(self):
        self.sql = []

    def execute(self, sql, params=()):
        self.sql.append((sql, tuple(params)))
        return self

    def fetchall(self):
        return []

    def close(self):
        pass


@pytest.fixture()
def conn(monkeypatch):
    c = _Conn()
    monkeypatch.setattr(sm, "_mc_conn", lambda: c)
    return c


@pytest.mark.parametrize("key", ["1=1 OR provider", "provider; DROP TABLE mc_cloud_instances --",
                                 "il_support", "min_vcpus"])
def test_a_key_that_is_not_a_filterable_column_is_refused(conn, key):
    with pytest.raises(ValueError, match="filter"):
        sm.get_cloud_instances_advanced("aws", filters={key: "x"})
    assert conn.sql == []  # refused before any query


def test_a_filterable_column_is_bound_not_spliced(conn):
    sm.get_cloud_instances_advanced("aws", filters={"family": "m5' OR '1'='1"})
    sql, params = conn.sql[-1]
    assert "family=%s" in sql and "m5' OR '1'='1" in params and "OR '1'" not in sql
