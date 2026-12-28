# CUI // SP-CTI
"""Canvas SOP approve/reject: a security-decision role, and the verified decider (R15).

R2e (#2715) and R2f (#2717) gated NDC and infra SOP decisions. Four more canvases had the
hole: boundary, observability and security_canvas took ``approved_by``/``rejected_by``
from the REQUEST BODY (any caller approves under any name), migration took the session
user but had no role gate, and none of the four restricted WHO may decide. (pipeline
already derives the approver server-side behind an elevated-role gate.)

Now each /approve and /reject requires a role from ``args/security_decision_roles.yaml``
(``require_role(..., jwt=True)``, R2e's mechanism) and records the VERIFIED decider
(``authenticated_user_id()``); body identity fields are ignored.
"""
from __future__ import annotations

import importlib
from unittest.mock import patch

import pytest
from flask import Flask, g

FORGED = "mallory-chose-this"

# (canvas, blueprint factory, url prefix, store module, returns a tuple?)
CANVASES = [
    ("boundary", "tools.boundary_canvas.blueprint", "create_boundary_blueprint", "/boundary",
     "tools.boundary_canvas.sops", True),
    ("migration", "tools.migration_canvas.blueprint", "create_migration_blueprint", "/migration-canvas",
     "tools.migration_canvas.sops", True),  # svc-fu-30: now (sop, err) like its siblings
    ("observability", "tools.observability_canvas.blueprint", "create_observability_blueprint",
     "/observability", "tools.observability_canvas.sops", True),
    ("security", "tools.security_canvas.blueprint", "create_security_blueprint", "/security",
     "tools.security_canvas.sops", True),
]
IDS = [c[0] for c in CANVASES]


def _client(bp_module, factory, prefix, user):
    mod = importlib.import_module(bp_module)
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    app.register_blueprint(getattr(mod, factory)(), url_prefix=prefix, name=f"r15_{factory}")
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = (user or {}).get("id", "session-user")
    return client, mod


def _decide(canvas, action, user):
    _, bp_module, factory, prefix, store, as_tuple = canvas
    client, bp_mod = _client(bp_module, factory, prefix, user)
    store_mod = importlib.import_module(store)
    fn = f"{action}_sop"
    result = ({"id": "s1"}, None) if as_tuple else {"id": "s1"}
    with patch.object(store_mod, fn, return_value=result) as m:
        # R15-2: the two-person rule reads the authorship log; nobody authored "s1".
        extra = [patch.object(store_mod, "contributors", return_value=set())]
        extra += [patch.object(bp_mod, fn, m)] if hasattr(bp_mod, fn) else []
        for p in extra:
            p.start()
        try:
            resp = client.post(f"{prefix}/api/sops/s1/{action}",
                               json={"reason": "r", "approved_by": FORGED, "rejected_by": FORGED})
        finally:
            for p in extra:
                p.stop()
    return resp, m


@pytest.mark.parametrize("canvas", CANVASES, ids=IDS)
@pytest.mark.parametrize("action", ["approve", "reject"])
def test_a_decision_role_decides_as_the_verified_user(canvas, action):
    resp, m = _decide(canvas, action, {"id": "bob", "role": "isso"})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    kw = m.call_args.kwargs
    who = kw.get("approved_by") if action == "approve" else kw.get("rejected_by", "bob")
    assert who == "bob" and FORGED not in str(m.call_args)


@pytest.mark.parametrize("canvas", CANVASES, ids=IDS)
@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize("role", ["developer", "pm"])
def test_another_role_is_403(canvas, action, role):
    resp, m = _decide(canvas, action, {"id": "dan", "role": role})
    assert resp.status_code == 403 and not m.called


@pytest.mark.parametrize("canvas", CANVASES, ids=IDS)
@pytest.mark.parametrize("action", ["approve", "reject"])
def test_no_verified_identity_is_401(canvas, action):
    resp, m = _decide(canvas, action, None)
    assert resp.status_code == 401 and not m.called
