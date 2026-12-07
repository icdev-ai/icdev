# CUI // SP-CTI
"""Peering agreements and IP-space definitions: a decision role and the verified decider (R22).

``POST /api/peering-agreements/<id>/approve`` took BOTH the approver's name and their
role from the body. ``/api/ip-space-definitions/<id>/approve`` and ``/reject`` needed
only a login. Each route also passed its DB connection to ``_audit`` as the detail, so
the audit row recorded no decider. Now:
- the three routes require a role from ``args/security_decision_roles.yaml``;
- the peering approver and role are the VERIFIED user's;
- the ip-space approver is recorded with the party's approval, and a rejection
  needs a reason;
- the audit detail names the verified decider.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from flask import Blueprint, Flask, g

FORGED = "mallory"


def _client(user, register):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    bp = Blueprint("ndc_r22", __name__)
    register(bp)
    app.register_blueprint(bp)
    c = app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = (user or {}).get("id", "session-user")
    return c


def _peering(user):
    from tools.network.routes import peering_inventory as mod
    return _client(user, mod.register_peering_inventory_routes), mod


def _misc(user):
    from tools.network.routes import misc as mod
    return _client(user, mod.register_misc_routes), mod


def test_peering_approve_needs_a_decision_role():
    client, mod = _peering({"id": "bob", "role": "developer"})
    with patch("tools.network.agreement_lifecycle.approve_agreement") as m, \
            patch.object(mod, "get_connection", return_value=MagicMock()):
        r = client.post("/api/peering-agreements/a1/approve", json={"approver": FORGED, "role": "isso"})
    assert r.status_code == 403 and not m.called


def test_peering_approver_and_role_are_the_verified_users():
    client, mod = _peering({"id": "carol", "role": "isso"})
    audits = []
    with patch("tools.network.agreement_lifecycle.approve_agreement", return_value={"ok": 1}) as m, \
            patch.object(mod, "get_connection", return_value=MagicMock()), \
            patch.object(mod, "_audit", side_effect=lambda *a: audits.append(a)):
        r = client.post("/api/peering-agreements/a1/approve", json={"approver": FORGED, "role": "admin"})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert m.call_args.args[1:] == ("a1", "carol", "isso")
    assert audits == [("APPROVE", "peering_agreement", "a1", "by=carol role=isso")]


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_ip_space_decisions_need_a_decision_role(action):
    client, mod = _misc({"id": "bob", "role": "developer"})
    with patch(f"tools.network.ip_address_space.{action}_definition") as m, \
            patch.object(mod, "get_connection", return_value=MagicMock()):
        r = client.post(f"/api/ip-space-definitions/d1/{action}",
                        json={"party_role": "initiating", "reason": "r"})
    assert r.status_code == 403 and not m.called


def test_ip_space_approval_records_the_verified_approver():
    client, mod = _misc({"id": "carol", "role": "isso"})
    audits = []
    # R22b: the party comes from carol's org membership (tests/test_ndc_party_approval.py)
    with patch("tools.network.ip_address_space.approve_definition", return_value={"id": "d1"}) as m, \
            patch("tools.network.ip_address_space.get_ip_space_definition", return_value={"id": "d1"}), \
            patch("tools.network.org_membership.ensure_schema"), \
            patch("tools.network.org_membership.sides_for", return_value=["initiating"]), \
            patch.object(mod, "get_connection", return_value=MagicMock()), \
            patch.object(mod, "_audit", side_effect=lambda *a: audits.append(a)):
        r = client.post("/api/ip-space-definitions/d1/approve",
                        json={"party_role": "initiating", "notes": "ok", "approver": FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert m.call_args.kwargs["notes"] == "approved by carol -- ok"
    assert m.call_args.kwargs["approver_id"] == "carol"
    assert audits == [("APPROVE", "ip_space_definition", "d1", "party=initiating by=carol")]


def test_ip_space_rejection_needs_a_reason_and_names_the_rejecter():
    client, mod = _misc({"id": "carol", "role": "isso"})
    with patch("tools.network.ip_address_space.reject_definition", return_value={"id": "d1"}) as m, \
            patch.object(mod, "get_connection", return_value=MagicMock()), \
            patch.object(mod, "_audit"):
        assert client.post("/api/ip-space-definitions/d1/reject", json={}).status_code == 400
        assert not m.called
        r = client.post("/api/ip-space-definitions/d1/reject", json={"reason": "overlaps"})
    assert r.status_code == 200
    assert m.call_args.kwargs["reason"] == "overlaps (rejected by carol)"
