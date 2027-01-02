# CUI // SP-CTI
"""cnvopt-small-03: a scenario saved in the AI GameDay builder can be run.

Before this, POST /api/gameday/scenarios stored YAML that no session could load,
and saved unparseable YAML as if it were an empty scenario.
"""
from __future__ import annotations

import json
import re

import pytest
import yaml

from tests.test_penta_gd_routes import _make_app, gd_db  # noqa: F401 — fixture

SLUG = "built_drill"


def _definition(**over) -> dict:
    data = {
        "name": 'Drill "Alpha": <b>now</b>',
        "session_mode": "live",
        "duration_minutes": 60,
        "max_teams": 4,
        "roles": [{"id": "lead", "label": "Lead O'Brien", "description": "Runs it"}],
        "injects": [
            {"id": "inject-01", "title": 'Outage: "primary" DC', "sequence": 1,
             "body_md": "line1\nline2", "ai_tools_allowed": [],
             "scoring": {"base_pts": 70}},
        ],
    }
    data.update(over)
    return data


def _save(client, definition=None, slug=SLUG, **extra):
    text = extra.pop("yaml_content", None)
    if text is None:
        text = yaml.safe_dump(definition or _definition())
    return client.post("/api/gameday/scenarios",
                       json={"name": "Drill", "slug": slug, "yaml_content": text, **extra})


@pytest.fixture
def client(gd_db):  # noqa: F811
    return _make_app().test_client()


def test_saved_scenario_runs_in_a_session(client):
    assert _save(client).status_code == 201

    resp = client.post("/api/gameday/session", json={"scenario_slug": SLUG})

    assert resp.status_code == 201, resp.get_json()
    session = resp.get_json()["session"]
    injects = client.get(f"/api/gameday/session/{session['session_id']}/injects").get_json()
    assert [i["title"] for i in injects["injects"]] == ['Outage: "primary" DC']
    cfg = json.loads(session["config_json"])
    assert cfg["scenario"]["roles"][0]["id"] == "lead"


def test_saved_scenario_is_offered_everywhere_a_session_picks_one(client):
    assert _save(client).status_code == 201
    assert f'value="{SLUG}"' in client.get("/gameday").get_data(as_text=True)
    manager = client.get("/gameday/scenarios").get_data(as_text=True)
    assert f'data-slug="{SLUG}"' in manager

    sid = client.post("/api/gameday/session",
                      json={"scenario_slug": "ai_gameday"}).get_json()["session"]["session_id"]
    options = client.get(f"/api/gameday/session/{sid}/scenario-recommendation").get_json()
    assert SLUG in [o["slug"] for o in options["all_options"]]
    swapped = client.patch(f"/api/gameday/session/{sid}/scenario", json={"scenario_slug": SLUG})
    assert swapped.status_code == 200, swapped.get_json()


@pytest.mark.parametrize("text,needle", [
    ('name: "a "quoted" name"\n', "Invalid YAML"),
    ("", "mapping"),
    ("- just\n- a list\n", "mapping"),
    (yaml.safe_dump(_definition(name="")), "name"),
    (yaml.safe_dump(_definition(session_mode="later")), "session_mode"),
    (yaml.safe_dump(_definition(injects=[])), "inject"),
    (yaml.safe_dump(_definition(roles=[])), "role"),
    (yaml.safe_dump(_definition(injects=[{"id": "a"}])), "title"),
    (yaml.safe_dump(_definition(injects=[{"id": "a');alert(1)//", "title": "t"}])), "id"),
    (yaml.safe_dump(_definition(injects=[{"id": "a", "title": "t", "body_path": "../x"}])),
     "body_path"),
], ids=["bad-quotes", "empty", "list", "no-name", "bad-mode", "no-injects", "no-roles",
        "no-title", "unsafe-id", "file-reference"])
def test_invalid_definition_is_refused_and_not_saved(client, text, needle):
    resp = _save(client, yaml_content=text)

    assert resp.status_code == 400, resp.get_json()
    assert needle.lower() in resp.get_json()["error"].lower()
    assert client.get("/api/gameday/scenarios").get_json()["db_scenarios"] == []


@pytest.mark.parametrize("slug", ["../etc", "a/b", "a'b", "-lead", "x" * 65])
def test_slug_is_strict(client, slug):
    assert _save(client, slug=slug).status_code == 400


def test_file_pack_slug_cannot_be_taken_or_shadowed(client):
    from tools.db.storage import get_connection
    from tools.ttx.scenario_loader import load_scenario

    assert _save(client, slug="ai_gameday").status_code == 409

    conn = get_connection()
    conn.execute(
        "INSERT INTO ttx_scenarios (slug, name, yaml_content, created_at) VALUES (%s,%s,%s,%s)",
        ("ai_gameday", "imposter", yaml.safe_dump(_definition()), "2027-01-01"),
    )
    conn.commit()
    assert load_scenario("ai_gameday")["name"].startswith("AI GameDay")


def test_edit_updates_in_place_and_a_new_scenario_cannot_overwrite(client):
    first = _save(client).get_json()
    assert _save(client).status_code == 409

    edited = _definition(name="Renamed")
    resp = _save(client, edited, scenario_id=first["scenario_id"])

    assert resp.status_code == 200, resp.get_json()
    from tools.ttx.scenario_loader import load_scenario

    assert load_scenario(SLUG)["name"] == "Renamed"
    page = client.get(f"/gameday/scenarios/builder?edit={first['scenario_id']}")
    assert '"Renamed"' in page.get_data(as_text=True)
    assert client.get("/gameday/scenarios/builder?edit=9999").status_code == 404


def test_edited_scenario_is_not_served_stale(client):
    from tools.ai_game_engine.scenario_registry import load_scenario

    sid = _save(client).get_json()["scenario_id"]
    assert load_scenario(SLUG)["duration_minutes"] == 60
    _save(client, _definition(duration_minutes=90), scenario_id=sid)

    assert load_scenario(SLUG)["duration_minutes"] == 90


def test_role_text_cannot_break_out_of_the_register_page_handler(client):
    assert _save(client).status_code == 201
    sid = client.post("/api/gameday/session",
                      json={"scenario_slug": SLUG}).get_json()["session"]["session_id"]

    page = client.get(f"/gameday/session/{sid}/register").get_data(as_text=True)

    handler = re.search(r"""onclick=(['"])(selectRole\(.*?)\1""", page).group(2)
    assert "&#39;" not in handler  # decodes back to a quote inside the JS string


def test_writes_stay_facilitator_only(gd_db):  # noqa: F811
    client = _make_app(role="developer", impact_level="IL2").test_client()
    assert _save(client).status_code == 403
    assert client.get("/gameday/scenarios/builder?edit=1").status_code == 403


def test_builder_template_reorders_and_escapes():
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1]
            / "tools/dashboard/templates/ai_gameday/scenario_builder.html").read_text("utf-8")
    assert "e=>e.preventDefault()" not in html
    assert 'ondragover="event.preventDefault()"' in html
    assert "moveInject(" in html
    assert "<h4>${esc(inj.title)}" in html


# ---------------------------------------------------------------------------
# Swapping a pending session's scenario, and registrant text on the roster page
# ---------------------------------------------------------------------------

def _new_session(client, slug="ai_gameday") -> int:
    resp = client.post("/api/gameday/session", json={"scenario_slug": slug})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["session"]["session_id"]


def _rows(sql, *params) -> list[dict]:
    from tools.db.storage import get_connection

    return [dict(r) for r in get_connection().execute(sql, params).fetchall()]


def _injects(sid) -> list[dict]:
    return _rows("SELECT * FROM ttx_injects WHERE session_id = %s ORDER BY inject_id", sid)


def _session_row(sid) -> dict:
    return _rows("SELECT * FROM ttx_sessions WHERE session_id = %s", sid)[0]


def _swap(client, sid, slug=SLUG):
    return client.patch(f"/api/gameday/session/{sid}/scenario", json={"scenario_slug": slug})


def test_swapping_a_pending_session_reseeds_its_injects(client):
    _save(client)
    sid = _new_session(client)
    other = _new_session(client)
    untouched = _injects(other)

    assert _swap(client, sid).status_code == 200

    assert [i["title"] for i in _injects(sid)] == ['Outage: "primary" DC']
    assert _injects(other) == untouched


@pytest.mark.parametrize("states", [["active"], ["active", "paused"], ["active", "ended"],
                                    ["active", "pending"]])
def test_a_started_session_is_never_reseeded(client, states):
    _save(client)
    sid = _new_session(client)
    for state in states:
        client.patch(f"/api/gameday/session/{sid}/state", json={"state": state})
    before = (_session_row(sid), _injects(sid))

    assert _swap(client, sid).status_code == 409

    assert (_session_row(sid), _injects(sid)) == before


def test_a_session_with_responses_is_never_reseeded(client):
    from tools.db.storage import get_connection

    _save(client)
    sid = _new_session(client)
    team = client.post("/api/gameday/session/join",
                       json={"session_code": _session_row(sid)["join_code"], "team_name": "T"})
    conn = get_connection()
    conn.execute(
        "INSERT INTO ttx_responses (team_id, inject_id, response_text) VALUES (%s, %s, %s)",
        (team.get_json()["team"]["team_id"], _injects(sid)[0]["inject_id"], "answer"),
    )
    conn.commit()
    before = _injects(sid)

    assert _swap(client, sid).status_code == 409
    assert _injects(sid) == before


def test_a_failed_reseed_changes_nothing(client, monkeypatch):
    import uuid

    two = _definition(injects=[{"id": "a", "title": "A"}, {"id": "b", "title": "B"}])
    _save(client, two)
    sid = _new_session(client)
    before = (_session_row(sid), _injects(sid))
    monkeypatch.setattr(uuid, "uuid4", lambda: "same-id")  # second insert collides

    assert _swap(client, sid).status_code == 500

    assert (_session_row(sid), _injects(sid)) == before


HOSTILE = '<img src=x onerror=alert(1)> "q" \'s\' </script> back\\'


def test_registrant_text_survives_the_roster_script_unchanged(client):
    sid = _new_session(client)
    client.post(f"/api/gameday/session/{sid}/register",
                json={"player_name": HOSTILE, "role_id": "ciso_lead"})
    client.post(f"/api/gameday/session/{sid}/form-teams", json={})
    slot = _rows("SELECT * FROM ttx_formation_plan WHERE session_id = %s", sid)[0]
    client.post(f"/api/gameday/session/{sid}/formation-plan/move",
                json={"registration_id": slot["registration_id"],
                      "target_team_slot": 1, "target_team_name": HOSTILE})

    page = client.get(f"/gameday/session/{sid}/registrations").get_data(as_text=True)

    assert "<img src=x" not in page
    for key in ("player_name", "team_name"):
        literal = re.search(rf'{key}: ("(?:[^"\\\n]|\\.)*")\s*[,}}]', page)
        assert literal, f"{key} is not a well-formed JSON string literal"
        assert json.loads(literal.group(1)) == HOSTILE


def test_roster_page_escapes_every_supplied_value_it_builds_into_html():
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1]
            / "tools/dashboard/templates/ai_gameday/registrations.html").read_text("utf-8")
    for raw in ("${team.team_name}", "${t.team_name}", "${d.error||'Failed'}",
                "${t.team_name.replace("):
        assert raw not in html


def test_a_saved_draft_renders_under_strict_undefined_with_its_roles(gd_db):  # noqa: F811
    import jinja2

    app = _make_app()
    client = app.test_client()
    sid = _new_session(client)
    client.post(f"/api/gameday/session/{sid}/register",
                json={"player_name": "Bo", "role_id": "ciso_lead", "role_label": "CISO Lead"})
    client.post(f"/api/gameday/session/{sid}/form-teams", json={})
    # The dashboard renders with jinja2.Undefined, which tojson cannot serialise.
    app.jinja_env.undefined = jinja2.Undefined
    source = app.jinja_env.loader.get_source(app.jinja_env, "ai_gameday/registrations.html")[0]
    body = source.split("{% block content %}")[1].rsplit("{% endblock %}", 1)[0]
    from apps.ai_gameday import registration

    with app.test_request_context():
        page = app.jinja_env.from_string(body).render(
            session={"session_id": sid, "scenario_slug": "ai_gameday", "max_teams": 8,
                     "join_code": "X", "state": "pending"},
            roles={}, registrations=[], teams=registration.get_formation_plan(sid),
        )

    assert 'role_id: "ciso_lead"' in page
    assert ">CISO Lead</span>" in page


def test_swapping_a_scenario_takes_its_mode_duration_and_team_limit(client):
    _save(client, _definition(session_mode="async", duration_minutes=45, max_teams=3))
    sid = _new_session(client)

    assert _swap(client, sid).status_code == 200

    row = _session_row(sid)
    assert (row["session_mode"], row["duration_minutes"], row["max_teams"]) == ("async", 45, 3)
