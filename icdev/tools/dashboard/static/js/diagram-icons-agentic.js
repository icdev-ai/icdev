/* [CUI // SP-CTI] Icons for the Agentic AI Design Canvas (cnvopt-ux-04): one
 * original line glyph per node type, on a 24x24 grid, drawn for ICDEV. No
 * vendor artwork. Pure functions, so tests can run them under node. */
(function (root) {
  'use strict';

  const G = {
    llm: 'M4 5h16v11H9l-5 4zM8 9h8M8 12h5',
    'llm-local': 'M3 11l9-8 9 8M5 10v11h14V10M9 13h6v5H9z',
    'embedding-model': 'M4 4h.1M12 4h.1M20 4h.1M4 12h.1M4 20h.1M12 20h.1M20 20h.1M20 12h.1M7 17l9-9M10 8h6v6',
    'fine-tuned-adapter': 'M6 3v7M6 14v7M4 10h4v4H4zM12 3v12M12 19v2M10 15h4v4h-4zM18 3v3M18 10v11M16 6h4v4h-4z',
    classifier: 'M12 3v6M12 9L5 15M12 9l7 6M3 15h5v5H3zM16 15h5v5h-5z',
    reranker: 'M4 6h10M4 12h7M4 18h4M18 4v16M15 7l3-3 3 3M15 17l3 3 3-3',
    multimodal: 'M3 4h11v10H3zM6 11l3-3 5 5M17 8v8M20 10v4M10 18h.1M8 21h6',
    'vector-db': 'M5 6c0-4 14-4 14 0s-14 4-14 0v12c0 4 14 4 14 0V6M9 17l6-6M11 11h4v4',
    'doc-store': 'M3 6h6l2 3h10v11H3zM8 13h8M8 16h5',
    'short-term-mem': 'M12 4a8 8 0 108 8M12 8v4l3 2M17 3l4 4M21 3l-4 4',
    'long-term-mem': 'M3 4h18v5H3zM5 9v11h14V9M10 13h4',
    'episodic-buffer': 'M4 5h16v14H4zM8 5v14M16 5v14M4 9h4M4 15h4M16 9h4M16 15h4',
    'knowledge-graph': 'M6 4a2 2 0 100 4 2 2 0 000-4zM18 6a2 2 0 100 4 2 2 0 000-4zM10 16a2 2 0 100 4 2 2 0 000-4zM8 6.5l8 1.5M7 8l4 8M17 10l-4 7',
    'embedding-cache': 'M13 2L5 14h6l-1 8 9-13h-6z',
    'working-memory': 'M4 7h16v10H4zM8 7V4M12 7V4M16 7V4M8 20v-3M12 20v-3M16 20v-3',
    'semantic-cache': 'M12 3l9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5',
    'conversation-history': 'M3 4h12v9H8l-5 4zM18 9h3v11l-4-3h-7',
    'autonomous-agent': 'M5 8h14v11H5zM12 8V4M12 3h.1M9 12h.1M15 12h.1M9 16h6M2 12v3M22 12v3',
    'semi-auto-agent': 'M3 9h10v9H3zM6 12h.1M10 12h.1M8 9V6M18 7a2.5 2.5 0 100 5 2.5 2.5 0 000-5zM15 20c0-6 7-6 7 0',
    orchestrator: 'M12 9a3 3 0 100 6 3 3 0 000-6zM12 2v7M12 15v7M2 12h7M15 12h7M5 5l4.5 4.5M14.5 14.5L19 19',
    'sub-agent': 'M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4',
    'researcher-agent': 'M10 3a7 7 0 100 14 7 7 0 000-14zM15 15l6 6M7 10h6M10 7v6',
    'writer-agent': 'M4 20l1-5L16 4l4 4L9 19zM13 7l4 4',
    'analyst-agent': 'M4 3v17h17M8 16v-5M12 16V7M16 16v-8M20 16v-3',
    'reviewer-agent': 'M2 12c5-8 15-8 20 0-5 8-15 8-20 0zM12 9a3 3 0 100 6 3 3 0 000-6z',
    'mcp-server': 'M4 4h16v7H4zM4 13h16v7H4zM7 7.5h2M7 16.5h2M13 7.5h4M13 16.5h4',
    'mcp-gateway': 'M4 21V8l8-5 8 5v13M9 21v-7h6v7',
    'tool-chain': 'M10 14l4-4M8 11l-3 3a3.5 3.5 0 005 5l3-3M16 13l3-3a3.5 3.5 0 00-5-5l-3 3',
    'function-caller': 'M5 20L12 4l7 16M8.5 13h4',
    'output-validator': 'M4 4h16v16H4zM8 12l3 3 5-6',
    'external-api': 'M12 3a9 9 0 100 18 9 9 0 000-18zM3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18',
    'code-executor': 'M3 4h18v16H3zM7 9l3 3-3 3M13 16h4',
    'web-search': 'M11 4a7 7 0 100 14 7 7 0 000-14zM16 16l5 5M4 11h14M11 4c3 4 3 10 0 14M11 4c-3 4-3 10 0 14',
    'training-data': 'M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9',
    'inference-input': 'M3 12h11M10 7l5 5-5 5M19 4v16',
    'feedback-collector': 'M4 4h16v12h-8l-4 4v-4H4zM8 10h.1M12 10h.1M16 10h.1',
    'rlhf-pipeline': 'M20 12a8 8 0 11-3-6.2M18 2v5h-5M12 9a3 3 0 100 6 3 3 0 000-6z',
    'data-lake': 'M2 8c3-5 6-5 10 0s7 5 10 0M2 14c3-5 6-5 10 0s7 5 10 0M2 20c3-5 6-5 10 0s7 5 10 0',
    chunker: 'M6 5a2.5 2.5 0 100 5 2.5 2.5 0 000-5zM6 14a2.5 2.5 0 100 5 2.5 2.5 0 000-5zM8 9l12 8M8 15l12-8',
    'data-validator': 'M4 4h16v6H4zM4 14h8v6H4zM14 17l3 3 5-6',
    guardrail: 'M3 8h18M3 13h18M6 5v15M12 5v15M18 5v15',
    'pii-detector': 'M5 11h14v10H5zM8 11V7a4 4 0 018 0v4M12 14v4',
    'toxicity-filter': 'M3 4h18l-7 8v7l-4 2v-9zM17 15l5 5M22 15l-5 5',
    'confidence-threshold': 'M3 18a9 9 0 0118 0M12 18l5-7M3 21h18',
    'circuit-breaker': 'M2 15h6M16 15h6M8 15l8-7M8 15h.1M16 15h.1',
    'rate-limiter': 'M12 5a8 8 0 100 16 8 8 0 000-16zM12 9v4l3 2M9 2h6',
    'input-sanitizer': 'M3 4h18l-7 8v7l-4 2v-9z',
    'redaction-engine': 'M5 3h14v18H5zM8 8h8M8 12h8M8 16h8M8 11h8v2H8z',
    'pii-field-detector': 'M3 5h18v14H3zM6 9h5M6 14h12M16 7a3 3 0 100 6 3 3 0 000-6z',
    'trusted-monitor': 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM8.5 12l2.5 2.5 4.5-5',
    'hitl-gate': 'M12 4a4 4 0 100 8 4 4 0 000-8zM4 21c0-8 16-8 16 0',
    'audit-logger': 'M6 3h9l4 4v14H6zM15 3v4h4M9 11h7M9 14.5h7M9 18h4',
    'approval-workflow': 'M3 4h6v5H3zM15 15h6v5h-6zM9 6.5h9V12M15.5 9.5L18 12l2.5-2.5M4 17l3 3 4-5',
    'caio-override': 'M3 9l9-6 9 6zM5 10v8M10 10v8M14 10v8M19 10v8M3 21h18',
    'compliance-reporter': 'M6 3h9l4 4v14H6zM15 3v4h4M9 13l2.5 2.5L16 10',
    'alert-manager': 'M6 17V11a6 6 0 0112 0v6l2 2H4zM10 21h4M12 3v2',
    'prompt-registry': 'M4 4h16v16H4zM4 9h16M8 13l2 2-2 2M12 17h4',
    'gpu-cluster': 'M6 6h12v12H6zM10 10h4v4h-4zM9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4',
    'model-registry': 'M3 4h5v16H3zM10 4h5v16h-5zM17 5l4 1-2 14-4-1z',
    'token-budget': 'M12 3a9 9 0 100 18 9 9 0 000-18zM15 9c-1-2-6-2-6 1s6 2 6 4-5 3-6 1M12 6v12',
    'vector-index': 'M4 20V4M4 20h16M4 20l10-10M10 10h4v4M8 5h.1M19 8h.1M18 15h.1',
    'siem-forwarder': 'M12 11a2 2 0 100 4 2 2 0 000-4zM12 15v6M8 9a6 6 0 018 0M5 6a10 10 0 0114 0',
    'baseline-snapshot': 'M3 8h4l2-3h6l2 3h4v11H3zM12 10a3.5 3.5 0 100 7 3.5 3.5 0 000-7z',
    'drift-detector': 'M3 12h18M3 17l5-2 4-6 4-2 5-3',
    checkpoint: 'M4 4h13l3 3v13H4zM8 4v5h8V4M8 20v-6h8v6',
    fork: 'M12 21v-8M12 13L6 7V3M12 13l6-6V3',
    join: 'M12 3v8M12 11l-6 6v4M12 11l6 6v4',
    'parallel-group': 'M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M9 8v8M15 8v8',
    'trace-collector': 'M3 5h10M7 10h11M10 15h8M13 20h8M3 3v4M7 8v4M10 13v4M13 18v4',
    'span-recorder': 'M3 8h18v8H3zM7 8v4M11 8v3M15 8v4M19 8v3',
    'metrics-emitter': 'M3 4h18v13H3zM6 12l3-4 3 5 2.5-3.5L18 12M8 21h8M12 17v4',
    'a2a-bridge': 'M3 8h15l-3-3M21 16H6l3 3',
    'sandbox-exec': 'M3 7h18v13H3zM3 7l3-4h12l3 4M10 11l5 3-5 3z',
  };

  const FALLBACK = 'M12 3l9 9-9 9-9-9z';

  function hasGlyph(type) {
    return Object.prototype.hasOwnProperty.call(G, type);
  }

  /* Only #rgb / #rrggbb ever reaches the markup. */
  function safeColor(value) {
    return /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.test(value || '') ? value : '#6366f1';
  }

  function svg(type, color) {
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 30 30" width="40" height="40">' +
      '<rect width="30" height="30" rx="7" fill="' + safeColor(color) + '"/>' +
      '<path transform="translate(3 3)" d="' + (hasGlyph(type) ? G[type] : FALLBACK) + '" fill="none" ' +
      'stroke="#fff" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  }

  function dataUri(type, color) {
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg(type, color));
  }

  const api = { GLYPHS: G, hasGlyph: hasGlyph, svg: svg, dataUri: dataUri };
  root.DiagramIconsAgentic = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
