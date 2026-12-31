# [CUI // SP-CTI]
"""ndx-fix-03/04: a refused save says so; containers have a CIDR field."""
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JS = (ROOT / "tools/dashboard/static/js/network-canvas.js").read_text(encoding="utf-8")
HTML = (ROOT / "tools/dashboard/templates/network/canvas.html").read_text(encoding="utf-8")


def _save(topology_id: str, status: int) -> dict:
    """Run the real saveTopology against a server that answers ``status``."""
    function = re.search(r"^async function saveTopology\(\) \{.*?^\}", JS, re.S | re.M)[0]
    script = f"""
let currentTopoId = {json.dumps(topology_id)}, isDirty = true, status = '', _cleanSnapshot = null;
const dropped = [];
const _dropLocalBackup = (id) => dropped.push(id);
const NC_BASE = '';
const saved = {{ textContent: '' }};
const document = {{ getElementById: (id) => id === 'sb-saved' ? saved : {{ textContent: 'n' }} }};
const window = {{ history: {{ replaceState() {{}} }} }};
const graphToJSON = () => ({{}});
const setStatus = (s) => {{ status = s; }};
const fetch = async () => ({{ ok: {status} < 400, status: {status},
  json: async () => ({status} < 400 ? {{ id: 't1' }} : {{ error: 'the auditor role is read-only' }}) }});
{function}
saveTopology().then(() => console.log(JSON.stringify({{ status, isDirty, saved: saved.textContent, dropped }})));
"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.mark.parametrize("topology_id", ["new", "t1"])
def test_a_refused_save_is_reported_and_stays_unsaved(topology_id):
    out = _save(topology_id, 403)
    assert out["status"] == "Save failed: the auditor role is read-only"
    assert out["isDirty"] is True and out["saved"] == ""
    assert out["dropped"] == []  # the local backup is the only copy left


@pytest.mark.parametrize("topology_id", ["new", "t1"])
def test_an_accepted_save_still_says_saved(topology_id):
    out = _save(topology_id, 200)
    assert out["status"] == "Saved" and out["isDirty"] is False
    assert out["dropped"] == (["t1", "new"] if topology_id == "new" else ["t1"])


def test_containers_have_a_cidr_input_wired_to_the_shape():
    assert 'id="cfg-cidr"' in HTML and "updateContainerCidr(this.value)" in HTML
    assert "selectedCell.attr('sublabel/text'" in JS
