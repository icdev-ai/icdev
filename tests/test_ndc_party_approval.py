# CUI // SP-CTI
"""Each party's approval comes from a member of that party's organisation (R22b).

After R22 the approver was verified, but WHICH party they signed for was still the
body's word: nothing linked a platform user to an organisation. Now:
- ``nc_org_membership_events`` is an admin-only, append-only grant/revoke log of who
  is a member of which organisation;
- an IP-space definition's party, and a peering agreement's side, is the one whose
  organisation the verified approver belongs to, recorded per party;
- one person never approves for both parties, even as a member of both;
- a peering agreement cannot be signed (and so never becomes operational) until
  both sides have approved;
- its status no longer moves through create/PUT, and editing a party clears the
  approvals given for the old parties.
"""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest
from flask import Blueprint, Flask, g

ROOT = Path(__file__).resolve().parents[1]
MIG = ROOT / "tools" / "db" / "migrations" / "20261207011611_ndc_party_approval"


@pytest.fixture(scope="module")
def _template_db(tmp_path_factory):
    """The NDC schema is large; build it once and copy it per test."""
    from tools.network.db import init_db as nc_init
    path = tmp_path_factory.mktemp("ndc") / "template.db"
    saved = (nc_init._NC_BACKEND, nc_init.DB_PATH)
    nc_init._NC_BACKEND, nc_init.DB_PATH = "sqlite", path
    try:
        nc_init.init_db()
    finally:
        nc_init._NC_BACKEND, nc_init.DB_PATH = saved
    return path


@pytest.fixture()
def ndc(tmp_path, monkeypatch, _template_db):
    import shutil

    from tools.network.db import init_db as nc_init
    shutil.copy(_template_db, tmp_path / "nc.db")
    monkeypatch.setattr(nc_init, "_NC_BACKEND", "sqlite")
    monkeypatch.setattr(nc_init, "DB_PATH", tmp_path / "nc.db")
    from tools.network.routes import misc, peering_inventory

    users = {}

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if users.get("now"):
            g.current_user = users["now"]

    bp = Blueprint("ndc_r22b", __name__)
    misc.register_misc_routes(bp)
    peering_inventory.register_peering_inventory_routes(bp)
    app.register_blueprint(bp)

    def as_user(uid, role="isso"):
        users["now"] = {"id": uid, "role": role}
        c = app.test_client()
        with c.session_transaction() as s:
            s["user_id"] = uid
        return c

    def grant(uid, org):
        r = as_user("root", "admin").post("/api/org-memberships",
                                          json={"user_id": uid, "org_name": org, "event": "grant"})
        assert r.status_code == 201, r.get_data(as_text=True)

    return as_user, grant, nc_init, tmp_path / "nc.db"


# ── membership ───────────────────────────────────────────────────────────────

def test_only_an_admin_assigns_membership(ndc):
    as_user, _grant, _m, _db = ndc
    r = as_user("dev", "isso").post("/api/org-memberships", json={"user_id": "dev", "org_name": "Agency"})
    assert r.status_code == 403


def test_membership_is_append_only_and_revocable(ndc):
    as_user, grant, nc_init, db = ndc
    grant("ivy", "Agency")
    assert as_user("ivy").get("/api/org-memberships/ivy").get_json()["orgs"] == ["agency"]
    as_user("root", "admin").post("/api/org-memberships",
                                  json={"user_id": "ivy", "org_name": " agency ", "event": "revoke"})
    assert as_user("ivy").get("/api/org-memberships/ivy").get_json()["orgs"] == []
    raw = sqlite3.connect(db)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        raw.execute("DELETE FROM nc_org_membership_events")
    raw.rollback()
    raw.close()


# ── IP-space definitions ────────────────────────────────────────────────────

def _definition(nc_init):
    from tools.network import ip_address_space as ip
    conn = nc_init.get_connection()
    try:
        d = ip.create_ip_space_definition(
            conn, "Alice", "Bob", "Agency", "PeerCo",
            initial_prefixes=[{"prefix": "192.0.2.0/24", "party_role": "initiating",
                               "prefix_type": "aggregate"}])
        did = d.get("definition_id") or d.get("id")
        ip.submit_definition(conn, did)
        ip.acknowledge_definition(conn, did)
        return did
    finally:
        conn.close()


def test_ip_space_party_is_the_approvers_org(ndc):
    as_user, grant, nc_init, _db = ndc
    did = _definition(nc_init)
    grant("ivy", "Agency")
    r = as_user("ivy").post(f"/api/ip-space-definitions/{did}/approve", json={"party_role": "responding"})
    assert r.status_code == 403  # not a member of PeerCo
    r = as_user("ivy").post(f"/api/ip-space-definitions/{did}/approve", json={})
    assert r.status_code == 200, r.get_data(as_text=True)
    d = r.get_json()["definition"]
    assert d["initiating_approver_id"] == "ivy" and d["status"] == "acknowledged"
    grant("pat", "PeerCo")
    d = as_user("pat").post(f"/api/ip-space-definitions/{did}/approve", json={}).get_json()["definition"]
    assert d["responding_approver_id"] == "pat" and d["status"] == "verified"


def test_a_non_member_cannot_approve_ip_space(ndc):
    as_user, _grant, nc_init, _db = ndc
    did = _definition(nc_init)
    assert as_user("ivy").post(f"/api/ip-space-definitions/{did}/approve", json={}).status_code == 403


def test_a_member_of_both_cannot_approve_both_ip_space_parties(ndc):
    as_user, grant, nc_init, _db = ndc
    did = _definition(nc_init)
    grant("bo", "Agency")
    grant("bo", "PeerCo")
    assert as_user("bo").post(f"/api/ip-space-definitions/{did}/approve", json={}).status_code == 400
    assert as_user("bo").post(f"/api/ip-space-definitions/{did}/approve",
                              json={"party_role": "initiating"}).status_code == 200
    r = as_user("bo").post(f"/api/ip-space-definitions/{did}/approve", json={"party_role": "responding"})
    assert r.status_code == 409 and "both parties" in r.get_json()["error"]


# ── peering agreements ──────────────────────────────────────────────────────

def _agreement(as_user):
    r = as_user("eng", "developer").post("/api/peering-agreements",
                                         json={"peer_name": "PeerCo", "our_org": "Agency", "status": "operational"})
    assert r.status_code == 201
    return r.get_json()["id"]


def _status(nc_init, aid):
    conn = nc_init.get_connection()
    try:
        return dict(conn.execute("SELECT status, our_approver_id, peer_approver_id FROM nc_peering_agreements "
                                 "WHERE id=%s", (aid,)).fetchone())
    finally:
        conn.close()


def test_status_never_moves_through_create_or_put(ndc):
    as_user, _grant, nc_init, _db = ndc
    aid = _agreement(as_user)
    assert _status(nc_init, aid)["status"] == "evaluation"
    as_user("eng", "developer").put(f"/api/peering-agreements/{aid}", json={"status": "operational"})
    assert _status(nc_init, aid)["status"] == "evaluation"


def test_an_agreement_is_signed_only_after_both_sides_approve(ndc):
    as_user, grant, nc_init, _db = ndc
    aid = _agreement(as_user)
    isso = as_user("carol")
    assert isso.post(f"/api/peering-agreements/{aid}/approve").status_code == 200  # -> negotiation
    r = isso.post(f"/api/peering-agreements/{aid}/approve")
    assert r.status_code == 400 and "both parties" in r.get_json()["error"]
    grant("ivy", "Agency")
    grant("pat", "PeerCo")
    assert as_user("ivy").post(f"/api/peering-agreements/{aid}/party-approve", json={}).status_code == 200
    assert as_user("carol").post(f"/api/peering-agreements/{aid}/approve").status_code == 400
    assert as_user("pat").post(f"/api/peering-agreements/{aid}/party-approve", json={}).status_code == 200
    assert as_user("carol").post(f"/api/peering-agreements/{aid}/approve").status_code == 200
    assert _status(nc_init, aid) == {"status": "agreement_signed", "our_approver_id": "ivy",
                                     "peer_approver_id": "pat"}


def test_one_person_cannot_approve_both_peering_sides(ndc):
    as_user, grant, nc_init, _db = ndc
    aid = _agreement(as_user)
    grant("bo", "Agency")
    grant("bo", "PeerCo")
    assert as_user("bo").post(f"/api/peering-agreements/{aid}/party-approve", json={"side": "our"}).status_code == 200
    r = as_user("bo").post(f"/api/peering-agreements/{aid}/party-approve", json={"side": "peer"})
    assert r.status_code == 409


def test_party_approval_needs_a_decision_role_and_membership(ndc):
    as_user, grant, nc_init, _db = ndc
    aid = _agreement(as_user)
    grant("dev", "Agency")
    assert as_user("dev", "developer").post(f"/api/peering-agreements/{aid}/party-approve").status_code == 403
    assert as_user("nobody").post(f"/api/peering-agreements/{aid}/party-approve").status_code == 403


def test_editing_a_party_clears_the_approvals(ndc):
    as_user, grant, nc_init, _db = ndc
    aid = _agreement(as_user)
    grant("ivy", "Agency")
    as_user("ivy").post(f"/api/peering-agreements/{aid}/party-approve")
    assert _status(nc_init, aid)["our_approver_id"] == "ivy"
    as_user("eng", "developer").put(f"/api/peering-agreements/{aid}", json={"peer_name": "OtherCo"})
    assert _status(nc_init, aid)["our_approver_id"] is None


# ── the migration ───────────────────────────────────────────────────────────

def _mig():
    spec = importlib.util.spec_from_file_location("r22b_up", MIG / "up.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_migration_adds_the_columns_and_an_append_only_log(tmp_path):
    from tools.db.storage import StorageConnection
    raw = sqlite3.connect(tmp_path / "icdev.db")
    raw.execute("CREATE TABLE nc_peering_agreements (id TEXT PRIMARY KEY, peer_name TEXT)")
    conn = StorageConnection(raw, "sqlite")
    assert _mig().up(conn)["status"] == "applied"
    _mig().up(conn)  # converges
    cols = {r[1] for r in raw.execute("PRAGMA table_info(nc_peering_agreements)")}
    assert {"our_org", "our_approver_id", "peer_approver_id"} <= cols
    raw.execute("INSERT INTO nc_org_membership_events VALUES ('1','u','o','grant','a','', 't')")
    raw.commit()
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        raw.execute("UPDATE nc_org_membership_events SET user_id='x'")
    raw.rollback()
    raw.close()


def test_the_migration_ddl_matches_the_module():
    from tools.network import org_membership
    mod = _mig()
    assert mod.DDL == org_membership.DDL
    assert mod.SQLITE_TRIGGERS == org_membership.SQLITE_TRIGGERS
    assert mod.PG_TRIGGERS == org_membership.PG_TRIGGERS


# ── review round 16 ─────────────────────────────────────────────────────────

def test_an_admin_cannot_grant_itself_a_membership(ndc):
    as_user, _grant, _m, _db = ndc
    r = as_user("root", "admin").post("/api/org-memberships",
                                      json={"user_id": "root", "org_name": "Agency", "event": "grant"})
    assert r.status_code == 400


def _signed(as_user, grant, nc_init):
    aid = _agreement(as_user)
    isso = as_user("carol")
    assert isso.post(f"/api/peering-agreements/{aid}/approve").status_code == 200  # -> negotiation
    grant("ivy", "Agency")
    grant("pat", "PeerCo")
    as_user("ivy").post(f"/api/peering-agreements/{aid}/party-approve")
    as_user("pat").post(f"/api/peering-agreements/{aid}/party-approve")
    assert as_user("carol").post(f"/api/peering-agreements/{aid}/approve").status_code == 200
    assert _status(nc_init, aid)["status"] == "agreement_signed"
    return aid


@pytest.mark.parametrize("edit", [{"monthly_cost": 999}, {"routing_method": "static"}, {"peer_asn": "65001"}])
def test_any_material_edit_voids_the_approvals_and_unsigns(ndc, edit):
    as_user, grant, nc_init, _db = ndc
    aid = _signed(as_user, grant, nc_init)
    as_user("eng", "developer").put(f"/api/peering-agreements/{aid}", json=edit)
    assert _status(nc_init, aid) == {"status": "negotiation", "our_approver_id": None, "peer_approver_id": None}


def test_a_notes_edit_is_not_material(ndc):
    as_user, grant, nc_init, _db = ndc
    aid = _signed(as_user, grant, nc_init)
    as_user("eng", "developer").put(f"/api/peering-agreements/{aid}", json={"notes": "called the NOC"})
    assert _status(nc_init, aid)["status"] == "agreement_signed"


def test_our_org_cannot_be_the_peer(ndc):
    as_user, _grant, _m, _db = ndc
    r = as_user("eng", "developer").post("/api/peering-agreements",
                                         json={"peer_name": "X", "legal_entity": "Agency", "our_org": " agency "})
    assert r.status_code == 400


@pytest.mark.parametrize("edit", ["add_prefix", "remove_prefix", "set_routing_policy"])
def test_an_ip_space_edit_voids_a_partial_approval(ndc, edit):
    as_user, grant, nc_init, _db = ndc
    from tools.network import ip_address_space as ip
    did = _definition(nc_init)
    grant("ivy", "Agency")
    as_user("ivy").post(f"/api/ip-space-definitions/{did}/approve", json={})
    conn = nc_init.get_connection()
    try:
        if edit == "add_prefix":
            rec = ip.add_prefix(conn, did, "198.51.100.0/24", "responding", "aggregate")
        elif edit == "remove_prefix":
            rec = ip.remove_prefix(conn, did, 0)
        else:
            rec = ip.set_routing_policy(conn, did, max_prefixes_initiating=10)
        stored = ip.get_ip_space_definition(conn, did)
    finally:
        conn.close()
    assert rec["initiating_approver_id"] is None
    assert (stored["initiating_approved"], stored["initiating_approver_id"]) in ((0, None), (False, None))


def test_postgres_refuses_truncate_too():
    from tools.network import org_membership
    assert any("BEFORE TRUNCATE" in s for s in org_membership.PG_TRIGGERS)
    assert _mig().PG_TRIGGERS == org_membership.PG_TRIGGERS


def test_routes_run_no_ddl_per_request():
    import ast
    for rel in ("tools/network/routes/misc.py", "tools/network/routes/peering_inventory.py"):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        assert not [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "ensure_schema"], rel


# ── review round 17 ──────────────────────────────────────────────────────────

def test_another_users_memberships_are_admin_only(ndc):
    as_user, grant, _m, _db = ndc
    grant("ivy", "Agency")
    assert as_user("eve", "isso").get("/api/org-memberships/ivy").status_code == 403
    assert as_user("ivy", "isso").get("/api/org-memberships/ivy").status_code == 200
    assert as_user("root", "admin").get("/api/org-memberships/ivy").get_json()["orgs"] == ["agency"]


def _stale(monkeypatch, ip, nc_init, did):
    """Freeze get_ip_space_definition at the record as it is NOW: a request that read
    before another one wrote."""
    conn = nc_init.get_connection()
    try:
        snap = dict(ip.get_ip_space_definition(conn, did))
    finally:
        conn.close()
    monkeypatch.setattr(ip, "get_ip_space_definition", lambda c, d: dict(snap))


def test_opposite_side_approvals_racing_still_verify(ndc, monkeypatch):
    """Both parties read 'nobody approved yet', then both wrote: approved twice,
    never verified. The status is now decided by the UPDATE, not the read."""
    from tools.network import ip_address_space as ip
    _as, _g, nc_init, _db = ndc
    did = _definition(nc_init)
    _stale(monkeypatch, ip, nc_init, did)
    conn = nc_init.get_connection()
    try:
        ip.approve_definition(conn, did, "initiating", approver_id="ivy")
        ip.approve_definition(conn, did, "responding", approver_id="pat")
        row = conn.execute("SELECT status, initiating_approved, responding_approved "
                           "FROM federal_ip_space_definitions WHERE id=?", (did,)).fetchone()
    finally:
        conn.close()
    assert tuple(row) == ("verified", 1, 1)


def test_a_same_side_approval_that_lost_the_race_is_refused(ndc, monkeypatch):
    from tools.network import ip_address_space as ip
    _as, _g, nc_init, _db = ndc
    did = _definition(nc_init)
    _stale(monkeypatch, ip, nc_init, did)
    conn = nc_init.get_connection()
    try:
        ip.approve_definition(conn, did, "initiating", approver_id="ivy")
        with pytest.raises(ValueError, match="already"):
            ip.approve_definition(conn, did, "initiating", approver_id="mallory")
        by = conn.execute("SELECT initiating_approver_id FROM federal_ip_space_definitions WHERE id=?",
                          (did,)).fetchone()[0]
    finally:
        conn.close()
    assert by == "ivy"


def test_a_reject_that_lost_the_race_to_verification_is_refused(ndc, monkeypatch):
    from tools.network import ip_address_space as ip
    _as, _g, nc_init, _db = ndc
    did = _definition(nc_init)
    _stale(monkeypatch, ip, nc_init, did)
    conn = nc_init.get_connection()
    try:
        ip.approve_definition(conn, did, "initiating", approver_id="ivy")
        ip.approve_definition(conn, did, "responding", approver_id="pat")
        with pytest.raises(ValueError, match="terminal|verified"):
            ip.reject_definition(conn, did, reason="late")
        st = conn.execute("SELECT status FROM federal_ip_space_definitions WHERE id=?", (did,)).fetchone()[0]
    finally:
        conn.close()
    assert st == "verified"


def test_approving_runs_no_ddl_once_the_columns_exist(ndc, monkeypatch):
    from tools.network import ip_address_space as ip
    _as, _g, nc_init, _db = ndc
    did = _definition(nc_init)
    calls = []
    monkeypatch.setattr(ip, "_init_schema", lambda c: calls.append(1))
    conn = nc_init.get_connection()
    try:
        ip.approve_definition(conn, did, "initiating", approver_id="ivy")
    finally:
        conn.close()
    assert calls == []


# ── review round 19: the peering party approval holds under concurrency ─────

def _stale_agreement(monkeypatch, nc_init, aid):
    """Freeze _get_agreement at the record as it is NOW: a request that read before
    another one wrote."""
    from tools.network import agreement_lifecycle as al
    conn = nc_init.get_connection()
    try:
        snap = dict(al._get_agreement(conn, aid))
    finally:
        conn.close()
    monkeypatch.setattr(al, "_get_agreement", lambda c, a: dict(snap))


def test_a_same_side_peering_approval_that_lost_the_race_is_refused(ndc, monkeypatch):
    from tools.network import agreement_lifecycle as al
    as_user, _grant, nc_init, _db = ndc
    aid = _agreement(as_user)
    _stale_agreement(monkeypatch, nc_init, aid)
    conn = nc_init.get_connection()
    try:
        al.record_party_approval(conn, aid, "our", "ivy")
        with pytest.raises(ValueError, match="already|concurrent"):
            al.record_party_approval(conn, aid, "our", "mallory")
    finally:
        conn.close()
    assert _status(nc_init, aid)["our_approver_id"] == "ivy"


def test_one_person_racing_both_peering_sides_is_refused(ndc, monkeypatch):
    from tools.network import agreement_lifecycle as al
    as_user, _grant, nc_init, _db = ndc
    aid = _agreement(as_user)
    _stale_agreement(monkeypatch, nc_init, aid)
    conn = nc_init.get_connection()
    try:
        al.record_party_approval(conn, aid, "our", "bo")
        with pytest.raises(ValueError, match="both parties|concurrent"):
            al.record_party_approval(conn, aid, "peer", "bo")
    finally:
        conn.close()
    st = _status(nc_init, aid)
    assert st["our_approver_id"] == "bo" and st["peer_approver_id"] is None
