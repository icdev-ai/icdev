# CUI // SP-CTI
"""Infra-canvas SOP approve/reject: a declared role, and the verified decider recorded (R2f).

``POST /infra/api/sops/<id>/transition`` moved an SOP to ``approved`` or ``rejected``
for ANY authenticated user, and the ``actor`` it accepted in the body was ignored --
``transition_status`` never stored it -- so no decider was recorded anywhere. That is
the R2e hole on the second SOP surface. (The ``approver`` field on create/update is a
designation -- "CTO / ISSO" in the seeds -- not a caller identity, and is unchanged.)

Now a transition to ``approved``/``rejected`` needs a role from
``args/security_decision_roles.yaml`` (the same ``require_role(..., jwt=True)`` as R2e),
and the verified decider -- never the body ``actor`` -- is written to the audit trail
(``approval_granted`` / ``approval_denied``). Submitting for review and archiving stay
open to any authenticated user. The two-person rule needs a record of who authored an
infra SOP, which ``idc_sops`` does not keep; that is a separate item.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from flask import Flask, g

from tools.infra_canvas import blueprint as infra
from tools.infra_canvas import sops as infra_sops


def _client(user):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    app.register_blueprint(infra.infra_bp)
    return app.test_client()


def _transition(user, status, body_actor="mallory-chose-this"):
    # R2f-2: decisions also check the authorship log; nobody here authored s1.
    with patch.object(infra_sops, "transition_status",
                      return_value={"id": "s1", "status": status}) as tr, \
            patch.object(infra_sops, "contributors", return_value=set()), \
            patch("tools.audit.audit_logger.log_event") as audit:
        resp = _client(user).post("/infra/api/sops/s1/transition",
                                  json={"status": status, "actor": body_actor})
    return resp, tr, audit


@pytest.mark.parametrize("status,event", [("approved", "approval_granted"),
                                          ("rejected", "approval_denied")])
def test_a_decision_role_decides_and_the_verified_decider_is_audited(status, event):
    resp, tr, audit = _transition({"id": "bob", "role": "isso"}, status)
    assert resp.status_code == 200 and tr.called
    kw = audit.call_args.kwargs
    assert kw["event_type"] == event and kw["actor"] == "bob"
    assert "mallory-chose-this" not in str(audit.call_args)


@pytest.mark.parametrize("status", ["approved", "rejected"])
@pytest.mark.parametrize("role", ["developer", "pm", "reviewer"])
def test_another_role_is_403_and_nothing_changes(status, role):
    resp, tr, audit = _transition({"id": "dan", "role": role}, status)
    assert resp.status_code == 403 and not tr.called and not audit.called


@pytest.mark.parametrize("status", ["approved", "rejected"])
def test_no_identity_is_401(status):
    resp, tr, _ = _transition(None, status)
    assert resp.status_code == 401 and not tr.called


@pytest.mark.parametrize("status", ["pending_review", "archived"])
def test_submitting_and_archiving_stay_open_to_an_authenticated_user(status):
    resp, tr, audit = _transition({"id": "dan", "role": "developer"}, status)
    assert resp.status_code == 200 and tr.called and not audit.called


def test_the_body_actor_is_not_passed_on():
    _, tr, _ = _transition({"id": "bob", "role": "isso"}, "approved")
    assert "mallory-chose-this" not in str(tr.call_args)
