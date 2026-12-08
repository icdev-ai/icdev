# CUI // SP-CTI
"""Decision routes carry the decision-role gate; identity census covers every SOP canvas (R18).

``tools/ci/decision_route_census.py`` finds a Flask route that writes an approve/reject
decision without ``require_role(*security_decision_roles(), ...)``. It ships report-only
(``args/decision_route_gate.yaml``, ``mode: report``), with the routes open at adoption
enumerated by name. ``tools/ci/request_identity_census.py`` now also scans the R15
canvases, qdc and data, with findings known on that day enumerated in ``KNOWN_OPEN``.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tools.ci import decision_route_census as drc
from tools.ci import request_identity_census as ric

ROOT = Path(__file__).resolve().parents[1]

HEAD = "from flask import request\n"
GATE = "@require_role(*security_decision_roles(), jwt=True)\n"

WRITES = {
    "update_set": ('@bp.route("/a", methods=["POST"])\ndef f():\n'
                   '    conn.execute("UPDATE t SET approval_status = ?, approved_by = ? WHERE id = ?", p)\n'),
    "fragment": ('@bp.route("/a", methods=["PUT"])\ndef f():\n'
                 '    updates.append("approved_by = %s")\n'),
    "decider_call": '@bp.route("/a", methods=["POST"])\ndef f():\n    return approve_sop(1)\n',
    "attribute_decider": '@bp.route("/a", methods=["POST"])\ndef f():\n    return store.reject_item(1)\n',
    "through_a_helper": ('def _persist(x):\n    conn.execute("UPDATE t SET approver=? WHERE id=?", x)\n'
                         'def _go(x):\n    return _persist(x)\n'
                         '@bp.route("/a", methods=["POST"])\ndef f():\n    return _go(1)\n'),
}

NOT_WRITES = {
    "select_filter": ('@bp.route("/a")\ndef f():\n'
                      '    return conn.execute("SELECT * FROM t WHERE approval_status = ?", ("x",))\n'),
    "literal_where": ('@bp.route("/a", methods=["POST"])\ndef f():\n'
                      '    conn.execute("UPDATE t SET title=? WHERE approval_status = \'draft\'", p)\n'),
    "insert_on_create": ('@bp.route("/a", methods=["POST"])\ndef f():\n'
                         '    conn.execute("INSERT INTO t (id, approval_status, approver) VALUES (?,?,?)", p)\n'),
    "not_a_route": 'def f():\n    return approve_sop(1)\n',
}


@pytest.mark.parametrize("name", sorted(WRITES))
def test_an_ungated_decision_write_is_found(name):
    routes = drc.decision_routes(HEAD + WRITES[name])
    assert [r["route"] for r in routes] == ["f"] and routes[0]["gated"] is False


@pytest.mark.parametrize("name", sorted(WRITES))
def test_the_decision_role_gate_satisfies_it(name):
    src = HEAD + WRITES[name].replace('def f():', GATE.rstrip("\n") + "\ndef f():", 1)
    assert [r["gated"] for r in drc.decision_routes(src)] == [True]


def test_another_role_list_is_not_the_decision_gate():
    src = HEAD + WRITES["decider_call"].replace('def f():', '@require_role("admin")\ndef f():', 1)
    assert [r["gated"] for r in drc.decision_routes(src)] == [False]


@pytest.mark.parametrize("name", sorted(NOT_WRITES))
def test_reads_creates_and_non_routes_are_not_decisions(name):
    assert drc.decision_routes(HEAD + NOT_WRITES[name]) == []


def test_r16_and_r17_were_caught_and_are_now_gated():
    """The two live holes a round after R15 were in the enumerated list at adoption;
    R16 (#2733) and R17 (#2734) gated them, so they left it (refreshed 2026-12-07)."""
    cfg, r = drc.load_config(), drc.census()
    for route in ("tools/qdc_canvas/blueprint.py::api_update_sop",
                  "tools/data_canvas/blueprint.py::dc_api_sops_approve"):
        assert route not in cfg["open"] and route not in r["ungated"]


def test_it_ships_report_only_and_every_open_route_has_a_reason():
    cfg = drc.load_config()
    assert cfg["mode"] == "report"
    assert all(isinstance(v, str) and v.strip() for v in cfg["open"].values())


def test_the_live_survey_runs_and_its_gated_routes_are_found():
    result = drc.census()
    assert result["errors"] == []
    assert result["gated"] >= 8  # R2e/R2f/R15: ndc, infra and the four R15 canvases


def test_check_is_report_only_until_armed(tmp_path, monkeypatch):
    (tmp_path / "args").mkdir()
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "bp.py").write_text(HEAD + WRITES["decider_call"], encoding="utf-8")
    monkeypatch.setattr(drc, "ROOT", tmp_path)
    for mode, code in (("report", 0), ("enforce", 1)):
        (tmp_path / drc.CONFIG).write_text(f"mode: {mode}\nopen: {{}}\n", encoding="utf-8")
        assert drc.main(["--check"]) == code
    (tmp_path / drc.CONFIG).write_text("mode: enforce\nopen:\n  tools/bp.py::f: known\n", encoding="utf-8")
    assert drc.main(["--check"]) == 0


def test_the_cli_runs():
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "ci" / "decision_route_census.py")],
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0 and "decision-route census (report)" in proc.stdout


# ── request_identity_census: the R18 extension ──────────────────────────────

@pytest.mark.parametrize("rel", [
    "tools/boundary_canvas/blueprint.py", "tools/migration_canvas/blueprint.py",
    "tools/observability_canvas/blueprint.py", "tools/security_canvas/blueprint.py",
    "tools/qdc_canvas/blueprint.py", "tools/data_canvas/blueprint.py",
])
def test_the_identity_census_scans_every_sop_canvas(rel):
    assert rel in ric.SCANNED


def test_known_open_hides_only_its_own_function_and_key():
    src = ('from flask import request\n'
           'def mine():\n    return request.get_json().get("approver")\n'
           'def other():\n    return request.get_json().get("approver")\n')
    hits = ric.scoped_findings(src)
    assert {(fn, key) for fn, _, key in hits} == {("mine", "approver"), ("other", "approver")}


def test_every_known_open_entry_has_a_reason():
    assert all(v.strip() for v in ric.KNOWN_OPEN.values())


# ── review round 16: the enumerated lists only shrink ───────────────────────

def test_the_open_route_list_cannot_grow():
    import yaml
    from pathlib import Path
    cfg = yaml.safe_load((Path(drc.ROOT) / drc.CONFIG).read_text(encoding="utf-8"))
    assert len(cfg["open"]) <= cfg["open_max"], (
        "args/decision_route_gate.yaml `open:` grew: gate the route instead of enumerating it")


def test_known_open_cannot_grow():
    assert len(ric.KNOWN_OPEN) <= ric.KNOWN_OPEN_MAX, (
        "request_identity_census.KNOWN_OPEN grew: fix the read instead of enumerating it")


def test_the_manifest_row_matches_its_packaged_twin():
    from pathlib import Path
    root = Path(drc.ROOT)
    assert (root / "tools/manifest/quality.md").read_bytes() == (root / "icdev/tools/manifest/quality.md").read_bytes()


# ── review round 17: a reviewed non-decision, with its reason ───────────────

def _tree(tmp_path, cfg):
    (tmp_path / "tools" / "x").mkdir(parents=True)
    (tmp_path / "tools" / "x" / "blueprint.py").write_text(
        "from flask import Blueprint\nbp = Blueprint('x', __name__)\n\n"
        "@bp.route('/submit/<i>', methods=['POST'])\n"
        "def api_submit(i):\n"
        "    conn.execute('UPDATE t SET approval_status = %s WHERE id = %s', ('pending_review', i))\n",
        encoding="utf-8")
    (tmp_path / "args").mkdir()
    (tmp_path / "args" / "decision_route_gate.yaml").write_text(cfg, encoding="utf-8")
    return tmp_path


def test_a_reviewed_non_decision_with_a_reason_is_not_counted(tmp_path):
    root = _tree(tmp_path, 'mode: report\nopen: {}\nnot_decisions:\n'
                           '  tools/x/blueprint.py::api_submit: "submit-for-review: always pending_review"\n')
    r = drc.census(root)
    assert r["ungated"] == [] and r["new"] == [] and r["errors"] == []


def test_a_non_decision_without_a_reason_is_an_error_not_an_exemption(tmp_path):
    root = _tree(tmp_path, 'mode: report\nopen: {}\nnot_decisions:\n  tools/x/blueprint.py::api_submit: ""\n')
    r = drc.census(root)
    assert r["new"] == ["tools/x/blueprint.py::api_submit"] and r["errors"]


def test_the_repo_has_nothing_unenumerated_after_the_refresh():
    r = drc.census()
    assert r["stale"] == [] and r["new"] == []
