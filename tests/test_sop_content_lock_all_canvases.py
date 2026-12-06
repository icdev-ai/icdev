# CUI // SP-CTI
"""Canvas SOP content is locked once submitted or approved (R11).

R7 (#2722) locked NDC SOP content in review. The other SOP stores had no status check
in ``update_sop`` at all: a PUT rewrote an APPROVED SOP -- steps, classification,
anything -- and the approval silently no longer covered what the document said, and a
pending SOP changed under its reviewer. Same rule everywhere now: content is editable
only in ``draft`` or ``rejected``; in ``pending_review``, ``approved`` (and infra's
``archived``) ``update_sop`` raises ValueError and writes nothing, and each PUT route
answers 409. None of these stores has an approved -> draft transition, so changing an
approved SOP means a new SOP (as NDC already says: "create a new version").
"""
from __future__ import annotations

import ast
import importlib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask, g

ROOT = Path(__file__).resolve().parents[1]

#: (module, status field) -- the six stores with this shape.
STORES = [
    ("tools.boundary_canvas.sops", "approval_status"),
    ("tools.migration_canvas.sops", "approval_status"),
    ("tools.observability_canvas.sops", "approval_status"),
    ("tools.pipeline.sops", "approval_status"),
    ("tools.security_canvas.sops", "approval_status"),
    ("tools.infra_canvas.sops", "status"),
]
LOCKED = ["pending_review", "approved"]
EDITABLE = ["draft", "rejected"]


class _Row(dict):
    """An SOP row where any field the update reads back exists."""
    def __missing__(self, key):
        return [] if key in ("steps", "nist_controls", "tags") else (365 if "interval" in key else "")


def _update(module, field, status):
    mod = importlib.import_module(module)
    factory = MagicMock()
    conn = factory.return_value
    conn.__enter__.return_value = conn
    with patch.object(mod, "get_sop_by_id", return_value=_Row(id="s1", **{field: status})), \
            patch.object(mod, "_get_conn", factory):
        try:
            mod.update_sop("s1", {"title": "changed", "classification": "UNCLASSIFIED"})
            raised = None
        except ValueError as exc:
            raised = exc
    return raised, conn


@pytest.mark.parametrize("module,field", STORES, ids=[m.split(".")[1] for m, _ in STORES])
@pytest.mark.parametrize("status", LOCKED)
def test_content_is_locked_once_submitted_or_approved(module, field, status):
    raised, conn = _update(module, field, status)
    assert raised is not None and status in str(raised)
    assert not conn.execute.called, "a locked SOP must not be written"


@pytest.mark.parametrize("module,field", STORES, ids=[m.split(".")[1] for m, _ in STORES])
@pytest.mark.parametrize("status", EDITABLE)
def test_a_draft_or_rejected_sop_is_still_editable(module, field, status):
    raised, conn = _update(module, field, status)
    assert raised is None and conn.execute.called


def test_infra_archived_is_locked_too():
    raised, conn = _update("tools.infra_canvas.sops", "status", "archived")
    assert raised is not None and not conn.execute.called


# ── each PUT route answers 409 ──────────────────────────────────────────────

ROUTE_FILES = ["tools/boundary_canvas/blueprint.py", "tools/migration_canvas/blueprint.py",
               "tools/observability_canvas/blueprint.py", "tools/pipeline/blueprint.py",
               "tools/security_canvas/blueprint.py", "tools/infra_canvas/blueprint.py"]


def _update_calls_guarded(path):
    """(guarded, unguarded) counts of update_sop calls in the file: guarded means
    inside a try whose ValueError handler returns a 409."""
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    guarded = unguarded = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", None) or getattr(node.func, "id", "")
        if not name.endswith("update_sop"):
            continue
        ok = False
        for t in (n for n in ast.walk(tree) if isinstance(n, ast.Try)):
            in_body = any(node is c for s in t.body for c in ast.walk(s))
            handles = any(getattr(h.type, "id", "") == "ValueError" and "409" in ast.unparse(h)
                          for h in t.handlers)
            ok = ok or (in_body and handles)
        guarded, unguarded = (guarded + 1, unguarded) if ok else (guarded, unguarded + 1)
    return guarded, unguarded


@pytest.mark.parametrize("path", ROUTE_FILES)
def test_every_sop_put_route_maps_the_lock_to_409(path):
    guarded, unguarded = _update_calls_guarded(path)
    assert guarded >= 1 and unguarded == 0, (path, guarded, unguarded)


def test_the_infra_put_route_answers_409_end_to_end():
    from tools.infra_canvas import blueprint as infra
    from tools.infra_canvas import sops
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="k")

    @app.before_request
    def _hook():
        g.current_user = {"id": "bob", "role": "developer"}

    app.register_blueprint(infra.infra_bp)
    factory = MagicMock()
    with patch.object(sops, "get_sop_by_id", return_value=_Row(id="s1", status="approved")), \
            patch.object(sops, "_get_conn", factory):
        resp = app.test_client().put("/infra/api/sops/s1", json={"title": "changed"})
    assert resp.status_code == 409 and not factory.return_value.execute.called
