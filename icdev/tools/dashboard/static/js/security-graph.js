// CUI // SP-CTI — Security Design Canvas: lossless graph serialization.
// No DOM or JointJS dependency, so it is unit-testable under node.
(function (root) {
  'use strict';

  // Fields the canvas edits directly. Everything else stored on the graph, a
  // node or a flow is carried through untouched.
  const NODE_KEYS = ['untyped', 'id', 'type', 'label', 'x', 'y', 'width', 'height', 'config'];
  const EDGE_KEYS = ['source', 'target', 'label'];
  const GRAPH_KEYS = ['nodes', 'edges', 'boundaries'];

  function rest(obj, known) {
    const out = {};
    Object.keys(obj || {}).forEach(k => { if (!known.includes(k)) out[k] = obj[k]; });
    return out;
  }

  const nodeExtra = n => rest(n, NODE_KEYS);
  const edgeExtra = e => rest(e, EDGE_KEYS);
  const graphExtra = g => rest(g, GRAPH_KEYS);

  // elements: {id,type,untyped,label,x,y,width,height,config,extraData}
  // `untyped` marks a boundary stored without a type (the shipped templates).
  // links:    {source,target,label,extraData}
  function serialize(extra, elements, links) {
    const nodes = [], boundaries = [];
    elements.forEach(el => {
      const obj = {...(el.extraData || {}), id: el.id, type: el.type, label: el.label,
        x: el.x, y: el.y, config: el.config || {}};
      if ((el.type || '').startsWith('boundary-')) {
        if (el.untyped) delete obj.type;
        boundaries.push({...obj, width: el.width, height: el.height});
      } else {
        nodes.push(obj);
      }
    });
    const edges = links.map(l => ({protocol: '', encrypted: 0, authenticated: 0,
      ...(l.extraData || {}), source: l.source, target: l.target, label: l.label}));
    return {...(extra || {}), nodes, edges, boundaries};
  }

  const api = { nodeExtra, edgeExtra, graphExtra, serialize };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.SecurityGraph = api;
})(typeof window !== 'undefined' ? window : globalThis);
