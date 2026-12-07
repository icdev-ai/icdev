# CUI // SP-CTI
"""The request-identity census catches every way to read a caller identity from the request (R8).

The R2e pin (tests/test_security_decision_roles.py) missed an annotated assignment, a
two-hop alias, ``from flask import request as rq``, a payload passed to a helper, a key
held in a variable, and keys such as ``created_by``; and it scanned only ndc_sops.
``tools/ci/request_identity_census.py`` is the hardened, reusable check (reviewer round
11). Each form the old pin missed is a case here, and so is each thing it must NOT
flag: data read back from storage, designations, and writing the verified identity.
"""
from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tools.ci import request_identity_census as ric

ROOT = Path(__file__).resolve().parents[1]

CAUGHT = {
    "plain_get": 'from flask import request\ndef f():\n    data = request.get_json()\n    return data.get("approver")\n',
    "annotated": 'from flask import request\ndef f():\n    b: dict = request.get_json()\n    return b.get("author")\n',
    "two_hop": 'from flask import request\ndef f():\n    b = request.get_json() or {}\n    c = b\n    d = c\n    return d["submitted_by"]\n',
    "aliased_request": 'from flask import request as rq\ndef f():\n    return rq.json["actor"]\n',
    "helper": ('from flask import request\n'
               'def _who(payload):\n    return payload.get("created_by")\n'
               'def f():\n    return _who(request.get_json())\n'),
    "helper_kw": ('from flask import request\n'
                  'def _who(x, payload=None):\n    return payload.get("approved_by")\n'
                  'def f():\n    return _who(1, payload=request.form)\n'),
    "key_in_variable": 'from flask import request\nKEY = "approver"\ndef f():\n    return request.args.get(KEY)\n',
    "local_key_variable": 'from flask import request\ndef f():\n    k = "decided_by"\n    return request.form[k]\n',
    "header": 'from flask import request\ndef f():\n    return request.headers.get("X-User")\n',
    "setdefault": 'from flask import request\ndef f():\n    body = request.get_json(silent=True)\n    body.setdefault("actor", "me")\n',
    "walrus": 'from flask import request\ndef f():\n    if (d := request.get_json()):\n        return d.get("rejected_by")\n',
}

CLEAN = {
    "storage_row": ('def f(sop_id):\n    sop = store.get_sop(sop_id)\n'
                    '    return sop.get("author"), {h.get("actor") for h in store.history(sop_id)}\n'),
    "designation": 'from flask import request\ndef f():\n    d = request.get_json()\n    return d.get("reviewer"), d.get("user_id")\n',
    "writing_the_verified_identity": ('from flask import request\ndef f():\n    data = dict(request.get_json())\n'
                                      '    data["actor"] = authenticated_user_id()\n    return data\n'),
    "unrelated_name_in_another_function": ('from flask import request\n'
                                           'def a():\n    sop = request.get_json()\n    return sop\n'
                                           'def b(sop_id):\n    sop = store.get_sop(sop_id)\n    return sop.get("author")\n'),
    "dev_header_is_not_an_identity_key": 'from flask import request\ndef f():\n    return request.headers.get("X-Dev-User")\n',
}


@pytest.mark.parametrize("name", sorted(CAUGHT))
def test_every_form_the_old_pin_missed_is_caught(name):
    assert ric.findings(textwrap.dedent(CAUGHT[name])), name


@pytest.mark.parametrize("name", sorted(CLEAN))
def test_storage_designations_and_writes_are_not_flagged(name):
    assert ric.findings(textwrap.dedent(CLEAN[name])) == [], name


def test_it_scans_the_identity_recording_modules():
    for rel in ("tools/dashboard/api/ndc_sops.py", "tools/dashboard/api/poam.py",
                "tools/workflow_hitl/blueprint.py"):
        assert rel in ric.SCANNED


def test_the_scanned_modules_are_clean():
    assert {k: v for k, v in ric.census().items() if v} == {}


def test_it_would_have_caught_the_pre_r2c_ndc_sops():
    """The ndc_sops actor helper before R2c (#2713): header, then body ``actor``."""
    old = textwrap.dedent('''
        from flask import request
        def _actor_from_request():
            hdr = request.headers.get("X-ICDEV-User")
            if hdr:
                return hdr
            body = request.get_json(silent=True) or {}
            return body.get("actor") or "anonymous"
    ''')
    keys = {k for _, k in ric.findings(old)}
    assert keys == {"X-ICDEV-User", "actor"}


def test_the_cli_check_passes_on_the_tree():
    proc = subprocess.run([sys.executable, "tools/ci/request_identity_census.py", "--check"],
                          cwd=str(ROOT), capture_output=True, text=True, timeout=120, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
