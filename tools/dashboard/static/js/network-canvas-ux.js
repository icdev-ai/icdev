/* [CUI // SP-CTI] Network canvas editing experience (ndx): containers, favorites,
 * connector routing, clipboard, alignment, guides, minimap, title block and
 * as-drawn SVG export. Loaded after network-canvas.js; uses its graph/paper. */
/* global joint, graph, paper, NetIcons, selectedCell, _selectedCells */
(function (root) {
  'use strict';

  /* ── Containers (ndx-box-01) ─────────────────────────────────────────── */
  const CONTAINERS = {
    'box-region': { label: 'Region', stroke: '#5b6b85', fill: '#f4f6fa', dash: '8 5', icon: 'cloud-region', w: 620, h: 420 },
    'box-vpc': { label: 'VPC / VNet', stroke: '#2563a8', fill: '#eef5fd', dash: '', icon: 'vpc', w: 460, h: 300 },
    'box-az': { label: 'Availability Zone', stroke: '#7c4dbe', fill: '#f7f2fd', dash: '5 4', icon: 'cloud-region', w: 300, h: 230 },
    'box-subnet': { label: 'Subnet', stroke: '#2b8a57', fill: '#eef9f2', dash: '', icon: 'subnet', w: 240, h: 160 },
  };

  const isContainerType = (type) => !!CONTAINERS[type] || type === 'group-site';

  const Container = joint.dia.Element.define('network.Container', {
    attrs: {
      body: { refWidth: '100%', refHeight: '100%', rx: 8, ry: 8, strokeWidth: 2, fillOpacity: 0.85 },
      icon: { x: 8, y: 8, width: 22, height: 22 },
      label: { x: 38, y: 24, fontSize: 13, fontWeight: '700', fill: '#1a1a2e', textAnchor: 'start',
        fontFamily: 'Segoe UI, system-ui, sans-serif' },
      sublabel: { x: 38, y: 40, fontSize: 10, fill: '#4a5568', textAnchor: 'start',
        fontFamily: 'Cascadia Code, Consolas, monospace' },
    },
  }, {
    markup: [
      { tagName: 'rect', selector: 'body' },
      { tagName: 'image', selector: 'icon' },
      { tagName: 'text', selector: 'label' },
      { tagName: 'text', selector: 'sublabel' },
    ],
  });
  joint.shapes.network = joint.shapes.network || {};
  joint.shapes.network.Container = Container;

  function createContainer(type, x, y, label, id, config) {
    const def = CONTAINERS[type];
    const cfg = config || {};
    const node = new Container({
      id: id || joint.util.uuid(),
      position: { x: x || 100, y: y || 100 },
      size: { width: cfg._width || def.w, height: cfg._height || def.h },
      attrs: {
        body: { fill: cfg._fill || def.fill, stroke: cfg._stroke || def.stroke, strokeDasharray: def.dash || 'none' },
        icon: { 'xlink:href': NetIcons.dataUri(def.icon) },
        label: { text: label || def.label, fill: cfg._textColor || '#1a1a2e' },
        sublabel: { text: cfg.cidr || '' },
      },
    });
    node.set('nodeType', type);
    node.set('configData', cfg);
    graph.addCell(node);
    restack();
    return node;
  }

  function depth(cell) {
    return cell.getAncestors().length;
  }

  /* Containers always sit behind links and devices, deeper ones above shallower. */
  function restack() {
    graph.getCells().forEach((cell) => {
      if (cell.isElement() && CONTAINERS[cell.get('nodeType')]) cell.set('z', -1000 + depth(cell) * 10);
      else if (!(cell.get('z') > 0)) cell.set('z', cell.isLink() ? 5 : 10);
    });
  }

  function canEmbed(childView, parentView) {
    const child = childView.model;
    const parent = parentView.model;
    return isContainerType(parent.get('nodeType')) && child !== parent && !parent.isEmbeddedIn(child);
  }

  /* Put a freshly dropped element into the smallest container under its centre. */
  function adopt(node) {
    if (!node || !node.isElement()) return;
    const c = node.getBBox().center();
    const hosts = graph.getElements().filter((el) => el !== node && isContainerType(el.get('nodeType')) &&
      !el.isEmbeddedIn(node) && el.getBBox().containsPoint(c));
    hosts.sort((a, b) => a.getBBox().width * a.getBBox().height - b.getBBox().width * b.getBBox().height);
    if (hosts.length) hosts[0].embed(node);
    restack();
  }

  function restoreParents(nodes) {
    (nodes || []).forEach((n) => {
      const child = n.parent && graph.getCell(n.id);
      const parent = child && graph.getCell(n.parent);
      if (parent) parent.embed(child);
    });
    restack();
  }

  /* Deleting a container keeps its contents. */
  function release(cell) {
    if (!cell || !cell.isElement()) return;
    const up = cell.getParentCell();
    cell.getEmbeddedCells().forEach((child) => {
      cell.unembed(child);
      if (up) up.embed(child);
    });
  }

  let ResizeControl = null;
  function showResize(view) {
    paper.removeTools();
    if (!CONTAINERS[view.model.get('nodeType')]) return;
    ResizeControl = ResizeControl || joint.elementTools.Control.extend({
      children: [{ tagName: 'rect', selector: 'handle',
        attributes: { x: -6, y: -6, width: 12, height: 12, fill: '#2563a8', stroke: '#fff', 'stroke-width': 1.5, cursor: 'nwse-resize' } },
        { tagName: 'rect', selector: 'extras', attributes: { fill: 'none', display: 'none' } }],
      getPosition: (v) => ({ x: v.model.size().width, y: v.model.size().height }),
      setPosition: (v, coords) => {
        const w = Math.max(120, Math.round(coords.x / 10) * 10);
        const h = Math.max(80, Math.round(coords.y / 10) * 10);
        v.model.resize(w, h);
        v.model.set('configData', Object.assign({}, v.model.get('configData'), { _width: w, _height: h }));
      },
    });
    const control = new ResizeControl({ selector: 'body' });
    control.on && control.on('pointerdown', () => root.pushUndo());
    view.addTools(new joint.dia.ToolsView({ tools: [control] }));
  }

  /* ── Connector routing (ndx-edit-01) ─────────────────────────────────── */
  function applyRouting(link, mode) {
    if (mode === 'orthogonal') {
      link.router('orthogonal', { padding: 16 });
      link.connector('rounded', { radius: 8 });
    } else if (mode === 'curved') {
      link.unset('router');
      link.connector('smooth');
    } else if (mode === 'straight') {
      link.unset('router');
      link.connector('normal');
    }
  }

  /* ── Connection points (ndx-port-01) ─────────────────────────────────── */
  const SIDES = ['top', 'right', 'bottom', 'left'];

  /* Pin each end of a link to the chosen side of its shape; '' means automatic. */
  function applySides(link, lc) {
    [['source', 'srcSide'], ['target', 'tgtSide']].forEach(([end, key]) => {
      if (!(key in lc)) return;
      const current = link.get(end);
      if (!current || !current.id) return;
      link.set(end, SIDES.includes(lc[key])
        ? { id: current.id, anchor: { name: lc[key] }, connectionPoint: { name: 'anchor' } }
        : { id: current.id });
    });
    // Right-angle links need the side-aware router to enter a side head-on.
    if (lc.routing === 'orthogonal') {
      const pinned = SIDES.includes(lc.srcSide) || SIDES.includes(lc.tgtSide);
      link.router(pinned ? 'rightAngle' : 'orthogonal', { padding: 16, margin: 16 });
    }
  }

  function setLinkSide(key, side) {
    const link = root.getSelectedCell();
    if (!link || !link.isLink()) return;
    root.pushUndo();
    const lc = Object.assign({}, link.get('linkConfig'), { [key]: side });
    link.set('linkConfig', lc);
    applySides(link, lc);
    root.markDirty();
  }

  /* Apply NetIcons.layoutPlan to the canvas. Drawings and text stay put. */
  function layout(direction) {
    const els = graph.getElements().filter((el) => !/^(draw|text)-/.test(el.get('nodeType') || ''));
    if (!els.length) return;
    root.pushUndo();
    const plan = NetIcons.layoutPlan(
      els.map((el) => Object.assign({ id: el.id, parent: el.get('parent') || null }, el.size())),
      graph.getLinks().map((l) => ({ source: l.get('source').id, target: l.get('target').id })),
      root.dagre, direction);
    paper.freeze();
    try {
      els.forEach((el) => {
        const box = plan[el.id];
        el.set('position', { x: box.x, y: box.y });
        if (isContainerType(el.get('nodeType')) && el.getEmbeddedCells().length) {
          el.resize(box.width, box.height);
          el.set('configData', Object.assign({}, el.get('configData'), { _width: box.width, _height: box.height }));
        }
      });
      graph.getLinks().forEach((l) => l.set('vertices', []));
    } finally {
      paper.unfreeze();
    }
    root.markDirty();
  }

  function setLinkRouting(mode) {
    const link = root.getSelectedCell();
    if (!link || !link.isLink()) return;
    root.pushUndo();
    link.set('linkConfig', Object.assign({}, link.get('linkConfig'), { routing: mode }));
    applyRouting(link, mode);
    applySides(link, link.get('linkConfig'));
    root.markDirty();
  }

  /* ── Selection, clipboard, nudge, align (ndx-edit-02) ────────────────── */
  let clipboard = [];
  let pastes = 0;

  function selection() {
    const multi = root.getMultiSelection();
    if (multi.length) return multi.slice();
    const one = root.getSelectedCell();
    return one && one.isElement() ? [one] : [];
  }

  function copy() {
    const roots = selection();
    if (!roots.length) return false;
    const set = new Map();
    roots.forEach((el) => [el].concat(el.getEmbeddedCells({ deep: true })).forEach((c) => set.set(c.id, c)));
    graph.getLinks().forEach((l) => {
      if (set.has(l.source().id) && set.has(l.target().id)) set.set(l.id, l);
    });
    clipboard = Object.values(graph.cloneSubgraph(Array.from(set.values())));
    pastes = 0;
    root.setStatus('Copied ' + roots.length + ' item(s)');
    return true;
  }

  function paste() {
    if (!clipboard.length) return false;
    root.pushUndo();
    pastes += 1;
    const cells = Object.values(graph.cloneSubgraph(clipboard));
    cells.forEach((c) => {
      if (c.isElement()) {
        const p = c.position();
        c.set('position', { x: p.x + 30 * pastes, y: p.y + 30 * pastes });
        c.set('configData', JSON.parse(JSON.stringify(c.get('configData') || {})));
      }
    });
    graph.addCells(cells);
    restack();
    root.markDirty();
    return true;
  }

  function movedRoots() {
    const sel = selection();
    return sel.filter((el) => !sel.some((o) => o !== el && el.isEmbeddedIn(o)));
  }

  function nudge(dx, dy) {
    const sel = movedRoots();
    if (!sel.length) return false;
    root.pushUndo();
    sel.forEach((el) => el.translate(dx, dy));
    root.markDirty();
    return true;
  }

  function align(mode) {
    const sel = movedRoots();
    if (sel.length < 2) { root.setStatus('Shift+click two or more shapes to align them'); return; }
    root.pushUndo();
    const rects = sel.map((el) => Object.assign({ id: el.id }, el.position(), { w: el.size().width, h: el.size().height }));
    const to = NetIcons.arrange(rects, mode);
    sel.forEach((el) => {
      const p = el.position();
      el.translate(to[el.id].x - p.x, to[el.id].y - p.y);
    });
    root.markDirty();
  }

  function onKey(e) {
    const tag = (document.activeElement || {}).tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    const mod = e.ctrlKey || e.metaKey;
    const step = e.shiftKey ? 10 : 1;
    const arrows = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    let done = false;
    if (mod && e.key === 'c') done = !window.getSelection().toString() && copy();
    else if (mod && e.key === 'v') done = paste();
    else if (arrows[e.key]) done = nudge(arrows[e.key][0], arrows[e.key][1]);
    if (done) e.preventDefault();
  }

  function buildAlignBar(host) {
    const bar = document.createElement('div');
    bar.className = 'nc-align-bar';
    bar.hidden = true;
    // Shown only while there is something to align; read after the canvas handled the click.
    const sync = () => setTimeout(() => { bar.hidden = root.getMultiSelection().length < 2; }, 0);
    paper.on('element:pointerclick blank:pointerclick link:pointerclick', sync);
    document.addEventListener('keyup', sync);
    [['left', '⇤', 'Align left'], ['center', '↔', 'Align centres'], ['right', '⇥', 'Align right'],
      ['top', '⤒', 'Align top'], ['middle', '↕', 'Align middles'], ['bottom', '⤓', 'Align bottom'],
      ['distribute-h', '⋯', 'Distribute horizontally'], ['distribute-v', '⋮', 'Distribute vertically']]
      .forEach(([mode, glyph, title]) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.textContent = glyph;
        b.title = title;
        b.setAttribute('aria-label', title);
        b.addEventListener('click', () => align(mode));
        bar.appendChild(b);
      });
    host.appendChild(bar);
  }

  /* ── Undo for moves, alignment guides (ndx-edit-02/03) ───────────────── */
  let before = null;
  const lines = {};

  function line(axis, at) {
    const svg = paper.svg;
    if (!lines[axis]) {
      const l = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      l.setAttribute('class', 'nc-guide');
      lines[axis] = l;
    }
    const l = lines[axis];
    if (at === null) { l.remove(); return; }
    const s = paper.scale().sx;
    const t = paper.translate();
    const px = at * s + (axis === 'x' ? t.tx : t.ty);
    const attrs = axis === 'x' ? { x1: px, x2: px, y1: 0, y2: 5000 } : { x1: 0, x2: 5000, y1: px, y2: px };
    Object.entries(attrs).forEach(([k, v]) => l.setAttribute(k, v));
    svg.appendChild(l);
  }

  const rectOf = (el) => Object.assign({}, el.position(), { w: el.size().width, h: el.size().height });

  function onPointerDown(view) {
    before = { snapshot: root.graphToJSON(), pos: JSON.stringify(graph.getElements().map((e) => e.position())) };
  }

  function onPointerMove(view) {
    const el = view.model;
    const others = graph.getElements().filter((o) => o !== el && !o.isEmbeddedIn(el) && !el.isEmbeddedIn(o)).map(rectOf);
    const g = NetIcons.guides(rectOf(el), others, 6);
    line('x', g.x);
    line('y', g.y);
  }

  function onPointerUp(view) {
    const el = view.model;
    if (el.isElement() && (lines.x && lines.x.parentNode || lines.y && lines.y.parentNode)) {
      const others = graph.getElements().filter((o) => o !== el && !o.isEmbeddedIn(el) && !el.isEmbeddedIn(o)).map(rectOf);
      const g = NetIcons.guides(rectOf(el), others, 6);
      if (g.dx || g.dy) el.translate(g.dx, g.dy);
    }
    line('x', null);
    line('y', null);
    restack();
    if (before && before.pos !== JSON.stringify(graph.getElements().map((e) => e.position()))) {
      root.pushUndoState(before.snapshot);
    }
    before = null;
  }

  /* ── Minimap (ndx-edit-03) ───────────────────────────────────────────── */
  function buildMinimap(host, area) {
    const map = document.createElement('canvas');
    map.className = 'nc-minimap';
    map.width = 200;
    map.height = 130;
    map.title = 'Overview — click to move the view';
    host.appendChild(map);
    const ctx = map.getContext('2d');
    let frame = null;
    let view = null;

    function draw() {
      frame = null;
      const els = graph.getElements();
      map.style.display = els.length ? '' : 'none';
      if (!els.length) return;
      const s = paper.scale().sx;
      const shown = { x: area.scrollLeft / s, y: area.scrollTop / s, width: area.clientWidth / s, height: area.clientHeight / s };
      const box = graph.getBBox().union(new joint.g.Rect(shown));
      const k = Math.min(map.width / box.width, map.height / box.height);
      view = { box: box, k: k };
      ctx.clearRect(0, 0, map.width, map.height);
      els.forEach((el) => {
        const b = el.getBBox();
        const boxed = CONTAINERS[el.get('nodeType')];
        ctx.fillStyle = boxed ? boxed.stroke + '22' : NetIcons.color(el.get('nodeType') || '');
        ctx.fillRect((b.x - box.x) * k, (b.y - box.y) * k, b.width * k, b.height * k);
      });
      ctx.strokeStyle = '#e94560';
      ctx.strokeRect((shown.x - box.x) * k, (shown.y - box.y) * k, shown.width * k, shown.height * k);
    }

    const queue = () => { if (!frame) frame = window.requestAnimationFrame(draw); };
    graph.on('change add remove reset', queue);
    paper.on('scale translate', queue);
    area.addEventListener('scroll', queue);
    map.addEventListener('click', (e) => {
      if (!view) return;
      const r = map.getBoundingClientRect();
      const s = paper.scale().sx;
      area.scrollLeft = ((e.clientX - r.left) / view.k + view.box.x) * s - area.clientWidth / 2;
      area.scrollTop = ((e.clientY - r.top) / view.k + view.box.y) * s - area.clientHeight / 2;
    });
    queue();
  }

  /* ── Favorites and recently used (ndx-icon-03) ───────────────────────── */
  const load = (key) => {
    try { return JSON.parse(localStorage.getItem(key)) || []; } catch (e) { return []; }
  };
  const store = (key, value) => localStorage.setItem(key, JSON.stringify(value));
  const FAV = 'ndx.favorites';
  const RECENT = 'ndx.recent';

  function tileFor(type) {
    return document.querySelector('#palette .palette-item:not(.nc-copy)[data-type="' + CSS.escape(type) + '"]');
  }

  function renderShelf(id, title, types) {
    let section = document.getElementById(id);
    if (!section) {
      section = document.createElement('div');
      section.id = id;
      section.className = 'palette-section open';
      section.innerHTML = '<div class="palette-cat"></div><div class="palette-items"></div>';
      section.firstChild.textContent = title;
      section.firstChild.addEventListener('click', () => section.classList.toggle('open'));
      const palette = document.getElementById('palette');
      const first = id === 'nc-favorites' ? palette.querySelector('.palette-section') :
        document.getElementById('nc-favorites').nextSibling;
      palette.insertBefore(section, first);
    }
    const body = section.lastChild;
    body.replaceChildren();
    types.forEach((type) => {
      const tile = tileFor(type);
      if (!tile) return;
      const copyTile = tile.cloneNode(true);
      copyTile.classList.add('nc-copy');
      copyTile.addEventListener('dragstart', (e) => root.onDragStart(e));
      body.appendChild(copyTile);
    });
    section.hidden = !body.childElementCount;
  }

  function renderShelves() {
    renderShelf('nc-favorites', '★ Favorites', load(FAV));
    renderShelf('nc-recent', 'Recently used', load(RECENT));
  }

  function noteRecent(type) {
    store(RECENT, NetIcons.pushRecent(load(RECENT), type, 8));
    renderShelves();
  }

  function initPalette() {
    const palette = document.getElementById('palette');
    if (!palette) return;
    const containers = document.createElement('div');
    containers.className = 'palette-section open';
    containers.innerHTML = '<div class="palette-cat">Containers</div><div class="palette-items"></div>';
    Object.entries(CONTAINERS).forEach(([type, def]) => {
      const item = document.createElement('div');
      item.className = 'palette-item';
      item.draggable = true;
      item.dataset.type = type;
      item.title = def.label + ' — shapes dropped inside move with it';
      const img = document.createElement('img');
      img.src = NetIcons.dataUri(def.icon);
      img.alt = '';
      const slot = document.createElement('div');
      slot.className = 'pi-icon pi-svg';
      slot.appendChild(img);
      const name = document.createElement('span');
      name.textContent = def.label;
      item.append(slot, name);
      item.addEventListener('dragstart', (e) => root.onDragStart(e));
      containers.lastChild.appendChild(item);
    });
    containers.firstChild.addEventListener('click', () => containers.classList.toggle('open'));
    palette.insertBefore(containers, palette.querySelector('.palette-section'));

    // Right-click a tile to star or unstar it.
    palette.addEventListener('contextmenu', (e) => {
      const tile = e.target.closest('.palette-item[data-type]');
      if (!tile) return;
      e.preventDefault();
      store(FAV, NetIcons.toggleFavorite(load(FAV), tile.dataset.type));
      renderShelves();
    });
    const hint = document.createElement('div');
    hint.className = 'nc-palette-hint';
    hint.textContent = 'Right-click a shape to add it to Favorites';
    palette.insertBefore(hint, containers);
    renderShelves();
    // The cloud sections load asynchronously; refill the shelves once they arrive.
    const cloud = document.getElementById('cloud-palette-container');
    if (cloud) new MutationObserver(renderShelves).observe(cloud, { childList: true });
  }

  /* ── Title block (ndx-ent-02) ────────────────────────────────────────── */
  let titleBlock = null;
  const FIELDS = [['title', 'Title'], ['author', 'Author'], ['version', 'Version'], ['date', 'Date'], ['classification', 'Classification']];

  function renderTitleBlock() {
    const el = document.getElementById('nc-titleblock');
    if (!el) return;
    el.hidden = !titleBlock;
    el.replaceChildren();
    if (!titleBlock) return;
    FIELDS.forEach(([key, name]) => {
      const row = document.createElement('label');
      row.textContent = name;
      const input = document.createElement('input');
      input.value = titleBlock[key] || '';
      input.addEventListener('input', () => { titleBlock[key] = input.value; root.markDirty(); });
      row.appendChild(input);
      el.appendChild(row);
    });
  }

  function setTitleBlock(value) {
    titleBlock = value && typeof value === 'object' ? Object.assign({}, value) : null;
    renderTitleBlock();
  }

  function toggleTitleBlock() {
    setTitleBlock(titleBlock ? null : {
      title: '', author: '', version: '1.0', date: new Date().toISOString().slice(0, 10), classification: 'CUI',
    });
    root.markDirty();
  }

  /* ── SVG export of the diagram as drawn (ndx-ent-01) ─────────────────── */
  async function exportSvg() {
    if (!graph.getCells().length) { root.setStatus('Nothing to export'); return; }
    paper.removeTools();
    const box = paper.getContentBBox({ useModelGeometry: false });
    const pad = 30;
    const foot = titleBlock ? 90 : 0;
    const w = Math.ceil(box.width + pad * 2);
    const h = Math.ceil(box.height + pad * 2 + foot);
    const NS = 'http://www.w3.org/2000/svg';
    const svg = paper.svg.cloneNode(true);
    svg.querySelectorAll('.joint-tools-layer, .nc-guide, .joint-port, .marker-vertices, .link-tools, .marker-arrowheads, .connection-wrap')
      .forEach((n) => n.remove());
    svg.setAttribute('xmlns', NS);
    svg.setAttribute('xmlns:xlink', 'http://www.w3.org/1999/xlink');
    svg.setAttribute('width', w);
    svg.setAttribute('height', h);
    svg.setAttribute('viewBox', [box.x - pad, box.y - pad, w, h].join(' '));
    // Imported stencil icons are served by URL; embed them so the file stands alone.
    for (const image of svg.querySelectorAll('image')) {
      const href = image.getAttribute('xlink:href') || image.getAttribute('href') || '';
      if (href && !href.startsWith('data:')) {
        const blob = await (await fetch(href)).blob();
        const uri = await new Promise((done) => {
          const reader = new FileReader();
          reader.onload = () => done(reader.result);
          reader.readAsDataURL(blob);
        });
        image.setAttribute('xlink:href', uri);
      }
    }
    if (titleBlock) {
      FIELDS.forEach(([key, name], i) => {
        const t = document.createElementNS(NS, 'text');
        t.setAttribute('x', box.x);
        t.setAttribute('y', box.y + box.height + pad + i * 15);
        t.setAttribute('font-family', 'Segoe UI, system-ui, sans-serif');
        t.setAttribute('font-size', '12');
        t.textContent = name + ': ' + (titleBlock[key] || '');
        svg.appendChild(t);
      });
    }
    const blob = new Blob([new XMLSerializer().serializeToString(svg)], { type: 'image/svg+xml' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = ((titleBlock && titleBlock.title) || 'network-diagram').replace(/[^\w.-]+/g, '-') + '.svg';
    a.click();
  }

  /* ── Wiring ──────────────────────────────────────────────────────────── */
  function init() {
    const area = document.querySelector('.canvas-area');
    if (!area) return;
    const host = area.parentElement;
    host.classList.add('nc-ux-host');
    graph.on('add', restack);
    paper.on('element:pointerdown', onPointerDown);
    paper.on('element:pointermove', onPointerMove);
    paper.on('element:pointerup', onPointerUp);
    paper.on('element:pointerclick', showResize);
    paper.on('blank:pointerclick link:pointerclick', () => paper.removeTools());
    document.addEventListener('keydown', onKey);
    const tb = document.createElement('div');
    tb.id = 'nc-titleblock';
    tb.hidden = true;
    host.appendChild(tb);
    renderTitleBlock();
    buildAlignBar(host);
    buildMinimap(host, area);
    initPalette();
  }

  root.NetUX = {
    isContainerType: isContainerType, isBox: (t) => !!CONTAINERS[t], createContainer: createContainer,
    canEmbed: canEmbed, adopt: adopt, restoreParents: restoreParents, release: release, restack: restack,
    applyRouting: applyRouting, setLinkRouting: setLinkRouting,
    applySides: applySides, setLinkSide: setLinkSide, layout: layout, noteRecent: noteRecent, align: align,
    copy: copy, paste: paste, nudge: nudge, getTitleBlock: () => titleBlock, setTitleBlock: setTitleBlock,
    toggleTitleBlock: toggleTitleBlock, exportSvg: exportSvg,
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else setTimeout(init, 0);
})(window);
