/**
 * ICDEV™ Studio — Workflow Studio (DAG Editor)
 * Vanilla JS + SVG canvas for drag-and-drop workflow design.
 */

const StudioWF = (() => {
  // ── State ──
  let nodes = [];
  let edges = [];
  let selectedNode = null;
  let dragState = null; // {nodeId, offsetX, offsetY} or {type:'tool', data}
  let connectState = null; // {fromId, fromPort}
  let zoom = 1;
  let panX = 0, panY = 0;
  let isPanning = false, panStart = null;
  let nextNodeY = 60;
  let _nodeSeq = 0;
  const GRID = 24;
  let _rolesCache = null;
  let _docTemplatesCache = null;
  let _navStack = [];  // [{nodes, edges, groups, name, parentNodeId}]
  let _contextMenu = null;
  // Drawing features (cnvopt-ux-05). Containers are kept apart from `nodes`,
  // so validation, export and execution never see one as a step.
  let groups = [];
  let titleBlock = null;
  let docExtra = {};       // top-level YAML keys a save must not drop
  let ux = null;           // DiagramUxDom handle
  let _undo = [], _redo = [];
  const STEP_KEYS = ['id', 'name', 'tool', 'depends_on', 'args', 'timeout', 'required', 'description', 'node_type',
    'role', 'human_required', 'approval_policy', 'doc_template', 'mcp_tool', 'mcp_params', 'prompt', 'agent_tools',
    'sub_steps', 'dependsOn', 'color'];

  // ── DOM refs ──
  const $ = id => document.getElementById(id);
  const canvas = () => $('wf-canvas');
  const world  = () => $('wf-world');
  const nodesEl = () => $('wf-nodes');
  const edgesSvg = () => $('wf-edges');
  const emptyState = () => $('wf-empty-state');

  // ── Toast helper ──
  function toast(msg, type = 'info') {
    const container = $('studio-toasts');
    const el = document.createElement('div');
    el.className = `studio-toast studio-toast--${type}`;
    el.innerHTML = `
      <div class="studio-toast__message">${esc(msg)}</div>
      <button class="studio-toast__dismiss" onclick="this.parentElement.remove()">&times;</button>
    `;
    container.appendChild(el);
    setTimeout(() => el.remove(), 4000);
  }

  // ── Snap to grid ──
  function snap(v) { return Math.round(v / GRID) * GRID; }

  // ── Load tool catalog ──
  async function loadCatalog() {
    try {
      const resp = await fetch('/api/studio/tools/catalog');
      const data = await resp.json();
      renderPalette(data);
    } catch (e) {
      console.error('Failed to load catalog:', e);
      renderPaletteFallback();
    }
  }

  function renderPalette(catalog) {
    const container = $('wf-palette-groups');
    let html = '';
    for (const [catId, cat] of Object.entries(catalog)) {
      html += `<div class="wf-studio__palette-group wf-palette-group--collapsed" data-category="${catId}">`;
      html += `<div class="wf-studio__palette-group-title" onclick="StudioWF.toggleGroup(this)">
        <span>${cat.label}</span>
        <span class="wf-group-chevron">&#9656;</span>
      </div>`;
      html += `<div class="wf-palette-group__items">`;
      for (const tool of cat.tools) {
        html += `
          <div class="wf-studio__tool-item"
               draggable="true"
               data-tool-id="${tool.id}"
               data-tool-name="${tool.name}"
               data-tool-path="${tool.tool}"
               data-tool-desc="${tool.description || ''}"
               data-tool-color="${cat.color}"
               ondragstart="StudioWF.handleToolDragStart(event, this)">
            <div class="wf-studio__tool-icon wf-studio__tool-icon--${cat.color}">
              ${iconFor(cat.color)}
            </div>
            <span>${tool.name}</span>
          </div>`;
      }
      html += `</div>`;
      html += '</div>';
    }
    container.innerHTML = html;
  }

  function toggleGroup(titleEl) {
    const group = titleEl.closest('.wf-studio__palette-group');
    group.classList.toggle('wf-palette-group--collapsed');
  }

  function renderPaletteFallback() {
    const container = $('wf-palette-groups');
    container.innerHTML = `
      <div class="studio-empty" style="padding:24px 16px;">
        <div class="studio-text-muted" style="font-size:0.75rem;">
          Could not load tool catalog.<br>API may not be running.
        </div>
      </div>`;
  }

  function iconFor(color) {
    const icons = {
      compliance: '&#128737;', ai_security: '&#129504;', security: '&#128274;',
      build: '&#128296;', testing: '&#9989;', code_intel: '&#128269;',
      deploy: '&#9729;', devsecops: '&#128737;&#128274;', requirements: '&#128203;',
      mbse: '&#128208;', modernization: '&#128260;', maintenance: '&#128295;',
      monitoring: '&#128200;', analysis: '&#128161;', knowledge: '&#128218;',
      govcon: '&#128188;', telecom: '&#128225;', test: '&#9888;'
    };
    return icons[color] || '&#9632;';
  }

  // ── Tool search ──
  function filterTools(query) {
    const q = query.toLowerCase();
    document.querySelectorAll('.wf-studio__tool-item').forEach(el => {
      const name = el.dataset.toolName.toLowerCase();
      const desc = el.dataset.toolDesc.toLowerCase();
      el.style.display = (!q || name.includes(q) || desc.includes(q)) ? '' : 'none';
    });
    document.querySelectorAll('.wf-studio__palette-group').forEach(group => {
      const visible = group.querySelectorAll('.wf-studio__tool-item:not([style="display: none;"])');
      const hasMatch = visible.length > 0;
      group.style.display = hasMatch ? '' : 'none';
      // Auto-expand when searching, collapse back when cleared
      if (q && hasMatch) {
        group.classList.remove('wf-palette-group--collapsed');
      } else if (!q) {
        group.classList.add('wf-palette-group--collapsed');
      }
    });
  }

  // ── Drag & Drop ──
  function handleToolDragStart(e, el) {
    e.dataTransfer.setData('application/json', JSON.stringify({
      toolId: el.dataset.toolId,
      toolName: el.dataset.toolName,
      toolPath: el.dataset.toolPath,
      toolDesc: el.dataset.toolDesc,
      toolColor: el.dataset.toolColor,
    }));
    e.dataTransfer.effectAllowed = 'copy';
  }

  function handleDrop(e) {
    e.preventDefault();
    try {
      const data = JSON.parse(e.dataTransfer.getData('application/json'));
      const canvasRect = canvas().getBoundingClientRect();
      const x = snap((e.clientX - canvasRect.left - panX) / zoom);
      const y = snap((e.clientY - canvasRect.top  - panY) / zoom);
      remember();
      addNode(data, x, y);
    } catch (err) {
      console.warn('Drop parse error:', err);
    }
  }

  // ── Node Management ──
  function addNode(toolData, x, y) {
    const id = 'node-' + Date.now().toString(36) + '-' + (++_nodeSeq).toString(36);
    const node = {
      id,
      toolId: toolData.toolId,
      name: toolData.toolName,
      tool: toolData.toolPath,
      description: toolData.toolDesc || '',
      color: toolData.toolColor || 'compliance',
      x: x || 60,
      y: y || nextNodeY,
      args: toolData.args || {},
      dependsOn: [],
      timeout: Number(toolData.timeout) || 300,
      required: toolData.required !== false && toolData.required !== 'false',
      stepId: toolData.stepId || null,
      extra: toolData.extra || {},
      status: 'idle',
      node_type: toolData.node_type || 'tool',
      role: toolData.role || null,
      human_required: toolData.human_required || false,
      approval_policy: toolData.approval_policy || null,
      doc_template: toolData.doc_template || null,
      mcp_tool: toolData.mcp_tool || null,
      mcp_params: toolData.mcp_params || {},
      prompt: toolData.prompt || null,
      agent_tools: toolData.agent_tools || [],
      sub_steps: toolData.sub_steps || [],
    };
    nodes.push(node);
    nextNodeY = Math.max(nextNodeY, y + 80);
    renderNode(node);
    updateCounts();
    hideEmptyState();
    if (ux) ux.refresh();
    return node;
  }

  function renderNode(node) {
    const container = nodesEl();
    const el = document.createElement('div');
    el.className = `wf-node ${node.status !== 'idle' ? 'wf-node--' + node.status : ''}`;
    el.id = node.id;
    el.style.left = node.x + 'px';
    el.style.top = node.y + 'px';
    el.dataset.nodeType = node.node_type || 'tool';
    if (node.role) el.dataset.role = node.role;
    if (node.approval_policy) el.dataset.approvalPolicy = node.approval_policy;
    const hasSubSteps = true;  // always show decompose button on every node
    el.dataset.hasSubSteps = node.sub_steps && node.sub_steps.length > 0 ? 'true' : 'false';
    let badgeHtml = '';
    if (node.node_type === 'human' && node.role) {
      badgeHtml = `<div class="wf-node__badge">Human | ${esc(node.role)}</div>`;
    } else if (node.node_type === 'approval' && node.approval_policy) {
      badgeHtml = `<div class="wf-node__badge">Approval | ${esc(node.approval_policy)}</div>`;
    } else if (node.node_type === 'mcp' && node.mcp_tool) {
      badgeHtml = `<div class="wf-node__badge">MCP | ${esc(node.mcp_tool)}</div>`;
    } else if (node.node_type === 'agent') {
      badgeHtml = `<div class="wf-node__badge">Agent | ${esc((node.agent_tools || []).join(', ') || 'no tools')}</div>`;
    }

    el.innerHTML = `
      <div class="wf-node__port wf-node__port--input"
           onmousedown="StudioWF.startConnect(event, '${node.id}', 'input')"
           onmouseup="StudioWF.endConnect(event, '${node.id}', 'input')"></div>
      ${hasSubSteps ? `<button class="wf-node__expand" onclick="event.stopPropagation();StudioWF.drillInto('${node.id}')" title="Expand sub-steps" style="position:absolute;top:4px;right:4px;background:transparent;border:1px solid var(--studio-border,#2d3047);border-radius:3px;width:20px;height:20px;font-size:13px;cursor:pointer;color:var(--studio-accent,#6366f1);padding:0;display:flex;align-items:center;justify-content:center;z-index:1;">⊞</button>` : ''}
      <div class="wf-node__header">
        <div class="wf-node__icon wf-studio__tool-icon--${node.color}">
          ${iconFor(node.color)}
        </div>
        <div class="wf-node__name">${esc(node.name)}</div>
        ${badgeHtml}
        <div class="wf-node__status wf-node__status--${node.status}"></div>
      </div>
      <div class="wf-node__body">${esc(node.description)}</div>
      <div class="wf-node__port wf-node__port--output"
           onmousedown="StudioWF.startConnect(event, '${node.id}', 'output')"
           onmouseup="StudioWF.endConnect(event, '${node.id}', 'output')"></div>
    `;

    // Double-click to configure
    el.addEventListener('dblclick', () => openNodeConfig(node.id));

    // Right-click context menu
    el.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      showContextMenu(e.clientX, e.clientY, node.id);
    });

    container.appendChild(el);
  }

  // ── Context Menu ──
  function showContextMenu(x, y, nodeId) {
    hideContextMenu();
    const menu = document.createElement('div');
    menu.id = 'wf-context-menu';
    menu.style.cssText = `position:fixed;left:${x}px;top:${y}px;z-index:9999;` +
      `background:var(--studio-bg-elevated,#1e2030);border:1px solid var(--studio-border,#2d3047);` +
      `border-radius:6px;padding:4px 0;box-shadow:0 8px 32px rgba(0,0,0,0.4);min-width:160px;`;
    menu.innerHTML = `<div style="padding:8px 16px;cursor:pointer;font-size:0.85rem;` +
      `color:var(--studio-text,#e2e8f0);"` +
      ` onmouseenter="this.style.background='rgba(99,102,241,0.15)'"` +
      ` onmouseleave="this.style.background=''"` +
      ` onclick="StudioWF.drillInto('${nodeId}');StudioWF.hideContextMenu();">` +
      `⊞ Decompose node</div>`;
    document.body.appendChild(menu);
    _contextMenu = menu;
    setTimeout(() => document.addEventListener('click', hideContextMenu, { once: true }), 0);
  }

  function hideContextMenu() {
    if (_contextMenu) { _contextMenu.remove(); _contextMenu = null; }
  }

  // ── Sub-canvas navigation ──
  function drillInto(nodeId) {
    const node = nodes.find(n => n.id === nodeId);
    if (!node) return;
    hideContextMenu();

    _navStack.push({
      nodes: nodes.map(n => Object.assign({}, n, { sub_steps: (n.sub_steps || []).slice() })),
      edges: edges.map(e => Object.assign({}, e)),
      name: $('wf-name').value,
      parentNodeId: nodeId,
      groups,
    });

    // This level's layout, containers and routes (saved under diagram.levels).
    const layout = node.subDiagram || {};
    nodes = []; edges = []; groups = (layout.groups || []).map(g => Object.assign({}, g));
    selectedNode = null; nextNodeY = 60;
    _undo = []; _redo = [];
    nodesEl().innerHTML = '';
    edgesSvg().innerHTML = '';

    if (node.sub_steps && node.sub_steps.length > 0) {
      const layoutSteps = node.sub_steps.map(s => ({ id: s.id, depends_on: s.dependsOn || s.depends_on || [] }));
      const positions = computeDagLayout(layoutSteps);
      const idMap = {};
      for (const sub of node.sub_steps) {
        const pos = storedAt(layout, sub.id) || positions[sub.id] || { x: 60, y: nextNodeY };
        const n = addNode({
          toolId: sub.id,
          toolName: sub.name,
          toolPath: sub.tool || '',
          toolDesc: sub.description || '',
          toolColor: sub.color || guessColor(sub.tool || ''),
          node_type: sub.node_type || 'tool',
          role: sub.role || null,
          human_required: sub.human_required || false,
          approval_policy: sub.approval_policy || null,
          doc_template: sub.doc_template || null,
          mcp_tool: sub.mcp_tool || null,
          mcp_params: sub.mcp_params || {},
          prompt: sub.prompt || null,
          agent_tools: sub.agent_tools || [],
          sub_steps: sub.sub_steps || [],
          args: sub.args, timeout: sub.timeout, required: sub.required, stepId: sub.id, extra: extraKeys(sub),
        }, pos.x, pos.y);
        n.subDiagram = (layout.levels || {})[sub.id] || null;
        idMap[sub.id] = n.id;
      }
      for (const sub of node.sub_steps) {
        for (const dep of [].concat(sub.dependsOn || sub.depends_on || [])) {
          const fromId = idMap[dep], toId = idMap[sub.id];
          if (fromId && toId && !edges.some(e => e.from === fromId && e.to === toId)) {
            edges.push({ from: fromId, to: toId });
            const target = nodes.find(n => n.id === toId);
            if (target && !target.dependsOn.includes(fromId)) target.dependsOn.push(fromId);
          }
        }
      }
      applyRoutes(layout.routes, idMap);
      requestAnimationFrame(() => requestAnimationFrame(() => renderEdges()));
      toast(`Drilling into “${node.name}” — ${node.sub_steps.length} sub-steps`, 'info');
    } else {
      if (groups.length) hideEmptyState(); else showEmptyState();
      renderEdges();
      toast(`Sub-canvas for “${node.name}” — add steps to build sub-workflow`, 'info');
    }

    $('wf-name').value = node.name;
    updateCounts();
    renderBreadcrumb();
  }

  function drillBack() {
    if (!_navStack.length) return;
    const frame = _navStack.pop();

    const parentNode = frame.nodes.find(n => n.id === frame.parentNodeId);
    if (parentNode) Object.assign(parentNode, foldLevel({ nodes, edges, groups }));

    nodes = frame.nodes; edges = frame.edges; groups = frame.groups || []; selectedNode = null;
    _undo = []; _redo = [];
    nodesEl().innerHTML = '';
    edgesSvg().innerHTML = '';
    nodes.forEach(n => renderNode(n));
    $('wf-name').value = frame.name;
    updateCounts();
    if (nodes.length || groups.length) hideEmptyState(); else showEmptyState();
    renderBreadcrumb();
    renderEdges();
    requestAnimationFrame(() => requestAnimationFrame(() => renderEdges()));
  }

  // ── Levels: a sub-canvas is its parent step's sub_steps plus its layout ──
  function ensureStepId(n) {
    if (!n.stepId) n.stepId = n.toolId + '-' + n.id.slice(-6);
    return n.stepId;
  }

  // Layout, containers and routes of one level, with deeper levels under `levels`.
  function levelDiagram(list, links, boxes) {
    const idOf = new Map(list.map(n => [n.id, ensureStepId(n)]));
    const out = { positions: Object.fromEntries(list.map(n => [n.stepId, [Math.round(n.x), Math.round(n.y)]])) };
    if (boxes.length) out.groups = boxes;
    const routes = links.filter(e => e.routing).map(e => [idOf.get(e.from), idOf.get(e.to), e.routing]);
    if (routes.length) out.routes = routes;
    const deeper = list.filter(n => n.subDiagram).map(n => [n.stepId, n.subDiagram]);
    if (deeper.length) out.levels = Object.fromEntries(deeper);
    return out;
  }

  function stepOf(n, links, idOf) {
    return {
      ...(n.extra || {}),
      id: n.stepId, name: n.name, tool: n.tool,
      depends_on: links.filter(e => e.to === n.id).map(e => idOf.get(e.from)).filter(Boolean),
      args: n.args, timeout: n.timeout, required: n.required, description: n.description,
      node_type: n.node_type, role: n.role, human_required: n.human_required,
      approval_policy: n.approval_policy, doc_template: n.doc_template, mcp_tool: n.mcp_tool,
      mcp_params: n.mcp_params, prompt: n.prompt, agent_tools: n.agent_tools, sub_steps: n.sub_steps,
    };
  }

  function stepsOf(list, links) {
    const idOf = new Map(list.map(n => [n.id, ensureStepId(n)]));
    return list.map(n => stepOf(n, links, idOf));
  }

  // What a level contributes to its parent step.
  function foldLevel(level) {
    const diagram = levelDiagram(level.nodes, level.edges, level.groups);
    return {
      sub_steps: stepsOf(level.nodes, level.edges),
      subDiagram: level.nodes.length || level.groups.length ? diagram : null,
    };
  }

  // The whole workflow as seen from the root, without leaving the open sub-canvas.
  function rootLevel() {
    let level = { nodes, edges, groups, name: $('wf-name').value };
    for (let i = _navStack.length - 1; i >= 0; i--) {
      const frame = _navStack[i];
      const child = foldLevel(level);
      frame.nodes.forEach(ensureStepId);
      level = {
        nodes: frame.nodes.map(n => n.id === frame.parentNodeId ? Object.assign({}, n, child) : n),
        edges: frame.edges, groups: frame.groups || [], name: frame.name,
      };
    }
    return level;
  }

  const documentName = () => String((_navStack.length ? _navStack[0].name : $('wf-name').value) || '').trim();

  function storedAt(diagram, stepId) {
    const at = (diagram.positions || {})[stepId];
    return Array.isArray(at) ? { x: Number(at[0]), y: Number(at[1]) } : null;
  }

  function applyRoutes(routes, idMap) {
    for (const [from, to, routing] of routes || []) {
      const edge = edges.find(e => e.from === idMap[from] && e.to === idMap[to]);
      if (edge) edge.routing = routing;
    }
  }

  function drillBackTo(stackIndex) {
    const popCount = _navStack.length - stackIndex;
    for (let k = 0; k < popCount; k++) drillBack();
  }

  function renderBreadcrumb() {
    let crumbEl = $('wf-breadcrumb');
    if (!crumbEl) {
      crumbEl = document.createElement('div');
      crumbEl.id = 'wf-breadcrumb';
      // Overlaid on the canvas: as a sibling it took a grid cell and squeezed the canvas.
      crumbEl.style.cssText = `position:absolute;top:8px;left:8px;z-index:30;display:flex;align-items:center;` +
        `gap:6px;padding:4px 12px;background:var(--studio-bg-elevated,#1e2030);` +
        `border:1px solid var(--studio-border,#2d3047);border-radius:6px;font-size:0.8rem;` +
        `color:var(--studio-text-muted,#94a3b8);flex-wrap:wrap;`;
      crumbEl.addEventListener('mousedown', e => e.stopPropagation());
      canvas().appendChild(crumbEl);
    }
    if (!_navStack.length) { crumbEl.style.display = 'none'; return; }
    crumbEl.style.display = 'flex';
    let html = _navStack.map((f, i) =>
      `<span style="cursor:pointer;color:var(--studio-accent,#6366f1);" onclick="StudioWF.drillBackTo(${i})">${esc(f.name || 'Root')}</span>` +
      `<span style="opacity:0.5;">›</span>`
    ).join('');
    const nameEl = $('wf-name');
    html += `<span>${esc(nameEl ? nameEl.value : '')}</span>`;
    html += `<button onclick="StudioWF.drillBack()" style="margin-left:auto;padding:2px 8px;` +
      `font-size:0.75rem;background:transparent;border:1px solid var(--studio-border,#2d3047);` +
      `border-radius:4px;color:var(--studio-text,#e2e8f0);cursor:pointer;">↩ Back</button>`;
    crumbEl.innerHTML = html;
  }

  // ── Panning and connection preview (node drag: diagram-ux-dom.js) ──
  document.addEventListener('mousemove', (e) => {
    // Canvas pan
    if (isPanning) {
      panX = e.clientX - panStart.x;
      panY = e.clientY - panStart.y;
      applyZoom();
      return;
    }
    // Rubber-band connection line
    if (connectState) {
      const fromEl = $(connectState.fromId);
      if (!fromEl) return;
      const fromNode = nodes.find(n => n.id === connectState.fromId);
      if (!fromNode) return;
      const canvasEl = canvas();
      const canvasRect = canvasEl.getBoundingClientRect();
      const fromW = fromEl.offsetWidth || 200;
      const fromH = fromEl.offsetHeight || 72;
      const x1 = fromNode.x + fromW - 8;
      const y1 = fromNode.y + fromH / 2;
      const x2 = (e.clientX - canvasRect.left - panX) / zoom;
      const y2 = (e.clientY - canvasRect.top  - panY) / zoom;
      const dx = Math.max(Math.abs(x2 - x1) * 0.5, 60);
      const svg = edgesSvg();
      // Ensure SVG covers cursor position
      const svgW = Math.max(svg.getAttribute('width') || 0, x2 + 40);
      const svgH = Math.max(svg.getAttribute('height') || 0, y2 + 40);
      svg.setAttribute('width', svgW);
      svg.setAttribute('height', svgH);
      // Remove old rubber-band, keep committed edges
      const old = svg.querySelector('.wf-edge--rubber');
      if (old) old.remove();
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      path.setAttribute('class', 'wf-edge wf-edge--rubber');
      path.setAttribute('d', `M${x1},${y1} C${x1+dx},${y1} ${x2-dx},${y2} ${x2},${y2}`);
      svg.appendChild(path);
    }
  });

  document.addEventListener('mouseup', () => {
    // Remove rubber-band line on any mouseup (endConnect may have already removed it)
    const old = edgesSvg().querySelector('.wf-edge--rubber');
    if (old) old.remove();
    dragState = null;
    connectState = null;
    if (isPanning) {
      isPanning = false;
      panStart = null;
      canvas().classList.remove('is-panning');
    }
  });

  // ── Selection ──
  function selectNode(id) {
    if (selectedNode) {
      const prev = $(selectedNode);
      if (prev) prev.classList.remove('wf-node--selected');
    }
    selectedNode = id;
    const el = $(id);
    if (el) el.classList.add('wf-node--selected');
  }

  // ── Connections ──
  function startConnect(e, nodeId, port) {
    e.stopPropagation();
    if (port === 'output') {
      connectState = { fromId: nodeId };
    }
  }

  function endConnect(e, nodeId, port) {
    e.stopPropagation();
    if (connectState && port === 'input' && ux.connect(connectState.fromId, nodeId)) {
      toast('Connection added', 'success');
    }
    connectState = null;
  }

  // ── Edges, containers, selection (diagram-ux-dom.js) ──
  function renderEdges() { if (ux) ux.refresh(); }

  function link(from, to) {
    if (!edges.some(e => e.from === from && e.to === to)) edges.push({ from, to });
    const target = nodes.find(n => n.id === to);
    if (target && !target.dependsOn.includes(from)) target.dependsOn.push(from);
  }

  function renderAll() {
    nodesEl().innerHTML = '';
    nodes.forEach(renderNode);
    updateCounts();
    if (nodes.length || groups.length) hideEmptyState(); else showEmptyState();
    renderEdges();
  }

  function clearDiagram() {
    nodes = []; edges = []; groups = []; titleBlock = null; docExtra = {};
    selectedNode = null; nextNodeY = 60; _undo = []; _redo = [];
    if (_navStack.length) { _navStack = []; renderBreadcrumb(); }
    nodesEl().innerHTML = '';
    if (ux) ux.select([]);
    // Every new, imported, template or loaded document passes here: it is not
    // the previously saved workflow until the loader says so.
    if (StudioWF.onDocumentReplaced) StudioWF.onDocumentReplaced();
  }

  // ── Undo / redo ──
  const snapshot = () => JSON.stringify({ nodes, edges, groups, titleBlock });
  function remember() { _undo.push(snapshot()); if (_undo.length > 50) _undo.shift(); _redo = []; }
  function step(from, to) {
    if (!from.length) { toast('Nothing to ' + (from === _undo ? 'undo' : 'redo'), 'info'); return; }
    to.push(snapshot());
    ({ nodes, edges, groups, titleBlock } = JSON.parse(from.pop()));
    selectedNode = null;
    renderAll();
  }

  function mountDiagramUx() {
    ux = DiagramUxDom.attach({
      host: canvas(), world: world(), svgClass: 'wf-canvas__svg', handles: false, defaultRouting: 'curved',
      snap,
      view: () => ({ s: zoom, tx: panX, ty: panY }),
      setView: v => { zoom = v.s; panX = v.tx; panY = v.ty; applyZoom(); },
      nodes: () => nodes,
      el: id => $(id),
      size: n => ({ w: ($(n.id) && $(n.id).offsetWidth) || 200, h: ($(n.id) && $(n.id).offsetHeight) || 72 }),
      place: n => { const el = $(n.id); if (el) { el.style.left = n.x + 'px'; el.style.top = n.y + 'px'; } },
      label: n => n.name,
      color: n => catFg(n.color),
      icon: n => WorkflowIcons.dataUri(n.node_type || 'tool', catFg(n.color)),
      placeIcon: (el, img) => el.querySelector('.wf-node__icon').replaceChildren(img),
      groups: () => groups,
      addGroup: g => groups.push(g),
      removeGroups: ids => { groups = groups.filter(g => !ids.includes(g.id)); },
      groupTypes: {
        phase: { label: 'Phase', stroke: '#6366f1' }, swimlane: { label: 'Swimlane', stroke: '#0ea5e9' },
        group: { label: 'Group', stroke: '#64748b' },
      },
      edges: () => edges.map(e => ({ id: e.from + '>' + e.to, source: e.from, target: e.to, routing: e.routing, raw: e })),
      connect: link,
      removeEdge: edge => {
        edges = edges.filter(e => e !== edge.raw);
        const target = nodes.find(n => n.id === edge.target);
        if (target) target.dependsOn = target.dependsOn.filter(d => d !== edge.source);
      },
      setRoute: (edge, value) => { if (value) edge.raw.routing = value; else delete edge.raw.routing; },
      newId: () => 'node-' + Date.now().toString(36) + '-' + (++_nodeSeq).toString(36),
      // A pasted step is a new step: it gets its own YAML id at the next export.
      insert: (copies, links) => {
        copies.forEach(n => { n.stepId = null; n.status = 'idle'; n.dependsOn = []; nodes.push(n); });
        links.forEach(e => {
          link(e.source, e.target);
          if (e.routing) edges[edges.length - 1].routing = e.routing;
        });
      },
      removeNodes: ids => {
        nodes = nodes.filter(n => !ids.includes(n.id));
        edges = edges.filter(e => !ids.includes(e.from) && !ids.includes(e.to));
        nodes.forEach(n => { n.dependsOn = n.dependsOn.filter(d => !ids.includes(d)); });
      },
      render: renderAll,
      before: remember,
      commit: () => {
        updateCounts();
        if (nodes.length || groups.length) hideEmptyState(); else showEmptyState();
      },
      getTitle: () => titleBlock,
      setTitle: value => { titleBlock = value ? Object.assign({}, value) : null; },
      fileName: () => $('wf-name').value.trim() || 'workflow',
      status: msg => toast(msg, 'info'),
      onSelect: ids => {
        selectNode(ids.length === 1 && nodes.some(n => n.id === ids[0]) ? ids[0] : null);
      },
    });
  }

  // ── Role / doc-template lazy fetchers ──
  async function fetchRoles() {
    if (_rolesCache) return _rolesCache;
    try {
      const data = await fetch('/api/studio/roles').then(r => r.json());
      _rolesCache = Array.isArray(data) ? data : (data.roles || []);
    } catch (e) { _rolesCache = []; }
    return _rolesCache;
  }

  async function fetchDocTemplates() {
    if (_docTemplatesCache) return _docTemplatesCache;
    try {
      const data = await fetch('/api/studio/doc-templates').then(r => r.json());
      _docTemplatesCache = Array.isArray(data) ? data : (data.templates || data.doc_templates || []);
    } catch (e) { _docTemplatesCache = []; }
    return _docTemplatesCache;
  }

  function buildRoleOptions(roles, selected) {
    return roles.map(r => {
      const val = typeof r === 'string' ? r : (r.id || r.name || '');
      const lbl = typeof r === 'string' ? r : (r.name || r.id || '');
      return `<option value="${esc(val)}"${selected === val ? ' selected' : ''}>${esc(lbl)}</option>`;
    }).join('');
  }

  function buildDocTplOptions(templates, selected) {
    return templates.map(t => {
      const val = typeof t === 'string' ? t : (t.id || t.name || '');
      const lbl = typeof t === 'string' ? t : `${t.name || t.id}${t.doc_type ? ' (' + t.doc_type + ')' : ''}`;
      return `<option value="${esc(val)}"${selected === val ? ' selected' : ''}>${esc(lbl)}</option>`;
    }).join('');
  }

  function onNodeTypeChange(value) {
    const toolSec = $('cfg-tool-section');
    const humanSec = $('cfg-human-section');
    const approvalSec = $('cfg-approval-section');
    const mcpSec = $('cfg-mcp-section');
    const agentSec = $('cfg-agent-section');
    if (!toolSec || !humanSec || !approvalSec || !mcpSec || !agentSec) return;
    toolSec.style.display     = value === 'tool'     ? '' : 'none';
    humanSec.style.display    = value === 'human'    ? '' : 'none';
    approvalSec.style.display = value === 'approval' ? '' : 'none';
    mcpSec.style.display      = value === 'mcp'      ? '' : 'none';
    agentSec.style.display    = value === 'agent'    ? '' : 'none';
  }

  // ── Node Config Modal ──
  async function openNodeConfig(nodeId) {
    const node = nodes.find(n => n.id === nodeId);
    if (!node) return;
    const nodeType = node.node_type || 'tool';

    let roles = [], docTemplates = [];
    try {
      [roles, docTemplates] = await Promise.all([fetchRoles(), fetchDocTemplates()]);
    } catch (e) { console.warn('Config fetch error:', e); }

    const rolesOpts   = buildRoleOptions(roles, node.role);
    const docTplOpts  = buildDocTplOptions(docTemplates, node.doc_template);

    $('wf-modal-title').textContent = `Configure: ${node.name}`;
    $('wf-modal-body').innerHTML = `
      <div class="studio-form-group">
        <label class="studio-label">Node Type</label>
        <select class="studio-input studio-select" id="cfg-node-type"
                onchange="StudioWF.onNodeTypeChange(this.value)">
          <option value="tool"${nodeType === 'tool' ? ' selected' : ''}>Tool</option>
          <option value="human"${nodeType === 'human' ? ' selected' : ''}>Human Gate</option>
          <option value="approval"${nodeType === 'approval' ? ' selected' : ''}>Approval Gate</option>
          <option value="mcp"${nodeType === 'mcp' ? ' selected' : ''}>MCP Tool</option>
          <option value="agent"${nodeType === 'agent' ? ' selected' : ''}>Agent Loop</option>
        </select>
      </div>
      <div class="studio-form-group">
        <label class="studio-label">Step Name</label>
        <input type="text" class="studio-input" id="cfg-name" value="${esc(node.name)}">
      </div>
      <div class="studio-form-group">
        <label class="studio-label">Description</label>
        <input type="text" class="studio-input" id="cfg-desc" value="${esc(node.description)}">
      </div>
      <div id="cfg-tool-section">
        <div class="studio-form-group">
          <label class="studio-label">Tool Path</label>
          <input type="text" class="studio-input" id="cfg-tool" value="${esc(node.tool)}" readonly
                 style="opacity:0.7;">
        </div>
        <div class="studio-grid studio-grid--2">
          <div class="studio-form-group">
            <label class="studio-label">Timeout (seconds)</label>
            <input type="number" class="studio-input" id="cfg-timeout" value="${node.timeout}">
          </div>
          <div class="studio-form-group">
            <label class="studio-label">Required</label>
            <select class="studio-input studio-select" id="cfg-required">
              <option value="true"${node.required ? ' selected' : ''}>Yes</option>
              <option value="false"${!node.required ? ' selected' : ''}>No (skip on failure)</option>
            </select>
          </div>
        </div>
        <div class="studio-form-group">
          <label class="studio-label">Custom Arguments (JSON)</label>
          <textarea class="studio-input studio-textarea" id="cfg-args" rows="4"
                    style="font-family:var(--studio-font-mono);font-size:0.8rem;"
                    placeholder='{"categorize": true}'>${esc(JSON.stringify(node.args, null, 2))}</textarea>
        </div>
      </div>
      <div id="cfg-human-section">
        <div class="studio-form-group">
          <label class="studio-label">Role</label>
          <select class="studio-input studio-select" id="cfg-role">
            <option value="">— select role —</option>
            ${rolesOpts}
          </select>
        </div>
        <div class="studio-form-group">
          <label class="studio-label" style="display:flex;align-items:center;gap:8px;">
            <input type="checkbox" id="cfg-human-required"${node.human_required !== false ? ' checked' : ''}>
            Human Required
          </label>
        </div>
        <div class="studio-form-group">
          <label class="studio-label">Document Template</label>
          <select class="studio-input studio-select" id="cfg-doc-template">
            <option value="">— none —</option>
            ${docTplOpts}
          </select>
        </div>
      </div>
      <div id="cfg-approval-section">
        <div class="studio-form-group">
          <label class="studio-label">Approval Policy</label>
          <select class="studio-input studio-select" id="cfg-approval-policy">
            <option value="any"${node.approval_policy === 'any' ? ' selected' : ''}>Any One</option>
            <option value="all"${node.approval_policy === 'all' ? ' selected' : ''}>All</option>
            <option value="majority"${node.approval_policy === 'majority' ? ' selected' : ''}>Majority</option>
          </select>
        </div>
        <div class="studio-form-group">
          <label class="studio-label">Approver Role</label>
          <select class="studio-input studio-select" id="cfg-approver-role">
            <option value="">— select role —</option>
            ${buildRoleOptions(roles, node.role)}
          </select>
        </div>
      </div>
      <div id="cfg-mcp-section">
        <div class="studio-form-group">
          <label class="studio-label">MCP Tool Name</label>
          <input type="text" class="studio-input" id="cfg-mcp-tool"
                 value="${esc(node.mcp_tool || '')}"
                 placeholder="scan_dependencies">
        </div>
        <div class="studio-form-group">
          <label class="studio-label">MCP Parameters (JSON)</label>
          <textarea class="studio-input studio-textarea" id="cfg-mcp-params" rows="4"
                    style="font-family:var(--studio-font-mono);font-size:0.8rem;"
                    placeholder='{"path": "tools/"}'>${esc(JSON.stringify(node.mcp_params || {}, null, 2))}</textarea>
        </div>
      </div>
      <div id="cfg-agent-section">
        <div class="studio-form-group">
          <label class="studio-label">Agent Prompt</label>
          <textarea class="studio-input studio-textarea" id="cfg-agent-prompt" rows="4"
                    placeholder="Read tools/foo.py and add a module docstring.">${esc(node.prompt || '')}</textarea>
        </div>
        <div class="studio-form-group">
          <label class="studio-label">Toolset Bundles (comma-separated)</label>
          <input type="text" class="studio-input" id="cfg-agent-tools"
                 value="${esc((node.agent_tools || []).join(', '))}"
                 placeholder="worktree_build">
          <div class="studio-hint" style="font-size:0.75rem;opacity:0.7;margin-top:4px;">
            Bundle names from args/agent_toolsets.yaml. Default-deny — a step with
            no bundle is refused rather than handed every tool.
          </div>
        </div>
      </div>
      <div style="margin-top:12px;">
        <button class="studio-btn studio-btn--danger studio-btn--sm"
                onclick="StudioWF.deleteNode('${nodeId}')">
          &#128465; Delete Step
        </button>
      </div>
    `;
    $('wf-node-modal').dataset.nodeId = nodeId;
    $('wf-node-modal').style.display = '';
    onNodeTypeChange(nodeType);
  }

  function closeModal() {
    $('wf-node-modal').style.display = 'none';
  }

  function saveNodeConfig() {
    const nodeId = $('wf-node-modal').dataset.nodeId;
    const node = nodes.find(n => n.id === nodeId);
    if (!node) return;

    node.name        = $('cfg-name').value;
    node.description = $('cfg-desc').value;
    const nodeType   = $('cfg-node-type').value;
    node.node_type   = nodeType;

    if (nodeType === 'tool') {
      node.timeout  = parseInt($('cfg-timeout').value, 10) || 300;
      node.required = $('cfg-required').value === 'true';
      try {
        node.args = JSON.parse($('cfg-args').value || '{}');
      } catch (e) {
        toast('Invalid JSON in arguments', 'error');
        return;
      }
      node.role            = null;
      node.human_required  = false;
      node.doc_template    = null;
      node.approval_policy = null;
      node.mcp_tool        = null;
      node.mcp_params      = {};
      node.prompt          = null;
      node.agent_tools     = [];
    } else if (nodeType === 'human') {
      node.role            = $('cfg-role').value || null;
      node.human_required  = $('cfg-human-required').checked;
      node.doc_template    = $('cfg-doc-template').value || null;
      node.approval_policy = null;
      node.mcp_tool        = null;
      node.mcp_params      = {};
      node.prompt          = null;
      node.agent_tools     = [];
    } else if (nodeType === 'approval') {
      node.approval_policy = $('cfg-approval-policy').value || null;
      node.role            = $('cfg-approver-role').value || null;
      node.human_required  = false;
      node.doc_template    = null;
      node.mcp_tool        = null;
      node.mcp_params      = {};
      node.prompt          = null;
      node.agent_tools     = [];
    } else if (nodeType === 'mcp') {
      const mcpTool = $('cfg-mcp-tool').value.trim();
      if (!mcpTool) {
        toast('MCP nodes require a tool name', 'error');
        return;
      }
      try {
        node.mcp_params = JSON.parse($('cfg-mcp-params').value || '{}');
      } catch (e) {
        toast('Invalid JSON in MCP parameters', 'error');
        return;
      }
      node.mcp_tool        = mcpTool;
      node.role            = null;
      node.human_required  = false;
      node.doc_template    = null;
      node.approval_policy = null;
      node.prompt          = null;
      node.agent_tools     = [];
    } else if (nodeType === 'agent') {
      const prompt = $('cfg-agent-prompt').value.trim();
      if (!prompt) {
        toast('Agent nodes require a prompt', 'error');
        return;
      }
      const bundles = $('cfg-agent-tools').value
        .split(',').map(s => s.trim()).filter(Boolean);
      if (!bundles.length) {
        // Default-deny: the executor refuses a step with no declared bundle, so
        // saving one here would only move the refusal to run time.
        toast('Agent nodes require at least one toolset bundle', 'error');
        return;
      }
      node.prompt          = prompt;
      node.agent_tools     = bundles;
      node.role            = null;
      node.human_required  = false;
      node.doc_template    = null;
      node.approval_policy = null;
      node.mcp_tool        = null;
      node.mcp_params      = {};
    }

    const el = $(nodeId);
    if (el) {
      el.dataset.nodeType = nodeType;
      el.querySelector('.wf-node__name').textContent = node.name;
      el.querySelector('.wf-node__body').textContent = node.description;
      const existing = el.querySelector('.wf-node__badge');
      if (existing) existing.remove();
      let badge = '';
      if (nodeType === 'human' && node.role) {
        badge = `<div class="wf-node__badge">Human | ${esc(node.role)}</div>`;
      } else if (nodeType === 'approval' && node.approval_policy) {
        badge = `<div class="wf-node__badge">Approval | ${esc(node.approval_policy)}</div>`;
      } else if (nodeType === 'mcp' && node.mcp_tool) {
        badge = `<div class="wf-node__badge">MCP | ${esc(node.mcp_tool)}</div>`;
      } else if (nodeType === 'agent') {
        badge = `<div class="wf-node__badge">Agent | ${esc((node.agent_tools || []).join(', '))}</div>`;
      }
      if (badge) {
        const statusEl = el.querySelector('.wf-node__status');
        if (statusEl) statusEl.insertAdjacentHTML('beforebegin', badge);
      }
    }

    closeModal();
    toast('Step configured', 'success');
  }

  function deleteNode(nodeId) {
    remember();
    nodes = nodes.filter(n => n.id !== nodeId);
    edges = edges.filter(e => e.from !== nodeId && e.to !== nodeId);
    nodes.forEach(n => {
      n.dependsOn = n.dependsOn.filter(d => d !== nodeId);
    });
    const el = $(nodeId);
    if (el) el.remove();
    renderEdges();
    updateCounts();
    closeModal();
    if (nodes.length === 0) showEmptyState();
    toast('Step removed', 'info');
  }

  // ── Helpers ──
  function updateCounts() {
    $('wf-node-count').textContent = `${nodes.length} step${nodes.length !== 1 ? 's' : ''}`;
  }

  function hideEmptyState() {
    const es = emptyState();
    if (es) es.style.display = 'none';
  }

  function showEmptyState() {
    const es = emptyState();
    if (!es) return;
    if (_navStack.length > 0) {
      es.innerHTML = `
        <div class="studio-empty__icon">&#10753;</div>
        <div class="studio-empty__title">Empty Sub-Canvas</div>
        <div class="studio-empty__description">
          Drag tools from the palette to build the sub-workflow for this step.
        </div>`;
    } else {
      es.innerHTML = `
        <div class="studio-empty__icon">&#128640;</div>
        <div class="studio-empty__title">Start Building</div>
        <div class="studio-empty__description">
          Drag tools from the palette to create workflow steps,
          or start from a template.
        </div>
        <button class="studio-btn studio-btn--primary" onclick="StudioWF.loadTemplate()">
          Browse Templates
        </button>`;
    }
    es.style.display = '';
  }

  // ── Tabs ──
  function switchTab(el) {
    document.querySelectorAll('.studio-tab').forEach(t => t.classList.remove('studio-tab--active'));
    el.classList.add('studio-tab--active');
    document.querySelectorAll('.studio-tab-panel').forEach(p => p.style.display = 'none');
    const panel = $('panel-' + el.dataset.tab);
    if (panel) panel.style.display = '';

    if (el.dataset.tab === 'saved') loadSavedWorkflows();
    if (el.dataset.tab === 'templates') loadTemplates();
  }

  // ── Save ──
  async function save() {
    const name = documentName() || 'Untitled Workflow';
    const yamlStr = exportToYAML();

    try {
      const resp = await fetch('/api/studio/workflows', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name,
          template_yaml: yamlStr,
          description: `${rootLevel().nodes.length} steps`,
          category: 'custom',
        }),
      });
      const data = await resp.json();
      if (data.status === 'ok') {
        toast(`Workflow "${name}" saved`, 'success');
      } else {
        toast(data.error || 'Save failed', 'error');
      }
    } catch (e) {
      toast('Network error saving workflow', 'error');
    }
  }

  // ── YAML step serializer (recursive, handles sub_steps) ──
  function extraKeys(step) {
    return Object.fromEntries(Object.entries(step).filter(([k]) => !STEP_KEYS.includes(k) && /^\w+$/.test(k)));
  }

  // Every value is written as JSON, which is also valid YAML.
  function serializeStepYAML(s, stepIndent) {
    const sp = ' '.repeat(stepIndent);
    const pp = ' '.repeat(stepIndent + 2);
    const q = v => JSON.stringify(v);
    const list = v => '[' + v.map(x => q(x)).join(', ') + ']';
    let out = `${sp}- id: ${q(String(s.id))}\n${pp}name: ${q(s.name || '')}\n${pp}tool: ${q(s.tool || '')}\n`;
    const deps = [].concat(s.depends_on || s.dependsOn || []);
    if (deps.length) out += `${pp}depends_on: ${list(deps)}\n`;
    if (s.args && Object.keys(s.args).length) out += `${pp}args: ${q(s.args)}\n`;
    if (s.timeout && Number(s.timeout) !== 300) out += `${pp}timeout: ${Number(s.timeout)}\n`;
    if (s.required === false) out += `${pp}required: false\n`;
    if (s.description) out += `${pp}description: ${q(s.description)}\n`;
    if (s.node_type) out += `${pp}node_type: ${q(s.node_type)}\n`;
    if (s.role) out += `${pp}role: ${q(s.role)}\n`;
    if (s.human_required) out += `${pp}human_required: true\n`;
    if (s.approval_policy) out += `${pp}approval_policy: ${q(s.approval_policy)}\n`;
    if (s.doc_template) out += `${pp}doc_template: ${q(s.doc_template)}\n`;
    if (s.mcp_tool) out += `${pp}mcp_tool: ${q(s.mcp_tool)}\n`;
    if (s.mcp_params && Object.keys(s.mcp_params).length) out += `${pp}mcp_params: ${q(s.mcp_params)}\n`;
    if (s.prompt) out += `${pp}prompt: ${JSON.stringify(s.prompt)}\n`;
    if (s.agent_tools && s.agent_tools.length) out += `${pp}agent_tools: ${list(s.agent_tools)}\n`;
    for (const [k, v] of Object.entries(extraKeys(s))) {
      if (v !== undefined) out += `${pp}${k}: ${q(v)}\n`;
    }
    if (s.sub_steps && s.sub_steps.length) {
      out += `${pp}sub_steps:\n`;
      for (const sub of s.sub_steps) out += serializeStepYAML(sub, stepIndent + 4);
    }
    return out;
  }

  // ── Export YAML ──
  function exportToYAML() {
    const root = rootLevel();
    const steps = stepsOf(root.nodes, root.edges);
    // Layout, containers and title block: one top-level key that the runner ignores.
    const diagram = levelDiagram(root.nodes, root.edges, root.groups);
    if (titleBlock) diagram.titleBlock = titleBlock;

    const top = Object.assign({
      description: documentName() || 'Untitled Workflow', category: 'custom',
    }, docExtra, { diagram });
    let yaml = Object.entries(top).filter(([k]) => /^[\w-]+$/.test(k))
      .map(([k, v]) => `${k}: ${JSON.stringify(v)}\n`).join('');
    yaml += `steps:\n`;
    for (const s of steps) yaml += serializeStepYAML(s, 2);
    return yaml;
  }

  function exportYAML() {
    const yaml = exportToYAML();
    const blob = new Blob([yaml], { type: 'text/yaml' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = (documentName() || 'workflow').replace(/\s+/g, '_') + '.yaml';
    a.click();
    URL.revokeObjectURL(url);
    toast('YAML exported', 'success');
  }

  // ── Import YAML ──
  function importYAML() {
    $('wf-yaml-modal').style.display = '';
  }

  // ── YAML import helpers ──
  function _yamlIndent(line) { return line.search(/\S/); }
  function _yamlUnquote(s) { return (s || '').replace(/^["']|["']$/g, '').trim(); }
  function _yamlValue(s) {
    try { return JSON.parse(s); } catch (e) { return _yamlUnquote(s); }
  }

  function _parseYAMLSteps(lines, stepIndent) {
    const steps = [];
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      const indent = _yamlIndent(line);
      if (indent < stepIndent) break;
      const trimmed = line.trim();
      if (trimmed.startsWith('- id:') && indent === stepIndent) {
        const step = { id: _yamlUnquote(trimmed.replace('- id:', '').trim()), sub_steps: [] };
        i++;
        while (i < lines.length) {
          const pl = lines[i];
          if (!pl.trim()) { i++; continue; }
          const pi = _yamlIndent(pl);
          if (pi < stepIndent + 2) break;
          const pt = pl.trim();
          if (pt === 'sub_steps:' && pi === stepIndent + 2) {
            i++;
            const subLines = [];
            while (i < lines.length) {
              const sl = lines[i];
              if (!sl.trim()) { i++; continue; }
              if (_yamlIndent(sl) <= stepIndent + 2) break;
              subLines.push(sl);
              i++;
            }
            step.sub_steps = _parseYAMLSteps(subLines, stepIndent + 4);
          } else if (pi === stepIndent + 2) {
            const kv = pt.match(/^(\w+):\s*(.+)/);
            if (kv && kv[1] !== 'id') step[kv[1]] = _yamlValue(kv[2].trim());
            i++;
          } else {
            i++;
          }
        }
        steps.push(step);
      } else {
        i++;
      }
    }
    return steps;
  }

  function doImportYAML() {
    const raw = $('wf-yaml-input').value.trim();
    if (!raw) { toast('Paste YAML first', 'warning'); return; }

    try {
      const lines = raw.split('\n');
      let stepsStart = -1;
      const doc = {};

      for (let i = 0; i < lines.length; i++) {
        if (lines[i].trim() === 'steps:') stepsStart = i + 1;
        // Top-level keys only, so a step's description cannot rename the workflow.
        const kv = lines[i].match(/^(\w+):\s+(.+?)\s*$/);
        if (kv) doc[kv[1]] = _yamlValue(kv[2]);
      }

      if (stepsStart < 0) { toast('No steps: found in YAML', 'error'); return; }

      const steps = _parseYAMLSteps(lines.slice(stepsStart), 2);
      if (!steps.length) { toast('No steps found in YAML', 'error'); return; }

      applyDocument(doc.description || documentName(), Object.assign(doc, { steps }));
      $('wf-yaml-modal').style.display = 'none';
      toast(`Imported ${steps.length} step${steps.length !== 1 ? 's' : ''}`, 'success');
    } catch (e) {
      toast('Parse error: ' + e.message, 'error');
    }
  }

  function guessColor(toolPath) {
    if (toolPath.includes('compliance')) return 'compliance';
    if (toolPath.includes('security')) return 'security';
    if (toolPath.includes('build') || toolPath.includes('test')) return 'build';
    if (toolPath.includes('infra') || toolPath.includes('deploy')) return 'deploy';
    if (toolPath.includes('analysis') || toolPath.includes('research')) return 'analysis';
    return 'compliance';
  }

  // ── Saved workflows ──
  async function loadSavedWorkflows() {
    try {
      const resp = await fetch('/api/studio/workflows');
      const data = await resp.json();
      const grid = $('wf-saved-grid');
      $('wf-saved-count').textContent = data.workflows.length;

      if (!data.workflows.length) {
        grid.innerHTML = `
          <div class="studio-empty" style="grid-column:1/-1;">
            <div class="studio-empty__icon">&#128451;</div>
            <div class="studio-empty__title">No saved workflows</div>
            <div class="studio-empty__description">Create your first workflow in the editor tab.</div>
          </div>`;
        return;
      }

      grid.innerHTML = data.workflows.map((wf, i) => `
        <div class="studio-card studio-card--interactive studio-animate-in" style="animation-delay:${i * 40}ms;">
          <div class="studio-card__header">
            <div class="studio-card__header-title">${esc(wf.name)}</div>
            <span class="studio-badge studio-badge--accent">v${wf.version}</span>
          </div>
          <div class="studio-card__body">
            <div class="studio-text-muted" style="font-size:0.8rem;margin-bottom:12px;">
              ${esc(wf.description || 'No description')}
            </div>
            <div class="studio-flex studio-items-center studio-gap-2">
              <span class="studio-tag">${esc(wf.category || 'custom')}</span>
              ${wf.shared ? '<span class="studio-badge studio-badge--info">Shared</span>' : ''}
            </div>
          </div>
          <div class="studio-card__footer">
            <span class="studio-text-muted" style="font-size:0.7rem;">
              ${new Date(wf.updated_at).toLocaleDateString()}
            </span>
            <div style="display:flex;gap:6px;align-items:center;">
              <button class="studio-btn studio-btn--secondary studio-btn--sm"
                      title="Edit workflow in canvas"
                      onclick="StudioWF.loadWorkflow('${wf.workflow_id}')">
                &#9998; Edit
              </button>
              <button class="studio-btn studio-btn--primary studio-btn--sm"
                      title="Run workflow now"
                      onclick="StudioWF.loadWorkflow('${wf.workflow_id}').then(()=>StudioWF.run())">
                &#9654; Run
              </button>
              <button class="studio-btn studio-btn--ghost studio-btn--sm"
                      title="Delete workflow"
                      style="color:#f87171;border-color:#7f1d1d;"
                      onclick="StudioWF.deleteSavedWorkflow('${wf.workflow_id}')">
                &#128465;
              </button>
            </div>
          </div>
        </div>
      `).join('');
    } catch (e) {
      console.error(e);
    }
  }

  async function deleteSavedWorkflow(workflowId) {
    if (!confirm('Delete this workflow? This cannot be undone.')) return;
    try {
      const resp = await fetch('/api/studio/workflows/' + encodeURIComponent(workflowId), {method: 'DELETE'});
      if (resp.ok) loadSavedWorkflows();
    } catch (e) { console.error(e); }
  }

  // ── Templates ──
  async function loadTemplates() {
    try {
      const resp = await fetch('/api/studio/templates');
      const data = await resp.json();
      const grid = $('wf-template-grid');
      const templates = data.templates || [];

      $('tpl-builtin-count').textContent = templates.length;
      $('tpl-community-count').textContent = '0';
      const cats = new Set(templates.map(t => t.category));
      $('tpl-category-count').textContent = cats.size;

      if (!templates.length) {
        grid.innerHTML = `
          <div class="studio-empty" style="grid-column:1/-1;">
            <div class="studio-empty__icon">&#128218;</div>
            <div class="studio-empty__title">No templates found</div>
            <div class="studio-empty__description">
              Add YAML files to args/workflow_templates/ to see them here.
            </div>
          </div>`;
        return;
      }

      grid.innerHTML = templates.map((tpl, i) => `
        <div class="mkt-asset studio-animate-in" style="animation-delay:${i * 40}ms;">
          <div class="mkt-asset__banner" style="background: ${catGradient(tpl.category)};"></div>
          <div class="mkt-asset__body">
            <div class="mkt-asset__icon" style="background:${catBg(tpl.category)};color:${catFg(tpl.category)};">
              ${catIcon(tpl.category)}
            </div>
            <div class="mkt-asset__name">${esc(tpl.name)}</div>
            <div class="mkt-asset__description">${tpl.steps_count} steps &middot; ${esc(tpl.category)}</div>
            <div class="mkt-asset__tags">
              <span class="studio-tag">${esc(tpl.category)}</span>
              <span class="studio-tag studio-tag--accent">built-in</span>
            </div>
          </div>
          <div class="mkt-asset__footer">
            <span class="mkt-asset__stat">${tpl.steps_count} steps</span>
            <button class="studio-btn studio-btn--primary studio-btn--sm"
                    onclick="StudioWF.useTemplate('${esc(tpl.id)}')">
              Use Template
            </button>
          </div>
        </div>
      `).join('');
    } catch (e) {
      console.error(e);
    }
  }

  function catGradient(cat) {
    const m = {
      compliance: 'linear-gradient(135deg,#6366f1,#8b5cf6)',
      ai_security: 'linear-gradient(135deg,#ec4899,#f472b6)',
      security: 'linear-gradient(135deg,#ef4444,#f97316)',
      build: 'linear-gradient(135deg,#22c55e,#10b981)',
      testing: 'linear-gradient(135deg,#f59e0b,#eab308)',
      code_intel: 'linear-gradient(135deg,#0ea5e9,#38bdf8)',
      deploy: 'linear-gradient(135deg,#3b82f6,#2563eb)',
      devsecops: 'linear-gradient(135deg,#8b5cf6,#a78bfa)',
      requirements: 'linear-gradient(135deg,#14b8a6,#2dd4bf)',
      mbse: 'linear-gradient(135deg,#06b6d4,#22d3ee)',
      modernization: 'linear-gradient(135deg,#f97316,#fb923c)',
      maintenance: 'linear-gradient(135deg,#71717a,#a1a1aa)',
      monitoring: 'linear-gradient(135deg,#22c55e,#4ade80)',
      analysis: 'linear-gradient(135deg,#a855f7,#c084fc)',
      knowledge: 'linear-gradient(135deg,#f59e0b,#fbbf24)',
      govcon: 'linear-gradient(135deg,#64748b,#94a3b8)',
      general: 'linear-gradient(135deg,#3b82f6,#6366f1)',
    };
    return m[cat] || m.general;
  }

  function catBg(cat) {
    const m = {
      compliance: 'rgba(99,102,241,0.12)', ai_security: 'rgba(236,72,153,0.12)',
      security: 'rgba(239,68,68,0.12)', build: 'rgba(34,197,94,0.12)',
      testing: 'rgba(245,158,11,0.12)', code_intel: 'rgba(14,165,233,0.12)',
      deploy: 'rgba(59,130,246,0.12)', devsecops: 'rgba(139,92,246,0.12)',
      requirements: 'rgba(20,184,166,0.12)', mbse: 'rgba(6,182,212,0.12)',
      modernization: 'rgba(249,115,22,0.12)', maintenance: 'rgba(161,161,170,0.12)',
      monitoring: 'rgba(34,197,94,0.12)', analysis: 'rgba(168,85,247,0.12)',
      knowledge: 'rgba(251,191,36,0.12)', govcon: 'rgba(100,116,139,0.12)',
      general: 'rgba(59,130,246,0.12)',
    };
    return m[cat] || m.general;
  }

  function catFg(cat) {
    const m = {
      compliance: '#818cf8', ai_security: '#f472b6', security: '#ef4444',
      build: '#22c55e', testing: '#f59e0b', code_intel: '#38bdf8',
      deploy: '#3b82f6', devsecops: '#a78bfa', requirements: '#2dd4bf',
      mbse: '#22d3ee', modernization: '#fb923c', maintenance: '#a1a1aa',
      monitoring: '#4ade80', analysis: '#c084fc', knowledge: '#fbbf24',
      govcon: '#94a3b8', general: '#3b82f6',
    };
    return m[cat] || m.general;
  }

  function catIcon(cat) {
    const m = {
      compliance: '&#128737;', ai_security: '&#129504;', security: '&#128274;',
      build: '&#128296;', testing: '&#9989;', code_intel: '&#128269;',
      deploy: '&#9729;', devsecops: '&#128737;', requirements: '&#128203;',
      mbse: '&#128208;', modernization: '&#128260;', maintenance: '&#128295;',
      monitoring: '&#128200;', analysis: '&#128161;', knowledge: '&#128218;',
      govcon: '&#128188;', general: '&#9881;',
    };
    return m[cat] || m.general;
  }

  // ── Zoom & Pan ──
  function applyZoom() {
    const w = world();
    if (w) w.style.transform = `translate(${panX}px,${panY}px) scale(${zoom})`;
    const lbl = $('wf-zoom-label');
    if (lbl) lbl.textContent = Math.round(zoom * 100) + '%';
    if (ux) ux.viewChanged();
  }

  function zoomAtPoint(screenX, screenY, newZoom) {
    const r = canvas().getBoundingClientRect();
    const wx = (screenX - r.left - panX) / zoom;
    const wy = (screenY - r.top  - panY) / zoom;
    zoom = Math.min(2, Math.max(0.25, newZoom));
    panX = screenX - r.left - wx * zoom;
    panY = screenY - r.top  - wy * zoom;
    applyZoom();
  }

  function zoomIn() {
    const r = canvas().getBoundingClientRect();
    zoomAtPoint(r.left + r.width / 2, r.top + r.height / 2, zoom + 0.1);
  }
  function zoomOut() {
    const r = canvas().getBoundingClientRect();
    zoomAtPoint(r.left + r.width / 2, r.top + r.height / 2, zoom - 0.1);
  }
  function fitView() {
    if (!nodes.length) { zoom = 1; panX = 0; panY = 0; applyZoom(); return; }
    const c = canvas();
    if (!c) return;
    const vw = c.clientWidth  || 800;
    const vh = c.clientHeight || 600;
    const PAD = 60;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    nodes.forEach(n => {
      const el = document.getElementById(n.id);
      const w = (el && el.offsetWidth)  || 220;
      const h = (el && el.offsetHeight) || 120;
      minX = Math.min(minX, n.x);
      minY = Math.min(minY, n.y);
      maxX = Math.max(maxX, n.x + w);
      maxY = Math.max(maxY, n.y + h);
    });
    const cw = maxX - minX || 1;
    const ch = maxY - minY || 1;
    zoom = Math.min((vw - PAD * 2) / cw, (vh - PAD * 2) / ch, 1);
    zoom = Math.max(zoom, 0.1);
    panX = (vw - cw * zoom) / 2 - minX * zoom;
    panY = (vh - ch * zoom) / 2 - minY * zoom;
    applyZoom();
  }

  // Mouse-wheel zoom (zoom toward cursor)
  document.addEventListener('DOMContentLoaded', () => {
    const c = canvas();
    if (!c) return;

    c.addEventListener('wheel', (e) => {
      e.preventDefault();
      const delta = e.deltaY < 0 ? 0.1 : -0.1;
      zoomAtPoint(e.clientX, e.clientY, zoom + delta);
    }, { passive: false });

    // Click-drag on empty canvas → pan
    c.addEventListener('mousedown', (e) => {
      if (e.button !== 0) return;
      if (e.target.closest('.wf-node')) return;
      if (e.target.closest('#wf-empty-state')) return;
      e.preventDefault();
      isPanning = true;
      panStart = { x: e.clientX - panX, y: e.clientY - panY };
      c.classList.add('is-panning');
    });
  });

  // ── Validate ──
  function validate() {
    if (!nodes.length) { toast('Add steps before validating', 'warning'); return; }
    const issues = [];

    // 1. Cycle check (DFS)
    const visited = new Set(), visiting = new Set();
    function hasCycle(id) {
      if (visiting.has(id)) return true;
      if (visited.has(id)) return false;
      visiting.add(id);
      for (const e of edges.filter(e => e.from === id)) { if (hasCycle(e.to)) return true; }
      visiting.delete(id); visited.add(id); return false;
    }
    for (const n of nodes) { if (hasCycle(n.id)) { issues.push('Circular dependency detected'); break; } }

    // 2. Union-Find — detect isolated nodes and disconnected subgraphs
    if (nodes.length > 1) {
      const parent = {};
      nodes.forEach(n => { parent[n.id] = n.id; });
      function find(x) {
        while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x]; }
        return x;
      }
      function union(a, b) { const ra = find(a), rb = find(b); if (ra !== rb) parent[ra] = rb; }
      edges.forEach(e => { if (e.from in parent && e.to in parent) union(e.from, e.to); });

      const compMap = {};
      nodes.forEach(n => {
        const r = find(n.id);
        (compMap[r] = compMap[r] || []).push(n.label || n.id);
      });
      const comps = Object.values(compMap);
      if (comps.length > 1) {
        const iso = comps.filter(c => c.length === 1).map(c => c[0]);
        const sub = comps.filter(c => c.length > 1);
        if (iso.length) issues.push(`${iso.length} isolated node(s): ${iso.join(', ')}`);
        if (sub.length > 1) issues.push(`${sub.length} disconnected subgraph(s) — connect all chains into one graph`);
        if (!iso.length && !sub.length && comps.length > 1) issues.push(`${comps.length} disconnected component(s)`);
      }
    }

    const validLabel = _navStack.length > 0 ? 'Sub-workflow valid' : 'Workflow valid';
    if (issues.length) toast('Validation failed: ' + issues.join(' | '), 'warning');
    else toast(validLabel + ' — ' + nodes.length + ' steps, ' + edges.length + ' connections', 'success');
  }

  // ── Utility ──
  function esc(s) {
    return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function createNew() {
    clearDiagram();
    $('wf-name').value = 'Untitled Workflow';
    updateCounts();
    showEmptyState();
    renderEdges();
    // Switch to editor tab
    const editorTab = document.querySelector('[data-tab="editor"]');
    if (editorTab) switchTab(editorTab);
    toast('New workflow created', 'info');
  }

  function loadTemplate() {
    const tplTab = document.querySelector('[data-tab="templates"]');
    if (tplTab) switchTab(tplTab);
  }

  // ── DAG layout — assign (x, y) positions via rank + column ──
  function computeDagLayout(steps) {
    const NODE_W = 190;
    const NODE_H = 72;
    const GAP_X  = 80;
    const GAP_Y  = 28;
    const PAD_X  = 60;
    const PAD_Y  = 60;

    // Build dep/successor maps
    const deps = {};   // id → [dep-id, ...]
    const succs = {};  // id → [successor-id, ...]
    steps.forEach(s => {
      deps[s.id]  = s.depends_on
        ? (Array.isArray(s.depends_on) ? s.depends_on : [s.depends_on])
        : [];
      succs[s.id] = [];
    });
    steps.forEach(s => deps[s.id].forEach(d => { if (succs[d]) succs[d].push(s.id); }));

    // Assign rank = longest path from any root
    const rank = {};
    steps.forEach(s => { rank[s.id] = 0; });
    const inDeg = {};
    steps.forEach(s => { inDeg[s.id] = deps[s.id].length; });
    const queue = steps.filter(s => inDeg[s.id] === 0).map(s => s.id);
    while (queue.length) {
      const id = queue.shift();
      succs[id].forEach(sid => {
        rank[sid] = Math.max(rank[sid], rank[id] + 1);
        inDeg[sid]--;
        if (inDeg[sid] === 0) queue.push(sid);
      });
    }

    // Group by rank
    const byRank = {};
    steps.forEach(s => {
      const r = rank[s.id];
      (byRank[r] = byRank[r] || []).push(s.id);
    });

    // Assign positions: rank → x column, position-in-rank → y row
    const maxPerCol = Math.max(...Object.values(byRank).map(a => a.length));
    const positions = {};
    Object.entries(byRank).forEach(([r, ids]) => {
      const x = PAD_X + parseInt(r) * (NODE_W + GAP_X);
      const colH = ids.length * (NODE_H + GAP_Y) - GAP_Y;
      const gridH = maxPerCol * (NODE_H + GAP_Y) - GAP_Y;
      const startY = PAD_Y + (gridH - colH) / 2;
      ids.forEach((id, i) => {
        positions[id] = { x, y: startY + i * (NODE_H + GAP_Y) };
      });
    });

    return positions;
  }

  // Draw a parsed workflow document; stored positions win over the DAG layout.
  function applyDocument(name, doc) {
    const steps = doc.steps || [];
    const diagram = doc.diagram || {};
    clearDiagram();
    $('wf-name').value = name || 'Untitled Workflow';
    const { steps: _s, diagram: _d, ...rest } = doc;
    docExtra = rest;
    groups = (diagram.groups || []).map(g => Object.assign({}, g));
    titleBlock = diagram.titleBlock || null;
    updateCounts();
    showEmptyState();

    // Switch to the editor first so the nodes have a size.
    const editorTab = document.querySelector('[data-tab="editor"]');
    if (editorTab) switchTab(editorTab);

    const positions = computeDagLayout(steps);
    const idMap = {};
    for (const s of steps) {
      const at = storedAt(diagram, s.id) || positions[s.id] || { x: 60, y: 60 };
      const node = addNode({
        toolId: s.id,
        stepId: s.id,
        toolName: s.name || s.id,
        toolPath: s.tool || '',
        toolDesc: s.description || '',
        toolColor: guessColor(s.tool || ''),
        node_type: s.node_type || 'tool',
        role: s.role || null,
        human_required: s.human_required === true || s.human_required === 'true',
        approval_policy: s.approval_policy || null,
        doc_template: s.doc_template || null,
        mcp_tool: s.mcp_tool || null,
        mcp_params: s.mcp_params || {},
        prompt: s.prompt || null,
        agent_tools: s.agent_tools || [],
        sub_steps: s.sub_steps || [],
        args: s.args,
        timeout: s.timeout,
        required: s.required,
        extra: extraKeys(s),
      }, at.x, at.y);
      node.subDiagram = (diagram.levels || {})[s.id] || null;
      idMap[s.id] = node.id;
    }
    for (const s of steps) {
      for (const dep of [].concat(s.depends_on || [])) {
        if (idMap[dep] && idMap[s.id]) link(idMap[dep], idMap[s.id]);
      }
    }
    applyRoutes(diagram.routes, idMap);

    if (groups.length) hideEmptyState();
    requestAnimationFrame(() => requestAnimationFrame(() => {
      renderEdges();
      requestAnimationFrame(() => setTimeout(fitView, 80));
    }));
  }

  async function loadWorkflow(id) {
    if (!id) return false;
    try {
      toast('Loading workflow...', 'info');
      // Fetch metadata (name) and parsed steps (composer format) in parallel
      const [metaResp, stepsResp] = await Promise.all([
        fetch('/api/studio/workflows/' + encodeURIComponent(id)),
        fetch('/api/studio/workflows/' + encodeURIComponent(id) + '/composer'),
      ]);
      if (!metaResp.ok) { toast('Workflow not found', 'error'); return false; }
      // Without the parsed document an empty canvas could be saved over the stored one.
      if (!stepsResp.ok) { toast('Workflow YAML could not be read', 'error'); return false; }
      const wf   = await metaResp.json();
      const doc  = await stepsResp.json();
      const count = (doc.steps || []).length;
      applyDocument(wf.name, doc);
      toast(count ? `Workflow "${wf.name}" loaded — ${count} steps` : `Workflow "${wf.name}" loaded (no steps)`,
        count ? 'success' : 'warning');
      return true;
    } catch (e) {
      toast('Failed to load workflow: ' + e.message, 'error');
      return false;
    }
  }

  async function useTemplate(id) {
    try {
      toast('Loading template...', 'info');
      const resp = await fetch('/api/studio/templates/' + encodeURIComponent(id));
      if (!resp.ok) { toast('Template not found', 'error'); return; }
      const data = await resp.json();
      const steps = data.steps || [];
      if (!steps.length) { toast('Template has no steps', 'warning'); return; }
      applyDocument(data.name, { steps, diagram: data.diagram });
      toast(`Template "${data.name}" loaded — ${steps.length} steps`, 'success');
    } catch (e) {
      toast('Failed to load template: ' + e.message, 'error');
    }
  }

  // ── Palette collapse ──
  let paletteCollapsed = false;

  function togglePalette() {
    paletteCollapsed = !paletteCollapsed;
    const studio = document.querySelector('.wf-studio');
    const btn = $('wf-palette-toggle');
    if (paletteCollapsed) {
      studio.classList.add('wf-studio--palette-collapsed');
      if (btn) btn.textContent = '»';
    } else {
      studio.classList.remove('wf-studio--palette-collapsed');
      if (btn) btn.textContent = '«';
    }
  }

  // ── Init ──
  function init() {
    mountDiagramUx();
    loadCatalog();
    // Auto-collapse palette on load
    togglePalette();
    // Keyboard shortcuts
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { closeModal(); connectState = null; }
    });
  }

  document.addEventListener('DOMContentLoaded', init);

  // ── More menu (toolbar overflow) ──
  function toggleMoreMenu(e) {
    if (e) e.stopPropagation();
    const menu = $('wf-more-menu');
    if (!menu) return;
    if (menu.hidden) {
      menu.hidden = false;
      setTimeout(() => document.addEventListener('click', function _close() {
        menu.hidden = true;
        document.removeEventListener('click', _close);
      }), 0);
    } else {
      menu.hidden = true;
    }
  }
  function closeMoreMenu() {
    const menu = $('wf-more-menu');
    if (menu) menu.hidden = true;
  }

  // ── Public API ──
  return {
    handleToolDragStart, handleDrop, filterTools,
    startConnect, endConnect,
    switchTab, save, exportYAML, importYAML, doImportYAML,
    validate, createNew, loadTemplate, loadWorkflow, useTemplate, deleteSavedWorkflow,
    openNodeConfig: openNodeConfig, closeModal, saveNodeConfig, deleteNode, onNodeTypeChange,
    zoomIn, zoomOut, fitView, togglePalette, toggleGroup,
    undo: () => step(_undo, _redo), redo: () => step(_redo, _undo),
    drillInto, drillBack, drillBackTo, hideContextMenu,
    toggleMoreMenu, closeMoreMenu,
    _exportToYAMLInternal: exportToYAML,
    documentName,
    rootStepCount: () => rootLevel().nodes.length,
  };
})();
