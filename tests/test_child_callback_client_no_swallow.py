# CUI // SP-CTI
"""The generated A2A callback client never swallows a failed write (R30d).

FORGE-11, measured on the child (R30b), failed ``swallowed_persistence``: the
``query_parent_rag`` cache write in the generated ``tools/a2a/icdev_callback_client.py``
ended in ``except Exception: pass``. The write stays best-effort -- the parent's answer
is still returned -- but its failure is now logged.
"""
from __future__ import annotations

import importlib
import py_compile

cag = importlib.import_module("tools.builder.child_app_generator")


def test_the_generated_client_compiles_and_swallows_nothing(tmp_path):
    root = tmp_path / "probe-app"
    root.mkdir()
    cag.step_08_a2a_callback_client(root, {"app_name": "probe-app"})
    client = root / "tools" / "a2a" / "icdev_callback_client.py"
    py_compile.compile(str(client), doraise=True)
    from tools.workflow import app_coherence
    result = app_coherence.check_swallowed_persistence(root)
    assert result.status == "pass", result.evidence
    assert "rag_parent_cache write failed" in client.read_text(encoding="utf-8")
