# [CUI // SP-CTI]
"""Visio VSDX Export — generates modern Visio format with embedded metadata.

Each canvas node becomes a Visio shape with:
- Shape data properties (hostname, IP, location, rack, circuit, etc.)
- Proper positioning matching canvas coordinates
- Connection lines with protocol labels

Export also generates companion CSV files for Ops teams.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile

# ── VSDX Constants ────────────────────────────────────────────────────────────

_CONTENT_TYPES_XML = """\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/docProps/core.xml"
    ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/visio/document.xml"
    ContentType="application/vnd.ms-visio.drawing.main+xml"/>
  <Override PartName="/visio/pages/pages.xml"
    ContentType="application/vnd.ms-visio.pages+xml"/>
  <Override PartName="/visio/pages/page1.xml"
    ContentType="application/vnd.ms-visio.page+xml"/>
</Types>"""

_TOP_RELS_XML = """\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/document"
    Target="visio/document.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
    Target="docProps/core.xml"/>
</Relationships>"""

_DOCUMENT_XML_TPL = """\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<VisioDocument xmlns="http://schemas.microsoft.com/office/visio/2012/main"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>"""

# Title and creator live in the OPC core-properties part. <DocumentProperties>
# inside VisioDocument belongs to the 2003 .vdx format, not to .vsdx.
_CORE_XML_TPL = """\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
  xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:title>{title}</dc:title>
  <dc:creator>ICDEV Network Canvas</dc:creator>
</cp:coreProperties>"""

_VISIO_RELS_XML = """\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/pages"
    Target="pages/pages.xml"/>
</Relationships>"""

_PAGES_XML = """\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Pages xmlns="http://schemas.microsoft.com/office/visio/2012/main"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <Page ID="0" NameU="Page-1" Name="Page-1">
    <Rel r:id="rId1"/>
  </Page>
</Pages>"""

_PAGES_RELS_XML = """\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/page"
    Target="page1.xml"/>
</Relationships>"""

# Metadata fields to embed as Visio shape properties
_META_FIELDS = [
    "hostname",
    "ip",
    "model",
    "serial",
    "asset_tag",
    "slot",
    "port",
    "port_type",
    "bandwidth",
    "site",
    "location",
    "rack",
    "vlan",
    "vrf",
    "asn",
    "protocol",
    "mtu",
    "peer_asn",
    "peer_ip",
    "peering_type",
    "project_id",
    "circuit_id",
    "customer_id",
    "ipam_block_id",
    "cable_id",
    "xconn_id",
    "notes",
]


def _xml_escape(text: str) -> str:
    """Escape XML special characters."""
    if not text:
        return ""
    # Control characters are illegal in XML 1.0 even when escaped.
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(text))
    text = text.replace("&", "&amp;")
    text = text.replace("<", "&lt;")
    text = text.replace(">", "&gt;")
    text = text.replace('"', "&quot;")
    text = text.replace("'", "&apos;")
    return text


_PX = 96  # canvas pixels per inch
_DEVICE_SIZE = (110, 70)
_CONTAINER_SIZES = {
    "box-region": (620, 420), "box-vpc": (460, 300), "box-az": (300, 230),
    "box-subnet": (240, 160), "group-site": (300, 200),
}
_CONTAINER_LINES = {
    "box-region": "#5b6b85", "box-vpc": "#2563a8", "box-az": "#7c4dbe",
    "box-subnet": "#2b8a57", "group-site": "#5f6e8e",
}


def _node_rect(node: dict) -> tuple:
    """(x, y, width, height) in canvas pixels."""
    cfg = node.get("config") or {}
    node_type = node.get("type", "")
    default = _CONTAINER_SIZES.get(node_type)
    if default is None:
        default = (200, 150) if node_type in ("draw-rect", "zone", "boundary") else _DEVICE_SIZE
    width = cfg.get("_width") or node.get("width") or default[0]
    height = cfg.get("_height") or node.get("height") or default[1]
    return node.get("x", 0), node.get("y", 0), width, height


def _inch(px: float) -> float:
    return round(px / _PX, 3)


def _cell(name: str, value) -> str:
    return f'    <Cell N="{name}" V="{value}"/>\n'


def _geometry(points: list, closed: bool) -> str:
    """Geometry section in shape-local inches. Visio draws nothing without one."""
    rows = []
    for index, (x, y) in enumerate(points, start=1):
        kind = "MoveTo" if index == 1 else "LineTo"
        rows.append(f'      <Row T="{kind}" IX="{index}"><Cell N="X" V="{x}"/><Cell N="Y" V="{y}"/></Row>')
    return (
        '    <Section N="Geometry" IX="0">\n'
        f'      <Cell N="NoFill" V="{0 if closed else 1}"/>\n' + "\n".join(rows) + "\n    </Section>\n"
    )


def _build_shape_xml(shape_id: int, node: dict, page_height: float) -> str:
    """Build a Visio <Shape> XML element for a node."""
    config = node.get("config") or {}
    label = _xml_escape(node.get("label", node.get("id", "")))
    node_type = node.get("type", "")
    is_container = node_type in _CONTAINER_SIZES
    x, y, width, height = _node_rect(node)
    w, h = _inch(width), _inch(height)
    # Visio's origin is bottom-left and PinX/PinY is the shape centre.
    pin_x = round(_inch(x) + w / 2, 3)
    pin_y = round(page_height - _inch(y) - h / 2, 3)

    # Shape data properties
    prop_rows = []
    for field in _META_FIELDS:
        val = _xml_escape(config.get(field, ""))
        if not val:
            continue
        prop_rows.append(
            f'        <Row N="{field}"><Cell N="Value" V="{val}" U="STR"/><Cell N="Label" V="{field}"/></Row>'
        )
    props_section = "\n".join(prop_rows)

    fill_color = _xml_escape(config.get("fill_color") or config.get("_fill") or "#ffffff")
    line_color = _xml_escape(config.get("_stroke") or _CONTAINER_LINES.get(node_type, "#2563a8"))

    cells = (
        _cell("PinX", pin_x) + _cell("PinY", pin_y) + _cell("Width", w) + _cell("Height", h)
        + _cell("LocPinX", round(w / 2, 3)) + _cell("LocPinY", round(h / 2, 3))
        + _cell("FillForegnd", fill_color) + _cell("FillPattern", 0 if is_container else 1)
        + _cell("LineColor", line_color) + _cell("LineWeight", 0.0208)
        + (_cell("VerticalAlign", 0) if is_container else "")
    )
    return (
        # No NameU: it must be unique on a page, and labels like "Subnet" repeat.
        f'  <Shape ID="{shape_id}" Type="Shape">\n'
        + cells
        + (f'    <Section N="Property">\n{props_section}\n    </Section>\n' if props_section else "")
        + _geometry([(0, 0), (w, 0), (w, h), (0, h), (0, 0)], closed=True)
        + f"    <Text>{label}</Text>\n"
        "  </Shape>"
    )


def _border_point(rect: tuple, towards: tuple) -> tuple:
    """Where the line from a rectangle's centre to ``towards`` leaves the rectangle."""
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    dx, dy = towards[0] - cx, towards[1] - cy
    if not dx and not dy:
        return cx, cy
    scale = min((w / 2) / abs(dx) if dx else float("inf"), (h / 2) / abs(dy) if dy else float("inf"))
    return cx + dx * min(scale, 1), cy + dy * min(scale, 1)


def _side_point(rect: tuple, side: str, towards: tuple) -> tuple:
    """The midpoint of the chosen side, or the automatic border point."""
    x, y, w, h = rect
    points = {"top": (x + w / 2, y), "right": (x + w, y + h / 2),
              "bottom": (x + w / 2, y + h), "left": (x, y + h / 2)}
    return points.get(side) or _border_point(rect, towards)


def _build_connector_xml(shape_id: int, edge: dict, rects: dict, page_height: float) -> str:
    """Build a Visio 1-D connector between the two shapes it joins."""
    label = _xml_escape(edge.get("label", ""))
    src, dst = rects.get(edge.get("source")), rects.get(edge.get("target"))
    if src and dst:
        config = edge.get("config") or {}
        a = _side_point(src, config.get("srcSide"), (dst[0] + dst[2] / 2, dst[1] + dst[3] / 2))
        b = _side_point(dst, config.get("tgtSide"), (src[0] + src[2] / 2, src[1] + src[3] / 2))
    else:
        a = (edge.get("srcX", 0), edge.get("srcY", 0))
        b = (edge.get("tgtX", 0), edge.get("tgtY", 0))
    bx, by = _inch(a[0]), round(page_height - _inch(a[1]), 3)
    ex, ey = _inch(b[0]), round(page_height - _inch(b[1]), 3)
    w, h = round(ex - bx, 3), round(ey - by, 3)
    points = [(0, 0), (w, h)]
    if (edge.get("config") or {}).get("routing") == "orthogonal":
        mid = round(w / 2, 3)
        points = [(0, 0), (mid, 0), (mid, h), (w, h)]
    cells = (
        _cell("PinX", round((bx + ex) / 2, 3)) + _cell("PinY", round((by + ey) / 2, 3))
        + _cell("Width", w) + _cell("Height", h)
        + _cell("LocPinX", round(w / 2, 3)) + _cell("LocPinY", round(h / 2, 3))
        + _cell("BeginX", bx) + _cell("BeginY", by) + _cell("EndX", ex) + _cell("EndY", ey)
        + _cell("ObjType", 2) + _cell("EndArrow", 4) + _cell("LineColor", "#4a5568")
    )
    return (
        f'  <Shape ID="{shape_id}" Type="Shape">\n'
        + cells
        + _geometry(points, closed=False)
        + f"    <Text>{label}</Text>\n"
        "  </Shape>"
    )


def export_vsdx(topology_name: str, graph_json: dict, enrichment: dict | None = None) -> bytes:
    """Export topology to Visio .vsdx format.

    Args:
        topology_name: Name of the topology.
        graph_json: dict with nodes/edges.
        enrichment: optional dict of node_id -> extra metadata to merge.

    Returns:
        bytes: The .vsdx file content (ZIP archive).
    """
    nodes = graph_json.get("nodes", [])
    edges = graph_json.get("edges", [])

    # Merge enrichment data into node configs
    if enrichment:
        for node in nodes:
            nid = node.get("id", "")
            if nid in enrichment:
                cfg = node.setdefault("config", {})
                cfg.update(enrichment[nid])

    # Build page1.xml with all shapes. Containers first (outermost first) so
    # they sit behind what they hold.
    by_id = {n.get("id", ""): n for n in nodes}

    def layer(node: dict) -> tuple:
        depth, seen, up = 0, set(), by_id.get(node.get("parent"))
        while up is not None and up.get("id") not in seen:
            seen.add(up.get("id"))
            depth, up = depth + 1, by_id.get(up.get("parent"))
        return (0 if node.get("type") in _CONTAINER_SIZES else 1, depth)

    rects = {n.get("id", ""): _node_rect(n) for n in nodes}
    page_width = max([11.0] + [_inch(x + w) + 0.5 for x, _, w, _ in rects.values()])
    page_height = max([8.5] + [_inch(y + h) + 0.5 for _, y, _, h in rects.values()])

    shape_parts = []
    node_id_to_shape = {}
    sid = 1

    for node in sorted(nodes, key=layer):
        node_id_to_shape[node.get("id", "")] = sid
        shape_parts.append(_build_shape_xml(sid, node, page_height))
        sid += 1

    connects = []
    for edge in edges:
        shape_parts.append(_build_connector_xml(sid, edge, rects, page_height))
        for end, cell in (("source", "BeginX"), ("target", "EndX")):
            target = node_id_to_shape.get(edge.get(end))
            if target:
                connects.append(f'  <Connect FromSheet="{sid}" FromCell="{cell}" ToSheet="{target}" ToCell="PinX"/>')
        sid += 1

    shapes_xml = "\n".join(shape_parts)
    connects_xml = "<Connects>\n" + "\n".join(connects) + "\n</Connects>\n" if connects else ""
    page1_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<PageContents xmlns="http://schemas.microsoft.com/office/visio/2012/main">\n'
        f"<Shapes>\n{shapes_xml}\n</Shapes>\n{connects_xml}"
        "</PageContents>"
    )
    pages_xml = _PAGES_XML.replace(
        "<Rel ",
        f'<PageSheet><Cell N="PageWidth" V="{page_width}"/><Cell N="PageHeight" V="{page_height}"/></PageSheet>\n    <Rel ',
    )

    safe_title = _xml_escape(topology_name)
    document_xml = _DOCUMENT_XML_TPL.format(title=safe_title)

    # Assemble ZIP
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES_XML)
        zf.writestr("_rels/.rels", _TOP_RELS_XML)
        zf.writestr("docProps/core.xml", _CORE_XML_TPL.format(title=safe_title))
        zf.writestr("visio/document.xml", document_xml)
        zf.writestr("visio/_rels/document.xml.rels", _VISIO_RELS_XML)
        zf.writestr("visio/pages/pages.xml", pages_xml)
        zf.writestr("visio/pages/_rels/pages.xml.rels", _PAGES_RELS_XML)
        zf.writestr("visio/pages/page1.xml", page1_xml)

    return buf.getvalue()


# ── CSV Ops Exports ───────────────────────────────────────────────────────────


def _csv_string(rows: list[list[str]], header: list[str]) -> str:
    """Write rows with header to CSV string."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue()


def export_ops_csvs(topology_name: str, graph_json: dict) -> dict:
    """Export topology as multiple Ops CSV files.

    Args:
        topology_name: Topology name (used in filenames).
        graph_json: dict with nodes/edges.

    Returns:
        dict of filename -> csv_content_string.
    """
    nodes = graph_json.get("nodes", [])
    edges = graph_json.get("edges", [])
    safe = re.sub(r"[^a-zA-Z0-9_-]", "_", topology_name)

    # Build node lookup
    node_map = {}
    for n in nodes:
        node_map[n.get("id", "")] = n

    # 1. Device inventory
    dev_header = [
        "hostname",
        "type",
        "model",
        "serial",
        "asset_tag",
        "ip",
        "site",
        "location",
        "rack",
        "vendor",
    ]
    dev_rows = []
    for n in nodes:
        c = n.get("config", {})
        # Skip zone/boundary types
        if n.get("type", "") in ("draw-rect", "zone", "boundary", "text-annotation"):
            continue
        vendor = ""
        model_val = c.get("model", "")
        if model_val:
            parts = model_val.split(" ", 1)
            vendor = parts[0] if len(parts) > 1 else ""
        dev_rows.append(
            [
                c.get("hostname", n.get("label", "")),
                n.get("type", ""),
                model_val,
                c.get("serial", ""),
                c.get("asset_tag", ""),
                c.get("ip", ""),
                c.get("site", ""),
                c.get("location", ""),
                c.get("rack", ""),
                vendor,
            ]
        )

    # 2. Circuit list (derived from edges with protocol info)
    circ_header = [
        "circuit_id",
        "a_end_device",
        "z_end_device",
        "bandwidth",
        "provider",
        "protocol",
        "status",
    ]
    circ_rows = []
    for e in edges:
        src_node = node_map.get(e.get("source", ""), {})
        dst_node = node_map.get(e.get("target", ""), {})
        src_cfg = src_node.get("config", {})
        dst_cfg = dst_node.get("config", {})
        circ_rows.append(
            [
                e.get("label", e.get("id", "")),
                src_cfg.get("hostname", src_node.get("label", "")),
                dst_cfg.get("hostname", dst_node.get("label", "")),
                src_cfg.get("bandwidth", ""),
                "",  # provider — not stored on edges
                src_cfg.get("protocol", ""),
                "active",
            ]
        )

    # 3. Cable schedule
    cable_header = [
        "cable_id",
        "a_port",
        "z_port",
        "cable_type",
        "length",
        "pathway",
    ]
    cable_rows = []
    for e in edges:
        src_node = node_map.get(e.get("source", ""), {})
        dst_node = node_map.get(e.get("target", ""), {})
        src_cfg = src_node.get("config", {})
        dst_cfg = dst_node.get("config", {})
        a_port = src_cfg.get("port", "")
        z_port = dst_cfg.get("port", "")
        cable_type = src_cfg.get("port_type", dst_cfg.get("port_type", ""))
        cable_rows.append(
            [
                e.get("id", ""),
                f"{src_cfg.get('hostname', src_node.get('label', ''))}:{a_port}",
                f"{dst_cfg.get('hostname', dst_node.get('label', ''))}:{z_port}",
                cable_type,
                "",  # length — not stored in config
                "",  # pathway
            ]
        )

    # 4. IP allocation
    ip_header = [
        "ip",
        "subnet",
        "vlan",
        "vrf",
        "assigned_to_device",
        "site",
    ]
    ip_rows = []
    for n in nodes:
        c = n.get("config", {})
        ip_val = c.get("ip", "")
        if not ip_val:
            continue
        # Split IP/subnet if in CIDR notation
        if "/" in ip_val:
            ip_part, subnet_part = ip_val.split("/", 1)
        else:
            ip_part, subnet_part = ip_val, ""
        ip_rows.append(
            [
                ip_part,
                subnet_part,
                c.get("vlan", ""),
                c.get("vrf", ""),
                c.get("hostname", n.get("label", "")),
                c.get("site", ""),
            ]
        )

    # 5. Peering matrix
    peer_header = [
        "local_device",
        "local_asn",
        "peer_asn",
        "peer_ip",
        "peering_type",
        "protocol",
    ]
    peer_rows = []
    for n in nodes:
        c = n.get("config", {})
        if c.get("peer_asn") or c.get("peer_ip"):
            peer_rows.append(
                [
                    c.get("hostname", n.get("label", "")),
                    c.get("asn", ""),
                    c.get("peer_asn", ""),
                    c.get("peer_ip", ""),
                    c.get("peering_type", ""),
                    c.get("protocol", ""),
                ]
            )

    result = {}
    result[f"{safe}_device_inventory.csv"] = _csv_string(dev_rows, dev_header)
    result[f"{safe}_circuit_list.csv"] = _csv_string(circ_rows, circ_header)
    result[f"{safe}_cable_schedule.csv"] = _csv_string(cable_rows, cable_header)
    result[f"{safe}_ip_allocation.csv"] = _csv_string(ip_rows, ip_header)
    result[f"{safe}_peering_matrix.csv"] = _csv_string(peer_rows, peer_header)

    return result
