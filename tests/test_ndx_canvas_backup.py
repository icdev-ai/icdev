# [CUI // SP-CTI]
"""ndx-clean-03: the canvas offers a local backup only for work the server lacks."""
import re
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "tools/dashboard/static/js/network-canvas.js").read_text(encoding="utf-8")


def _function(name):
    return re.search(rf"function {name}\(.*?\n}}\n", JS, re.S).group(0)


def test_only_a_change_to_the_saved_content_counts_as_an_edit():
    body = _function("markDirty")

    assert "_loadingGraph" in body
    assert "JSON.stringify(graphToJSON()) !== _cleanSnapshot" in body


def test_recovery_is_checked_after_the_design_loads_and_compared_with_it():
    assert "_checkLocalRecovery();" in _function("loadTopology")
    assert "=== _cleanSnapshot" in _function("_checkLocalRecovery")


def test_a_saved_or_declined_backup_is_removed():
    assert "_dropLocalBackup(currentTopoId)" in _function("saveTopology")
    assert "_dropLocalBackup(currentTopoId)" in _function("discardRecovery")
