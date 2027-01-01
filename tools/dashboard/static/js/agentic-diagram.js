/* [CUI // SP-CTI] Drawing features for the Agentic AI Design Canvas (cnvopt-ux-04).
 * The editor draws with <div> nodes and an SVG edge layer, so this uses the
 * DOM-free helpers of diagram-ux.js rather than its JointJS adapter.
 *
 * Containers live in graph.containers, NOT graph.nodes: every server analysis
 * and export reads the node list. Membership is geometric (a node belongs to the
 * smallest container holding its centre), so nodes carry no extra field.
 */
(function (root) {
  'use strict';

  const ux = () => root.DiagramUx || require('./diagram-ux.js');
  const NODE_W = 140;
  const NODE_H = 50;
  const HEAD = 24;
  const KINDS = {
    group: ['Group', '#64748b'],
    trust: ['Trust boundary', '#ef4444'],
    team: ['Agent team', '#f59e0b'],
    environment: ['Environment', '#0ea5e9'],
  };
  const DIRS = { top: [0, -1], right: [1, 0], bottom: [0, 1], left: [-1, 0] };

  /* ── Pure helpers ─────────────────────────────────────────────────────── */
  const num = (v, fallback) => (Number.isFinite(Number(v)) && v !== null && v !== '' ? Number(v) : fallback);
  const xml = (s) => String(s === undefined || s === null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const kind = (c) => KINDS[c.kind] || KINDS.group;

  function box(n) {
    return { id: n.id, x: num(n.x, 0), y: num(n.y, 0), w: num(n.w, NODE_W), h: num(n.h, NODE_H) };
  }

  /* {id: containerId} for every node and container that sits inside another. */
  function membership(nodes, containers) {
    const boxes = (containers || []).map(box);
    const out = {};
    (nodes || []).map(box).concat(boxes).forEach((r) => {
      /* A container only joins a strictly larger one, so there are no cycles. */
      const bigger = boxes.filter((b) => r.w * r.h < b.w * b.h);
      const id = ux().smallestContainer(r, bigger);
      if (id) out[r.id] = id;
    });
    return out;
  }

  /* Ids of everything inside any of `ids`, at any depth, plus `ids`. */
  function withContents(ids, parents) {
    const out = new Set(ids);
    for (let grew = true; grew;) {
      grew = false;
      Object.entries(parents).forEach(([child, parent]) => {
        if (out.has(parent) && !out.has(child)) { out.add(child); grew = true; }
      });
    }
    return out;
  }

  function anchor(r, side) {
    const d = DIRS[side];
    return [r.x + r.w / 2 * (1 + d[0]), r.y + r.h / 2 * (1 + d[1])];
  }

  function facing(a, b) {
    const dx = b.x + b.w / 2 - a.x - a.w / 2;
    const dy = b.y + b.h / 2 - a.y - a.h / 2;
    if (Math.abs(dx) >= Math.abs(dy)) return dx >= 0 ? 'right' : 'left';
    return dy >= 0 ? 'bottom' : 'top';
  }

  /* The usable bend points of a link: edge.vertices = [{x, y}, …]. */
  function bends(edge) {
    const list = edge && Array.isArray(edge.vertices) ? edge.vertices : [];
    return list.filter((p) => p && num(p.x, null) !== null && num(p.y, null) !== null)
      .map((p) => ({ x: Number(p.x), y: Number(p.y) }));
  }

  /* Point half way along a polyline. */
  function halfway(points) {
    const length = (i) => Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]);
    let rest = 0;
    for (let i = 1; i < points.length; i++) rest += length(i) / 2;
    for (let i = 1; i < points.length; i++) {
      const l = length(i);
      if (l && rest <= l) {
        return [0, 1].map((k) => points[i - 1][k] + (points[i][k] - points[i - 1][k]) * rest / l);
      }
      rest -= l;
    }
    return points[0].slice();
  }

  /* A link drawn through its bend points. segments[i] is the middle of the
   * stretch in which a new point would become vertices[i]. */
  function bentPath(e, s, t, vertices) {
    const spot = (p) => ({ x: p.x, y: p.y, w: 0, h: 0 });
    const from = DIRS[e.srcSide] ? e.srcSide : facing(s, spot(vertices[0]));
    const to = DIRS[e.tgtSide] ? e.tgtSide : facing(t, spot(vertices[vertices.length - 1]));
    const stops = [anchor(s, from)].concat(vertices.map((p) => [p.x, p.y]), [anchor(t, to)]);
    const points = [stops[0]];
    const segments = [];
    for (let i = 1; i < stops.length; i++) {
      const a = stops[i - 1], b = stops[i], leg = [a];
      if (e.routing === 'orthogonal' && a[0] !== b[0] && a[1] !== b[1]) {
        /* Enter the target square to its side; otherwise leave square to the source's. */
        const flatFirst = i === stops.length - 1 && i > 1 ? !DIRS[to][0] : i > 1 || !!DIRS[from][0];
        leg.push(flatFirst ? [b[0], a[1]] : [a[0], b[1]]);
      }
      leg.push(b);
      segments.push(halfway(leg));
      points.push(...leg.slice(1));
    }
    return { d: 'M' + points.map((p) => p.join(',')).join(' L'), mid: halfway(points), segments: segments };
  }

  /* Path of a link. Links with no routing, side or bend point stored keep the
   * original centre-to-centre curve, so old designs look as they did. */
  function edgePath(edge, source, target) {
    const s = box(source);
    const t = box(target);
    const e = edge || {};
    const ortho = e.routing === 'orthogonal';
    const vertices = bends(e);
    if (vertices.length) return bentPath(e, s, t, vertices);
    if (!ortho && !DIRS[e.srcSide] && !DIRS[e.tgtSide]) {
      const x1 = s.x + s.w / 2, y1 = s.y + s.h / 2, x2 = t.x + t.w / 2, y2 = t.y + t.h / 2;
      return { d: 'M' + x1 + ',' + y1 + ' Q' + (x1 + x2) / 2 + ',' + y1 + ' ' + x2 + ',' + y2,
        mid: [(x1 + x2) / 2, (y1 + y2) / 2], segments: [[(x1 + x2) / 2, (3 * y1 + y2) / 4]] };
    }
    const from = DIRS[e.srcSide] ? e.srcSide : facing(s, t);
    const to = DIRS[e.tgtSide] ? e.tgtSide : facing(t, s);
    const a = anchor(s, from), b = anchor(t, to), da = DIRS[from], db = DIRS[to];
    const stub = ortho ? 16 : 60;
    const a1 = [a[0] + da[0] * stub, a[1] + da[1] * stub];
    const b1 = [b[0] + db[0] * stub, b[1] + db[1] * stub];
    const mid = [(a1[0] + b1[0]) / 2, (a1[1] + b1[1]) / 2];
    if (!ortho) {
      /* The cubic's own middle, so the "add a point" handle sits on the line. */
      const on = [0, 1].map((k) => (a[k] + 3 * a1[k] + 3 * b1[k] + b[k]) / 8);
      return { d: 'M' + a + ' C' + a1 + ' ' + b1 + ' ' + b, mid: mid, segments: [on] };
    }
    let turns;
    if (da[0] && db[0]) {
      const ahead = da[0] * (b1[0] - a1[0]) >= 0 && db[0] * (a1[0] - b1[0]) >= 0;
      const out = da[0] > 0 ? Math.max(a1[0], b1[0]) : Math.min(a1[0], b1[0]);
      turns = ahead ? [[mid[0], a1[1]], [mid[0], b1[1]]]
        : da[0] === db[0] ? [[out, a1[1]], [out, b1[1]]] : [[a1[0], mid[1]], [b1[0], mid[1]]];
    } else if (da[1] && db[1]) {
      const ahead = da[1] * (b1[1] - a1[1]) >= 0 && db[1] * (a1[1] - b1[1]) >= 0;
      const out = da[1] > 0 ? Math.max(a1[1], b1[1]) : Math.min(a1[1], b1[1]);
      turns = ahead ? [[a1[0], mid[1]], [b1[0], mid[1]]]
        : da[1] === db[1] ? [[a1[0], out], [b1[0], out]] : [[mid[0], a1[1]], [mid[0], b1[1]]];
    } else {
      turns = [da[0] ? [b1[0], a1[1]] : [a1[0], b1[1]]];
    }
    const points = [a, a1].concat(turns, [b1, b]);
    return { d: 'M' + points.map((p) => p.join(',')).join(' L'), mid: mid, segments: [halfway(points)] };
  }

  /* Move the bend points of links whose two ends are both in `ids`, measured
   * from `before`, the same links as they were when the move began. */
  function shiftBends(edges, before, ids, dx, dy) {
    (edges || []).forEach((e, i) => {
      const was = bends(before[i]);
      if (!was.length || !ids.has(e.source) || !ids.has(e.target)) return;
      e.vertices = was.map((p) => ({ x: Math.max(0, Math.round(p.x + dx)), y: Math.max(0, Math.round(p.y + dy)) }));
    });
  }

  /* Standalone SVG of the design. options: {titleBlock, icon(node) -> uri}. */
  function buildSvg(graph, options) {
    const o = options || {};
    const nodes = graph.nodes || [];
    const containers = graph.containers || [];
    const points = (graph.edges || []).reduce((list, e) => list.concat(bends(e)), []);
    const all = nodes.concat(containers).map(box).concat(points.map((p) => ({ x: p.x, y: p.y, w: 0, h: 0 })));
    const minX = Math.min(0, ...all.map((r) => r.x)) - 30;
    const minY = Math.min(0, ...all.map((r) => r.y)) - 30;
    const maxX = Math.max(400, ...all.map((r) => r.x + r.w)) + 30;
    const footAt = Math.max(300, ...all.map((r) => r.y + r.h)) + 30;
    const fields = o.titleBlock ? ux().TITLE_FIELDS : [];
    const w = maxX - minX;
    const h = footAt - minY + (fields.length ? fields.length * 15 + 10 : 0);
    const text = (x, y, value, size, fill, anchorAt) => '<text x="' + x + '" y="' + y + '" font-size="' + size +
      '" fill="' + fill + '" text-anchor="' + (anchorAt || 'start') + '">' + xml(value) + '</text>';
    const color = (v) => (/^#[0-9a-f]{3,8}$/i.test(v || '') ? v : '#6366f1');
    const out = ['<svg xmlns="http://www.w3.org/2000/svg" width="' + w + '" height="' + h + '" viewBox="' +
      [minX, minY, w, h].join(' ') + '" font-family="sans-serif">',
    '<rect x="' + minX + '" y="' + minY + '" width="' + w + '" height="' + h + '" fill="#090e1a"/>',
    '<defs><marker id="arr" markerWidth="8" markerHeight="8" refX="8" refY="3" orient="auto">' +
      '<path d="M0,0 L0,6 L8,3 z" fill="#6366f1"/></marker></defs>'];
    containers.slice().sort((a, b) => box(b).w * box(b).h - box(a).w * box(a).h).forEach((c) => {
      const r = box(c);
      out.push('<rect x="' + r.x + '" y="' + r.y + '" width="' + r.w + '" height="' + r.h + '" rx="8" fill="' +
        kind(c)[1] + '" fill-opacity="0.07" stroke="' + kind(c)[1] + '" stroke-dasharray="6 4"/>');
      out.push(text(r.x + 10, r.y + 16, c.label, 11, kind(c)[1]));
    });
    const byId = new Map(nodes.map((n) => [n.id, n]));
    (graph.edges || []).forEach((e) => {
      const s = byId.get(e.source), t = byId.get(e.target);
      if (!s || !t) return;
      const p = edgePath(e, s, t);
      out.push('<path d="' + p.d + '" stroke="#6366f1" stroke-width="1.5" fill="none" marker-end="url(#arr)"/>');
      if (e.label) out.push(text(p.mid[0], p.mid[1] - 5, e.label, 10, '#7a8cb0', 'middle'));
    });
    nodes.forEach((n) => {
      const r = box(n);
      const icon = o.icon && o.icon(n);
      out.push('<rect x="' + r.x + '" y="' + r.y + '" width="' + r.w + '" height="' + r.h +
        '" rx="6" fill="#16213e" stroke="' + color(n.color) + '" stroke-width="2"/>');
      if (icon) out.push('<image x="' + (r.x + 7) + '" y="' + (r.y + r.h / 2 - 11) +
        '" width="22" height="22" href="' + xml(icon) + '"/>');
      /* SVG text does not clip, so shorten what would spill out of the box. */
      const fits = Math.max(4, Math.floor((r.w - (icon ? 40 : 12)) / 6));
      const label = String(n.label === undefined || n.label === null ? '' : n.label);
      out.push(text(r.x + r.w / 2 + (icon ? 13 : 0), r.y + r.h / 2 + 4,
        label.length > fits ? label.slice(0, fits - 1) + '…' : label, 11, '#eaeaea', 'middle'));
    });
    fields.forEach(([key, name], i) => out.push(text(minX + 20, footAt + i * 15,
      name + ': ' + (o.titleBlock[key] || ''), 12, '#eaeaea')));
    out.push('</svg>');
    return out.join('');
  }

  /* draw.io file. Containers become nested cells, links keep their bend points. */
  function buildDrawio(graph) {
    const nodes = graph.nodes || [];
    const containers = (graph.containers || []).slice().sort((a, b) => box(b).w * box(b).h - box(a).w * box(a).h);
    const parents = membership(nodes, containers);
    /* XML 1.0 has no way to carry most control characters, even escaped. */
    const attr = (v) => xml(String(v === undefined || v === null ? '' : v)
      .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffe\uffff]/g, ''))
      .replace(/\t/g, '&#9;').replace(/\n/g, '&#10;').replace(/\r/g, '&#13;');
    const color = (v, fallback) => (/^#[0-9a-f]{3,8}$/i.test(v || '') ? v : fallback);
    const cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>'];
    const ids = new Map();
    const byContainer = new Map(containers.map((c) => [c.id, box(c)]));
    containers.concat(nodes).forEach((n, i) => ids.set(n.id, 'cell' + (i + 2)));
    const vertex = (n, style) => {
      const r = box(n);
      const held = byContainer.get(parents[n.id]);
      cells.push('<mxCell id="' + ids.get(n.id) + '" value="' + attr(n.label) + '" style="' + style +
        '" vertex="1" parent="' + (held ? ids.get(held.id) : '1') + '"><mxGeometry x="' + (r.x - (held ? held.x : 0)) +
        '" y="' + (r.y - (held ? held.y : 0)) + '" width="' + r.w + '" height="' + r.h + '" as="geometry"/></mxCell>');
    };
    containers.forEach((c) => vertex(c, 'rounded=1;dashed=1;container=1;collapsible=0;fillColor=none;' +
      'verticalAlign=top;align=left;spacingLeft=10;strokeColor=' + kind(c)[1] + ';fontColor=' + kind(c)[1] + ';'));
    nodes.forEach((n) => vertex(n, 'rounded=1;fillColor=#16213e;strokeColor=' + color(n.color, '#6366f1') +
      ';fontColor=#eaeaea;'));
    (graph.edges || []).forEach((e, i) => {
      if (!ids.has(e.source) || !ids.has(e.target)) return;
      let style = 'endArrow=classic;strokeColor=#6366f1;';
      if (e.routing === 'orthogonal') style += 'edgeStyle=orthogonalEdgeStyle;rounded=1;';
      [['exit', e.srcSide], ['entry', e.tgtSide]].forEach(([end, side]) => {
        if (DIRS[side]) style += end + 'X=' + (1 + DIRS[side][0]) / 2 + ';' + end + 'Y=' + (1 + DIRS[side][1]) / 2 + ';';
      });
      const points = bends(e).map((p) => '<mxPoint x="' + p.x + '" y="' + p.y + '"/>').join('');
      cells.push('<mxCell id="edge' + i + '" value="' + attr(e.label) + '" style="' + style + '" edge="1" parent="1"' +
        ' source="' + ids.get(e.source) + '" target="' + ids.get(e.target) + '"><mxGeometry relative="1" as="geometry">' +
        (points ? '<Array as="points">' + points + '</Array>' : '') + '</mxGeometry></mxCell>');
    });
    return '<mxfile><diagram><mxGraphModel><root>' + cells.join('') + '</root></mxGraphModel></diagram></mxfile>';
  }

  /* One CSV cell. A spreadsheet runs a cell that starts like a formula, so such
   * text is prefixed with an apostrophe; numbers are left as they are. */
  function csvCell(value) {
    let text = String(value === undefined || value === null ? '' : value);
    if (typeof value !== 'number' && /^(\s*[=+\-@\uff1d\uff0b\uff0d\uff20]|[\t\r\n])/.test(text)) text = "'" + text;
    return '"' + text.replace(/"/g, '""') + '"';
  }

  /* CSV of the design: node rows, then container rows, then link rows. The first
   * eight columns are those of the earlier node-only export. */
  function buildCsv(graph) {
    const rows = [['id', 'label', 'type', 'x', 'y', 'width', 'height', 'color',
      'record', 'parent', 'source', 'target', 'bend_points']];
    const nodes = graph.nodes || [];
    const containers = graph.containers || [];
    const parents = membership(nodes, containers);
    const shapeRow = (n, record, type, color) => {
      const r = box(n);
      rows.push([n.id, n.label, type, n.x, n.y, r.w, r.h, color, record, parents[n.id], '', '', '']);
    };
    nodes.forEach((n) => shapeRow(n, 'node', n.type, n.color));
    containers.forEach((c) => shapeRow(c, 'container', c.kind, kind(c)[1]));
    (graph.edges || []).forEach((e) => rows.push([e.id, e.label, e.routing, '', '', '', '', '', 'link', '',
      e.source, e.target, bends(e).map((p) => p.x + ' ' + p.y).join('; ')]));
    return rows.map((row) => row.map(csvCell).join(',')).join('\r\n');
  }

  /* Positions for an auto-layout: {id: {x, y, width, height}}. */
  function layoutPositions(graph, dagre, direction) {
    const containers = graph.containers || [];
    const parents = membership(graph.nodes, containers);
    const items = (graph.nodes || []).concat(containers).map((n) => {
      const r = box(n);
      return { id: n.id, parent: parents[n.id], width: r.w, height: r.h };
    });
    return ux().layoutPlan(items, graph.edges || [], dagre, direction);
  }

  /* Copies of the selection (containers bring their contents). */
  function copyPlan(graph, ids, offset, newId) {
    const containers = graph.containers || [];
    const parents = membership(graph.nodes, containers);
    const isContainer = new Set(containers.map((c) => c.id));
    const items = (graph.nodes || []).concat(containers)
      .map((n) => Object.assign({}, n, { x: num(n.x, 0), y: num(n.y, 0), parent: parents[n.id] }));
    const made = ux().planPaste(items, graph.edges || [], ids, offset, newId);
    const chosen = withContents(ids, parents);
    const originals = items.filter((n) => chosen.has(n.id));
    const out = { nodes: [], containers: [], edges: made.edges };
    made.nodes.forEach((copy, i) => {
      delete copy.parent;
      (isContainer.has(originals[i].id) ? out.containers : out.nodes).push(copy);
    });
    return out;
  }

  const api = { KINDS: KINDS, membership: membership, withContents: withContents, edgePath: edgePath,
    shiftBends: shiftBends, buildSvg: buildSvg, buildDrawio: buildDrawio, buildCsv: buildCsv,
    layoutPositions: layoutPositions, copyPlan: copyPlan };
  root.AgenticDiagram = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof document === 'undefined') return;

  /* ── Editor wiring. Uses the canvas page's globals: graph, vp, render… ── */
  /* global graph, vp, selectedNodes, selectedNode, nextId, pushHistory, render,
     screenToCanvas, applyVP, setStatus, showToast, esc, _hideMenu */
  const $ = (id) => document.getElementById(id);
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const picked = new Set(); // selected container ids
  let activeEdge = null;
  let rightAngle = false; // routing given to newly drawn links
  let clipboard = null;
  let pastes = 0;
  let titleBlock = null;
  let minimap = null;
  let bars = null;

  const containers = () => graph.containers || [];
  const edgeKey = (e) => e.id || e.source + '>' + e.target;
  const newId = () => nextId();
  const iconFor = (n) => {
    const icons = root.DiagramIconsAgentic;
    return icons && icons.hasGlyph(n.type) ? icons.dataUri(n.type, n.color) : '';
  };

  function el(tag, props, children) {
    const node = Object.assign(document.createElement(tag), props || {});
    (children || []).forEach((c) => node.appendChild(c));
    return node;
  }

  function button(text, title, onClick) {
    const b = el('button', { type: 'button', textContent: text, title: title });
    b.setAttribute('aria-label', title);
    b.addEventListener('click', (e) => { e.stopPropagation(); onClick(); });
    return b;
  }

  function shape(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    return node;
  }

  function clearSelection() {
    picked.clear();
    activeEdge = null;
  }

  function currentIds() {
    const ids = new Set(selectedNodes);
    if (!ids.size && selectedNode) ids.add(selectedNode.id);
    picked.forEach((id) => ids.add(id));
    return [...ids];
  }

  /* Drag with the mouse, reporting canvas-coordinate deltas. */
  function drag(e, move, done) {
    const from = screenToCanvas(e.clientX, e.clientY);
    const onMove = (ev) => {
      const at = screenToCanvas(ev.clientX, ev.clientY);
      move(at.x - from.x, at.y - from.y, ev);
    };
    const onUp = (ev) => {
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
      done(ev);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  }

  /* ── Containers ───────────────────────────────────────────────────────── */
  function addContainer(kindName) {
    const chosen = graph.nodes.filter((n) => selectedNodes.has(n.id)).map(box);
    let rect;
    if (chosen.length) {
      const x = Math.min(...chosen.map((r) => r.x)) - 20;
      const y = Math.min(...chosen.map((r) => r.y)) - HEAD - 16;
      rect = { x: Math.max(0, x), y: Math.max(0, y),
        w: Math.max(...chosen.map((r) => r.x + r.w)) + 20 - Math.max(0, x),
        h: Math.max(...chosen.map((r) => r.y + r.h)) + 20 - Math.max(0, y) };
    } else {
      const area = $('canvas-container').getBoundingClientRect();
      const at = screenToCanvas(area.left + area.width / 2, area.top + area.height / 2);
      rect = { x: Math.max(0, Math.round(at.x - 160)), y: Math.max(0, Math.round(at.y - 100)), w: 320, h: 200 };
    }
    pushHistory();
    graph.containers = containers().concat(Object.assign(
      { id: 'c-' + nextId().slice(2), kind: kindName, label: KINDS[kindName][0] }, rect));
    $('drop-hint').style.display = 'none';
    render();
  }

  function dragContainer(e, c, resize) {
    if (e.button !== 0) return;
    e.stopPropagation();
    e.preventDefault();
    if (e.shiftKey) {
      if (picked.has(c.id)) picked.delete(c.id); else picked.add(c.id);
      render();
      return;
    }
    if (!picked.has(c.id)) { clearSelection(); picked.add(c.id); selectedNodes.clear(); }
    activeEdge = null;
    const ids = withContents(picked, membership(graph.nodes, containers()));
    const items = graph.nodes.concat(containers()).filter((n) => ids.has(n.id));
    const start = items.map((n) => ({ n: n, x: n.x, y: n.y }));
    const size = { w: num(c.w, 320), h: num(c.h, 200) };
    const before = historySnapshot();
    const links = JSON.parse(JSON.stringify(graph.edges));
    let moved = false;
    render();
    drag(e, (dx, dy) => {
      moved = moved || !!(dx || dy);
      if (resize) {
        c.w = Math.max(120, Math.round(size.w + dx));
        c.h = Math.max(70, Math.round(size.h + dy));
      } else {
        const cx = Math.max(dx, -Math.min(...start.map((s) => s.x)));
        const cy = Math.max(dy, -Math.min(...start.map((s) => s.y)));
        start.forEach((s) => { s.n.x = s.x + cx; s.n.y = s.y + cy; });
        shiftBends(graph.edges, links, ids, cx, cy);
      }
      render();
    }, () => { if (moved) remember(before); });
  }

  function renderContainers() {
    const layer = $('containers-layer');
    layer.replaceChildren();
    containers().slice().sort((a, b) => box(b).w * box(b).h - box(a).w * box(a).h).forEach((c) => {
      const r = box(c);
      const color = kind(c)[1];
      const frame = el('div', { className: 'aadc-container' + (picked.has(c.id) ? ' picked' : '') });
      frame.dataset.id = c.id;
      frame.style.cssText = 'left:' + r.x + 'px;top:' + r.y + 'px;width:' + r.w + 'px;height:' + r.h +
        'px;border-color:' + color + ';background:' + color + '12';
      const head = el('div', { className: 'aadc-container-head', textContent: c.label || '',
        title: 'Drag to move · double-click to rename' });
      head.style.color = color;
      head.addEventListener('mousedown', (e) => dragContainer(e, c, false));
      head.addEventListener('dblclick', () => {
        const label = root.prompt('Container label:', c.label || '');
        if (label === null) return;
        pushHistory();
        c.label = label;
        render();
      });
      const grip = el('div', { className: 'aadc-container-grip', title: 'Resize' });
      grip.addEventListener('mousedown', (e) => dragContainer(e, c, true));
      frame.append(head, grip);
      layer.appendChild(frame);
    });
  }

  /* ── Connectors ───────────────────────────────────────────────────────── */
  function renderEdges() {
    const layer = $('edges-layer');
    const byId = new Map(graph.nodes.map((n) => [n.id, n]));
    layer.innerHTML = '<defs><marker id="arr" markerWidth="8" markerHeight="8" refX="8" refY="3" orient="auto">' +
      '<path d="M0,0 L0,6 L8,3 z" fill="#6366f1"/></marker></defs>';
    $('overlay-layer').querySelectorAll('.aadc-bend, .aadc-bend-add').forEach((n) => n.remove());
    graph.edges.forEach((e) => {
      const s = byId.get(e.source), t = byId.get(e.target);
      if (!s || !t) return;
      const p = edgePath(e, s, t);
      const on = activeEdge === edgeKey(e);
      layer.appendChild(shape('path', { d: p.d, fill: 'none', stroke: on ? '#e9a23b' : '#6366f1',
        'stroke-width': on ? '2.5' : '1.5', 'marker-end': 'url(#arr)', opacity: on ? '1' : '0.7' }));
      const hit = shape('path', { d: p.d, fill: 'none', stroke: 'transparent', 'stroke-width': '12',
        class: 'aadc-edge-hit', 'data-edge': edgeKey(e) });
      hit.addEventListener('mousedown', (ev) => ev.stopPropagation());
      hit.addEventListener('click', (ev) => {
        ev.stopPropagation();
        selectedNodes.clear();
        picked.clear();
        activeEdge = edgeKey(e);
        render();
      });
      layer.appendChild(hit);
      if (e.label) {
        const label = shape('text', { x: p.mid[0], y: p.mid[1] - 5, fill: '#7a8cb0', 'font-size': '10',
          'text-anchor': 'middle' });
        label.textContent = e.label;
        layer.appendChild(label);
      }
      if (on) renderBends(e, p);
    });
  }

  /* Handles of the selected link: one per bend point, and one per stretch that
   * becomes a new point when dragged. */
  function renderBends(edge, path) {
    const layer = $('overlay-layer');
    const handle = (cls, x, y, title, index, adding) => {
      const dot = shape('circle', { class: cls, cx: x, cy: y, r: adding ? 4 : 6, 'data-index': index });
      const hint = shape('title', {});
      hint.textContent = title;
      dot.appendChild(hint);
      dot.addEventListener('mousedown', (e) => dragBend(e, edge, index, adding));
      dot.addEventListener('click', (e) => e.stopPropagation());
      if (!adding) {
        ['dblclick', 'contextmenu'].forEach((name) => dot.addEventListener(name, (e) => {
          e.preventDefault();
          e.stopPropagation();
          removeBend(edge, index);
        }));
      }
      layer.appendChild(dot);
    };
    path.segments.forEach((m, i) => handle('aadc-bend-add', m[0], m[1], 'Drag to add a bend point', i, true));
    bends(edge).forEach((v, i) => handle('aadc-bend', v.x, v.y, 'Drag to move · double-click to remove', i, false));
  }

  function setBends(edge, points) {
    if (points.length) edge.vertices = points; else delete edge.vertices;
    render();
  }

  function dragBend(e, edge, index, adding) {
    if (e.button !== 0) return;
    e.stopPropagation();
    e.preventDefault();
    const before = historySnapshot();
    const points = bends(edge);
    const at = screenToCanvas(e.clientX, e.clientY);
    const from = adding ? { x: at.x, y: at.y } : points[index];
    let moved = false;
    /* Nothing is redrawn until the mouse moves, so a double-click can land. */
    drag(e, (dx, dy) => {
      if (!moved && Math.hypot(dx, dy) * vp.scale < 3) return;
      if (!moved && adding) points.splice(index, 0, from);
      moved = true;
      points[index] = { x: Math.max(0, Math.round(from.x + dx)), y: Math.max(0, Math.round(from.y + dy)) };
      setBends(edge, points);
    }, () => { if (moved) remember(before); });
  }

  function removeBend(edge, index) {
    const points = bends(edge);
    points.splice(index, 1);
    pushHistory();
    setBends(edge, points);
  }

  function straighten() {
    const edge = graph.edges.find((e) => edgeKey(e) === activeEdge);
    if (!edge || !bends(edge).length) return;
    pushHistory();
    setBends(edge, []);
  }

  function startConnect(e, node, side) {
    if (e.button !== 0) return;
    e.stopPropagation();
    e.preventDefault();
    const a = anchor(box(node), side);
    const line = shape('path', { class: 'aadc-draft' });
    $('overlay-layer').appendChild(line);
    drag(e, (dx, dy, ev) => {
      const at = screenToCanvas(ev.clientX, ev.clientY);
      line.setAttribute('d', 'M' + a + ' L' + at.x + ',' + at.y);
    }, (ev) => {
      line.remove();
      const under = document.elementFromPoint(ev.clientX, ev.clientY);
      const over = under && under.closest('.canvas-node');
      const target = over && graph.nodes.find((n) => n.id === over.dataset.id);
      if (!target || target.id === node.id) return;
      if (graph.edges.some((x) => x.source === node.id && x.target === target.id)) {
        setStatus('Those nodes are already connected');
        return;
      }
      const port = under.closest('.aadc-port');
      const edge = { id: 'e-' + nextId().slice(2), source: node.id, target: target.id, label: '',
        srcSide: side, tgtSide: port ? port.dataset.side : facing(box(target), box(node)) };
      if (rightAngle) edge.routing = 'orthogonal';
      pushHistory();
      graph.edges.push(edge);
      activeEdge = edgeKey(edge);
      render();
    });
  }

  function decorateNode(element, node) {
    const uri = iconFor(node);
    if (uri && element.firstElementChild) {
      element.firstElementChild.replaceWith(el('img', { src: uri, alt: '', width: 22, height: 22, draggable: false }));
    }
    Object.keys(DIRS).forEach((side) => {
      const port = el('span', { className: 'aadc-port ' + side, title: 'Drag to connect' });
      port.dataset.side = side;
      port.addEventListener('mousedown', (e) => startConnect(e, node, side));
      port.addEventListener('click', (e) => e.stopPropagation());
      element.appendChild(port);
    });
  }

  function toggleRightAngle() {
    const edge = graph.edges.find((e) => edgeKey(e) === activeEdge);
    const targets = edge ? [edge] : graph.edges;
    const on = edge ? edge.routing !== 'orthogonal' : !rightAngle;
    if (!edge) rightAngle = on;
    if (targets.length) {
      pushHistory();
      targets.forEach((e) => { if (on) e.routing = 'orthogonal'; else delete e.routing; });
    }
    render();
    setStatus((edge ? 'Selected link' : 'All links') + (on ? ': right-angle' : ': curved'));
  }

  /* ── Guides, align, layout ────────────────────────────────────────────── */
  function showGuides(g) {
    const layer = $('overlay-layer');
    layer.querySelectorAll('.du-guide').forEach((n) => n.remove());
    if (!g) return;
    if (g.x !== null) layer.appendChild(shape('line', { class: 'du-guide', x1: g.x, x2: g.x, y1: 0, y2: 4000 }));
    if (g.y !== null) layer.appendChild(shape('line', { class: 'du-guide', y1: g.y, y2: g.y, x1: 0, x2: 4000 }));
  }

  /* Position the dragged node should take, drawing the alignment guides. */
  function snapDrag(node, x, y, moving) {
    const others = graph.nodes.filter((n) => n.id !== node.id && !moving[n.id]).map(box);
    const g = ux().guides(Object.assign(box(node), { x: x, y: y }), others, 6);
    showGuides(g);
    return { x: Math.max(0, x + g.dx), y: Math.max(0, y + g.dy) };
  }

  function align(mode) {
    const parents = membership(graph.nodes, containers());
    const ids = currentIds();
    const chosen = new Set(ids);
    const items = graph.nodes.concat(containers());
    /* Something inside a selected container moves with it, not on its own. */
    const held = (id) => { for (let p = parents[id]; p; p = parents[p]) if (chosen.has(p)) return true; return false; };
    const tops = items.filter((n) => chosen.has(n.id) && !held(n.id));
    const moves = ux().arrange(tops.map(box), mode);
    if (!Object.keys(moves).length) return;
    const plan = tops.map((n) => ({ ids: withContents([n.id], parents),
      dx: moves[n.id].x - box(n).x, dy: moves[n.id].y - box(n).y }));
    pushHistory();
    plan.forEach((step) => {
      items.filter((n) => step.ids.has(n.id)).forEach((n) => {
        n.x = Math.max(0, Math.round(n.x + step.dx));
        n.y = Math.max(0, Math.round(n.y + step.dy));
      });
      shiftBends(graph.edges, JSON.parse(JSON.stringify(graph.edges)), step.ids, step.dx, step.dy);
    });
    render();
  }

  function layout(direction) {
    if (!graph.nodes.length && !containers().length) return;
    const at = layoutPositions(graph, root.dagre, direction);
    pushHistory();
    graph.nodes.forEach((n) => { n.x = at[n.id].x; n.y = at[n.id].y; });
    containers().forEach((c) => Object.assign(c,
      { x: at[c.id].x, y: at[c.id].y, w: at[c.id].width, h: at[c.id].height }));
    /* Stored sides and bend points no longer fit the new arrangement. */
    graph.edges.forEach((e) => { delete e.srcSide; delete e.tgtSide; delete e.vertices; });
    render();
    root.zoomFit();
  }

  /* ── Clipboard and delete ─────────────────────────────────────────────── */
  function copy() {
    const ids = currentIds();
    if (!ids.length) return;
    const parents = membership(graph.nodes, containers());
    const all = withContents(ids, parents);
    const keep = (list) => list.filter((n) => all.has(n.id));
    clipboard = JSON.parse(JSON.stringify({ nodes: keep(graph.nodes), containers: keep(containers()),
      edges: graph.edges.filter((e) => all.has(e.source) && all.has(e.target)) }));
    pastes = 0;
    const count = clipboard.nodes.length + clipboard.containers.length;
    showToast('Copied ' + count + ' item' + (count !== 1 ? 's' : ''));
  }

  function paste() {
    if (!clipboard) return;
    const ids = clipboard.nodes.concat(clipboard.containers).map((n) => n.id);
    const made = copyPlan(clipboard, ids, 20 * ++pastes, newId);
    pushHistory();
    graph.nodes.push(...made.nodes);
    graph.edges.push(...made.edges);
    if (made.containers.length) graph.containers = containers().concat(made.containers);
    clearSelection();
    made.containers.forEach((c) => picked.add(c.id));
    selectedNodes.clear();
    made.nodes.forEach((n) => selectedNodes.add(n.id));
    $('drop-hint').style.display = 'none';
    render();
  }

  /* Delete a selected link or container. A container leaves its contents. */
  function deleteExtras() {
    const edge = activeEdge && graph.edges.find((e) => edgeKey(e) === activeEdge);
    const boxes = containers().filter((c) => picked.has(c.id));
    if (!edge && !boxes.length) return false;
    pushHistory();
    if (edge) graph.edges = graph.edges.filter((e) => e !== edge);
    if (boxes.length) graph.containers = containers().filter((c) => !picked.has(c.id));
    clearSelection();
    render();
    return true;
  }

  /* ── Undo support ─────────────────────────────────────────────────────── */
  function historySnapshot() {
    const snap = { nodes: graph.nodes, edges: graph.edges };
    if (graph.containers) snap.containers = graph.containers;
    if (graph.titleBlock) snap.titleBlock = graph.titleBlock;
    return JSON.parse(JSON.stringify(snap));
  }

  function restoreSnapshot(snapshot) {
    const copyOf = JSON.parse(JSON.stringify(snapshot));
    graph.nodes = copyOf.nodes;
    graph.edges = copyOf.edges;
    ['containers', 'titleBlock'].forEach((key) => {
      if (copyOf[key]) graph[key] = copyOf[key]; else delete graph[key];
    });
    clearSelection();
    if (titleBlock) titleBlock.set(graph.titleBlock);
  }

  function remember(snapshot) {
    root.recordHistory(snapshot);
  }

  /* ── Export ───────────────────────────────────────────────────────────── */
  const svgText = () => buildSvg(graph, { titleBlock: graph.titleBlock, icon: iconFor });
  const fileName = () => $('design-name').value || 'aadc-design';

  function download(blob, extension) {
    const a = el('a', { href: URL.createObjectURL(blob), download: fileName() + extension });
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  function exportSvg() {
    download(new Blob([svgText()], { type: 'image/svg+xml' }), '.svg');
    _hideMenu();
  }

  function exportPng() {
    _hideMenu();
    const url = URL.createObjectURL(new Blob([svgText()], { type: 'image/svg+xml' }));
    const img = new Image();
    img.onload = () => {
      /* Browsers refuse very large canvases, so scale big designs down. */
      const k = Math.min(2, 8000 / Math.max(img.width, img.height));
      const canvas = el('canvas', { width: Math.round(img.width * k), height: Math.round(img.height * k) });
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      canvas.toBlob((blob) => { if (blob) { download(blob, '.png'); setStatus('PNG exported'); } });
    };
    img.onerror = () => { URL.revokeObjectURL(url); setStatus('PNG export failed'); };
    img.src = url;
  }

  /* ── Overlays and boot ────────────────────────────────────────────────── */
  function afterRender() {
    if (!bars) return;
    const many = currentIds().length > 1;
    bars.align.hidden = !many;
    const edge = graph.edges.find((e) => edgeKey(e) === activeEdge);
    bars.link.hidden = !edge;
    if (edge && document.activeElement !== bars.label) bars.label.value = edge.label || '';
    bars.straight.hidden = !(edge && bends(edge).length);
    bars.corner.textContent = edge && edge.routing === 'orthogonal' ? 'Curved' : 'Right angle';
    if (minimap) minimap();
  }

  function init() {
    const host = $('canvas-container');
    const kindSelect = el('select', { title: 'Container type' },
      Object.entries(KINDS).map(([value, [name]]) => el('option', { value: value, textContent: name })));
    titleBlock = ux().createTitleBlock(host, () => {
      const value = titleBlock.get();
      if (value) graph.titleBlock = Object.assign({}, value); else delete graph.titleBlock;
      graph.arranged = true;
    });
    titleBlock.set(graph.titleBlock);
    const tools = el('div', { className: 'du-bar du-tools' }, [
      kindSelect,
      button('＋ Container', 'Add a container (wraps the selected nodes)', () => addContainer(kindSelect.value)),
      button('⌐ Right angle', 'Right-angle links (all links, or the selected one)', toggleRightAngle),
      button('Layout →', 'Auto-layout left to right', () => layout('LR')),
      button('Layout ↓', 'Auto-layout top to bottom', () => layout('TB')),
      button('Title', 'Show or hide the title block', () => titleBlock.toggle()),
      button('SVG', 'Export SVG', exportSvg),
      button('PNG', 'Export PNG', exportPng),
    ]);
    const alignBar = el('div', { className: 'du-bar du-align', hidden: true },
      [['⇤', 'left', 'Align left'], ['⇔', 'center', 'Align centre'], ['⇥', 'right', 'Align right'],
        ['⤒', 'top', 'Align top'], ['⇕', 'middle', 'Align middle'], ['⤓', 'bottom', 'Align bottom'],
        ['⋯ H', 'distribute-h', 'Distribute horizontally'], ['⋮ V', 'distribute-v', 'Distribute vertically']]
        .map(([text, mode, title]) => button(text, title, () => align(mode))));
    const label = el('input', { placeholder: 'Link label', className: 'aadc-link-label' });
    let typed = false;
    label.addEventListener('focus', () => { typed = false; });
    label.addEventListener('input', () => {
      const edge = graph.edges.find((e) => edgeKey(e) === activeEdge);
      if (!edge) return;
      if (!typed) { pushHistory(); typed = true; }
      edge.label = label.value;
      render();
    });
    const corner = button('Right angle', 'Toggle right-angle routing', toggleRightAngle);
    const straight = button('Straighten', 'Remove every bend point of the selected link', straighten);
    const link = el('div', { className: 'du-bar du-link', hidden: true },
      [label, corner, straight, button('Delete link', 'Delete the selected link', deleteExtras)]);
    bars = { align: alignBar, link: link, label: label, corner: corner, straight: straight };
    host.append(tools, alignBar, link);
    minimap = ux().createMinimap(host, {
      items: () => containers().map((c) => Object.assign(box(c), { color: kind(c)[1], box: true }))
        .concat(graph.nodes.map((n) => Object.assign(box(n), { color: n.color }))),
      view: () => ({ x: -vp.x / vp.scale, y: -vp.y / vp.scale,
        w: host.clientWidth / vp.scale, h: host.clientHeight / vp.scale }),
      centerOn: (x, y) => {
        vp.x = host.clientWidth / 2 - x * vp.scale;
        vp.y = host.clientHeight / 2 - y * vp.scale;
        applyVP();
      },
    });
    document.querySelectorAll('.palette-node').forEach((tile) => {
      const uri = iconFor({ type: tile.dataset.type, color: tile.dataset.color });
      if (uri && tile.firstElementChild) {
        tile.firstElementChild.replaceWith(el('img', { src: uri, alt: '', width: 18, height: 18, draggable: false }));
      }
    });
    render();
  }

  Object.assign(api, {
    init: init, renderContainers: renderContainers, renderEdges: renderEdges, decorateNode: decorateNode,
    afterRender: afterRender, viewChanged: () => { if (minimap) minimap(); }, clearSelection: clearSelection,
    snapDrag: snapDrag, clearGuides: () => showGuides(null), copy: copy, paste: paste,
    deleteExtras: deleteExtras, historySnapshot: historySnapshot, restoreSnapshot: restoreSnapshot,
    exportSvg: exportSvg, exportPng: exportPng,
  });
})(typeof window !== 'undefined' ? window : globalThis);
