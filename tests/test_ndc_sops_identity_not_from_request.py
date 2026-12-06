# CUI // SP-CTI
"""NDC SOP authorship, submission and approval record the VERIFIED user (R2c).

``tools/dashboard/api/ndc_sops.py`` took every identity from the request:
``_actor_from_request`` read the Flask session's ``user`` key (never set -- the login
stores ``user_id``), then the ``X-ICDEV-User`` header, then the body's ``actor``; and
the routes let the body override even that: ``author`` on create, ``submitted_by`` on
submit, ``approver`` on approve/reject, ``actor`` on deprecate and PATCH. PATCH also
passed ``approver`` straight into ``sops.update_sop``, which writes it as a column. So
any authenticated caller could approve an SOP, or stamp any approver on it, under any
name. Mounted at ``/api/ndc/sops`` and ``/api/v1/ndc/sops``.

Now every identity is ``tools.dashboard.auth.authenticated_user_id()``; identity fields
in the body are ignored (PATCH drops them), and a write with no verified identity is
401. The designated ``reviewer`` on submit stays a body field: it names who should
review, not who is calling.
"""
from __future__ import annotations

import inspect
from unittest.mock import patch

import pytest
from flask import Flask, g

from tools.dashboard.api import ndc_sops
from tools.dashboard.api.auth import install_api_v1_auth_middleware, issue_access_token

FORGED = "mallory-chose-this"
SPOOF_HEADERS = {"X-ICDEV-User": FORGED}


def _session_app(user_id):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user_id:
            g.current_user = {"id": user_id, "role": "admin"}

    app.register_blueprint(ndc_sops.ndc_sops_api, name="ndc_sops_legacy_test")
    return app.test_client()


def _jwt_client():
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    install_api_v1_auth_middleware(app)
    app.register_blueprint(ndc_sops.ndc_sops_api, url_prefix="/api/v1/ndc/sops",
                           name="ndc_sops_v1_test")
    return app.test_client()


SOP = {"sop_id": "s1", "status": "review"}

# (route, method, body, sops_mod function, kwarg that carries the identity)
CASES = [
    ("", "post", {"title": "t", "category": "c", "author": FORGED, "actor": FORGED}, "create_sop", "author"),
    ("/s1/submit", "post", {"reviewer": "rev", "submitted_by": FORGED, "actor": FORGED}, "submit_for_review", "submitted_by"),
    ("/s1/approve", "post", {"approver": FORGED, "actor": FORGED}, "approve_sop", "approver"),
    ("/s1/reject", "post", {"comment": "no", "approver": FORGED}, "reject_sop", "approver"),
    ("/s1/deprecate", "post", {"actor": FORGED}, "deprecate_sop", "actor"),
    ("/s1", "delete", None, "delete_sop", "actor"),
]


# Since R2e, approve/reject also look the SOP up to refuse self-approval; the author
# and submitter here are neither of the deciders these tests use.
NOT_ME = {"author": "erin"}
HISTORY = [{"action": "submitted", "actor": "frank"}]


def _call(client, prefix, route, method, body, fn):
    with patch.object(ndc_sops.sops_mod, fn, return_value={"ok": True, **SOP}) as m, \
            patch.object(ndc_sops.sops_mod, "get_sop", return_value={**SOP, **NOT_ME}), \
            patch.object(ndc_sops.sops_mod, "get_approval_history", return_value=HISTORY):
        kwargs = {"headers": SPOOF_HEADERS}
        if body is not None:
            kwargs["json"] = body
        resp = getattr(client, method)(prefix + route, **kwargs)
    return resp, m


@pytest.mark.parametrize("route,method,body,fn,kw", CASES, ids=[c[3] for c in CASES])
def test_session_user_is_recorded_not_header_or_body(route, method, body, fn, kw):
    resp, m = _call(_session_app("bob"), "/api/ndc/sops", route, method, body, fn)
    assert resp.status_code in (200, 201), resp.get_data(as_text=True)
    assert m.call_args.kwargs[kw] == "bob"


@pytest.mark.parametrize("route,method,body,fn,kw", CASES, ids=[c[3] for c in CASES])
def test_jwt_subject_is_recorded_not_header_or_body(route, method, body, fn, kw):
    # isso: since R2e only a security-decision role may approve/reject
    token = issue_access_token(sub="alice", role="isso")["token"]
    client = _jwt_client()
    with patch.object(ndc_sops.sops_mod, fn, return_value={"ok": True, **SOP}) as m, \
            patch.object(ndc_sops.sops_mod, "get_sop", return_value={**SOP, **NOT_ME}), \
            patch.object(ndc_sops.sops_mod, "get_approval_history", return_value=HISTORY):
        kwargs = {"headers": {**SPOOF_HEADERS, "Authorization": f"Bearer {token}"}}
        if body is not None:
            kwargs["json"] = body
        resp = getattr(client, method)("/api/v1/ndc/sops" + route, **kwargs)
    assert resp.status_code in (200, 201), resp.get_data(as_text=True)
    assert m.call_args.kwargs[kw] == "alice"


def test_patch_cannot_stamp_an_approver_or_actor():
    with patch.object(ndc_sops.sops_mod, "update_sop", return_value=SOP) as m:
        resp = _session_app("bob").patch("/api/ndc/sops/s1", headers=SPOOF_HEADERS,
                                          json={"title": "new", "approver": FORGED, "actor": FORGED,
                                                "author": FORGED})
    assert resp.status_code == 200
    fields = m.call_args.kwargs
    assert "approver" not in fields and "author" not in fields
    assert fields["actor"] == "bob" and fields["title"] == "new"


def test_submit_keeps_the_designated_reviewer_from_the_body():
    with patch.object(ndc_sops.sops_mod, "submit_for_review", return_value=SOP) as m:
        _session_app("bob").post("/api/ndc/sops/s1/submit", json={"reviewer": "carol"})
    assert m.call_args.kwargs["reviewer"] == "carol"


@pytest.mark.parametrize("route,method,body,fn,kw", CASES, ids=[c[3] for c in CASES])
def test_no_verified_identity_is_401(route, method, body, fn, kw):
    resp, m = _call(_session_app(None), "/api/ndc/sops", route, method, body, fn)
    assert resp.status_code == 401 and not m.called


def test_reads_stay_open_to_the_auth_layer_in_front():
    with patch.object(ndc_sops.sops_mod, "list_sops", return_value=[]):
        assert _session_app(None).get("/api/ndc/sops").status_code == 200


def test_no_identity_from_the_request_anywhere_in_the_module():
    src = inspect.getsource(ndc_sops)
    # Reads from the REQUEST body. (R2e's self-approval check reads ``actor`` from the
    # stored approval history, which is data, not a claim -- hence ``data.get``.)
    for needle in ('"X-ICDEV-User"', 'data.get("author")', 'data.get("approver")',
                   'data.get("submitted_by")', 'data.get("actor")', 'setdefault("actor"',
                   'body.get("actor")'):
        assert needle not in src, needle
