# CUI // SP-CTI
"""tools/network routes carry a route-level gate; the census ships report-only.

``tools/ci/network_route_gate_census.py`` finds a Flask route under tools/network with
no ``nc_login_required`` / ``login_required`` / ``require_role`` decorator. At adoption
100 of 479 have none (39 state-changing); they are enumerated by name in
``args/network_route_gate.yaml`` (``mode: report``). The dashboard's global auth hook
still authenticates them; the census tracks the missing route-level gate.
"""
from __future__ import annotations

import pytest

from tools.ci import network_route_gate_census as nrc

UNGATED = {
    "get": '@bp.route("/api/x")\ndef f():\n    return 1\n',
    "post": '@bp.route("/api/x", methods=["POST"])\ndef f():\n    return 1\n',
    "nested_register": ('def register(bp):\n    @bp.route("/api/x", methods=["DELETE"])\n'
                        '    def f():\n        return 1\n'),
}
GATED = {
    "nc_login": '@bp.route("/api/x", methods=["POST"])\n@nc_login_required\ndef f():\n    return 1\n',
    "login": '@bp.route("/api/x")\n@login_required\ndef f():\n    return 1\n',
    "role": ('@bp.route("/api/x", methods=["POST"])\n@require_role(*security_decision_roles(), jwt=True)\n'
             'def f():\n    return 1\n'),
    "dotted": '@bp.route("/api/x")\n@helpers.nc_login_required\ndef f():\n    return 1\n',
}


@pytest.mark.parametrize("name", sorted(UNGATED))
def test_an_ungated_route_is_found(name):
    [r] = nrc.routes(UNGATED[name])
    assert r["gated"] is False


@pytest.mark.parametrize("name", sorted(GATED))
def test_a_gated_route_is_not_flagged(name):
    [r] = nrc.routes(GATED[name])
    assert r["gated"] is True


def test_a_function_that_is_not_a_route_is_ignored():
    assert nrc.routes("@nc_login_required\ndef f():\n    return 1\n") == []


def test_state_changing_is_told_apart_from_read():
    assert nrc.routes(UNGATED["post"])[0]["writes"] is True
    assert nrc.routes(UNGATED["get"])[0]["writes"] is False


def test_the_repo_ships_it_report_only_and_enumerates_every_open_route():
    """Report mode; every ungated route is enumerated (nothing new), every entry is
    still ungated (nothing stale), and each entry has a reason."""
    result = nrc.census()
    assert result["mode"] == "report"
    assert result["new"] == [], f"ungated routes not in {nrc.CONFIG}: {result['new']}"
    assert result["stale"] == [], f"now gated or gone -- remove from {nrc.CONFIG}: {result['stale']}"
    assert result["errors"] == []


def test_the_open_list_only_shrinks():
    cfg = nrc.load_config()
    assert cfg["open_max"] is not None and len(cfg["open"]) <= cfg["open_max"]


def test_check_never_fails_in_report_mode(monkeypatch):
    monkeypatch.setattr(nrc, "census", lambda root=None: {
        "mode": "report", "gated": 0, "ungated": [{"key": "a::b", "writes": True, "methods": ["POST"]}],
        "ungated_writes": 1, "new": ["a::b"], "stale": [], "open_max": 0, "errors": []})
    assert nrc.main(["--check"]) == 0


def test_check_fails_on_a_new_route_once_armed(monkeypatch):
    monkeypatch.setattr(nrc, "census", lambda root=None: {
        "mode": "enforce", "gated": 0, "ungated": [{"key": "a::b", "writes": True, "methods": ["POST"]}],
        "ungated_writes": 1, "new": ["a::b"], "stale": [], "open_max": 0, "errors": []})
    assert nrc.main(["--check"]) == 1


def test_every_state_changing_network_route_refuses_an_anonymous_caller():
    """Behaviour, not just the census: the real network blueprint mounted WITHOUT the
    dashboard's global auth hook (as a test app or a child would mount it); an anonymous
    POST/PUT/PATCH/DELETE to every rule is refused with 401 before its body runs."""
    import re

    from flask import Flask

    from tools.network.blueprint import create_network_blueprint

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    app.register_blueprint(create_network_blueprint(), url_prefix="/network")
    client = app.test_client()
    open_routes = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/network"):
            continue
        for method in sorted(rule.methods & {"POST", "PUT", "PATCH", "DELETE"}):
            url = re.sub(r"<(?:int|float):[^>]+>", "1", rule.rule)
            url = re.sub(r"<(?:[^:>]+:)?[^>]+>", "x", url)
            status = client.open(url, method=method, json={}).status_code
            if status != 401:
                open_routes.append(f"{method} {rule.rule} -> {status}")
    assert open_routes == []


def test_every_network_read_refuses_an_anonymous_caller():
    """Batch 2: an anonymous GET to every network rule is refused before its body runs --
    401 for an API or JSON request, a redirect to /login for a page."""
    import re

    from flask import Flask

    from tools.network.blueprint import create_network_blueprint

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")
    app.register_blueprint(create_network_blueprint(), url_prefix="/network")
    client = app.test_client()
    open_routes = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/network") or "GET" not in rule.methods:
            continue
        url = re.sub(r"<(?:int|float):[^>]+>", "1", rule.rule)
        url = re.sub(r"<(?:[^:>]+:)?[^>]+>", "x", url)
        resp = client.get(url)
        if not (resp.status_code == 401 or (resp.status_code == 302 and resp.location.endswith("/login"))):
            open_routes.append(f"GET {rule.rule} -> {resp.status_code}")
    assert open_routes == []
