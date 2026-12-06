# CUI // SP-CTI
"""An NDC SOP's content is locked while it is in review (R7).

``tools/network/sops.py::update_sop`` refused edits only once an SOP was APPROVED. In
``review`` -- after submission, while the reviewer is deciding -- PATCH could still
change any content field, ``classification`` included. So the reviewer could approve a
document that changed under them after they read it, and the two-person rule (R2e)
covered the author's identity but not the content being decided.

Now any content field edit while the SOP is in review is refused (the simpler of the
two options the reviewer allowed). To change it, the author asks for it back: the
reviewer rejects it (review -> draft), which the history records. Reassigning the
REVIEWER is not a content edit and stays allowed.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from flask import Flask, g

from tools.dashboard.api import ndc_sops as api
from tools.network import sops


def _update(status, **fields):
    conn = MagicMock()
    with patch.object(sops, "get_sop", return_value={"sop_id": "s1", "status": status}), \
            patch.object(sops, "_get_conn", return_value=conn), \
            patch.object(sops, "_log_action"):
        result = sops.update_sop("s1", **fields)
    return result, conn


@pytest.mark.parametrize("field,value", [
    ("title", "changed"), ("steps", [{"n": 1}]), ("classification", "UNCLASSIFIED"),
    ("description", "new"), ("rollback", {"x": 1}),
])
def test_a_content_edit_in_review_is_refused(field, value):
    with pytest.raises(ValueError, match="in review"):
        _update("review", **{field: value, "actor": "bob"})


def test_nothing_is_written_when_refused():
    conn = MagicMock()
    with patch.object(sops, "get_sop", return_value={"sop_id": "s1", "status": "review"}), \
            patch.object(sops, "_get_conn", return_value=conn):
        with pytest.raises(ValueError):
            sops.update_sop("s1", title="changed")
    assert not conn.execute.called


def test_reassigning_the_reviewer_in_review_is_allowed():
    _, conn = _update("review", reviewer="carol", actor="bob")
    assert conn.execute.called


def test_a_draft_can_still_be_edited():
    _, conn = _update("draft", title="changed", actor="bob")
    assert conn.execute.called


def test_the_patch_route_answers_400_in_review():
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        g.current_user = {"id": "bob", "role": "developer"}

    app.register_blueprint(api.ndc_sops_api, name="sops_r7")
    with patch.object(sops, "get_sop", return_value={"sop_id": "s1", "status": "review"}), \
            patch.object(sops, "_get_conn") as conn:
        resp = app.test_client().patch("/api/ndc/sops/s1", json={"classification": "UNCLASSIFIED"})
    assert resp.status_code == 400 and "in review" in resp.get_json()["error"]
    assert not conn.called
