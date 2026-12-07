# CUI // SP-CTI
"""NDC sibling holes from review round 16 (R33).

- ``/api/nqe/hitl-approve`` had no login or role gate, took ``approved_by`` from the
  body, and its audit row did not record who approved.
- ``/api/ip-space-definitions/<id>/acknowledge`` let any signed-in user acknowledge
  for the responding party.
- ``/api/peering-agreements/<id>/amend`` took ``amended_by`` from the body.
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch


from tests.test_ndc_party_approval import _definition, _template_db, ndc  # noqa: F401 -- shared fixtures


def test_nqe_hitl_approve_needs_a_decision_role(ndc):
    as_user, _grant, _m, _db = ndc
    r = as_user("bob", "developer").post("/api/nqe/hitl-approve", json={"approved_by": "mallory"})
    assert r.status_code == 403


def test_nqe_hitl_approve_records_the_verified_approver(ndc):
    as_user, _grant, _m, _db = ndc
    conn = MagicMock()
    with patch("tools.db.storage.get_canvas_connection", return_value=conn):
        r = as_user("carol", "isso").post("/api/nqe/hitl-approve",
                                          json={"approved_by": "mallory", "nql_primary": "a", "nql_secondary": "b"})
    assert r.status_code == 200 and r.get_json()["approved_by"] == "carol"
    payload = json.loads(conn.execute.call_args.args[1][1])
    assert payload["approved_by"] == "carol"


def test_only_the_responding_party_acknowledges(ndc):
    as_user, grant, nc_init, _db = ndc
    from tools.network import ip_address_space as ip
    conn = nc_init.get_connection()
    try:
        d = ip.create_ip_space_definition(conn, "Alice", "Bob", "Agency", "PeerCo",
                                          initial_prefixes=[{"prefix": "192.0.2.0/24", "party_role": "initiating",
                                                             "prefix_type": "aggregate"}])
        did = d.get("definition_id") or d.get("id")
        ip.submit_definition(conn, did)
    finally:
        conn.close()
    grant("ivy", "Agency")
    assert as_user("ivy", "developer").post(f"/api/ip-space-definitions/{did}/acknowledge").status_code == 403
    grant("pat", "PeerCo")
    r = as_user("pat", "developer").post(f"/api/ip-space-definitions/{did}/acknowledge")
    assert r.status_code == 200 and r.get_json()["definition"]["status"] == "acknowledged"


def test_an_amendment_records_the_verified_author(ndc):
    as_user, _grant, _m, _db = ndc
    r = as_user("eng", "developer").post("/api/peering-agreements",
                                         json={"peer_name": "PeerCo", "our_org": "Agency"})
    aid = r.get_json()["id"]
    with patch("tools.network.agreement_lifecycle.create_amendment", return_value={"ok": 1}) as m:
        as_user("eng", "developer").post(f"/api/peering-agreements/{aid}/amend",
                                         json={"changes": {"port_speed": "10G"}, "amended_by": "mallory"})
    assert m.call_args.kwargs["amended_by"] == "eng"


def test_the_hitl_approval_audit_row_lands_on_sqlite(ndc):
    """Reviewer, round 17: the INSERT used NOW(), which SQLite has not got; the error
    was swallowed and the route still answered recorded:true. Measured on the real
    canvas database, not a MagicMock that accepts any SQL -- which also showed the
    write had never landed anywhere (no user_confirmed column here; 'hitl_approve'
    outside both backends' action CHECK)."""
    as_user, _grant, nc_init, db = ndc
    with patch("tools.db.storage.get_canvas_connection", side_effect=lambda *_a, **_k: nc_init.get_connection()):
        r = as_user("carol", "isso").post("/api/nqe/hitl-approve", json={"nql_primary": "a", "nql_secondary": "b"})
    assert r.status_code == 200 and r.get_json()["recorded"] is True
    import sqlite3
    raw = sqlite3.connect(db)
    try:
        rows = raw.execute("SELECT nql_generated, created_at FROM nc_nqe_audit_log "
                           "WHERE action='approve'").fetchall()
    finally:
        raw.close()
    assert len(rows) == 1 and rows[0][1]
    payload = json.loads(rows[0][0])
    assert payload["approved_by"] == "carol" and payload["kind"] == "nqe_hitl"


def test_an_unrecorded_approval_does_not_claim_it_was_recorded(ndc):
    as_user, _grant, _m, _db = ndc
    conn = MagicMock()
    conn.execute.side_effect = RuntimeError("disk full")
    with patch("tools.db.storage.get_canvas_connection", return_value=conn):
        r = as_user("carol", "isso").post("/api/nqe/hitl-approve", json={"nql_primary": "a", "nql_secondary": "b"})
    assert r.status_code == 500 and r.get_json().get("recorded") is False


def _canvas(nc_init):
    return patch("tools.db.storage.get_canvas_connection", side_effect=lambda *_a, **_k: nc_init.get_connection())


def _nqe_rows(db, action):
    import sqlite3
    raw = sqlite3.connect(db)
    try:
        return raw.execute("SELECT nql_generated, result_summary, created_at FROM nc_nqe_audit_log "
                           "WHERE action=?", (action,)).fetchall()
    finally:
        raw.close()


def test_the_nqe_audit_log_route_lands_a_row_on_sqlite(ndc):
    """Review round 18: the three other NQE audit INSERTs (translate, run, audit-log)
    had never landed on the canvas database either -- NOW(), user_confirmed,
    row_count. Measured on the real canvas SQLite database."""
    as_user, _grant, nc_init, db = ndc
    with _canvas(nc_init):
        r = as_user("carol").post("/api/nqe/audit-log",
                                  json={"action": "run", "nql": "foreach d", "user_confirmed": True})
    assert r.status_code == 200 and r.get_json()["recorded"] is True
    (nql, summary, created), = _nqe_rows(db, "run")
    assert nql == "foreach d" and created
    assert json.loads(summary) == {"actor": "carol", "user_confirmed": True}


def test_the_translate_audit_lands_and_the_response_says_so(ndc):
    as_user, _grant, nc_init, db = ndc
    with _canvas(nc_init), patch("tools.network.nql_translator.nl_to_nql", return_value="foreach d in x"):
        r = as_user("carol").post("/api/nqe/translate", json={"text": "show devices"})
    assert r.status_code == 200 and r.get_json()["audited"] is True
    assert len(_nqe_rows(db, "translate")) == 1
