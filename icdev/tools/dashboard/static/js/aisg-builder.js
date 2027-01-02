/* [CUI // SP-CTI] AISG Visual Agent Builder (cnvopt-small-04).
 * Drawing features come from diagram-ux-dom.js. A connector is the source
 * node's next_node_id, so each step has at most one successor. */
(function (root) {
  'use strict';

  const parseList = (text) => String(text || '').split(',').map((s) => s.trim()).filter(Boolean);

  /* canvas_json is a node array; containers and a title block need an object. */
  function parseCanvas(canvas) {
    const c = Array.isArray(canvas) ? { nodes: canvas } : canvas || {};
    return { nodes: c.nodes || [], groups: c.groups || [], titleBlock: c.titleBlock };
  }

  function serialize(doc) {
    if (!doc.groups.length && !doc.titleBlock) return JSON.stringify(doc.nodes);
    return JSON.stringify({ nodes: doc.nodes, groups: doc.groups, titleBlock: doc.titleBlock });
  }

  /* The diagram-ux-dom.js adapter over {nodes, groups, titleBlock}. */
  function store(get) {
    const byId = (id) => get().nodes.find((n) => n.id === id);
    return {
      nodes: () => get().nodes,
      groups: () => get().groups,
      addGroup: (g) => { get().groups.push(g); },
      removeGroups: (ids) => { get().groups = get().groups.filter((g) => !ids.includes(g.id)); },
      removeNodes: (ids) => {
        get().nodes = get().nodes.filter((n) => !ids.includes(n.id));
        get().nodes.forEach((n) => { if (ids.includes(n.next_node_id)) delete n.next_node_id; });
      },
      edges: () => get().nodes.filter((n) => n.next_node_id && byId(n.next_node_id))
        .map((n) => ({ id: 'e-' + n.id, source: n.id, target: n.next_node_id, routing: n.next_routing, raw: n })),
      connect: (source, target) => { byId(source).next_node_id = target; },
      removeEdge: (edge) => { delete edge.raw.next_node_id; },
      setRoute: (edge, value) => {
        if (value) edge.raw.next_routing = value;
        else delete edge.raw.next_routing;
      },
      insert: (nodes, edges) => {
        nodes.forEach((n) => { delete n.next_node_id; });
        edges.forEach((e) => { nodes.find((n) => n.id === e.source).next_node_id = e.target; });
        get().nodes.push(...nodes);
      },
      getTitle: () => get().titleBlock,
      setTitle: (value) => { get().titleBlock = value ? Object.assign({}, value) : undefined; },
    };
  }

  const api = { parseList: parseList, parseCanvas: parseCanvas, serialize: serialize, store: store };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; return; }

  /* ── Page ────────────────────────────────────────────────────────────── */
  const $ = (id) => document.getElementById(id);
  const canvas = $('builder-canvas');
  const world = $('canvas-world');
  let doc = parseCanvas([]);
  let designId = null;
  let selectedId = null;
  let saving = null;
  let generation = 0; // bumped when the canvas is replaced: late replies are ignored
  let view = { s: 1, tx: 0, ty: 0 };
  let ux = null;

  const nodeEl = (id) => $('node-' + id);
  const findNode = (id) => doc.nodes.find((n) => n.id === id);

  function say(text, failed) {
    const box = $('save-result');
    box.textContent = text;
    box.style.borderColor = failed ? 'var(--danger,#e94560)' : 'var(--success,#10b981)';
    box.style.display = 'block';
  }

  function place(node) {
    const el = nodeEl(node.id);
    if (el) { el.style.left = node.x + 'px'; el.style.top = node.y + 'px'; }
  }

  function render() {
    $('canvas-nodes').replaceChildren(...doc.nodes.map((node) => {
      const div = document.createElement('div');
      div.className = 'canvas-node';
      div.id = 'node-' + node.id;
      div.style.left = node.x + 'px';
      div.style.top = node.y + 'px';
      const icon = document.createElement('span');
      icon.textContent = '⚙';
      const label = document.createElement('span');
      label.textContent = node.label || node.tool_name || node.id;
      div.append(icon, label);
      return div;
    }));
  }

  function showProps(ids) {
    const node = ids.length === 1 ? findNode(ids[0]) : null;
    selectedId = node ? node.id : null;
    $('props-selected').style.display = node ? 'block' : 'none';
    if (!node) return;
    $('props-node-name').textContent = node.label || node.tool_name || node.id;
    $('props-inputs').value = (node.inputs || []).join(', ');
    $('props-outputs').value = (node.outputs || []).join(', ');
  }

  function changed() {
    $('canvas-placeholder').style.display = doc.nodes.length || doc.groups.length ? 'none' : 'block';
    if (selectedId && !findNode(selectedId)) showProps([]);
  }

  function addNode(toolName, label, x, y) {
    let n = 1;
    while (findNode(toolName + '-' + n)) n += 1;
    const node = { id: toolName + '-' + n, tool_name: toolName, label: label, x: Math.round(x), y: Math.round(y),
      inputs: [], outputs: [], trust_tier: 'executor' };
    doc.nodes.push(node);
    render();
    changed();
    ux.refresh();
    ux.select([node.id]);
  }

  function replaceDesign(next, id) {
    generation += 1;
    saving = null;
    doc = next;
    designId = id;
    view = { s: 1, tx: 0, ty: 0 };
    world.style.transform = '';
    render();
    ux.select([]);
    changed();
    ux.refresh();
    $('btn-generate-goal').style.display = id ? 'block' : 'none';
    $('save-result').style.display = 'none';
    $('saved-designs').value = id || '';
  }

  /* Resolves with the JSON body; rejects with the server's reason. */
  function call(url, body) {
    const options = body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
    return fetch(url, options || {}).then((r) => r.json().catch(() => ({})).then((data) => {
      if (!r.ok || data.error) throw new Error(data.error || 'HTTP ' + r.status);
      return data;
    }));
  }

  function loadList() {
    return call('/api/ai-builder/designs').then((d) => {
      const select = $('saved-designs');
      select.replaceChildren(select.options[0], ...d.designs.map((item) =>
        new Option(item.name + ' (' + item.id + ')', item.id)));
      select.value = designId || '';
    }).catch((err) => say('Could not list saved designs: ' + err.message, true));
  }

  /* Resolves true once what is on the canvas is stored. */
  function save() {
    if (saving) return saving;
    if (!doc.nodes.length) { window.alert('Add at least one node to the canvas first.'); return Promise.resolve(false); }
    const mine = generation;
    say('Saving…');
    saving = call('/api/ai-builder/save', { design_id: designId, name: $('design-name').value || 'My Agent Pipeline',
      canvas_json: serialize(doc), trust_tier: $('trust-tier').value, created_by: 'user' })
      .then((d) => {
        if (mine !== generation) return false;
        saving = null;
        designId = d.design_id;
        say('✓ Saved as design ' + d.design_id);
        $('btn-generate-goal').style.display = 'block';
        loadList();
        return true;
      })
      .catch((err) => {
        if (mine !== generation) return false;
        saving = null;
        say('Not saved: ' + err.message, true);
        return false;
      });
    return saving;
  }

  function generate() {
    save().then((stored) => {
      if (!stored) return;
      call('/api/ai-builder/generate', { design_id: designId })
        .then((d) => say('✓ Goal generated (' + d.goal_markdown.length + ' chars)'))
        .catch((err) => say('Goal not generated: ' + err.message, true));
    });
  }

  function open(id) {
    if (!id) return;
    if (doc.nodes.length && !window.confirm('Replace the canvas? Unsaved changes are lost.')) {
      $('saved-designs').value = designId || '';
      return;
    }
    call('/api/ai-builder/designs/' + encodeURIComponent(id)).then((d) => {
      const next = parseCanvas(d.canvas);
      next.nodes.forEach((n, i) => {
        if (typeof n.x !== 'number') { n.x = 40 + i * 180; n.y = 40; }
      });
      replaceDesign(next, d.id);
      $('design-name').value = d.name;
      if (d.trust_tier) $('trust-tier').value = d.trust_tier;
      ux.fit();
    }).catch((err) => say('Could not open design: ' + err.message, true));
  }

  ux = root.DiagramUxDom.attach(Object.assign(store(() => doc), {
    host: canvas,
    world: world,
    ownView: true,
    view: () => view,
    setView: (v) => { view = v; world.style.transform = `translate(${v.tx}px,${v.ty}px) scale(${v.s})`; },
    groupTypes: { group: { label: 'Group', stroke: '#64748b' } },
    el: nodeEl,
    size: (n) => {
      const el = nodeEl(n.id);
      return { w: (el && el.offsetWidth) || 130, h: (el && el.offsetHeight) || 44 };
    },
    place: place,
    label: (n) => n.label || n.tool_name || n.id,
    render: render,
    commit: changed,
    status: say,
    fileName: () => $('design-name').value,
    onSelect: showProps,
  }));

  document.querySelectorAll('.palette-node').forEach((tile) => {
    tile.addEventListener('dragstart', (e) => {
      e.dataTransfer.setData('tool_name', tile.dataset.tool);
      e.dataTransfer.setData('label', tile.dataset.label);
    });
    tile.addEventListener('click', () => {
      const s = view.s;
      const i = doc.nodes.length;
      addNode(tile.dataset.tool, tile.dataset.label,
        (60 - view.tx) / s + Math.floor(i / 6) * 180, (60 - view.ty) / s + (i % 6) * 70);
    });
  });
  canvas.addEventListener('dragover', (e) => e.preventDefault());
  canvas.addEventListener('drop', (e) => {
    e.preventDefault();
    const tool = e.dataTransfer.getData('tool_name');
    if (!tool) return;
    const at = ux.toModel(e);
    addNode(tool, e.dataTransfer.getData('label'), at.x - 60, at.y - 20);
  });

  [['props-inputs', 'inputs'], ['props-outputs', 'outputs']].forEach(([id, field]) => {
    $(id).addEventListener('input', () => {
      const node = findNode(selectedId);
      if (node) node[field] = parseList($(id).value);
    });
  });
  $('btn-save').addEventListener('click', save);
  $('btn-generate-goal').addEventListener('click', generate);
  $('btn-clear').addEventListener('click', () => replaceDesign(parseCanvas([]), null));
  $('saved-designs').addEventListener('change', (e) => open(e.target.value));
  loadList();
})(typeof window !== 'undefined' ? window : globalThis);
