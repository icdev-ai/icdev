// CUI // SP-CTI — Pipeline Design Canvas: graph serialization and save control.
// No DOM or JointJS dependency, so it is unit-testable under node.
(function (root) {
  'use strict';

  // Fields the canvas edits directly. Everything else on a stored node/edge is
  // carried through untouched, so opening and saving a pipeline loses nothing.
  const NODE_KEYS = ['id', 'label', 'type', 'x', 'y', 'config'];
  const EDGE_KEYS = ['id', 'source', 'target', 'label'];

  function rest(obj, known) {
    const out = {};
    Object.keys(obj || {}).forEach(k => { if (!known.includes(k)) out[k] = obj[k]; });
    return out;
  }

  // Cell attributes to set when materialising a stored node / edge.
  function nodeProps(n) { return { configData: n.config || {}, extraData: rest(n, NODE_KEYS) }; }
  function edgeProps(e) { return { extraData: rest(e, EDGE_KEYS) }; }

  // JointJS cells (graph.toJSON().cells) -> stored {nodes, edges}.
  function serialize(cells) {
    const nodes = cells.filter(c => c.type !== 'standard.Link').map(c => ({
      ...(c.extraData || {}),
      id: c.id, label: c.attrs?.label?.text || '', type: c.nodeType || '',
      x: c.position?.x || 0, y: c.position?.y || 0, config: c.configData || {},
    }));
    // A connector still being dragged out has no target yet: it is not an edge.
    const edges = cells.filter(c => c.type === 'standard.Link' && c.source?.id && c.target?.id).map(c => ({
      ...(c.extraData || {}),
      id: c.id, source: c.source?.id || '', target: c.target?.id || '',
      label: c.labels?.[0]?.attrs?.text?.text || '',
    }));
    return { nodes, edges };
  }

  // snapshot() -> string describing what would be saved; send(body) -> Promise.
  // Saves only when the snapshot differs from the last successful one, and never
  // runs two requests at once (a second POST would create a duplicate pipeline).
  function createSaver({ snapshot, send }) {
    let saved = null;
    let inFlight = null;

    function save(force) {
      if (inFlight) return inFlight.catch(() => {}).then(() => save());
      const body = snapshot();
      if (!force && body === saved) return Promise.resolve(null);
      inFlight = send(body).then(
        data => { saved = body; inFlight = null; return data; },
        err => { inFlight = null; throw err; });
      return inFlight;
    }

    return {
      save,
      baseline() { saved = snapshot(); },
      isDirty() { return snapshot() !== saved; },
    };
  }

  const api = { nodeProps, edgeProps, serialize, createSaver };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.PdcGraph = api;
})(typeof window !== 'undefined' ? window : globalThis);
