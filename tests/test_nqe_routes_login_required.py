# CUI // SP-CTI
"""Every NQE API route requires a verified user (round 19).

The NQE routes -- translate, explain, run (which executes a query against the network
model), collections, audit-log (which writes audit rows) and cross-validate -- carried no
``nc_login_required`` at all, so an unauthenticated caller could run network queries, spend
LLM calls and write audit rows. hitl-approve is gated by R33 (#2761). Measured with NO
dashboard auth in front, which #2773 made the decorator's job.
"""
from __future__ import annotations

import pytest
from flask import Flask, g

ROUTES = [
    ("post", "/api/nqe/translate", {"text": "show devices"}),
    ("post", "/api/nqe/explain", {"nql": "foreach d in network.devices select {d.name}"}),
    ("post", "/api/nqe/run", {"nql": "foreach d in network.devices select {d.name}"}),
    ("get", "/api/nqe/collections", None),
    ("post", "/api/nqe/audit-log", {"action": "run", "nql": "x"}),
    ("post", "/api/nqe/cross-validate", {"text": "show vlans"}),
]


def _client(user=None):
    from tools.network.blueprint import create_network_blueprint
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _identity():
        if user is not None:
            g.current_user = user
    app.register_blueprint(create_network_blueprint())
    return app.test_client()


@pytest.mark.parametrize("method,path,body", ROUTES, ids=[r[1] for r in ROUTES])
def test_an_anonymous_caller_is_refused(method, path, body):
    r = getattr(_client(), method)(path, json=body) if body is not None else getattr(_client(), method)(path)
    assert r.status_code == 401, (path, r.status_code)


def test_a_signed_in_user_reaches_them():
    r = _client({"id": "carol", "role": "isso"}).get("/api/nqe/collections")
    assert r.status_code == 200
