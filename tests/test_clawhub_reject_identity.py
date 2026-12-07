# CUI // SP-CTI
"""ClawHub reject/revoke and import record the signed-in person, never the body (R20).

``/api/clawhub/promote`` already took its promoter from the signed-in, named ISSO or
administrator (icx-sec-01). Its neighbours did not:
- ``/reject`` took ``rejected_by`` from the body (default ``dashboard-user``);
- ``/revoke`` took ``revoked_by`` from the body (default ``dashboard-isso``);
- ``/import`` and ``/bulk-import`` took ``imported_by`` from the body.
Any caller could decide under any name. Now reject and revoke pass the same
``_promoter`` gate as promote, and the imports record the signed-in principal.
"""
from __future__ import annotations

import pytest
from flask import Flask, g

FORGED = "someone-else"

PEOPLE = {"u-isso": {"id": "u-isso", "role": "isso", "created_by": "test-admin"},
          "u-dev": {"id": "u-dev", "role": "developer", "created_by": "test-admin"},
          "u-envadmin": {"id": "u-envadmin", "role": "admin", "created_by": "env_bootstrap"}}


@pytest.fixture()
def claw(monkeypatch):
    from tools.dashboard import auth
    from tools.dashboard.api import clawhub as mod
    from tools.marketplace import openclaw_bridge as bridge

    monkeypatch.setattr(auth, "get_user_by_id", lambda uid, tenant_id=None: PEOPLE.get(str(uid)))
    calls = []
    monkeypatch.setattr(bridge, "reject_import", lambda iid, by, reason: calls.append(("reject", iid, by)) or {"ok": 1})
    monkeypatch.setattr(bridge, "revoke_import", lambda iid, by, reason: calls.append(("revoke", iid, by)) or {"ok": 1})
    monkeypatch.setattr(bridge, "fetch_and_import",
                        lambda slug, tenant, by: calls.append(("import", slug, by)) or {"success": True})

    def client(user):
        app = Flask(__name__)
        app.config["TESTING"] = True

        @app.before_request
        def _auth():
            if user is not None:
                g.current_user = dict(user)

        app.register_blueprint(mod.clawhub_api)
        return app.test_client()

    return client, calls


@pytest.mark.parametrize("action,key", [("reject", "rejected_by"), ("revoke", "revoked_by")])
def test_a_named_isso_decides_as_themselves(claw, action, key):
    client, calls = claw
    r = client({"id": "u-isso", "role": "isso"}).post(f"/api/clawhub/{action}",
                                                      json={"import_id": "i1", key: FORGED})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert calls == [(action, "i1", "u-isso")]


@pytest.mark.parametrize("action", ["reject", "revoke"])
@pytest.mark.parametrize("who,status", [
    (None, 401),
    ({"id": "u-dev", "role": "developer"}, 403),
    ({"id": "u-envadmin", "role": "admin"}, 403),
    ({"id": "agent:helper", "role": "admin"}, 403),
], ids=["anonymous", "developer", "shared_account", "agent"])
def test_anyone_else_is_refused(claw, action, who, status):
    client, calls = claw
    r = client(who).post(f"/api/clawhub/{action}", json={"import_id": "i1"})
    assert r.status_code == status
    assert calls == []


@pytest.mark.parametrize("path,body", [
    ("/api/clawhub/import", {"slug": "s1", "imported_by": FORGED}),
    ("/api/clawhub/bulk-import", {"slugs": ["s1"], "imported_by": FORGED}),
])
def test_the_importer_is_the_signed_in_principal(claw, path, body):
    client, calls = claw
    assert client({"id": "u-dev", "role": "developer"}).post(path, json=body).status_code == 200
    assert calls == [("import", "s1", "u-dev")]
    calls.clear()
    assert client(None).post(path, json=body).status_code == 401
    assert calls == []


# ── R31: trust, rate and install-to-project ─────────────────────────────────

@pytest.mark.parametrize("path,body", [
    ("/api/clawhub/trust", {"import_id": "i1", "trust_score": 1.0}),
    ("/api/clawhub/rate", {"import_id": "i1", "rating": 5}),
    ("/api/clawhub/install-to-project", {"import_id": "i1"}),
])
@pytest.mark.parametrize("who,status", [
    (None, 401),
    ({"id": "u-dev", "role": "developer"}, 403),
    ({"id": "u-envadmin", "role": "admin"}, 403),
], ids=["anonymous", "developer", "shared_account"])
def test_trust_rate_and_install_need_a_named_isso_or_admin(claw, monkeypatch, path, body, who, status):
    client, _calls = claw
    from tools.marketplace import openclaw_bridge as bridge
    touched = []
    monkeypatch.setattr(bridge, "_get_db", lambda: touched.append(1))
    r = client(who).post(path, json=body)
    assert r.status_code == status
    assert touched == []
