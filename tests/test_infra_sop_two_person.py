# CUI // SP-CTI
"""Infra-canvas SOPs: authorship is recorded, and authors may not decide (R2f-2).

R2f (#2717) made an infra SOP's approve/reject need a security-decision role and
audited the verified decider. The two-person rule R2e applies to NDC SOPs could not be
applied here: ``idc_sops`` recorded nobody as author or editor (``owner``/``reviewer``/
``approver`` are designations typed into a form). Now:

* ``idc_sop_authorship`` (append-only) gets a row per create and per update, naming the
  VERIFIED user (``authenticated_user_id()``, never a body field); a create or update
  with no verified identity is refused 401;
* an approve/reject transition is refused 403 for anyone who ever created or updated
  that SOP -- admin included.
SOPs that existed before this change have no authorship rows: their authors are unknown,
so the rule cannot refuse anyone for them (recorded in the schema comment).
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from flask import Flask, g

from tools.infra_canvas import blueprint as infra
from tools.infra_canvas import sops


def _client(user):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        if user:
            g.current_user = user

    app.register_blueprint(infra.infra_bp)
    return app.test_client()


# ── authorship is recorded from the verified user ───────────────────────────

def _authorship_inserts(conn):
    return [c.args for c in conn.execute.call_args_list
            if "INSERT INTO idc_sop_authorship" in c.args[0]]


def test_create_records_the_verified_author():
    conn = MagicMock()
    with patch.object(sops, "_get_conn", return_value=conn), \
            patch.object(sops, "get_sop_by_id", return_value={"id": "s1"}):
        sops.create_sop({"title": "t", "actor": "mallory"}, actor="bob")
    (sql, params), = _authorship_inserts(conn)
    assert "bob" in params and "created" in params and "mallory" not in params


def test_update_records_the_verified_editor():
    conn = MagicMock()
    existing = {"id": "s1", "status": "draft", "title": "t", "category": "general", "description": "",
                "purpose": "", "scope": "", "steps": [], "version": "1.0", "owner": "", "reviewer": "",
                "approver": "", "effective_date": "", "review_interval_days": 365,
                "nist_controls": [], "tags": [], "classification": "CUI"}
    with patch.object(sops, "_get_conn", return_value=conn), \
            patch.object(sops, "get_sop_by_id", return_value=existing):
        sops.update_sop("s1", {"title": "t2"}, actor="carol")
    (sql, params), = _authorship_inserts(conn)
    assert "carol" in params and "updated" in params


@pytest.mark.parametrize("method,path,fn", [
    ("post", "/infra/api/sops", "create_sop"),
    ("put", "/infra/api/sops/s1", "update_sop"),
])
def test_the_routes_pass_the_verified_user_never_a_body_field(method, path, fn):
    with patch.object(sops, fn, return_value={"id": "s1"}) as m:
        resp = getattr(_client({"id": "bob", "role": "developer"}), method)(
            path, json={"title": "t", "actor": "mallory", "owner": "x"})
    assert resp.status_code in (200, 201)
    assert m.call_args.kwargs["actor"] == "bob"


@pytest.mark.parametrize("method,path,fn", [
    ("post", "/infra/api/sops", "create_sop"),
    ("put", "/infra/api/sops/s1", "update_sop"),
])
def test_a_write_with_no_verified_identity_is_401(method, path, fn):
    with patch.object(sops, fn) as m:
        resp = getattr(_client(None), method)(path, json={"title": "t"})
    assert resp.status_code == 401 and not m.called


# ── the two-person rule on decisions ────────────────────────────────────────

def _decide(user, status, contributors):
    with patch.object(sops, "contributors", return_value=set(contributors)), \
            patch.object(sops, "transition_status", return_value={"id": "s1", "status": status}) as tr, \
            patch("tools.audit.audit_logger.log_event"):
        resp = _client(user).post("/infra/api/sops/s1/transition", json={"status": status})
    return resp, tr


@pytest.mark.parametrize("status", ["approved", "rejected"])
@pytest.mark.parametrize("who", ["author", "editor"])
def test_an_author_or_editor_cannot_decide_even_as_admin(status, who):
    me = {"author": "erin", "editor": "gina"}[who]
    resp, tr = _decide({"id": me, "role": "admin"}, status, {"erin", "gina"})
    assert resp.status_code == 403 and not tr.called


@pytest.mark.parametrize("status", ["approved", "rejected"])
def test_someone_else_with_a_decision_role_decides(status):
    resp, tr = _decide({"id": "bob", "role": "isso"}, status, {"erin", "gina"})
    assert resp.status_code == 200 and tr.called


def test_submitting_for_review_is_not_a_decision():
    resp, tr = _decide({"id": "erin", "role": "developer"}, "pending_review", {"erin"})
    assert resp.status_code == 200 and tr.called


def test_contributors_reads_the_authorship_log():
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = [{"actor": "erin"}, {"actor": "gina"}]
    with patch.object(sops, "_get_conn", return_value=conn):
        assert sops.contributors("s1") == {"erin", "gina"}


def test_the_authorship_table_is_append_only_in_the_guard():
    from pathlib import Path
    hook = Path(__file__).resolve().parents[1] / ".claude" / "hooks" / "pre_tool_use.py"
    assert '"idc_sop_authorship"' in hook.read_text(encoding="utf-8")
