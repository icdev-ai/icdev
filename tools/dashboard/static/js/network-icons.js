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

  const api = { parseDrop: parseDrop, stencilShapeId: stencilShapeId };
  root.NetIcons = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
