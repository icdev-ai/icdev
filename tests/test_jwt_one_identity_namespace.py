# CUI // SP-CTI
"""One identity namespace: a JWT's subject is the dashboard_users row id (R6).

Dashboard sessions identify a user by ``dashboard_users.id`` (a UUID); JWTs from
``/api/v1/auth/token`` carried the ``ICDEV_DEV_USERS`` username in ``sub``. Every
identity check compares strings, so the SAME person was two people: author an SOP
through the dashboard session (recorded as the UUID), then approve it with a JWT
(recorded as the username) -- and R2e's two-person rule saw two different people.
The JWT's role was also invented ("admin" if the username is "admin", else "user")
rather than the role an admin assigned.

Now ``/auth/token`` resolves the authenticated name to its ``dashboard_users`` row
(``ICDEV_DEV_USERS`` names are dashboard_users emails): ``sub`` is the row id and
``role`` the row's role. A name with no row is refused (401), except in dev mode,
which keeps the legacy username subject; an inactive row is refused even in dev mode.
"""
from __future__ import annotations

from unittest.mock import patch

import jwt as pyjwt
import pytest
from flask import Flask

from tools.dashboard.api import auth as api_auth
from tools.dashboard.api import ndc_sops

ALICE = {"id": "u-alice-uuid", "email": "alice@x.mil", "role": "isso", "status": "active"}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("ICDEV_DEV_USERS", "alice@x.mil:pw,ghost@x.mil:pw")
    monkeypatch.delenv("ICDEV_DEV_MODE", raising=False)


def _rows(email):
    return {"alice@x.mil": ALICE,
            "inactive@x.mil": {**ALICE, "id": "u-in", "email": "inactive@x.mil", "status": "suspended"}}.get(email)


def _token(username, password="pw"):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    app.register_blueprint(api_auth.auth_api, url_prefix="/api/v1")
    with patch("tools.dashboard.auth.get_user_by_email", side_effect=_rows):
        return app.test_client().post("/api/v1/auth/token", json={"username": username, "password": password})


def _claims(resp):
    return pyjwt.decode(resp.get_json()["access"]["token"], options={"verify_signature": False})


def test_the_subject_is_the_dashboard_row_id_and_the_role_is_the_rows():
    resp = _token("alice@x.mil")
    assert resp.status_code == 200
    claims = _claims(resp)
    assert claims["sub"] == "u-alice-uuid" and claims["role"] == "isso"
    assert resp.get_json()["user"] == {"sub": "u-alice-uuid", "role": "isso"}


def test_a_name_with_no_dashboard_row_is_refused():
    assert _token("ghost@x.mil").status_code == 401


def test_in_dev_mode_a_name_with_no_row_keeps_the_legacy_subject(monkeypatch):
    monkeypatch.setenv("ICDEV_DEV_MODE", "true")
    resp = _token("ghost@x.mil")
    assert resp.status_code == 200 and _claims(resp)["sub"] == "ghost@x.mil"


@pytest.mark.parametrize("dev_mode", ["", "true"])
def test_an_inactive_row_is_refused_even_in_dev_mode(monkeypatch, dev_mode):
    monkeypatch.setenv("ICDEV_DEV_USERS", "inactive@x.mil:pw")
    monkeypatch.setenv("ICDEV_DEV_MODE", dev_mode)
    assert _token("inactive@x.mil").status_code == 401


def test_the_refresh_token_carries_the_same_subject():
    resp = _token("alice@x.mil")
    refresh = pyjwt.decode(resp.get_json()["refresh"]["token"], options={"verify_signature": False})
    assert refresh["sub"] == "u-alice-uuid"


def test_someone_who_authored_by_session_cannot_approve_by_jwt():
    """The reviewer's red test: one person, two logins, one identity."""
    token = _claims(_token("alice@x.mil"))  # proves the subject is the row id
    assert token["sub"] == ALICE["id"]

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    api_auth.install_api_v1_auth_middleware(app)
    app.register_blueprint(ndc_sops.ndc_sops_api, url_prefix="/api/v1/ndc/sops", name="sops_r6")
    bearer = api_auth.issue_access_token(sub=token["sub"], role=token["role"])["token"]
    # alice authored s1 through her dashboard session, so the history holds her row id
    history = [{"action": "created", "actor": ALICE["id"]}, {"action": "submitted", "actor": "frank"}]
    with patch.object(ndc_sops.sops_mod, "get_sop", return_value={"sop_id": "s1", "author": ALICE["id"],
                                                                   "status": "review"}), \
            patch.object(ndc_sops.sops_mod, "get_approval_history", return_value=history), \
            patch.object(ndc_sops.sops_mod, "approve_sop") as approve:
        resp = app.test_client().post("/api/v1/ndc/sops/s1/approve", json={},
                                      headers={"Authorization": f"Bearer {bearer}"})
    assert resp.status_code == 403 and not approve.called


def test_get_user_by_email_exists_beside_get_user_by_id():
    from tools.dashboard import auth as dash_auth
    assert callable(getattr(dash_auth, "get_user_by_email", None))


# ── refresh re-checks the row (reviewer round 10) ───────────────────────────
# /auth/refresh re-issued from the refresh token's own sub/role, so a user
# deactivated or re-roled after login kept getting access tokens for 7 days.

def _refresh(refresh_token, row):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    app.register_blueprint(api_auth.auth_api, url_prefix="/api/v1")
    with patch("tools.dashboard.auth.get_user_by_id", return_value=row):
        return app.test_client().post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})


def _alice_refresh_token():
    return _token("alice@x.mil").get_json()["refresh"]["token"]


def test_a_deactivated_user_cannot_refresh():
    resp = _refresh(_alice_refresh_token(), {**ALICE, "status": "suspended"})
    assert resp.status_code == 401


def test_a_deleted_user_cannot_refresh():
    assert _refresh(_alice_refresh_token(), None).status_code == 401


def test_a_re_roled_user_refreshes_into_the_new_role():
    resp = _refresh(_alice_refresh_token(), {**ALICE, "role": "developer"})
    assert resp.status_code == 200
    access = pyjwt.decode(resp.get_json()["access"]["token"], options={"verify_signature": False})
    assert access["sub"] == ALICE["id"] and access["role"] == "developer"


def test_in_dev_mode_a_legacy_subject_still_refreshes(monkeypatch):
    monkeypatch.setenv("ICDEV_DEV_MODE", "true")
    legacy = _token("ghost@x.mil").get_json()["refresh"]["token"]
    resp = _refresh(legacy, None)
    assert resp.status_code == 200
