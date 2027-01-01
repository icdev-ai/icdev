/* [CUI // SP-CTI] Drawing features for the editors that draw with <div> + SVG
 * (cnvopt-ux-05): Quality, AI/ML and Workflow Studio. The JointJS editors use
 * diagram-ux.js; its pure helpers are reused here.
 *
 * Containers are stored apart from the node list and membership is read from
 * geometry (the centre of a shape inside a box), so no assessment, export or
 * workflow run ever sees a container as a node and no node gains a field.
 */
(function (root) {
  'use strict';

  const DU = root.DiagramUx || (typeof require === 'function' ? require('./diagram-ux.js') : null);
  const NS = 'http://www.w3.org/2000/svg';
  const ROUTES = ['orthogonal', 'curved', 'straight'];

  /* ── Pure helpers ────────────────────────────────────────────────────── */
  const esc = (s) => String(s === undefined || s === null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

  /* Path between the facing sides of two {x,y,w,h} boxes, plus its midpoint. */
  function edgePath(a, b, routing) {
    const acx = a.x + a.w / 2;
    const acy = a.y + a.h / 2;
    const bcx = b.x + b.w / 2;
    const bcy = b.y + b.h / 2;
    const across = Math.abs(bcx - acx) >= Math.abs(bcy - acy);
    const sx = Math.sign(bcx - acx) || 1;
    const sy = Math.sign(bcy - acy) || 1;
    const x1 = across ? acx + sx * a.w / 2 : acx;
    const y1 = across ? acy : acy + sy * a.h / 2;
    const x2 = across ? bcx - sx * b.w / 2 : bcx;
    const y2 = across ? bcy : bcy - sy * b.h / 2;
    const mx = (x1 + x2) / 2;
    const my = (y1 + y2) / 2;
    let d;
    if (routing === 'orthogonal') d = across ? `M${x1} ${y1}H${mx}V${y2}H${x2}` : `M${x1} ${y1}V${my}H${x2}V${y2}`;
    else if (routing === 'curved') {
      d = across ? `M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}` : `M${x1} ${y1}C${x1} ${my} ${x2} ${my} ${x2} ${y2}`;
    } else d = `M${x1} ${y1}L${x2} ${y2}`;
    return { d: d, mx: mx, my: my };
  }

  /* {id: id of the smallest container holding it, or null}. A container only
   * nests inside a larger one, so two can never hold each other. */
  function parentsOf(rects, boxes) {
    const out = {};
    const boxIds = new Set(boxes.map((b) => b.id));
    rects.forEach((r) => {
      const bigger = boxIds.has(r.id) ? boxes.filter((b) => b.w * b.h > r.w * r.h) : boxes;
      out[r.id] = DU.smallestContainer(r, bigger);
    });
    return out;
  }

  /* The ids plus everything drawn inside any container among them. */
  function withMembers(ids, parents) {
    const out = new Set(ids);
    for (let grew = true; grew;) {
      grew = false;
      Object.keys(parents).forEach((id) => {
        if (parents[id] && out.has(parents[id]) && !out.has(id)) { out.add(id); grew = true; }
      });
    }
    return Array.from(out);
  }

  /* The adapter half for editors whose design is a plain {nodes, edges} object.
   * Containers live in graph.groups, except types an editor already stores in
   * another list (listFor). An absent list stays absent until something is added.
   * isZoneNode marks nodes that are drawn and handled as containers but stay in
   * graph.nodes, so the stored meaning of the design does not change. */
  function graphStore(get, options) {
    const o = options || {};
    const listFor = o.listFor || (() => 'groups');
    const lists = o.lists || ['groups'];
    const isZone = o.isZoneNode || (() => false);
    const dropNodes = (ids) => {
      const g = get();
      g.nodes = (g.nodes || []).filter((n) => !ids.includes(n.id));
      g.edges = (g.edges || []).filter((e) => !ids.includes(e.source) && !ids.includes(e.target));
    };
    const setRoute = (edge, value) => {
      if (ROUTES.includes(value)) edge.raw.routing = value;
      else delete edge.raw.routing;
    };
    return {
      nodes: () => (get().nodes || []).filter((n) => !isZone(n)),
      groups: () => [].concat(...lists.map((k) => get()[k] || []), (get().nodes || []).filter(isZone)),
      addGroup: (g) => { const k = listFor(g.type); (get()[k] || (get()[k] = [])).push(g); },
      removeGroups: (ids) => {
        lists.forEach((k) => {
          if (get()[k]) get()[k] = get()[k].filter((g) => !ids.includes(g.id));
        });
        const zones = (get().nodes || []).filter((n) => isZone(n) && ids.includes(n.id)).map((n) => n.id);
        if (zones.length) dropNodes(zones);
      },
      removeNodes: dropNodes,
      edges: () => (get().edges || []).map((e, i) => ({ id: e.id || 'edge-' + i, source: e.source, target: e.target,
        label: e.label, routing: e.routing, raw: e })),
      connect: (source, target) => {
        const g = get();
        (g.edges || (g.edges = [])).push(Object.assign({ source: source, target: target }, o.newEdge && o.newEdge()));
      },
      removeEdge: (edge) => { get().edges = get().edges.filter((e) => e !== edge.raw); },
      setRoute: setRoute,
      insert: (nodes, edges) => {
        const g = get();
        g.nodes = (g.nodes || []).concat(nodes);
        g.edges = (g.edges || []).concat(edges.map((e) => Object.assign({}, e.raw,
          { source: e.source, target: e.target }, e.raw.id ? { id: e.id } : {})));
      },
      getTitle: () => get().titleBlock,
      setTitle: (value) => {
        if (value) get().titleBlock = Object.assign({}, value);
        else delete get().titleBlock;
        if (o.touch) o.touch();
      },
    };
  }

  /* options: {nodes:[{id,label,x,y,w,h}], groups:[{id,label,x,y,width,height}],
   * edges:[{source,target,label,routing}], style(node), groupStyle(group),
   * titleBlock, defaultRouting} */
  function buildSvg(options) {
    const groups = options.groups || [];
    const boxes = groups.map((g) => ({ id: g.id, x: g.x, y: g.y, w: g.width, h: g.height }));
    const rects = options.nodes.concat(boxes);
    const parents = parentsOf(rects, boxes);
    const isGroup = new Set(boxes.map((b) => b.id));
    const model = options.nodes.map((n) => Object.assign({}, n, { width: n.w, height: n.h, parent: parents[n.id] }));
    const frames = groups.map((g) => Object.assign({}, g, { parent: parents[g.id] }));
    const svg = DU.modelToSvg(frames.concat(model), [], {
      titleBlock: options.titleBlock,
      style: (n) => (isGroup.has(n.id) ? (options.groupStyle ? options.groupStyle(n) : { dash: '6 4', fill: '#f4f6fa' })
        : (options.style ? options.style(n) : {})),
    });
    const byId = new Map(boxes.concat(options.nodes).map((n) => [n.id, n]));
    const lines = (options.edges || []).map((e) => {
      const a = byId.get(e.source);
      const b = byId.get(e.target);
      if (!a || !b) return '';
      const p = edgePath(a, b, e.routing || options.defaultRouting);
      return `<path d="${p.d}" fill="none" stroke="#5a6e8c" stroke-width="1.5" marker-end="url(#du-arrow)"/>` +
        (e.label ? `<text x="${p.mx}" y="${p.my - 5}" text-anchor="middle" font-size="10" fill="#4a5568">${esc(e.label)}</text>` : '');
    }).join('');
    return svg.replace(/<\/svg>$/, () => lines + '</svg>');
  }

  /* ── Browser part ────────────────────────────────────────────────────── */
  const CSS = '.dud-groups,.dud-edges{position:absolute;top:0;left:0;overflow:visible}' +
    // An <svg> with a zero side paints nothing, and a world element may have no size of its own.
    '.dud-groups{width:0;height:0}.dud-edges{width:1px;height:1px;pointer-events:none}' +
    '.dud-group{position:absolute;border:2px dashed;border-radius:10px;pointer-events:none;box-sizing:border-box}' +
    '.dud-group-head{position:absolute;left:0;top:0;right:0;height:22px;padding:0 8px;font-size:11px;font-weight:700;' +
    'line-height:22px;overflow:hidden;white-space:nowrap;cursor:move;pointer-events:auto;border-radius:8px 8px 0 0}' +
    '.dud-resize{position:absolute;right:-6px;bottom:-6px;width:12px;height:12px;background:#2563a8;border:1.5px solid #fff;' +
    'cursor:nwse-resize;pointer-events:auto}' +
    '.dud-hit{stroke:transparent;stroke-width:12px;fill:none;pointer-events:stroke;cursor:pointer}' +
    '.dud-line{fill:none;stroke-width:1.6px;pointer-events:none}' +
    '.dud-line.dud-on{stroke:#e9a23b!important;stroke-width:3px}' +
    '[data-du-id].du-selected{outline:2px solid #e9a23b;outline-offset:2px}' +
    '.dud-handle{position:absolute;width:10px;height:10px;border-radius:50%;background:#2563a8;border:1.5px solid #fff;' +
    'opacity:0;cursor:crosshair;z-index:5}' +
    '[data-du-id]:hover>.dud-handle{opacity:1}' +
    '.dud-handle.r{right:-7px;top:calc(50% - 6px)}.dud-handle.b{bottom:-7px;left:calc(50% - 6px)}' +
    '.dud-guide{position:absolute;background:#e94560;pointer-events:none;z-index:20}' +
    '.dud-icon{width:20px;height:20px;flex-shrink:0;pointer-events:none}' +
    // A stylesheet glyph on the icon slot would otherwise show beside ours.
    ':has(>.dud-icon)::before{content:none!important}';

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

  function download(blob, name) {
    const url = URL.createObjectURL(blob);
    el('a', { href: url, download: name }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  /* See the adapter list in the editors that call this. */
  function attach(options) {
    const o = Object.assign({ groupTypes: {}, defaultRouting: 'straight', snap: (v) => v }, options);
    const host = o.host;
    const world = o.world;
    if (!document.getElementById('dud-style')) {
      document.head.appendChild(el('style', { id: 'dud-style', textContent: CSS }));
    }
    const selected = new Set();
    let activeEdge = null;
    let clipboard = null;
    let pastes = 0;
    let shownTitle = 'null';
    let minimap = null;

    host.classList.add('du-host');
    const groupLayer = el('div', { className: 'dud-groups' });
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('class', 'dud-edges' + (o.svgClass ? ' ' + o.svgClass : ''));
    world.insertBefore(svg, world.firstChild);
    world.insertBefore(groupLayer, svg);

    const newId = o.newId || (() => 'du-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7));
    const scale = () => (o.view ? o.view().s : 1) || 1;
    const toModel = (e) => {
      const r = world.getBoundingClientRect();
      return { x: (e.clientX - r.left) / scale(), y: (e.clientY - r.top) / scale() };
    };
    const rectOf = (n) => Object.assign({ id: n.id, x: n.x || 0, y: n.y || 0 }, o.size(n));
    const boxOf = (g) => ({ id: g.id, x: g.x, y: g.y, w: g.width, h: g.height });
    const allRects = () => o.nodes().map(rectOf).concat(o.groups().map(boxOf));
    const currentParents = () => parentsOf(allRects(), o.groups().map(boxOf));
    const item = (id) => o.nodes().find((n) => n.id === id) || o.groups().find((g) => g.id === id);
    const groupType = (g) => o.groupTypes[g.type] || { label: 'Group', stroke: '#5b6b85' };
    const caption = (g) => (o.groupCaption ? o.groupCaption(g) : g.label || groupType(g).label);
    const before = () => { if (o.before) o.before(); };
    const commit = () => { if (o.commit) o.commit(); refresh(); };
    const say = (msg) => { if (o.status) o.status(msg); };

    /* ── drawing ── */
    function drawGroups() {
      groupLayer.replaceChildren(...o.groups().slice()
        .sort((a, b) => b.width * b.height - a.width * a.height)
        .map((g) => {
          const t = groupType(g);
          const color = /^#[0-9a-f]{6}$/i.test(t.stroke) ? t.stroke : '#5b6b85';
          const head = el('div', { className: 'dud-group-head', textContent: caption(g),
            title: 'Drag to move with contents; double-click to rename' });
          head.style.cssText = `color:${color};background:${color}22`;
          head.addEventListener('mousedown', (e) => press(e, g.id));
          head.addEventListener('dblclick', (e) => {
            e.stopPropagation();
            const name = window.prompt('Container name', g.label || t.label);
            if (name === null) return;
            before();
            g.label = name;
            commit();
          });
          const grip = el('div', { className: 'dud-resize' });
          grip.addEventListener('mousedown', (e) => resize(e, g));
          const box = el('div', { className: 'dud-group' }, [head, grip]);
          box.style.cssText = `left:${g.x}px;top:${g.y}px;width:${g.width}px;height:${g.height}px;` +
            `border-color:${color}${selected.has(g.id) ? '' : '99'};background:${color}0d` +
            (selected.has(g.id) ? ';outline:2px solid #e9a23b' : '');
          return box;
        }));
    }

    function drawEdges() {
      const byId = new Map(o.groups().map(boxOf).concat(o.nodes().map(rectOf)).map((r) => [r.id, r]));
      const parts = [];
      svg.replaceChildren();
      const defs = document.createElementNS(NS, 'defs');
      defs.innerHTML = '<marker id="dud-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" ' +
        'markerUnits="userSpaceOnUse" orient="auto"><path d="M0 1L9 5L0 9z" fill="#818cf8"/></marker>';
      svg.appendChild(defs);
      o.edges().forEach((edge) => {
        const a = byId.get(edge.source);
        const b = byId.get(edge.target);
        if (!a || !b) return;
        const p = edgePath(a, b, edge.routing || o.defaultRouting);
        const add = (tag, attrs) => {
          const n = document.createElementNS(NS, tag);
          Object.entries(attrs).forEach(([k, v]) => n.setAttribute(k, v));
          svg.appendChild(n);
          return n;
        };
        const line = add('path', { d: p.d, stroke: edge.color || '#818cf8', 'marker-end': 'url(#dud-arrow)',
          class: 'dud-line' + (activeEdge === edge.id ? ' dud-on' : ''), 'data-from': edge.source, 'data-to': edge.target });
        const hit = add('path', { d: p.d, class: 'dud-hit' });
        hit.addEventListener('mousedown', (e) => {
          e.stopPropagation();
          e.preventDefault();
          selected.clear();
          activeEdge = edge.id;
          paint();
          drawEdges();
        });
        if (edge.label) {
          add('text', { x: p.mx, y: p.my - 6, 'text-anchor': 'middle', 'font-size': 9,
            fill: edge.color || '#818cf8' }).textContent = edge.label;
        }
        parts.push(line);
      });
      const chosen = o.edges().find((e) => e.id === activeEdge);
      linkBar.hidden = !chosen;
      if (chosen) routeSelect.value = chosen.routing || '';
    }

    /* Mark node elements and give each its connect handles and icon. */
    function decorate() {
      o.nodes().forEach((n) => {
        const node = o.el(n.id);
        if (!node) return;
        node.dataset.duId = n.id;
        node.style.pointerEvents = 'auto';
        if (o.handles !== false && !node.querySelector(':scope > .dud-handle')) {
          ['r', 'b'].forEach((side) => {
            const handle = el('div', { className: 'dud-handle ' + side, title: 'Drag to another shape to connect' });
            handle.addEventListener('mousedown', (e) => connectFrom(e, n.id));
            node.appendChild(handle);
          });
        }
        const uri = o.icon && o.icon(n);
        if (uri) {
          let img = node.querySelector(':scope .dud-icon');
          if (!img) {
            img = el('img', { className: 'dud-icon', alt: '', draggable: false });
            if (o.placeIcon) o.placeIcon(node, img);
            else node.prepend(img);
          }
          if (img.getAttribute('src') !== uri) img.setAttribute('src', uri);
        }
      });
    }

    function paint() {
      o.nodes().forEach((n) => {
        const node = o.el(n.id);
        if (node) node.classList.toggle('du-selected', selected.has(n.id));
      });
      alignBar.hidden = selected.size < 2;
      drawGroups();
    }

    function refresh() {
      Array.from(selected).forEach((id) => { if (!item(id)) selected.delete(id); });
      decorate();
      paint();
      drawEdges();
      const value = (o.getTitle && o.getTitle()) || null;
      if (JSON.stringify(value) !== shownTitle) {
        shownTitle = JSON.stringify(value);
        titleBlock.set(value);
      }
      if (minimap) minimap();
    }

    function select(ids) {
      selected.clear();
      ids.forEach((id) => selected.add(id));
      activeEdge = null;
      paint();
      drawEdges();
      if (o.onSelect) o.onSelect(Array.from(selected));
    }

    /* ── drag ── */
    function track(move, up) {
      const onUp = (e) => {
        window.removeEventListener('mousemove', move, true);
        window.removeEventListener('mouseup', onUp, true);
        if (up) up(e);
      };
      window.addEventListener('mousemove', move, true);
      window.addEventListener('mouseup', onUp, true);
    }

    const guideEls = {};
    function guide(axis, at) {
      if (at === null) { if (guideEls[axis]) guideEls[axis].remove(); return; }
      const line = guideEls[axis] || (guideEls[axis] = el('div', { className: 'dud-guide' }));
      line.style.cssText = axis === 'x' ? `left:${at}px;top:-2000px;width:1px;height:10000px`
        : `top:${at}px;left:-2000px;height:1px;width:10000px`;
      world.appendChild(line);
    }

    function press(e, id) {
      if (e.button !== 0) return;
      e.stopPropagation();
      e.preventDefault();
      if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
      const toggle = e.shiftKey || e.ctrlKey || e.metaKey;
      if (toggle) {
        select(selected.has(id) ? Array.from(selected).filter((s) => s !== id) : Array.from(selected).concat(id));
        return;
      }
      if (!selected.has(id)) select([id]);
      const from = toModel(e);
      const parents = currentParents();
      const moving = withMembers(Array.from(selected), parents).map(item).filter(Boolean);
      const start = new Map(moving.map((m) => [m.id, { x: m.x || 0, y: m.y || 0 }]));
      const still = allRects().filter((r) => !start.has(r.id));
      const lead = item(id);
      const leadRect = lead.width ? boxOf(lead) : rectOf(lead);
      let moved = false;
      track((ev) => {
        const at = toModel(ev);
        let dx = at.x - from.x;
        let dy = at.y - from.y;
        if (!moved && Math.abs(dx) < 3 && Math.abs(dy) < 3) return;
        if (!moved) { moved = true; before(); }
        const s = start.get(id);
        const g = DU.guides({ x: s.x + dx, y: s.y + dy, w: leadRect.w, h: leadRect.h }, still, 6);
        dx = g.x === null ? o.snap(s.x + dx) - s.x : dx + g.dx;
        dy = g.y === null ? o.snap(s.y + dy) - s.y : dy + g.dy;
        guide('x', g.x);
        guide('y', g.y);
        moving.forEach((m) => {
          m.x = start.get(m.id).x + dx;
          m.y = start.get(m.id).y + dy;
          if (!m.width) o.place(m);
        });
        drawGroups();
        drawEdges();
      }, () => {
        guide('x', null);
        guide('y', null);
        if (moved) commit();
        else if (selected.size > 1) select([id]);
      });
    }

    function resize(e, g) {
      e.stopPropagation();
      e.preventDefault();
      const from = toModel(e);
      const size = { w: g.width, h: g.height };
      let moved = false;
      track((ev) => {
        const at = toModel(ev);
        if (!moved) { moved = true; before(); }
        g.width = Math.max(120, Math.round((size.w + at.x - from.x) / 10) * 10);
        g.height = Math.max(80, Math.round((size.h + at.y - from.y) / 10) * 10);
        drawGroups();
      }, () => { if (moved) commit(); });
    }

    function connectFrom(e, source) {
      e.stopPropagation();
      e.preventDefault();
      const band = document.createElementNS(NS, 'path');
      band.setAttribute('class', 'dud-line');
      band.setAttribute('stroke', '#f59e0b');
      band.setAttribute('stroke-dasharray', '6 4');
      const from = rectOf(item(source));
      track((ev) => {
        const at = toModel(ev);
        band.setAttribute('d', edgePath(from, { x: at.x, y: at.y, w: 0, h: 0 }, o.defaultRouting).d);
        svg.appendChild(band);
      }, (ev) => {
        band.remove();
        const over = document.elementFromPoint(ev.clientX, ev.clientY);
        const target = over && over.closest('[data-du-id]');
        if (target && world.contains(target)) connect(source, target.dataset.duId);
      });
    }

    function connect(source, target) {
      if (source === target) return false;
      if (o.edges().some((x) => x.source === source && x.target === target)) { say('Already connected'); return false; }
      before();
      o.connect(source, target);
      commit();
      return true;
    }

    /* Capture phase: the editor's own node handlers must not also start a drag.
     * Ports and buttons inside a node keep their own behaviour. */
    world.addEventListener('mousedown', (e) => {
      const node = e.target.closest('[data-du-id]');
      if (!node || !world.contains(node)) return;
      if (e.target.closest('.dud-handle, .wf-node__port, button, input, select, textarea')) return;
      if (e.altKey || e.button !== 0) return;
      press(e, node.dataset.duId);
    }, true);

    /* A click on empty canvas (not a pan) clears the selection. */
    host.addEventListener('mousedown', (e) => {
      if (e.button !== 0 || e.target.closest('[data-du-id], .dud-group-head, .dud-resize, .dud-hit, .du-bar, .du-title, .du-minimap, button')) return;
      const at = { x: e.clientX, y: e.clientY };
      let last = at;
      if (o.ownView) {
        track((ev) => {
          const v = o.view();
          o.setView({ s: v.s, tx: v.tx + ev.clientX - last.x, ty: v.ty + ev.clientY - last.y });
          last = { x: ev.clientX, y: ev.clientY };
          viewChanged();
        });
      }
      track(() => {}, (ev) => {
        if (Math.abs(ev.clientX - at.x) < 4 && Math.abs(ev.clientY - at.y) < 4 && (selected.size || activeEdge)) select([]);
      });
    });

    /* ── commands ── */
    function copy() {
      if (!selected.size) return false;
      const parents = currentParents();
      const items = allRects().map((r) => ({ id: r.id, x: r.x, y: r.y, parent: parents[r.id], ref: item(r.id),
        group: !o.nodes().some((n) => n.id === r.id) }));
      clipboard = { items: JSON.parse(JSON.stringify(items)), ids: Array.from(selected),
        edges: JSON.parse(JSON.stringify(o.edges())) };
      pastes = 0;
      say('Copied');
      return true;
    }

    function paste() {
      if (!clipboard) return false;
      pastes += 1;
      const plan = DU.planPaste(clipboard.items, clipboard.edges, clipboard.ids, 30 * pastes, newId);
      const make = (p) => Object.assign(p.ref, { id: p.id, x: p.x, y: p.y });
      before();
      o.insert(plan.nodes.filter((p) => !p.group).map(make), plan.edges);
      plan.nodes.filter((p) => p.group).map(make).forEach((g) => o.addGroup(g));
      o.render();
      commit();
      select(plan.nodes.map((p) => p.id));
      return true;
    }

    function remove() {
      const edge = o.edges().find((e) => e.id === activeEdge);
      if (!edge && !selected.size) return false;
      before();
      if (edge) o.removeEdge(edge);
      const ids = Array.from(selected);
      if (ids.length) {
        o.removeGroups(ids);
        o.removeNodes(ids.filter((id) => o.nodes().some((n) => n.id === id)));
      }
      activeEdge = null;
      select([]);
      o.render();
      commit();
      return true;
    }

    /* Selected shapes; contents of a selected container travel with it. */
    const roots = () => {
      const parents = currentParents();
      return Array.from(selected).filter((id) => !selected.has(parents[id]));
    };
    function shift(moves) {
      const parents = currentParents();
      before();
      Object.entries(moves).forEach(([id, by]) => withMembers([id], parents).map(item).forEach((m) => {
        m.x = (m.x || 0) + by.x;
        m.y = (m.y || 0) + by.y;
        if (!m.width) o.place(m);
      }));
      commit();
    }

    function nudge(dx, dy) {
      if (!selected.size) return false;
      shift(Object.fromEntries(roots().map((id) => [id, { x: dx, y: dy }])));
      return true;
    }

    function align(mode) {
      const ids = new Set(roots());
      const rects = allRects().filter((r) => ids.has(r.id));
      if (rects.length < 2) { say('Shift+click two or more shapes to align them'); return; }
      const to = DU.arrange(rects, mode);
      shift(Object.fromEntries(rects.map((r) => [r.id, { x: to[r.id].x - r.x, y: to[r.id].y - r.y }])));
    }

    function layout() {
      if (!o.nodes().length) return;
      const parents = currentParents();
      const plan = DU.layoutPlan(allRects().map((r) => ({ id: r.id, parent: parents[r.id], width: r.w, height: r.h })),
        o.edges(), o.dagre || root.dagre, 'LR');
      before();
      o.nodes().forEach((n) => { n.x = plan[n.id].x; n.y = plan[n.id].y; });
      const holds = new Set(Object.values(parents));
      o.groups().forEach((g) => {
        g.x = plan[g.id].x;
        g.y = plan[g.id].y;
        if (holds.has(g.id)) { g.width = plan[g.id].width; g.height = plan[g.id].height; }
      });
      o.render();
      commit();
      fit();
    }

    function addContainer(type) {
      const t = o.groupTypes[type];
      if (!t) return;
      const picked = allRects().filter((r) => selected.has(r.id));
      let box;
      if (picked.length) {
        const x = Math.min(...picked.map((r) => r.x)) - 24;
        const y = Math.min(...picked.map((r) => r.y)) - 40;
        box = { x: x, y: y, width: Math.max(...picked.map((r) => r.x + r.w)) + 24 - x,
          height: Math.max(...picked.map((r) => r.y + r.h)) + 24 - y };
      } else {
        const v = visible();
        box = { x: Math.round(v.x + v.w / 2 - 160), y: Math.round(v.y + v.h / 2 - 110), width: 320, height: 220 };
      }
      before();
      const group = Object.assign({ id: newId(), type: type, label: t.label }, box);
      o.addGroup(group);
      commit();
      select([group.id]);
    }

    function setRoute(value, every) {
      const edges = every ? o.edges() : o.edges().filter((e) => e.id === activeEdge);
      if (!edges.length) { say('No connectors'); return; }
      before();
      edges.forEach((e) => o.setRoute(e, value));
      commit();
    }

    /* ── view ── */
    const visible = () => {
      const v = o.view ? o.view() : { s: 1, tx: 0, ty: 0 };
      return { x: -v.tx / v.s, y: -v.ty / v.s, w: host.clientWidth / v.s, h: host.clientHeight / v.s };
    };
    function viewChanged() { if (minimap) minimap(); }
    function centerOn(x, y) {
      const s = scale();
      o.setView({ s: s, tx: host.clientWidth / 2 - x * s, ty: host.clientHeight / 2 - y * s });
      viewChanged();
    }
    function zoomBy(factor, px, py) {
      const v = o.view();
      o.setView(DU.zoomAt(v, px === undefined ? host.clientWidth / 2 : px, py === undefined ? host.clientHeight / 2 : py,
        factor, 0.15, 3));
      viewChanged();
    }
    function fit() {
      const rects = allRects();
      if (!rects.length || !o.setView) return;
      const x = Math.min(...rects.map((r) => r.x));
      const y = Math.min(...rects.map((r) => r.y));
      const w = Math.max(...rects.map((r) => r.x + r.w)) - x;
      const h = Math.max(...rects.map((r) => r.y + r.h)) - y;
      const s = Math.max(0.15, Math.min(1, (host.clientWidth - 80) / w, (host.clientHeight - 80) / h));
      o.setView({ s: s, tx: (host.clientWidth - w * s) / 2 - x * s, ty: (host.clientHeight - h * s) / 2 - y * s });
      viewChanged();
    }
    if (o.ownView) {
      host.addEventListener('wheel', (e) => {
        e.preventDefault();
        const r = host.getBoundingClientRect();
        zoomBy(e.deltaY < 0 ? 1.1 : 1 / 1.1, e.clientX - r.left, e.clientY - r.top);
      }, { passive: false });
    }

    /* ── export ── */
    function svgText() {
      return buildSvg({
        nodes: o.nodes().map((n) => Object.assign(rectOf(n), { label: o.label(n), raw: n })),
        groups: o.groups().map((g) => Object.assign({}, g, { label: caption(g) })),
        edges: o.edges(), titleBlock: titleBlock.get(), defaultRouting: o.defaultRouting,
        style: (n) => {
          const color = (o.color && o.color(n.raw)) || '#5a6e8c';
          return { stroke: color, fill: '#ffffff', icon: o.icon ? o.icon(n.raw) : null };
        },
        groupStyle: (g) => ({ stroke: groupType(g).stroke, fill: '#f4f6fa', dash: '6 4' }),
      });
    }
    function fileName() {
      const block = titleBlock.get();
      return String((block && block.title) || (o.fileName && o.fileName()) || 'diagram').replace(/[^\w.-]+/g, '-');
    }
    function exportSvg() {
      if (!allRects().length) { say('Nothing to export'); return; }
      download(new Blob([svgText()], { type: 'image/svg+xml' }), fileName() + '.svg');
    }
    function exportPng() {
      if (!allRects().length) { say('Nothing to export'); return; }
      const image = new Image();
      const url = URL.createObjectURL(new Blob([svgText()], { type: 'image/svg+xml' }));
      image.onload = () => {
        /* Browsers refuse very large canvases: cap the long side. */
        const k = Math.min(2, 8000 / Math.max(image.width, image.height));
        const canvas = el('canvas', { width: Math.ceil(image.width * k), height: Math.ceil(image.height * k) });
        canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(url);
        canvas.toBlob((blob) => {
          if (blob) download(blob, fileName() + '.png');
          else say('PNG export failed');
        }, 'image/png');
      };
      image.onerror = () => { URL.revokeObjectURL(url); say('PNG export failed'); };
      image.src = url;
    }

    /* ── bars ── */
    const titleBlock = DU.createTitleBlock(host, () => {
      const value = titleBlock.get();
      shownTitle = JSON.stringify(value);
      o.setTitle(value);
    });
    const alignBar = el('div', { className: 'du-bar du-align', hidden: true });
    [['left', '⇤', 'Align left'], ['center', '↔', 'Align centres'], ['right', '⇥', 'Align right'],
      ['top', '⤒', 'Align top'], ['middle', '↕', 'Align middles'], ['bottom', '⤓', 'Align bottom'],
      ['distribute-h', '⋯', 'Distribute horizontally'], ['distribute-v', '⋮', 'Distribute vertically']]
      .forEach(([mode, glyph, title]) => alignBar.appendChild(button(glyph, title, () => align(mode))));
    const linkBar = el('div', { className: 'du-bar du-link', hidden: true });
    const routeSelect = el('select', { title: 'Connector' },
      [''].concat(ROUTES).map((v) => el('option', { value: v, textContent: v === 'orthogonal' ? 'right-angle' : v || 'default' })));
    routeSelect.setAttribute('aria-label', 'Connector');
    routeSelect.addEventListener('change', () => setRoute(routeSelect.value));
    linkBar.append(el('label', { textContent: 'Connector ' }, [routeSelect]), button('Delete', 'Delete connector', remove));

    const groupSelect = el('select', { title: 'Add a container around the selection' },
      [el('option', { value: '', textContent: '+ Container' })].concat(Object.entries(o.groupTypes)
        .map(([type, t]) => el('option', { value: type, textContent: t.label }))));
    groupSelect.setAttribute('aria-label', 'Add container');
    groupSelect.addEventListener('change', () => { addContainer(groupSelect.value); groupSelect.value = ''; });
    const tools = el('div', { className: 'du-bar du-tools' }, [
      groupSelect,
      button('Auto-layout', 'Arrange the diagram', layout),
      button('Right-angle', 'Make every connector right-angled, or restore the default', () => {
        const all = o.edges().every((e) => e.routing === 'orthogonal');
        setRoute(all ? '' : 'orthogonal', true);
      }),
      button('Title block', 'Show or remove the title block', () => titleBlock.toggle()),
      button('SVG', 'Export as SVG', exportSvg),
      button('PNG', 'Export as PNG', exportPng),
    ]);
    host.append(tools, alignBar, linkBar);
    /* The bars sit on the canvas: they must not start a pan or a deselect. */
    const keep = (bar) => bar.addEventListener('mousedown', (e) => e.stopPropagation());
    [tools, alignBar, linkBar, host.querySelector('.du-title')].forEach(keep);

    minimap = DU.createMinimap(host, {
      items: () => o.groups().map((g) => Object.assign(boxOf(g), { box: true, color: groupType(g).stroke }))
        .concat(o.nodes().map((n) => Object.assign(rectOf(n), { color: (o.color && o.color(n)) || '#5a6e8c' }))),
      view: visible,
      centerOn: centerOn,
    });
    keep(host.querySelector('.du-minimap'));

    window.addEventListener('keydown', (e) => {
      const active = document.activeElement || {};
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName) || active.isContentEditable || !host.offsetParent) return;
      const mod = e.ctrlKey || e.metaKey;
      const step = e.shiftKey ? 10 : 1;
      const arrows = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
      let done = false;
      if (mod && e.key === 'c') done = !window.getSelection().toString() && copy();
      else if (mod && e.key === 'v') done = paste();
      else if (e.key === 'Delete' || e.key === 'Backspace') done = remove();
      else if (arrows[e.key]) done = nudge(arrows[e.key][0], arrows[e.key][1]);
      if (done) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
    }, true);

    return {
      refresh: refresh, viewChanged: viewChanged, select: select, toModel: toModel, connect: connect,
      copy: copy, paste: paste, remove: remove, nudge: nudge, align: align, layout: layout,
      addContainer: addContainer, zoomBy: zoomBy, fit: fit, svgText: svgText,
      selection: () => Array.from(selected),
    };
  }

  const api = { edgePath: edgePath, parentsOf: parentsOf, withMembers: withMembers, buildSvg: buildSvg,
    graphStore: graphStore,
    attach: attach };
  root.DiagramUxDom = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
