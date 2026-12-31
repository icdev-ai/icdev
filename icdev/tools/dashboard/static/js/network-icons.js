/* [CUI // SP-CTI] Network canvas icon helpers (ndx). Pure functions: no DOM, no
 * JointJS, so tests can run them under node. Loaded before network-canvas.js. */
(function (root) {
  'use strict';

  const STENCIL_PREFIX = 'stencil:';

  /* A palette drag carries either a device type name or, for an imported vendor
   * stencil, a JSON payload. Returns {type, label} or null. */
  function parseDrop(raw) {
    if (!raw) return null;
    if (raw.charAt(0) !== '{') return { type: raw, label: '' };
    try {
      const p = JSON.parse(raw);
      return p && p.type ? { type: String(p.type), label: String(p.label || '') } : null;
    } catch (e) {
      return null;
    }
  }

  function stencilShapeId(type) {
    return String(type || '').startsWith(STENCIL_PREFIX) ? type.slice(STENCIL_PREFIX.length) : '';
  }

  /* ── Original icon set (ndx-icon-01/02) ───────────────────────────────────
   * Line glyphs on a 24x24 grid, drawn for ICDEV; no vendor artwork. A tile
   * colour says whose it is (CSP) or what family it belongs to. */
  const G = {
    router: 'M12 3a9 9 0 100 18 9 9 0 000-18zM7 9h8l-2.5-2.5M17 15H9l2.5 2.5M15 9l-2.5 2.5M9 15l2.5-2.5',
    switch: 'M3 7h18v10H3zM6 10.5h9l-2-2M18 13.5H9l2 2',
    l3switch: 'M3 9h18v10H3zM6 14h12M12 2l3 3-3 3-3-3zM12 8v3',
    firewall: 'M3 5h18v14H3zM3 9.7h18M3 14.3h18M9 5v4.7M15 9.7v4.6M9 14.3V19',
    lb: 'M12 3v6M12 9L5 16M12 9l7 7M12 9v7M3 16h4v4H3zM10 16h4v4h-4zM17 16h4v4h-4z',
    wifi: 'M3 9a13 13 0 0118 0M6 12.5a9 9 0 0112 0M9 16a4.5 4.5 0 016 0M12 19.5v.1',
    server: 'M5 3h14v6H5zM5 9h14v6H5zM5 15h14v6H5zM8 6h.1M8 12h.1M8 18h.1',
    database: 'M5 6c0-4 14-4 14 0s-14 4-14 0v12c0 4 14 4 14 0V6M5 12c0 4 14 4 14 0',
    compute: 'M7 7h10v10H7zM10 10h4v4h-4zM9 3v4M15 3v4M9 17v4M15 17v4M3 9h4M3 15h4M17 9h4M17 15h4',
    cloud: 'M7 18a4 4 0 01-.5-8A6 6 0 0118 9.5 4.3 4.3 0 0117 18z',
    vpc: 'M3 4h18v16H3zM8 16a2.8 2.8 0 01-.3-5.6 4 4 0 017.7-.3A3 3 0 0115.500 16z',
    subnet: 'M4 4h16v16H4zM4 12h16M12 12v8',
    hub: 'M12 9a3 3 0 100 6 3 3 0 000-6zM12 3v6M12 15v6M3 12h6M15 12h6M5.5 5.5l4.400 4.400M14 14l4.500 4.500',
    gateway: 'M4 21V8l8-5 8 5v13M9 21v-7h6v7',
    vpn: 'M6 11h12v9H6zM8.500 11V8a3.500 3.500 0 017 0v3M12 14.500v2',
    link: 'M2 12h5M17 12h5M7 8h10v8H7zM10 12h4',
    globe: 'M12 3a9 9 0 100 18 9 9 0 000-18zM3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18',
    dns: 'M4 4h16v7H4zM4 13h16v7H4zM7 7.500h6M7 16.500h10',
    edge: 'M12 10a2 2 0 100 4 2 2 0 000-4zM7.500 7.500a6.400 6.400 0 000 9M16.500 7.500a6.400 6.400 0 010 9M4.500 4.500a10.600 10.600 0 000 15M19.500 4.500a10.600 10.600 0 010 15',
    nat: 'M4 9h13l-3-3M20 15H7l3 3',
    peering: 'M8 7a5 5 0 100 10 5 5 0 000-10zM16 7a5 5 0 100 10 5 5 0 000-10z',
    table: 'M4 4h16v16H4zM4 9h16M4 14.500h16M10 9v11',
    shield: 'M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6zM8.500 12l2.500 2.500 4.500-5',
    key: 'M8 9a4 4 0 100 8 4 4 0 000-8zM11 11l9-7M17 6l3 3M14.500 8l2.500 2.500',
    lock: 'M5 11h14v10H5zM8 11V7a4 4 0 018 0v4M12 14v4',
    identity: 'M12 4a4 4 0 100 8 4 4 0 000-8zM4 21c0-8 16-8 16 0',
    monitor: 'M3 4h18v13H3zM6 12l3-4 3 5 2.500-3.500L18 12M8 21h8M12 17v4',
    log: 'M6 3h9l4 4v14H6zM15 3v4h4M9 11h7M9 14.500h7M9 18h4',
    scan: 'M11 4a7 7 0 100 14 7 7 0 000-14zM16 16l5 5M8 11h6',
    gear: 'M12 9a3 3 0 100 6 3 3 0 000-6zM12 2v4M12 18v4M2 12h4M18 12h4M5 5l2.800 2.800M16.200 16.200L19 19M19 5l-2.800 2.800M7.800 16.200L5 19',
    desktop: 'M3 4h18v12H3zM9 20h6M12 16v4',
    phone: 'M7 3h10v18H7zM11 18h2',
    camera: 'M3 7h13v11H3zM16 11l5-3v9l-5-3',
    sensor: 'M9 9h6v6H9zM12 3v6M12 15v6M3 12h6M15 12h6M3 3l3 3M21 21l-3-3',
    optic: 'M12 8a4 4 0 100 8 4 4 0 000-8zM2 12h6M16 12h6M14.800 9.200L19 5M14.800 14.800L19 19',
    module: 'M3 8h15v8H3zM18 10h3v4h-3zM6 11v2M9 11v2M12 11v2',
    cable: 'M4 6h5v5H4zM15 13h5v5h-5zM9 8.500h3v7h3',
    panel: 'M3 7h18v10H3zM6 10h2v4H6zM11 10h2v4h-2zM16 10h2v4h-2z',
    rack: 'M5 3h14v18H5zM7.500 7h9M7.500 11h9M7.500 15h9',
    queue: 'M3 8h5v8H3zM9.500 8h5v8h-5zM16 8h5v8h-5z',
    note: 'M5 4h14v12l-4 4H5zM15 20v-4h4M8 9h8M8 13h5',
    transfer: 'M4 4h7v16H4zM13 4h7v16h-7zM7 12h10l-3-3M17 12l-3 3',
    building: 'M4 21V3h11v18M15 9h5v12M2 21h20M7 7h2M11 7h1M7 11h2M11 11h1M7 15h2M11 15h1',
    generic: 'M4 4h16v16H4z',
  };

  /* First match wins, so specific rules sit above general ones. */
  const RULES = [
    ['lb', /^(load-balancer|cisco-lb|aws-(alb|nlb|gwlb)|gcp-(lb|gfe)|oci-lb|ibm-lb|az-(appgw|front|crosslb))$/],
    ['transfer', /^dod-(cds|jwics-mail-relay)$/],
    ['dns', /(-dns|r53)(-|$)/],
    ['vpn', /vpn|ipsec|gre-tunnel/],
    ['shield', /waf|shield|armor|guardduty|securityhub|defender|ddos|cloudguard|scc$|assured|bcap|^ibm-cis$/],
    ['firewall', /firewall|nfw|az-fw|nsg|vdss|security-zone/],
    ['lock', /encryptor|^kg-|^fips-|macsec|tls-term|qkd/],
    ['key', /kms|hsm|hpcs|keyprotect|keyvault|vault|privateca|license/],
    ['identity', /(^|-)(ad|idc|entra|identity|appid)($|-)/],
    ['scan', /inspector|vss$|reach|pathanalyzer|netwatcher|nic$|siem|sentinel|blast|validator|network-tap/],
    ['log', /flowlogs|cloudtrail|-ct$|audit|policy|config$/],
    ['monitor', /monitor|netmgr|simulator|twin-network|ssm|tccm|vdms/],
    ['edge', /cloudfront|cdn|az-front|-ga$|pop$|sase/],
    ['nat', /nat$/],
    ['peering', /peer|internet-exchange|^ix|cross-connect|megaport|equinix|er-global|ncc-spoke/],
    ['link', /(^|-)(dx|er|ic|fc|dl)($|-)|expressroute|direct-connect|ergw|mpls-lsp|dx-gw|ic-partner|dedicated-link|onramp|jwics-backbone/],
    ['table', /tgw-rt|route-server|vrf|vlan/],
    ['hub', /tgw|(^|-)tg$|vwan|cloudwan|drg|ncc|route-reflector|sdwan/],
    ['router', /router|^mpls-p|^juniper-|megaport-mcr/],
    ['l3switch', /switch-l3/],
    ['switch', /switch|wlc/],
    ['wifi', /wap$|access-point/],
    ['gateway', /gw|gateway|-cpe$|-lng$|bastion|psc|privatelink|demarc/],
    ['subnet', /subnet|scif-lan/],
    ['vpc', /vpc|vnet|vcn/],
    ['database', /image-store|profile|database|-sql/],
    ['module', /sfp|media-(ge|\d+ge|converter)/],
    ['cable', /media-fiber|^odf|cable/],
    ['optic', /optical|olt|sonet|roadm|oadm|edfa|transponder/],
    ['panel', /patch-panel/],
    ['rack', /cabinet|cage|meet-me|outpost|stack|dedicated|gdc|satellite/],
    ['building', /localzone|cloud-region|-fd$|mec|fog/],
    ['desktop', /endpoint-pc|client|kiosk|workspace|appstream|vdi-web/],
    ['phone', /phone/],
    ['camera', /camera/],
    ['sensor', /iot|edge-gateway/],
    ['queue', /connection-broker/],
    ['compute', /gpu|cluster|hostpool|session-host|vdi|citrix|horizon/],
    ['server', /server|^srv/],
    ['note', /annotation/],
    ['cloud', /cloud|internet/],
  ];

  const PROVIDER_COLORS = [
    [/^aws-/, '#e8871a'], [/^(az|avd)-/, '#0f78d4'], [/^gcp-/, '#1e9e6a'], [/^oci-/, '#c74634'],
    [/^ibm-/, '#4b5ad9'], [/^dod-/, '#4d6b33'],
  ];
  const FAMILY_COLORS = {
    firewall: '#d64550', shield: '#d64550', lock: '#b7791f', key: '#b7791f',
    switch: '#2b8a57', l3switch: '#2b8a57', server: '#0f8b8d', compute: '#0f8b8d', database: '#0f8b8d',
    wifi: '#7c4dbe', optic: '#7c4dbe', cable: '#7c4dbe', module: '#6b7a2f',
    lb: '#c0701a', panel: '#5f6b7a', rack: '#5f6b7a', note: '#8a8f98',
  };

  /* Drawing shapes, text labels, connectors and site groups are not devices. */
  function isDevice(type) {
    return !!type && !/^(draw-|text-|conn-|callout-|stencil:)/.test(type) && type !== 'group-site';
  }

  function glyphName(type) {
    const rule = RULES.find((r) => r[1].test(type));
    return rule ? rule[0] : 'generic';
  }

  function color(type) {
    const p = PROVIDER_COLORS.find((c) => c[0].test(type));
    return p ? p[1] : (FAMILY_COLORS[glyphName(type)] || '#2563a8');
  }

  function svg(type) {
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="48" height="48">' +
      '<rect width="32" height="32" rx="7" fill="' + color(type) + '"/>' +
      '<path transform="translate(4 4)" d="' + G[glyphName(type)] + '" fill="none" stroke="#fff" ' +
      'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  }

  function dataUri(type) {
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg(type));
  }

  /* Swap the lettered badge of every device palette tile under `scope` for its icon. */
  function decoratePalette(scope) {
    if (!scope) return;
    scope.querySelectorAll('.palette-item[data-type]').forEach((item) => {
      const type = item.getAttribute('data-type');
      const slot = item.querySelector('.pi-icon');
      if (!slot || !isDevice(type)) return;
      const img = document.createElement('img');
      img.src = dataUri(type);
      img.alt = '';
      img.draggable = false;
      slot.className = 'pi-icon pi-svg';
      slot.replaceChildren(img);
    });
  }

  /* ── Pure list and geometry helpers (ndx-icon-03, ndx-edit-02/03) ─────── */
  function toggleFavorite(list, type) {
    return list.includes(type) ? list.filter((t) => t !== type) : list.concat(type);
  }

  function pushRecent(list, type, max) {
    return [type].concat(list.filter((t) => t !== type)).slice(0, max || 8);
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

  /* ── Layout (ndx-layout-01) ──────────────────────────────────────────── */
  const PAD = { top: 56, side: 24, gap: 40 };

  /**
   * Arrange items level by level: each container's contents first, so the
   * container can be sized to fit them before its own siblings are placed.
   * items: [{id, parent, width, height}]; returns {id: {x, y, width, height}}.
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
      const links = edges.map((e) => [holder(e.source), holder(e.target)])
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
      const top = linked.size ? bottom + PAD.gap : 0;
      let x = 0;
      let y = top;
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
        size.set(parent, {
          width: Math.max(160, right + PAD.side * 2),
          height: bottom + PAD.top + PAD.side,
        });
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

  const api = {
    parseDrop: parseDrop, stencilShapeId: stencilShapeId, isDevice: isDevice,
    glyphName: glyphName, color: color, svg: svg, dataUri: dataUri,
    decoratePalette: decoratePalette, toggleFavorite: toggleFavorite,
    pushRecent: pushRecent, arrange: arrange, guides: guides, layoutPlan: layoutPlan,
  };
  root.NetIcons = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
