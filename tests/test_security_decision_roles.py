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

import inspect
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


@pytest.mark.parametrize("text", [
    None, "roles: isso\n", "roles: []\n", "- isso\n", "roles: [isso, 3]\n",
    "roles: [isso\n",                              # yaml ParserError
    "roles: !!python/object/apply:os.getcwd []\n",  # yaml ConstructorError (safe_load)
], ids=["missing", "string", "empty", "toplist", "nonstring", "parser_error", "constructor_error"])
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

def _sop_decide(client, path, action, headers=None, author="erin", submitter="frank", editor="gina"):
    fn = {"approve": "approve_sop", "reject": "reject_sop"}[action]
    history = [{"action": "created", "actor": author}, {"action": "updated", "actor": editor},
               {"action": "submitted", "actor": submitter}]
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
@pytest.mark.parametrize("who", ["author", "submitter", "editor"])
def test_sop_no_self_approval_even_as_admin(action, who):
    """Two-person rule: anyone who authored content -- the author, a submitter, or an
    editor (an ``updated`` entry) -- may not decide it (reviewer round 8)."""
    client = _jwt_app(ndc_sops.ndc_sops_api, "/api/v1/ndc/sops", "sops_r2e_v1")
    me = {"author": "erin", "submitter": "frank", "editor": "gina"}[who]
    resp, decider = _sop_decide(client, "/api/v1/ndc/sops", action, _bearer(me, "admin"))
    assert resp.status_code == 403 and decider is None


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_sop_no_identity_is_401(action):
    client = _jwt_app(ndc_sops.ndc_sops_api, "/api/v1/ndc/sops", "sops_r2e_v1")
    resp, _ = _sop_decide(client, "/api/v1/ndc/sops", action)
    assert resp.status_code == 401


# ── no identity from the request, in ANY form (moved from the R2c file; reviewer round 8) ──

IDENTITY_KEYS = {"author", "approver", "submitted_by", "actor", "X-ICDEV-User"}


def _request_identity_reads(tree):
    """Every ``X.get("<identity key>")`` / ``X["<identity key>"]`` /
    ``X.setdefault("<identity key>", ...)`` where X is ``request...`` or a name assigned
    from an expression that reads ``request`` -- in ANY form (body, args, form, headers,
    json). History rows from ``sops_mod`` are data, not claims, and are not flagged."""
    import ast

    def mentions_request(node):
        return any(isinstance(n, ast.Name) and n.id == "request" for n in ast.walk(node))

    tainted = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and mentions_request(node.value):
            tainted |= {t.id for t in node.targets if isinstance(t, ast.Name)}

    def from_request(node):
        return mentions_request(node) or (isinstance(node, ast.Name) and node.id in tainted)

    hits = []
    for node in ast.walk(tree):
        key, base = None, None
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("get", "setdefault", "pop") and node.args
                and isinstance(node.args[0], ast.Constant)):
            key, base = node.args[0].value, node.func.value
        elif (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load)
              and isinstance(node.slice, ast.Constant)):
            # a READ; writing the verified identity (data["actor"] = ...) is the fix
            key, base = node.slice.value, node.value
        if key in IDENTITY_KEYS and base is not None and from_request(base):
            hits.append(f"line {node.lineno}: {key}")
    return hits


def test_no_identity_from_the_request_anywhere_in_the_module():
    """Breadth restored (reviewer round 8): any request read of an identity key, in any
    form, fails -- not only the ``data.get`` spellings."""
    import ast
    src = inspect.getsource(ndc_sops)
    assert '"X-ICDEV-User"' not in src
    assert _request_identity_reads(ast.parse(src)) == []


@pytest.mark.parametrize("snippet", [
    'data = request.get_json() or {}\nx = data.get("approver")\n',
    'x = request.json["author"]\n',
    'x = request.args.get("actor")\n',
    'x = request.form["submitted_by"]\n',
    'x = request.headers.get("X-ICDEV-User")\n',
    'body = request.get_json(silent=True)\nbody.setdefault("actor", "me")\n',
])
def test_the_pin_catches_every_request_form(snippet):
    import ast
    assert _request_identity_reads(ast.parse(snippet)), snippet


def test_the_pin_allows_stored_history():
    import ast
    src = 'rows = sops_mod.get_approval_history(s)\nwho = {h.get("actor") for h in rows}\n'
    assert _request_identity_reads(ast.parse(src)) == []
