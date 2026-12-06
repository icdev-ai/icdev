# CUI // SP-CTI
"""Security decisions: who may make them, and never on your own work (R2e).

POA&M ``/decision`` (approved / declined / accepted_risk / remediated) and NDC SOP
``/approve`` and ``/reject`` had NO role gate: any authenticated user could accept risk
on a finding or approve an SOP, and nothing stopped an SOP's author or submitter from
approving it themselves. R2b/R2c made the recorded decider the verified user; this makes
the decision itself an authorized one.

Owner decision (2026-12-06, relayed by the reviewer session):
* only isso, issm, ciso, security_officer, compliance_officer or admin may decide --
  declared ONCE in ``args/security_decision_roles.yaml``, not inline;
* an SOP's author or submitter may never approve or reject it, even as admin;
* every decision records the verified decider.
Gated with ``require_role(..., jwt=True)`` (#2714), so it holds on ``/api/*`` (session)
and ``/api/v1/*`` (verified JWT) alike. Access control on routes that had none, so no
report-only phase.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml
from flask import Flask, g

from tools.dashboard import auth as dash_auth
from tools.dashboard.api import ndc_sops, poam
from tools.dashboard.api.auth import install_api_v1_auth_middleware, issue_access_token

ROOT = Path(__file__).resolve().parents[1]
ARGS = ROOT / "args" / "security_decision_roles.yaml"
OWNER_ROLES = {"isso", "issm", "ciso", "security_officer", "compliance_officer", "admin"}


# ── the list is declared once, and is the owner's ───────────────────────────

def test_the_role_list_is_the_owners():
    assert set(yaml.safe_load(ARGS.read_text(encoding="utf-8"))["roles"]) == OWNER_ROLES
    assert set(dash_auth.security_decision_roles()) == OWNER_ROLES


def test_the_role_list_has_its_packaged_twin():
    twin = ROOT / "icdev" / "data" / "args" / "security_decision_roles.yaml"
    assert twin.read_bytes() == ARGS.read_bytes()


@pytest.mark.parametrize("text", [None, "roles: isso\n", "roles: []\n", "- isso\n", "roles: [isso, 3]\n"])
def test_a_missing_or_malformed_list_fails_closed(tmp_path, text):
    path = tmp_path / "roles.yaml"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    assert dash_auth.security_decision_roles(path) == ()


# ── apps ────────────────────────────────────────────────────────────────────

def _jwt_app(bp, prefix, name):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    install_api_v1_auth_middleware(app)
    app.register_blueprint(bp, url_prefix=prefix, name=name)
    return app.test_client()


def _session_app(bp, name, user):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    app.register_blueprint(bp, name=name)
    return app.test_client()


def _bearer(sub, role):
    return {"Authorization": f"Bearer {issue_access_token(sub=sub, role=role)['token']}"}


# ── POA&M /decision ─────────────────────────────────────────────────────────

TARGET = {"finding_hash": "fh1", "canvas_source": "c", "rule_id": "r", "severity": "high",
          "title": "t", "affected_entity": "e"}


def _poam_decide(client, path, headers=None):
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    with patch.object(poam, "aggregate_findings", return_value=[TARGET]), \
            patch.object(poam, "_get_db", return_value=conn), \
            patch.object(poam, "_audit_decision") as audit:
        resp = client.post(path, json={"decision": "accepted_risk", "rationale": "r"},
                           headers=headers or {})
    return resp, (audit.call_args.args[3] if audit.called else None)


@pytest.mark.parametrize("role", sorted(OWNER_ROLES))
def test_poam_an_owner_role_decides_over_jwt(role):
    client = _jwt_app(poam.poam_api, "/api/v1/poam", "poam_r2e_v1")
    resp, decider = _poam_decide(client, "/api/v1/poam/fh1/decision", _bearer("alice", role))
    assert resp.status_code == 200 and decider == "alice"


@pytest.mark.parametrize("role", ["developer", "pm", "user", "reviewer"])
def test_poam_another_role_is_403(role):
    client = _jwt_app(poam.poam_api, "/api/v1/poam", "poam_r2e_v1")
    resp, decider = _poam_decide(client, "/api/v1/poam/fh1/decision", _bearer("alice", role))
    assert resp.status_code == 403 and decider is None


def test_poam_a_session_isso_decides_and_a_session_developer_cannot():
    ok, decider = _poam_decide(_session_app(poam.poam_api, "poam_r2e_s1",
                                            {"id": "bob", "role": "isso"}), "/api/poam/fh1/decision")
    assert ok.status_code == 200 and decider == "bob"
    no, _ = _poam_decide(_session_app(poam.poam_api, "poam_r2e_s2",
                                      {"id": "dan", "role": "developer"}), "/api/poam/fh1/decision")
    assert no.status_code == 403


def test_poam_no_identity_is_401():
    resp, _ = _poam_decide(_jwt_app(poam.poam_api, "/api/v1/poam", "poam_r2e_v1"),
                           "/api/v1/poam/fh1/decision")
    assert resp.status_code == 401


# ── NDC SOP /approve and /reject ────────────────────────────────────────────

def _sop_decide(client, path, action, headers=None, author="erin", submitter="frank"):
    fn = {"approve": "approve_sop", "reject": "reject_sop"}[action]
    history = [{"action": "created", "actor": author}, {"action": "submitted", "actor": submitter}]
    with patch.object(ndc_sops.sops_mod, "get_sop", return_value={"sop_id": "s1", "author": author,
                                                                   "status": "review"}), \
            patch.object(ndc_sops.sops_mod, "get_approval_history", return_value=history), \
            patch.object(ndc_sops.sops_mod, fn, return_value={"sop_id": "s1"}) as m:
        resp = client.post(f"{path}/s1/{action}", json={"comment": "c"}, headers=headers or {})
    return resp, (m.call_args.kwargs.get("approver") if m.called else None)


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_sop_an_owner_role_decides_and_is_recorded(action):
    client = _jwt_app(ndc_sops.ndc_sops_api, "/api/v1/ndc/sops", "sops_r2e_v1")
    resp, decider = _sop_decide(client, "/api/v1/ndc/sops", action, _bearer("alice", "ciso"))
    assert resp.status_code == 200 and decider == "alice"


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_sop_another_role_is_403(action):
    client = _jwt_app(ndc_sops.ndc_sops_api, "/api/v1/ndc/sops", "sops_r2e_v1")
    resp, decider = _sop_decide(client, "/api/v1/ndc/sops", action, _bearer("alice", "developer"))
    assert resp.status_code == 403 and decider is None


@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize("who", ["author", "submitter"])
def test_sop_no_self_approval_even_as_admin(action, who):
    client = _jwt_app(ndc_sops.ndc_sops_api, "/api/v1/ndc/sops", "sops_r2e_v1")
    me = "erin" if who == "author" else "frank"
    resp, decider = _sop_decide(client, "/api/v1/ndc/sops", action, _bearer(me, "admin"))
    assert resp.status_code == 403 and decider is None


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_sop_no_identity_is_401(action):
    client = _jwt_app(ndc_sops.ndc_sops_api, "/api/v1/ndc/sops", "sops_r2e_v1")
    resp, _ = _sop_decide(client, "/api/v1/ndc/sops", action)
    assert resp.status_code == 401
