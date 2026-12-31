# [CUI // SP-CTI]
"""ndx-icon-01/02: every palette device and cloud service has its own icon."""
import json
import re
import shutil
import subprocess
import xml.dom.minidom
from pathlib import Path

from tools.network.constants import CLOUD_OBJECTS

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "tools/dashboard/static/js/network-icons.js"
TEMPLATE = ROOT / "tools/dashboard/templates/network/canvas.html"


def _types(obj):
    if isinstance(obj, dict):
        if "type" in obj:
            yield obj["type"]
            return
        obj = list(obj.values())
    for item in obj if isinstance(obj, list) else []:
        yield from _types(item)


def _device_types():
    static = re.findall(r'data-type="([^"{]+)"', TEMPLATE.read_text(encoding="utf-8"))
    return sorted(set(static) | set(_types(CLOUD_OBJECTS)))


def _icons(types):
    script = (
        f"const I=require({json.dumps(str(ICONS))});"
        f"process.stdout.write(JSON.stringify({json.dumps(types)}.filter(I.isDevice)"
        ".map(t=>[t,I.glyphName(t),I.svg(t)])))"
    )
    out = subprocess.run([shutil.which("node") or "node", "-e", script],
                         capture_output=True, text=True, check=True)
    return {t: (glyph, svg) for t, glyph, svg in json.loads(out.stdout)}


def test_no_device_falls_back_to_the_generic_glyph():
    icons = _icons(_device_types())
    assert len(icons) > 200
    assert [t for t, (glyph, _) in icons.items() if glyph == "generic"] == []


def test_every_icon_is_wellformed_and_drawn():
    for type_, (_, svg) in _icons(_device_types()).items():
        xml.dom.minidom.parseString(svg)
        assert "undefined" not in svg, type_


def test_distinct_families_look_different():
    types = ["router", "switch-l2", "switch-l3", "firewall", "load-balancer", "server",
             "wap", "aws-vpc", "aws-subnet", "aws-tgw", "aws-kms", "aws-vpn"]
    icons = _icons(types)
    assert len({glyph for glyph, _ in icons.values()}) == len(types)
