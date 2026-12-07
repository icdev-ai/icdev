# CUI // SP-CTI
"""The NDC audit trail records WHO acted (R24).

``tools/network/blueprint_helpers._audit`` wrote ``entity_type`` into
``ndc_audit."user"``, so for every NDC caller the audit named a table, never a person.
Callers also disagreed on its shape:
- 12 passed their DB connection as ``detail``, which was written as an object repr;
- ``collab_capture`` and ``twin_migration`` passed the connection FIRST, which shifted
  every column.

Now:
- ``"user"`` is ``authenticated_user_id()`` in a request, ``unauthenticated`` in a
  request with no identity, and ``system`` outside a request (explicitly);
- ``entity_type`` leads the detail, and a non-text detail is dropped;
- every caller family uses one shape: ``_audit("ACTION", entity_type, entity_id[, detail])``.

Rows written before this change cannot be corrected: ndc_audit is append-only.
"""
from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask, g

from tools.network import blueprint_helpers as bh

ROOT = Path(__file__).resolve().parents[1]


def _written(fn):
    conn = MagicMock()
    with patch("tools.network.db.init_db.get_connection", return_value=conn):
        fn()
    (sql, params), = [c.args for c in conn.execute.call_args_list]
    assert "INSERT INTO ndc_audit" in sql
    _id, design_id, user, action, detail, classification, _at = params
    return {"design_id": design_id, "user": user, "action": action, "detail": detail}


def test_a_request_records_the_verified_user():
    app = Flask(__name__)
    with app.test_request_context("/"):
        g.current_user = {"id": "carol", "role": "network_engineer"}
        row = _written(lambda: bh._audit("APPROVE", "peering_agreement", "a1", "by=carol"))
    assert row == {"design_id": "a1", "user": "carol", "action": "APPROVE",
                   "detail": "[peering_agreement] by=carol"}


def test_a_request_without_identity_says_so():
    app = Flask(__name__)
    with app.test_request_context("/"):
        row = _written(lambda: bh._audit("CREATE", "topology", "t1"))
    assert row["user"] == bh.UNAUTHENTICATED_ACTOR


def test_outside_a_request_the_actor_is_system_explicitly():
    row = _written(lambda: bh._audit("SAVE", "subnet_calc", "e1", "10.0.0.0/8"))
    assert row["user"] == bh.SYSTEM_ACTOR == "system"


def test_a_connection_passed_as_detail_is_not_written():
    row = _written(lambda: bh._audit("SUBMIT", "ip_space_definition", "d1", MagicMock(name="conn")))
    assert row["detail"] == "[ip_space_definition]"


def test_the_user_column_never_holds_the_entity_type():
    row = _written(lambda: bh._audit("DELETE", "topology", "t1"))
    assert row["user"] != "topology"


# ── one call shape, per caller family ───────────────────────────────────────

FAMILIES = sorted(
    p.relative_to(ROOT).as_posix() for p in (ROOT / "tools" / "network").rglob("*.py")
    if "_audit(" in p.read_text(encoding="utf-8") and p.name != "blueprint_helpers.py"
)


#: names a DB connection goes by at these call sites
_CONN_NAMES = {"conn", "connection", "_conn", "db", "cur", "cursor"}


def _calls(rel):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name) and n.func.id == "_audit"]


def test_the_families_are_found():
    assert {"tools/network/routes/collab_capture.py", "tools/network/routes/twin_migration.py",
            "tools/network/routes/crud.py", "tools/network/routes/topology.py"} <= set(FAMILIES)


@pytest.mark.parametrize("rel", FAMILIES)
def test_every_caller_uses_the_one_shape(rel):
    """``_audit("ACTION", entity_type, entity_id[, detail])``: the action is a string
    literal, never a connection, and at most four positional arguments."""
    bad = [c.lineno for c in _calls(rel)
           if not c.args or not (isinstance(c.args[0], ast.Constant) and isinstance(c.args[0].value, str))
           or len(c.args) > 4
           # review round 16: a connection in ANY position (it was missed second)
           or any(isinstance(a, ast.Name) and a.id in _CONN_NAMES for a in c.args)]
    assert bad == [], f"{rel}: _audit called with another shape at lines {bad}"
