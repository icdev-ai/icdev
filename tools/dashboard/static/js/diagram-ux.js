/* [CUI // SP-CTI] Canvas-agnostic diagram editing features (cnvopt-ux).
 * Extracted from the Network Design Canvas (ndx) for every other diagram editor.
 *
 *   Pure helpers      geometry, layout, clipboard planning, stored fields, SVG.
 *                     No DOM, no JointJS: requirable under node.
 *   Widgets           title block, minimap, palette search/favorites/recent.
 *                     Plain DOM, so editors that draw with <div>s use them too.
 *   mount(options)    wires everything onto a JointJS 3.7 graph and paper.
 */
(function (root) {
  'use strict';

  const SIDES = ['top', 'right', 'bottom', 'left'];
  const ROUTINGS = ['orthogonal', 'curved', 'straight'];
  const PAD = { top: 56, side: 24, gap: 40 };
  const TITLE_FIELDS = [['title', 'Title'], ['author', 'Author'], ['version', 'Version'],
    ['date', 'Date'], ['classification', 'Classification']];

  /* ── Lists and geometry ──────────────────────────────────────────────── */
  function toggleFavorite(list, type) {
    return list.includes(type) ? list.filter((t) => t !== type) : list.concat(type);
  }

  function pushRecent(list, type, max) {
    return [type].concat(list.filter((t) => t !== type)).slice(0, max || 8);
  }

  /* Every word of the query must appear in the type or the label. */
  function matchPalette(query, type, label) {
    const hay = (String(type || '') + ' ' + String(label || '')).toLowerCase();
    return String(query || '').toLowerCase().split(/\s+/).every((word) => hay.includes(word));
  }

  /* rects: [{id,x,y,w,h}] -> {id: {x,y}} */
  function arrange(rects, mode) {
    const out = {};
    if (rects.length < 2) return out;
    const minX = Math.min(...rects.map((r) => r.x));
    const minY = Math.min(...rects.map((r) => r.y));
    const maxX = Math.max(...rects.map((r) => r.x + r.w));
    const maxY = Math.max(...rects.map((r) => r.y + r.h));
    if (mode === 'distribute-h' || mode === 'distribute-v') {
      const h = mode === 'distribute-h';
      const sorted = rects.slice().sort((a, b) => (h ? a.x - b.x : a.y - b.y));
      const used = sorted.reduce((n, r) => n + (h ? r.w : r.h), 0);
      const gap = ((h ? maxX - minX : maxY - minY) - used) / (sorted.length - 1);
      let at = h ? minX : minY;
      sorted.forEach((r) => {
        out[r.id] = h ? { x: at, y: r.y } : { x: r.x, y: at };
        at += (h ? r.w : r.h) + gap;
      });
      return out;
    }
    rects.forEach((r) => {
      out[r.id] = {
        x: mode === 'left' ? minX : mode === 'right' ? maxX - r.w
          : mode === 'center' ? (minX + maxX - r.w) / 2 : r.x,
        y: mode === 'top' ? minY : mode === 'bottom' ? maxY - r.h
          : mode === 'middle' ? (minY + maxY - r.h) / 2 : r.y,
      };
    });
    return out;
  }

  /* Snap offsets and guide positions for a moving rect against the others. */
  function guides(moving, others, tolerance) {
    const tol = tolerance || 6;
    /* Edges snap to edges and centres to centres, never one to the other. */
    const axis = (start, size) => ({ edges: [start, start + size], mid: [start + size / 2] });
    const best = (mine, theirs) => {
      let hit = null;
      ['edges', 'mid'].forEach((kind) => mine[kind].forEach((m) => theirs.forEach((other) => {
        other[kind].forEach((t) => {
          const d = t - m;
          if (Math.abs(d) <= tol && (!hit || Math.abs(d) < Math.abs(hit.d))) hit = { d: d, at: t };
        });
      })));
      return hit;
    };
    const x = best(axis(moving.x, moving.w), others.map((o) => axis(o.x, o.w)));
    const y = best(axis(moving.y, moving.h), others.map((o) => axis(o.y, o.h)));
    return { dx: x ? x.d : 0, dy: y ? y.d : 0, x: x ? x.at : null, y: y ? y.at : null };
  }

  /* New view so that the paper point under screen offset (px, py) stays put. */
  function zoomAt(view, px, py, factor, min, max) {
    const s = Math.min(max || 4, Math.max(min || 0.1, view.s * factor));
    const k = s / view.s;
    return { s: s, tx: px - (px - view.tx) * k, ty: py - (py - view.ty) * k };
  }

  /* id of the smallest box containing the centre of `rect`, or null. */
  function smallestContainer(rect, boxes) {
    const cx = rect.x + rect.w / 2;
    const cy = rect.y + rect.h / 2;
    const hits = boxes.filter((b) => b.id !== rect.id && cx >= b.x && cx <= b.x + b.w &&
      cy >= b.y && cy <= b.y + b.h);
    hits.sort((a, b) => a.w * a.h - b.w * b.h);
    return hits.length ? hits[0].id : null;
  }

  /* ── Layout ──────────────────────────────────────────────────────────── */
  /**
   * Arrange items level by level: each container's contents first, so the
   * container can be sized to fit them before its own siblings are placed.
   * items: [{id, parent, width, height}]; returns {id: {x, y, width, height}}.
   * Without dagre everything goes in a grid.
   */
  function layoutPlan(items, edges, dagre, direction) {
    const byId = new Map(items.map((it) => [it.id, it]));
    const kids = new Map();
    items.forEach((it) => {
      const p = byId.has(it.parent) ? it.parent : null;
      if (!kids.has(p)) kids.set(p, []);
      kids.get(p).push(it);
    });
    const size = new Map();
    const local = new Map();

    function level(parent) {
      const members = kids.get(parent) || [];
      members.forEach((m) => {
        if (kids.has(m.id)) level(m.id);
        else size.set(m.id, { width: m.width, height: m.height });
      });
      const ids = new Set(members.map((m) => m.id));
      /* A link between descendants pulls the members that hold them together. */
      const holder = (id) => {
        while (id && !ids.has(id)) id = (byId.get(id) || {}).parent;
        return id;
      };
      const links = !dagre ? [] : edges.map((e) => [holder(e.source), holder(e.target)])
        .filter(([a, b]) => a && b && a !== b);
      const linked = new Set([].concat(...links));
      let right = 0;
      let bottom = 0;
      const place = (id, x, y) => {
        local.set(id, { x: x, y: y });
        right = Math.max(right, x + size.get(id).width);
        bottom = Math.max(bottom, y + size.get(id).height);
      };

      if (linked.size) {
        const g = new dagre.graphlib.Graph();
        g.setGraph({ rankdir: direction || 'TB', ranksep: 80, nodesep: 60 });
        g.setDefaultEdgeLabel(() => ({}));
        linked.forEach((id) => g.setNode(id, Object.assign({}, size.get(id))));
        links.forEach(([a, b]) => g.setEdge(a, b));
        dagre.layout(g);
        const boxes = [...linked].map((id) => {
          const n = g.node(id);
          return [id, n.x - size.get(id).width / 2, n.y - size.get(id).height / 2];
        });
        const minX = Math.min(...boxes.map((b) => b[1]));
        const minY = Math.min(...boxes.map((b) => b[2]));
        boxes.forEach(([id, x, y]) => place(id, x - minX, y - minY));
      }

      /* Unlinked members go in a grid underneath, not in one endless row. */
      const loose = members.filter((m) => !linked.has(m.id));
      const cols = Math.ceil(Math.sqrt(loose.length));
      let x = 0;
      let y = linked.size ? bottom + PAD.gap : 0;
      let rowHeight = 0;
      loose.forEach((m, i) => {
        if (i && i % cols === 0) {
          x = 0;
          y += rowHeight + PAD.gap;
          rowHeight = 0;
        }
        place(m.id, x, y);
        x += size.get(m.id).width + PAD.gap;
        rowHeight = Math.max(rowHeight, size.get(m.id).height);
      });

      if (parent !== null) {
        size.set(parent, { width: Math.max(160, right + PAD.side * 2), height: bottom + PAD.top + PAD.side });
      }
    }
    level(null);

    const out = {};
    (function absolute(parent, ox, oy) {
      (kids.get(parent) || []).forEach((m) => {
        const at = local.get(m.id);
        const x = Math.round(ox + at.x);
        const y = Math.round(oy + at.y);
        out[m.id] = Object.assign({ x: x, y: y }, size.get(m.id));
        absolute(m.id, x + PAD.side, y + PAD.top);
      });
    })(null, 40, 40);
    return out;
  }

  /* ── Clipboard for plain {nodes, edges} models ───────────────────────── */
  const offsetPoints = (points, by) => (points || []).map((p) => ({ x: p.x + by, y: p.y + by }));

  /* Copies of the selected nodes, their contents and the links among them,
   * with new ids and offset positions. Nodes are {id, parent?, x, y}. */
  function planPaste(nodes, edges, selectedIds, offset, newId) {
    const chosen = new Set(selectedIds);
    for (let grew = true; grew;) {
      grew = false;
      nodes.forEach((n) => {
        if (n.parent && chosen.has(n.parent) && !chosen.has(n.id)) {
          chosen.add(n.id);
          grew = true;
        }
      });
    }
    const ids = new Map();
    nodes.forEach((n) => { if (chosen.has(n.id)) ids.set(n.id, newId()); });
    const clone = (o) => JSON.parse(JSON.stringify(o));
    return {
      nodes: nodes.filter((n) => ids.has(n.id)).map((n) => {
        const copy = Object.assign(clone(n), { id: ids.get(n.id), x: n.x + offset, y: n.y + offset });
        if (n.parent) copy.parent = ids.get(n.parent) || n.parent;
        return copy;
      }),
      edges: edges.filter((e) => ids.has(e.source) && ids.has(e.target)).map((e) => {
        const copy = Object.assign(clone(e), { source: ids.get(e.source), target: ids.get(e.target) });
        if (e.vertices) copy.vertices = offsetPoints(e.vertices, offset);
        if (e.id) copy.id = newId();
        return copy;
      }),
    };
  }

  /* ── Connectors and connection points ────────────────────────────────── */
  /* What a stored {routing, srcSide, tgtSide} means to JointJS. A null router
   * removes it; an undefined key leaves the link as the editor made it; an empty
   * routing (`reset`) puts back what the editor made. */
  function linkSpec(fields) {
    const f = fields || {};
    const spec = {};
    const pinned = SIDES.includes(f.srcSide) || SIDES.includes(f.tgtSide);
    if (f.routing === 'orthogonal') {
      spec.router = { name: pinned ? 'rightAngle' : 'orthogonal', args: { padding: 16, margin: 16 } };
      spec.connector = { name: 'rounded', args: { radius: 8 } };
    } else if (ROUTINGS.includes(f.routing)) {
      spec.router = null;
      spec.connector = { name: f.routing === 'curved' ? 'smooth' : 'normal' };
    } else if (f.routing === '') {
      spec.reset = true;
    }
    [['source', 'srcSide'], ['target', 'tgtSide']].forEach(([end, key]) => {
      if (!(key in f)) return;
      spec[end] = SIDES.includes(f[key])
        ? { anchor: { name: f[key] }, connectionPoint: { name: 'anchor' } } : {};
    });
    return spec;
  }

  /* ── Stacking ────────────────────────────────────────────────────────── */
  /* How far every non-container must rise to clear the containers. One shift for
   * all of them, so their order (and so their saved order) never changes. */
  function liftAbove(boxZ, otherZ) {
    if (!boxZ.length || !otherZ.length) return 0;
    const ceiling = Math.max(...boxZ);
    const floor = Math.min(...otherZ);
    return floor > ceiling ? 0 : ceiling + 1 - floor;
  }

  /* ── Stored fields ───────────────────────────────────────────────────── */
  const NODE_FIELDS = ['parent', 'width', 'height'];
  const LINK_FIELDS = ['routing', 'srcSide', 'tgtSide', 'vertices'];

  function pick(source, keys) {
    const out = {};
    keys.forEach((k) => {
      const v = (source || {})[k];
      if (v !== undefined && v !== null && v !== '' && !(Array.isArray(v) && !v.length)) out[k] = v;
    });
    return out;
  }

  /* Match stored edges to live ones: by id, else by endpoints in order. */
  function matchEdges(edges, live) {
    const used = new Set();
    return edges.map((e) => {
      let i = e.id ? live.findIndex((l, n) => !used.has(n) && l.id === e.id) : -1;
      if (i < 0) i = live.findIndex((l, n) => !used.has(n) && l.source === e.source && l.target === e.target);
      if (i < 0) return null;
      used.add(i);
      return live[i];
    });
  }

  /* Add nesting, size, routing and title block to an editor's own payload.
   * states: {nodes: {id: fields}, links: [{id, source, target, ...fields}]}.
   * Arrays other than nodes/edges (e.g. boundaries) are named in `lists`. */
  function mergeFields(data, states, titleBlock, lists) {
    const out = Object.assign({}, data);
    (lists || ['nodes']).forEach((key) => {
      if (!data[key]) return;
      out[key] = data[key].map((n) => {
        const clean = Object.assign({}, n);
        delete clean.parent;
        return Object.assign(clean, pick(states.nodes[n.id], NODE_FIELDS));
      });
    });
    const edges = data.edges || [];
    const matches = matchEdges(edges, states.links || []);
    out.edges = edges.map((e, i) => Object.assign({}, e, pick(matches[i], LINK_FIELDS)));
    if (titleBlock) out.titleBlock = Object.assign({}, titleBlock);
    else delete out.titleBlock;
    return out;
  }

  /* ── SVG from a plain model (editors that do not use JointJS) ────────── */
  const xml = (s) => String(s === undefined || s === null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

  /* nodes: [{id, label, x, y, width, height, parent}]; options.style(node)
   * returns {stroke, fill, text, dash, icon}. */
  function modelToSvg(nodes, edges, options) {
    const o = options || {};
    const style = o.style || (() => ({}));
    const box = (n) => ({ x: n.x || 0, y: n.y || 0, w: n.width || n.w || 130, h: n.height || n.h || 50 });
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const depth = (n) => { let d = 0; for (let p = n; p && p.parent && d < 20; p = byId.get(p.parent)) d += 1; return d; };
    const parents = new Set(nodes.map((n) => n.parent).filter(Boolean));
    const boxes = nodes.map(box);
    const minX = Math.min(0, ...boxes.map((b) => b.x)) - 30;
    const minY = Math.min(0, ...boxes.map((b) => b.y)) - 30;
    const maxX = Math.max(100, ...boxes.map((b) => b.x + b.w)) + 30;
    let maxY = Math.max(100, ...boxes.map((b) => b.y + b.h)) + 30;
    const footAt = maxY;
    if (o.titleBlock) maxY += TITLE_FIELDS.length * 15 + 10;
    const w = maxX - minX;
    const h = maxY - minY;
    const out = ['<svg xmlns="http://www.w3.org/2000/svg" width="' + w + '" height="' + h +
      '" viewBox="' + [minX, minY, w, h].join(' ') + '" font-family="Segoe UI, system-ui, sans-serif">',
    '<defs><marker id="du-arrow" markerWidth="8" markerHeight="8" refX="8" refY="4" orient="auto">' +
      '<path d="M0 0L8 4L0 8z" fill="#5a6e8c"/></marker></defs>',
    '<rect x="' + minX + '" y="' + minY + '" width="' + w + '" height="' + h + '" fill="' +
      xml(o.background || '#ffffff') + '"/>'];

    const draw = (n) => {
      const b = box(n);
      const s = style(n) || {};
      const holds = parents.has(n.id);
      out.push('<rect x="' + b.x + '" y="' + b.y + '" width="' + b.w + '" height="' + b.h + '" rx="6" fill="' +
        xml(s.fill || '#ffffff') + '" stroke="' + xml(s.stroke || '#5a6e8c') + '" stroke-width="1.5"' +
        (s.dash ? ' stroke-dasharray="' + xml(s.dash) + '"' : '') + '/>');
      if (s.icon) out.push('<image x="' + (b.x + 6) + '" y="' + (b.y + 6) + '" width="20" height="20" href="' + xml(s.icon) + '"/>');
      out.push('<text x="' + (b.x + b.w / 2) + '" y="' + (holds ? b.y + 18 : b.y + b.h / 2 + 4) +
        '" text-anchor="middle" font-size="11" fill="' + xml(s.text || '#1a1a2e') + '">' + xml(n.label) + '</text>');
    };
    const ordered = nodes.slice().sort((a, b) => depth(a) - depth(b));
    ordered.filter((n) => parents.has(n.id)).forEach(draw);
    (edges || []).forEach((e) => {
      const a = byId.get(e.source);
      const b = byId.get(e.target);
      if (!a || !b) return;
      const p = box(a);
      const q = box(b);
      const x1 = p.x + p.w / 2;
      const y1 = p.y + p.h / 2;
      const x2 = q.x + q.w / 2;
      const y2 = q.y + q.h / 2;
      const horizontal = Math.abs(x2 - x1) > Math.abs(y2 - y1);
      /* Stop at the target's border so the arrow head is visible. */
      const ex = horizontal ? x2 - Math.sign(x2 - x1) * q.w / 2 : x2;
      const ey = horizontal ? y2 : y2 - Math.sign(y2 - y1) * q.h / 2;
      const d = e.routing === 'orthogonal'
        ? 'M' + x1 + ' ' + y1 + (horizontal ? 'H' + (x1 + ex) / 2 + 'V' + ey + 'H' + ex
          : 'V' + (y1 + ey) / 2 + 'H' + ex + 'V' + ey)
        : 'M' + x1 + ' ' + y1 + 'L' + ex + ' ' + ey;
      out.push('<path d="' + d + '" fill="none" stroke="#5a6e8c" stroke-width="1.5" marker-end="url(#du-arrow)"/>');
      if (e.label) out.push('<text x="' + (x1 + x2) / 2 + '" y="' + ((y1 + y2) / 2 - 4) +
        '" text-anchor="middle" font-size="10" fill="#4a5568">' + xml(e.label) + '</text>');
    });
    ordered.filter((n) => !parents.has(n.id)).forEach(draw);
    if (o.titleBlock) {
      TITLE_FIELDS.forEach(([key, name], i) => out.push('<text x="' + (minX + 20) + '" y="' + (footAt + i * 15) +
        '" font-size="12" fill="#1a1a2e">' + xml(name + ': ' + (o.titleBlock[key] || '')) + '</text>'));
    }
    out.push('</svg>');
    return out.join('');
  }

  /* ── DOM widgets ─────────────────────────────────────────────────────── */
  const CSS = '.du-host{position:relative}' +
    '.du-bar{position:absolute;z-index:30;display:flex;gap:4px;align-items:center;padding:4px 6px;' +
    'background:#0f1e35;border:1px solid #2a4a7a;border-radius:6px;color:#eaeaea;font-size:11px}' +
    '.du-bar[hidden],.du-title[hidden],.du-shelf[hidden]{display:none}' +
    '.du-bar button,.du-bar select{background:#16213e;color:#eaeaea;border:1px solid #2a4a7a;border-radius:4px;' +
    'padding:2px 7px;cursor:pointer;font-size:11px}' +
    '.du-tools{top:8px;right:8px}.du-align{top:8px;left:50%;transform:translateX(-50%)}' +
    '.du-link{bottom:8px;left:50%;transform:translateX(-50%)}' +
    '.du-title{position:absolute;right:8px;bottom:150px;z-index:30;width:220px;padding:8px;background:#fff;' +
    'color:#1a1a2e;border:1px solid #5a6e8c;border-radius:4px;font-size:11px}' +
    '.du-title label{display:flex;justify-content:space-between;gap:6px;margin:2px 0}' +
    '.du-title input{width:130px;font-size:11px;background:#fff;color:#1a1a2e;border:1px solid #c5ccd8}' +
    '.du-minimap{position:absolute;right:8px;bottom:8px;z-index:25;background:#fff;border:1px solid #5a6e8c;' +
    'border-radius:4px;cursor:pointer}' +
    '.du-guide{stroke:#e94560;stroke-width:1;stroke-dasharray:4 3;pointer-events:none}' +
    '.du-selected>*{filter:drop-shadow(0 0 4px #e9a23b)}' +
    '.du-shelf-head{cursor:pointer;font-size:11px;font-weight:700;padding:4px 8px;color:#e9c46a}' +
    '.du-shelf-body{display:flex;flex-direction:column;gap:3px}' +
    '.du-search{width:calc(100% - 12px);margin:6px;padding:4px;font-size:11px}';

  function injectCss() {
    if (document.getElementById('du-style')) return;
    const style = document.createElement('style');
    style.id = 'du-style';
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  function el(tag, props, children) {
    const node = Object.assign(document.createElement(tag), props || {});
    (children || []).forEach((c) => node.appendChild(c));
    return node;
  }

  function button(text, title, onClick) {
    const b = el('button', { type: 'button', textContent: text, title: title });
    b.setAttribute('aria-label', title);
    b.addEventListener('click', onClick);
    return b;
  }

  function createTitleBlock(host, onChange) {
    injectCss();
    const panel = el('div', { className: 'du-title', hidden: true });
    host.appendChild(panel);
    let value = null;
    function render() {
      panel.hidden = !value;
      panel.replaceChildren();
      if (!value) return;
      TITLE_FIELDS.forEach(([key, name]) => {
        const input = el('input', { value: value[key] || '' });
        input.addEventListener('input', () => { value[key] = input.value; onChange(); });
        panel.appendChild(el('label', { textContent: name }, [input]));
      });
    }
    function set(next) {
      value = next && typeof next === 'object' ? Object.assign({}, next) : null;
      render();
    }
    function toggle() {
      set(value ? null : { title: '', author: '', version: '1.0',
        date: new Date().toISOString().slice(0, 10), classification: 'CUI' });
      onChange();
    }
    return { get: () => value, set: set, toggle: toggle };
  }

  /* source: {items() -> [{x,y,w,h,color,box}], view() -> {x,y,w,h} in model
   * coordinates, centerOn(x, y)}. Returns redraw, to call on every change. */
  function createMinimap(host, source) {
    injectCss();
    const map = el('canvas', { className: 'du-minimap', width: 200, height: 130, title: 'Overview — click to move the view' });
    host.appendChild(map);
    const ctx = map.getContext('2d');
    let frame = null;
    let fit = null;
    function draw() {
      frame = null;
      const items = source.items();
      map.style.display = items.length ? '' : 'none';
      if (!items.length) return;
      const shown = source.view();
      const all = items.concat(shown);
      const x = Math.min(...all.map((r) => r.x));
      const y = Math.min(...all.map((r) => r.y));
      const k = Math.min(map.width / (Math.max(...all.map((r) => r.x + r.w)) - x),
        map.height / (Math.max(...all.map((r) => r.y + r.h)) - y));
      fit = { x: x, y: y, k: k };
      ctx.clearRect(0, 0, map.width, map.height);
      items.forEach((r) => {
        ctx.globalAlpha = r.box ? 0.18 : 1;
        ctx.fillStyle = r.color || '#5a6e8c';
        ctx.fillRect((r.x - x) * k, (r.y - y) * k, r.w * k, r.h * k);
      });
      ctx.globalAlpha = 1;
      ctx.strokeStyle = '#e94560';
      ctx.strokeRect((shown.x - x) * k, (shown.y - y) * k, shown.w * k, shown.h * k);
    }
    const queue = () => { if (!frame) frame = window.requestAnimationFrame(draw); };
    map.addEventListener('click', (e) => {
      if (!fit) return;
      const r = map.getBoundingClientRect();
      source.centerOn((e.clientX - r.left) / fit.k + fit.x, (e.clientY - r.top) / fit.k + fit.y);
      queue();
    });
    queue();
    return queue;
  }

  const load = (key) => {
    try { return JSON.parse(localStorage.getItem(key)) || []; } catch (e) { return []; }
  };
  const store = (key, value) => {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* private window */ }
  };

  /* Search, favorites and recently used over an editor's existing palette.
   * options: {root, key, item, typeAttr, section, body, labelOf(tile),
   *   openDisplay, openClass, searchInput, dragData(tile) -> [[mime, value]],
   *   bindClone(copy, original), icon(type) -> data URI, iconSlot} */
  function mountPalette(options) {
    injectCss();
    const o = Object.assign({ item: '.palette-item', typeAttr: 'data-type', section: '.palette-section',
      body: '.palette-items', openClass: 'open', openDisplay: 'block', key: 'canvas' }, options);
    const palette = o.root;
    const FAV = 'du.' + o.key + '.favorites';
    const RECENT = 'du.' + o.key + '.recent';
    const typeOf = (tile) => tile.getAttribute(o.typeAttr);
    const labelOf = o.labelOf || ((tile) => tile.textContent.trim());
    const selector = o.item + '[' + o.typeAttr + ']';
    const tiles = () => Array.from(palette.querySelectorAll(selector)).filter((t) => !t.closest('.du-shelf'));

    if (o.icon) {
      tiles().forEach((tile) => {
        const uri = o.icon(typeOf(tile));
        if (!uri) return;
        const img = el('img', { src: uri, alt: '', draggable: false, width: 22, height: 22 });
        const slot = o.iconSlot && tile.querySelector(o.iconSlot);
        if (slot) slot.replaceChildren(img);
        else tile.prepend(img);
      });
    }

    const shelf = (title) => {
      const head = el('div', { className: 'du-shelf-head', textContent: title });
      const body = el('div', { className: 'du-shelf-body' });
      head.addEventListener('click', () => { body.style.display = body.style.display === 'none' ? '' : 'none'; });
      return { box: el('div', { className: 'du-shelf', hidden: true }, [head, body]), body: body };
    };
    const favorites = shelf('★ Favorites');
    const recent = shelf('Recently used');
    const first = palette.querySelector(o.section);
    const anchor = first ? first.parentNode : palette;
    anchor.insertBefore(favorites.box, first);
    anchor.insertBefore(recent.box, first);

    function fill(target, types) {
      target.body.replaceChildren();
      const all = tiles();
      types.forEach((type) => {
        const original = all.find((t) => typeOf(t) === type);
        if (!original) return;
        const copy = original.cloneNode(true);
        copy.style.display = '';
        /* cloneNode drops listeners added in script; restore the drag data. */
        if (o.dragData) {
          copy.addEventListener('dragstart', (e) => o.dragData(original)
            .forEach(([mime, value]) => e.dataTransfer.setData(mime, value)));
        }
        if (o.bindClone) o.bindClone(copy, original);
        target.body.appendChild(copy);
      });
      target.box.hidden = !target.body.childElementCount;
    }
    const refresh = () => { fill(favorites, load(FAV)); fill(recent, load(RECENT)); };

    const input = o.searchInput || el('input', { type: 'search', className: 'du-search', placeholder: 'Search shapes…' });
    if (!o.searchInput) anchor.insertBefore(input, favorites.box);
    let saved = null;
    input.addEventListener('input', () => {
      const q = input.value.trim();
      const sections = Array.from(palette.querySelectorAll(o.section));
      const bodies = sections.map((s) => s.querySelector(o.body));
      if (q && !saved) {
        saved = sections.map((s, i) => [bodies[i] && bodies[i].style.display, s.classList.contains(o.openClass)]);
      }
      tiles().forEach((t) => { t.style.display = matchPalette(q, typeOf(t), labelOf(t)) ? '' : 'none'; });
      sections.forEach((section, i) => {
        const hit = Array.from(section.querySelectorAll(selector)).some((t) => t.style.display !== 'none');
        section.style.display = !q || hit ? '' : 'none';
        const was = saved ? saved[i] : null;
        if (!was) return;
        if (bodies[i]) bodies[i].style.display = q ? o.openDisplay : was[0];
        section.classList.toggle(o.openClass, q ? true : was[1]);
      });
      if (!q) saved = null;
    });

    palette.addEventListener('contextmenu', (e) => {
      const tile = e.target.closest(selector);
      if (!tile) return;
      e.preventDefault();
      store(FAV, toggleFavorite(load(FAV), typeOf(tile)));
      refresh();
    });
    refresh();
    return {
      refresh: refresh,
      noteRecent: (type) => { store(RECENT, pushRecent(load(RECENT), type, 8)); refresh(); },
    };
  }

  /* ── JointJS adapter ─────────────────────────────────────────────────── */
  function containerShape(joint) {
    joint.shapes.diagramux = joint.shapes.diagramux || {};
    if (!joint.shapes.diagramux.Container) {
      joint.shapes.diagramux.Container = joint.dia.Element.define('diagramux.Container', {
        attrs: {
          body: { width: 'calc(w)', height: 'calc(h)', rx: 8, ry: 8, strokeWidth: 2, fillOpacity: 0.85 },
          icon: { x: 8, y: 8, width: 22, height: 22 },
          label: { x: 38, y: 24, fontSize: 13, fontWeight: '700', fill: '#1a1a2e', textAnchor: 'start',
            fontFamily: 'Segoe UI, system-ui, sans-serif' },
        },
      }, {
        markup: [{ tagName: 'rect', selector: 'body' }, { tagName: 'image', selector: 'icon' },
          { tagName: 'text', selector: 'label' }],
      });
    }
    return joint.shapes.diagramux.Container;
  }

  /**
   * options (only graph and paper are required):
   *   joint, dagre        libraries (default window.joint / window.dagre)
   *   host                positioned wrapper for the overlays (paper.el.parentElement)
   *   viewport            element whose box is the visible area (host)
   *   toolbar             element to put Layout / Title / SVG buttons in
   *   containers          {type: {label, stroke, fill, dash, icon, w, h}}
   *   isContainer(type)   extra container types drawn by the editor
   *   typeOf(cell)        default cell.get('nodeType')
   *   idOf(cell)          id the editor stores (default cell.id)
   *   idKeys              attributes holding such ids, renewed on paste
   *   style(type)         {color, icon}
   *   palette             mountPalette options
   *   hooks               {pushUndo(), markDirty(), status(msg), viewChanged(),
   *                        selectionChanged(cells)}
   *   wheelZoom, keyboard, minimap, titleBlock, snapping   false to turn off
   *   connect             true to draw connectors by dragging a handle off a shape
   *   fileName()          base name for the SVG download
   */
  function mount(options) {
    const o = Object.assign({ containers: {}, idKeys: [], hooks: {} }, options);
    const graph = o.graph;
    const paper = o.paper;
    const joint = o.joint || root.joint;
    if (!graph || !paper || !joint) throw new Error('DiagramUx.mount needs joint, graph and paper');
    injectCss();
    const Container = containerShape(joint);
    const host = o.host || paper.el.parentElement;
    const viewport = o.viewport || host;
    host.classList.add('du-host');

    const typeOf = o.typeOf || ((c) => c.get('nodeType') || '');
    const idOf = o.idOf || ((c) => c.id);
    const style = (type) => (o.style && o.style(type)) || {};
    const isContainerType = (type) => !!o.containers[type] || !!(o.isContainer && o.isContainer(type));
    const isBox = (c) => c.isElement() && isContainerType(typeOf(c));
    const hook = (name, arg) => (o.hooks[name] ? o.hooks[name](arg) : undefined);
    const dirty = () => hook('markDirty');
    const rectOf = (c) => {
      const p = c.position();
      const s = c.size();
      return { id: c.id, x: p.x, y: p.y, w: s.width, h: s.height };
    };

    /* ── nesting ── */
    const depth = (c) => c.getAncestors().length;
    function restack() {
      const cells = graph.getCells();
      const boxes = cells.filter(isBox);
      boxes.forEach((c) => {
        const z = -1000 + depth(c) * 10;
        if (c.get('z') !== z) c.set('z', z);
      });
      const others = cells.filter((c) => !isBox(c));
      const lift = liftAbove(boxes.map((c) => c.get('z')), others.map((c) => c.get('z') || 0));
      if (lift) others.forEach((c) => c.set('z', (c.get('z') || 0) + lift));
    }

    function adopt(node) {
      if (!node || !node.isElement()) return;
      const boxes = graph.getElements().filter((b) => b !== node && isBox(b) && !b.isEmbeddedIn(node));
      const id = smallestContainer(rectOf(node), boxes.map(rectOf));
      const next = id ? graph.getCell(id) : null;
      const current = node.getParentCell();
      if (current !== next) {
        if (current) current.unembed(node);
        if (next) next.embed(node);
      }
      restack();
    }

    /* Call before removing a container so its contents survive. */
    function release(cell) {
      if (!cell || !cell.isElement()) return;
      const up = cell.getParentCell();
      cell.getEmbeddedCells().forEach((child) => {
        cell.unembed(child);
        if (up) up.embed(child);
      });
    }

    function createContainer(type, x, y, label, id) {
      const def = o.containers[type] || {};
      const node = new Container({
        id: id || joint.util.uuid(),
        position: { x: x === undefined ? 100 : x, y: y === undefined ? 100 : y },
        size: { width: def.w || 320, height: def.h || 220 },
        attrs: {
          body: { fill: def.fill || '#f4f6fa', stroke: def.stroke || '#5b6b85', strokeDasharray: def.dash || 'none' },
          icon: { 'xlink:href': def.icon || style(type).icon || '' },
          label: { text: label || def.label || type },
        },
      });
      node.set('nodeType', type);
      graph.addCell(node);
      restack();
      return node;
    }

    /* ── resize handle ── */
    const Resize = joint.elementTools.Control.extend({
      children: [{ tagName: 'rect', selector: 'handle',
        attributes: { x: -6, y: -6, width: 12, height: 12, fill: '#2563a8', stroke: '#fff', 'stroke-width': 1.5, cursor: 'nwse-resize' } },
      { tagName: 'rect', selector: 'extras', attributes: { fill: 'none', display: 'none' } }],
      getPosition: (view) => ({ x: view.model.size().width, y: view.model.size().height }),
      setPosition: (view, at) => {
        view.model.resize(Math.max(120, Math.round(at.x / 10) * 10), Math.max(80, Math.round(at.y / 10) * 10));
      },
      onPointerDown: function (evt) {
        hook('pushUndo');
        joint.elementTools.Control.prototype.onPointerDown.call(this, evt);
      },
      /* Once per gesture: some editors record undo on every dirty call. */
      onPointerUp: function (evt) {
        joint.elementTools.Control.prototype.onPointerUp.call(this, evt);
        dirty();
      },
    });

    /* ── connect handles: drag one onto another shape to draw a connector ── */
    const CONNECT = 'du-connect';
    const connectHandles = () => (!o.connect ? [] : [['50%', 0], ['100%', '50%'], ['50%', '100%'], [0, '50%']]
      .map(([x, y]) => new joint.elementTools.Connect({ x: x, y: y,
        markup: [{ tagName: 'circle', selector: 'button', className: 'du-connect',
          attributes: { r: 5, fill: '#2563a8', stroke: '#fff', 'stroke-width': 1.5, cursor: 'crosshair' } }] })));
    const connectView = () => new joint.dia.ToolsView({ name: CONNECT, tools: connectHandles() });

    /* ── selection ── */
    const selected = new Set();
    function paintSelection() {
      graph.getElements().forEach((c) => {
        const view = c.findView(paper);
        if (view) view.el.classList.toggle('du-selected', selected.size > 1 && selected.has(c.id));
      });
      alignBar.hidden = selected.size < 2;
      hook('selectionChanged', selection());
    }
    function selection() {
      return Array.from(selected).map((id) => graph.getCell(id)).filter(Boolean);
    }
    function select(cells) {
      selected.clear();
      cells.forEach((c) => selected.add(c.id));
      paintSelection();
    }
    const movedRoots = () => {
      const all = selection();
      return all.filter((c) => !all.some((p) => p !== c && c.isEmbeddedIn(p)));
    };

    /* ── clipboard, nudge, align, layout ── */
    let clipboard = [];
    let pastes = 0;
    function copy() {
      const roots = selection();
      if (!roots.length) return false;
      const set = new Map();
      roots.forEach((c) => [c].concat(c.getEmbeddedCells({ deep: true })).forEach((x) => set.set(x.id, x)));
      graph.getLinks().forEach((l) => {
        if (set.has(l.source().id) && set.has(l.target().id)) set.set(l.id, l);
      });
      clipboard = Object.values(graph.cloneSubgraph(Array.from(set.values())));
      pastes = 0;
      hook('status', 'Copied ' + roots.length + ' item(s)');
      return true;
    }

    function paste() {
      if (!clipboard.length) return false;
      hook('pushUndo');
      pastes += 1;
      const cells = Object.values(graph.cloneSubgraph(clipboard));
      cells.forEach((c) => {
        if (!c.isElement()) {
          if (c.get('vertices')) c.set('vertices', offsetPoints(c.get('vertices'), 30 * pastes));
          return;
        }
        const p = c.position();
        /* position(), not translate(): the clones are not in a graph yet. */
        c.set('position', { x: p.x + 30 * pastes, y: p.y + 30 * pastes });
        o.idKeys.forEach((k) => { if (c.get(k)) c.set(k, joint.util.uuid()); });
      });
      graph.addCells(cells);
      restack();
      select(cells.filter((c) => c.isElement()));
      dirty();
      return true;
    }

    function nudge(dx, dy) {
      const cells = movedRoots();
      if (!cells.length) return false;
      hook('pushUndo');
      cells.forEach((c) => c.translate(dx, dy));
      dirty();
      return true;
    }

    function align(mode) {
      const cells = movedRoots();
      if (cells.length < 2) { hook('status', 'Shift+click two or more shapes to align them'); return; }
      hook('pushUndo');
      const to = arrange(cells.map(rectOf), mode);
      cells.forEach((c) => {
        const p = c.position();
        c.translate(to[c.id].x - p.x, to[c.id].y - p.y);
      });
      dirty();
    }

    function layout(direction) {
      const cells = graph.getElements().filter((c) => !(o.isDrawing && o.isDrawing(typeOf(c))));
      if (!cells.length) return;
      hook('pushUndo');
      const plan = layoutPlan(
        cells.map((c) => Object.assign({ id: c.id, parent: c.get('parent') || null }, c.size())),
        graph.getLinks().map((l) => ({ source: l.source().id, target: l.target().id })),
        o.dagre || root.dagre, direction);
      cells.forEach((c) => {
        const box = plan[c.id];
        c.set('position', { x: box.x, y: box.y });
        if (isBox(c) && c.getEmbeddedCells().length) c.resize(box.width, box.height);
      });
      graph.getLinks().forEach((l) => l.vertices([]));
      dirty();
    }

    /* ── connectors ── */
    function applyLink(link) {
      const spec = linkSpec(link.get('linkConfig'));
      /* What the editor drew, kept before the first override so 'default' can return to it. */
      if (!link.get('duDefault') && (spec.router !== undefined || spec.connector)) {
        link.set('duDefault', { router: link.get('router') || null, connector: link.get('connector') || null });
      }
      if (spec.reset && link.get('duDefault')) {
        const own = link.get('duDefault');
        ['router', 'connector'].forEach((k) => { if (own[k]) link.set(k, own[k]); else link.unset(k); });
      }
      if (spec.router) link.router(spec.router.name, spec.router.args);
      else if (spec.router === null) link.unset('router');
      if (spec.connector) link.connector(spec.connector.name, spec.connector.args);
      ['source', 'target'].forEach((end) => {
        const current = link.get(end);
        if (spec[end] && current && current.id) {
          link.set(end, Object.assign({ id: current.id }, current.port ? { port: current.port } : {}, spec[end]));
        }
      });
    }
    /* key is routing, srcSide or tgtSide; '' means automatic. */
    function setLink(link, key, value) {
      hook('pushUndo');
      link.set('linkConfig', Object.assign({}, link.get('linkConfig'), { [key]: value }));
      applyLink(link);
      dirty();
    }

    /* ── stored fields ── */
    function states() {
      const nodes = {};
      graph.getElements().forEach((c) => {
        const parent = c.getParentCell();
        nodes[idOf(c)] = Object.assign({ parent: parent ? idOf(parent) : null }, c.size());
      });
      const end = (l, side) => {
        const cell = graph.getCell(l[side]().id);
        return cell ? idOf(cell) : l[side]().id;
      };
      return {
        nodes: nodes,
        links: graph.getLinks().map((l) => Object.assign({ id: l.id, source: end(l, 'source'), target: end(l, 'target'),
          vertices: l.vertices() }, l.get('linkConfig'))),
      };
    }
    /* data: the editor's own {nodes, edges[, boundaries]} payload. */
    const serialize = (data, lists) => mergeFields(data, states(), titleBlock.get(), lists);

    /* After the editor rendered `data`; cellFor maps a stored id to a cell. */
    function restore(data, cellFor, lists) {
      const find = cellFor || ((id) => graph.getCells().find((c) => c.isElement() && idOf(c) === id));
      const all = [].concat(...(lists || ['nodes']).map((k) => data[k] || []));
      all.forEach((n) => {
        const cell = find(n.id);
        if (cell && n.width && n.height) cell.resize(n.width, n.height);
      });
      all.forEach((n) => {
        const child = n.parent && find(n.id);
        const parent = child && find(n.parent);
        if (parent && child.getParentCell() !== parent) parent.embed(child);
      });
      const live = graph.getLinks().map((l) => ({ id: l.id, source: l.source().id, target: l.target().id, link: l }));
      const edges = (data.edges || []).map((e) => {
        const a = find(e.source);
        const b = find(e.target);
        return { id: e.id, source: a && a.id, target: b && b.id };
      });
      matchEdges(edges, live).forEach((hit, i) => {
        if (!hit) return;
        const fields = pick(data.edges[i], LINK_FIELDS);
        if (fields.vertices) hit.link.vertices(fields.vertices);
        delete fields.vertices;
        if (Object.keys(fields).length) {
          hit.link.set('linkConfig', fields);
          applyLink(hit.link);
        }
      });
      titleBlock.set(data.titleBlock);
      restack();
    }

    /* ── view: works whether the editor scrolls, translates or both ── */
    const visible = () => {
      const r = viewport.getBoundingClientRect();
      const a = paper.clientToLocalPoint(r.left, r.top);
      const b = paper.clientToLocalPoint(r.right, r.bottom);
      return { x: a.x, y: a.y, w: b.x - a.x, h: b.y - a.y };
    };
    function centerOn(x, y) {
      const now = visible();
      const s = paper.scale().sx;
      const t = paper.translate();
      paper.translate(t.tx - (x - now.x - now.w / 2) * s, t.ty - (y - now.y - now.h / 2) * s);
      hook('viewChanged');
    }
    function wheel(e) {
      e.preventDefault();
      const r = paper.el.getBoundingClientRect();
      const t = paper.translate();
      const next = zoomAt({ s: paper.scale().sx, tx: t.tx, ty: t.ty }, e.clientX - r.left, e.clientY - r.top,
        e.deltaY < 0 ? 1.1 : 1 / 1.1);
      paper.scale(next.s, next.s);
      paper.translate(next.tx, next.ty);
      hook('viewChanged');
    }

    /* ── overlays ── */
    const titleBlock = createTitleBlock(host, dirty);
    const alignBar = el('div', { className: 'du-bar du-align', hidden: true });
    [['left', '⇤', 'Align left'], ['center', '↔', 'Align centres'], ['right', '⇥', 'Align right'],
      ['top', '⤒', 'Align top'], ['middle', '↕', 'Align middles'], ['bottom', '⤓', 'Align bottom'],
      ['distribute-h', '⋯', 'Distribute horizontally'], ['distribute-v', '⋮', 'Distribute vertically']]
      .forEach(([mode, glyph, title]) => alignBar.appendChild(button(glyph, title, () => align(mode))));
    host.appendChild(alignBar);

    const linkBar = el('div', { className: 'du-bar du-link', hidden: true });
    let activeLink = null;
    const chooser = (key, label, values, auto) => {
      const select_ = el('select', { title: label },
        [''].concat(values).map((v) => el('option', { value: v, textContent: v || auto })));
      select_.setAttribute('aria-label', label);
      select_.addEventListener('change', () => { if (activeLink) setLink(activeLink, key, select_.value); });
      linkBar.appendChild(el('label', { textContent: label + ' ' }, [select_]));
      return [key, select_];
    };
    const choosers = [chooser('routing', 'Connector', ROUTINGS, 'default'),
      chooser('srcSide', 'From', SIDES, 'auto'), chooser('tgtSide', 'To', SIDES, 'auto')];
    host.appendChild(linkBar);
    function showLink(link) {
      activeLink = link;
      linkBar.hidden = !link;
      if (link) choosers.forEach(([key, s]) => { s.value = (link.get('linkConfig') || {})[key] || ''; });
    }

    const tools = [button('Auto-layout', 'Arrange the diagram', () => layout('TB'))];
    if (o.titleBlock !== false) tools.push(button('Title block', 'Show or remove the title block', () => titleBlock.toggle()));
    tools.push(button('SVG', 'Export the diagram as drawn', () => exportSvg()));
    if (o.toolbar) tools.forEach((b) => o.toolbar.appendChild(b));
    else host.appendChild(el('div', { className: 'du-bar du-tools' }, tools));

    const palette = o.palette ? mountPalette(o.palette) : null;

    let redraw = () => {};
    if (o.minimap !== false) {
      redraw = createMinimap(host, {
        items: () => graph.getElements().map((c) => Object.assign(rectOf(c), { box: isBox(c), color:
          (o.containers[typeOf(c)] || {}).stroke || style(typeOf(c)).color || c.attr('body/stroke') })),
        view: visible,
        centerOn: centerOn,
      });
    }

    /* ── SVG export ── */
    const PAINT = ['fill', 'fill-opacity', 'stroke', 'stroke-width', 'stroke-dasharray', 'opacity',
      'font-family', 'font-size', 'font-weight'];
    function buildSvg() {
      paper.removeTools();
      const box = paper.getContentArea({ useModelGeometry: false });
      const pad = 30;
      const foot = titleBlock.get() ? TITLE_FIELDS.length * 15 + 10 : 0;
      const w = Math.ceil(box.width + pad * 2);
      const h = Math.ceil(box.height + pad * 2 + foot);
      const NS = 'http://www.w3.org/2000/svg';
      const svg = paper.svg.cloneNode(true);
      /* Styles set by the page's stylesheets do not travel with the file. */
      const live = paper.svg.querySelectorAll('rect,circle,ellipse,path,polygon,polyline,line,text,tspan');
      const copies = svg.querySelectorAll('rect,circle,ellipse,path,polygon,polyline,line,text,tspan');
      live.forEach((node, i) => {
        const computed = window.getComputedStyle(node);
        PAINT.forEach((p) => copies[i].style.setProperty(p, computed.getPropertyValue(p)));
      });
      svg.querySelectorAll('.joint-tools-layer, .du-guide, .joint-port, .marker-vertices, .link-tools, ' +
        '.marker-arrowheads, .connection-wrap, [joint-selector="wrapper"]').forEach((n) => n.remove());
      svg.querySelectorAll('.du-selected').forEach((n) => n.classList.remove('du-selected'));
      const layers = svg.querySelector('.joint-layers') || svg.querySelector('.joint-viewport');
      if (layers) layers.removeAttribute('transform');
      svg.setAttribute('xmlns', NS);
      svg.setAttribute('xmlns:xlink', 'http://www.w3.org/1999/xlink');
      svg.setAttribute('width', w);
      svg.setAttribute('height', h);
      svg.setAttribute('viewBox', [box.x - pad, box.y - pad, w, h].join(' '));
      const add = (tag, attrs, before) => {
        const n = document.createElementNS(NS, tag);
        Object.entries(attrs).forEach(([k, v]) => n.setAttribute(k, v));
        svg.insertBefore(n, before || null);
        return n;
      };
      const bg = (paper.options.background || {}).color;
      const back = bg && bg !== 'transparent' ? bg : window.getComputedStyle(viewport).backgroundColor;
      add('rect', { x: box.x - pad, y: box.y - pad, width: w, height: h,
        fill: !back || back === 'rgba(0, 0, 0, 0)' ? '#ffffff' : back }, svg.firstChild);
      const block = titleBlock.get();
      if (block) {
        add('rect', { x: box.x - 8, y: box.y + box.height + pad - 14, width: 260,
          height: TITLE_FIELDS.length * 15 + 8, fill: '#ffffff', stroke: '#5a6e8c' });
        TITLE_FIELDS.forEach(([key, name], i) => {
          add('text', { x: box.x, y: box.y + box.height + pad + i * 15, 'font-size': 12, fill: '#1a1a2e',
            'font-family': 'Segoe UI, system-ui, sans-serif' }).textContent = name + ': ' + (block[key] || '');
        });
      }
      return svg;
    }

    async function exportSvg() {
      if (!graph.getCells().length) { hook('status', 'Nothing to export'); return; }
      const svg = buildSvg();
      /* Icons served by URL are embedded so the file stands alone. */
      for (const image of svg.querySelectorAll('image')) {
        const href = image.getAttribute('xlink:href') || image.getAttribute('href') || '';
        if (!href || href.startsWith('data:')) continue;
        const blob = await (await fetch(href)).blob();
        image.setAttribute('xlink:href', await new Promise((done) => {
          const reader = new FileReader();
          reader.onload = () => done(reader.result);
          reader.readAsDataURL(blob);
        }));
      }
      const block = titleBlock.get();
      const name = (block && block.title) || (o.fileName && o.fileName()) || 'diagram';
      const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)], { type: 'image/svg+xml' }));
      el('a', { href: url, download: name.replace(/[^\w.-]+/g, '-') + '.svg' }).click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    /* ── drag: guides, snapping, re-parenting, undo ── */
    const lines = {};
    let drag = null;
    function line(axis, at) {
      if (!lines[axis]) {
        lines[axis] = document.createElementNS('http://www.w3.org/2000/svg', 'line');
        lines[axis].setAttribute('class', 'du-guide');
      }
      const l = lines[axis];
      if (at === null) { l.remove(); return; }
      const t = paper.translate();
      const px = at * paper.scale().sx + (axis === 'x' ? t.tx : t.ty);
      const attrs = axis === 'x' ? { x1: px, x2: px, y1: 0, y2: 10000 } : { x1: 0, x2: 10000, y1: px, y2: px };
      Object.entries(attrs).forEach(([k, v]) => l.setAttribute(k, v));
      paper.svg.appendChild(l);
    }
    const snap = (cell) => guides(rectOf(cell), graph.getElements()
      .filter((x) => x !== cell && !x.isEmbeddedIn(cell) && !cell.isEmbeddedIn(x)).map(rectOf), 6);

    paper.on('element:pointerdown', (view) => { drag = { id: view.model.id, from: view.model.position() }; });
    paper.on('element:pointermove', (view) => {
      if (o.snapping === false) return;
      const g = snap(view.model);
      line('x', g.x);
      line('y', g.y);
    });
    paper.on('element:pointerup', (view) => {
      const cell = view.model;
      line('x', null);
      line('y', null);
      const start = drag;
      drag = null;
      if (!start || start.id !== cell.id) return;
      let to = cell.position();
      if (to.x === start.from.x && to.y === start.from.y) return;
      if (o.snapping !== false) {
        const g = snap(cell);
        cell.translate(g.dx, g.dy);
        to = cell.position();
      }
      /* The editor's undo captures "now", so step back for the capture. */
      cell.translate(start.from.x - to.x, start.from.y - to.y);
      hook('pushUndo');
      cell.translate(to.x - start.from.x, to.y - start.from.y);
      adopt(cell);
      dirty();
    });

    paper.on('element:pointerclick', (view, evt) => {
      const cell = view.model;
      showLink(null);
      if (evt && (evt.shiftKey || evt.ctrlKey || evt.metaKey)) {
        if (selected.has(cell.id)) selected.delete(cell.id);
        else selected.add(cell.id);
        paintSelection();
        return;
      }
      select([cell]);
      paper.removeTools();
      if (isBox(cell)) {
        view.addTools(new joint.dia.ToolsView({ tools: [new Resize({ selector: 'body' })].concat(connectHandles()) }));
      } else if (o.connect) {
        view.addTools(connectView());   // a touch screen has no hover
      }
    });
    paper.on('link:pointerclick', (view) => { paper.removeTools(); select([]); showLink(view.model); });
    paper.on('blank:pointerclick', () => { paper.removeTools(); select([]); showLink(null); });
    paper.on('scale translate', () => redraw());
    viewport.addEventListener('scroll', () => redraw());
    graph.on('change add remove reset', () => redraw());
    graph.on('remove', (cell) => {
      if (selected.delete(cell.id)) paintSelection();
      if (cell === activeLink) showLink(null);
    });
    graph.on('add', (cell) => { if (cell.isLink() && cell.get('linkConfig')) applyLink(cell); });

    /* JointJS cancels the mousedown, so a focused field would keep the keyboard
     * and copy / arrow / Delete keys would never reach the diagram. */
    paper.on('cell:pointerdown blank:pointerdown', () => {
      const a = document.activeElement;
      if (a && a.blur && !paper.el.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) a.blur();
    });

    /* ── drawing connectors ── */
    if (o.connect) {
      const allow = paper.options.validateConnection;
      paper.options.validateConnection = function (from, magnetFrom, to) {
        return !!to && to.model.isElement() && from !== to && allow.apply(this, arguments);
      };
      paper.on('element:mouseenter', (view) => { if (!view.hasTools()) view.addTools(connectView()); });
      paper.on('element:mouseleave', (view) => { if (view.hasTools(CONNECT)) view.removeTools(); });
      let drawing = null;
      graph.on('add', (cell) => { if (cell.isLink() && !cell.target().id) drawing = cell; });
      graph.on('batch:stop', (data) => {
        if (!data || data.batchName !== 'add-link') return;
        const link = drawing;
        drawing = null;
        if (!link || !link.graph || !link.source().id || !link.target().id) return;
        /* The editor's undo captures "now", so step back for the capture. */
        link.remove();
        hook('pushUndo');
        link.addTo(graph);
        dirty();
      });
    }

    if (o.wheelZoom !== false) viewport.addEventListener('wheel', wheel, { passive: false });
    if (o.keyboard !== false) {
      document.addEventListener('keydown', (e) => {
        const target = document.activeElement || {};
        if (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable) return;
        const mod = e.ctrlKey || e.metaKey;
        const step = e.shiftKey ? 10 : 1;
        const arrows = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
        let done = false;
        if (mod && e.key === 'c') done = !window.getSelection().toString() && copy();
        else if (mod && e.key === 'v') done = paste();
        else if (arrows[e.key]) done = nudge(arrows[e.key][0], arrows[e.key][1]);
        if (done) e.preventDefault();
      });
    }

    return {
      createContainer: createContainer, isContainerType: isContainerType, adopt: adopt, release: release,
      restack: restack, select: select, selection: selection, copy: copy, paste: paste, nudge: nudge,
      align: align, layout: layout, setLink: setLink, applyLink: applyLink, serialize: serialize,
      restore: restore, buildSvg: buildSvg, exportSvg: exportSvg, titleBlock: titleBlock, palette: palette,
      noteRecent: (type) => { if (palette) palette.noteRecent(type); },
    };
  }

  const api = {
    SIDES: SIDES, ROUTINGS: ROUTINGS, TITLE_FIELDS: TITLE_FIELDS,
    toggleFavorite: toggleFavorite, pushRecent: pushRecent, matchPalette: matchPalette, arrange: arrange,
    guides: guides, zoomAt: zoomAt, smallestContainer: smallestContainer, layoutPlan: layoutPlan,
    planPaste: planPaste, liftAbove: liftAbove, linkSpec: linkSpec, matchEdges: matchEdges, mergeFields: mergeFields,
    modelToSvg: modelToSvg, createTitleBlock: createTitleBlock, createMinimap: createMinimap,
    mountPalette: mountPalette, mount: mount,
  };
  root.DiagramUx = api;
  if (root.joint) containerShape(root.joint);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
