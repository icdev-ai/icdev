/* [CUI // SP-CTI] Original icon set for AI/ML Design Canvas node types
 * (cnvopt-ux-05). Every glyph is drawn for this project; no vendor artwork.
 * No DOM: requirable under node.
 */
(function (root) {
  'use strict';

  /* 24x24 stroke paths. */
  const G = {
    llm: 'M4 5h16v11H9l-5 4zM8 9h8M8 12h5',
    vision: 'M3 12c3-5 6-7 9-7s6 2 9 7c-3 5-6 7-9 7s-6-2-9-7zM9 12a3 3 0 106 0 3 3 0 10-6 0',
    vector: 'M5 19L19 5M19 5h-6M19 5v6M5 19V9M5 19h10',
    sort: 'M5 6h14M5 12h10M5 18h6',
    code: 'M8 7l-5 5 5 5M16 7l5 5-5 5M13.5 5l-3 14',
    scales: 'M12 4v16M8 20h8M5 7h14M5 7l-2.5 6h5zM19 7l-2.5 6h5z',
    tune: 'M6 4v16M12 4v16M18 4v16M4 14h4M10 8h4M16 16h4',
    retrieve: 'M4 4h9l3 3v4M4 4v16h6M10 16a4 4 0 108 0 4 4 0 10-8 0M17 19l4 3',
    store: 'M5 7a7 3 0 1014 0 7 3 0 10-14 0M5 7v10c0 1.7 3 3 7 3s7-1.3 7-3V7M5 12c0 1.7 3 3 7 3s7-1.3 7-3',
    docs: 'M8 3h11v14H8zM5 7v14h11M11 8h5M11 12h5',
    shield: 'M12 3l8 3v5c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V6zM8.5 12l2.5 2.5 4.5-5',
    filter: 'M3 5h18l-7 8v6l-4 2v-8z',
    bench: 'M4 20V4M4 20h16M8 16v-4M12 16V8M16 16v-6',
    target: 'M4 12a8 8 0 1016 0 8 8 0 10-16 0M9 12a3 3 0 106 0 3 3 0 10-6 0M12 2v4M12 18v4M2 12h4M18 12h4',
    split: 'M3 12h6l5-6h7M9 12l5 6h7M18 3l3 3-3 3M18 15l3 3-3 3',
    server: 'M4 4h16v6H4zM4 14h16v6H4zM8 7h.1M8 17h.1',
    cloud: 'M7 18a4 4 0 010-8 5 5 0 019.6-1.5A4.5 4.5 0 1117 18z',
    card: 'M4 5h16v14H4zM8 10h8M8 14h5',
    list: 'M9 6h11M9 12h11M9 18h11M4 6h.1M4 12h.1M4 18h.1',
    zone: 'M4 4h4M11 4h2M16 4h4v4M20 11v2M20 16v4h-4M13 20h-2M8 20H4v-4M4 13v-2M4 8V4',
    generic: 'M5 5h14v14H5z',
  };

  /* First match wins, so specific rules sit above general ones. */
  const RULES = [
    ['zone', /^bnd-/],
    ['vision', /^model-vlm/],
    ['vector', /^model-embedding/],
    ['sort', /^model-reranker/],
    ['code', /^model-code/],
    ['scales', /^model-(judge|classifier)/],
    ['llm', /^(model-|adapt-(prompt|fewshot))/],
    ['retrieve', /^adapt-(rag|hybrid)/],
    ['tune', /^adapt-/],
    ['store', /^data-(vector|opensearch|pinecone|weaviate|chroma|azure)/],
    ['docs', /^data-/],
    ['filter', /^safety-(content|pii)/],
    ['shield', /^safety-/],
    ['target', /^eval-(red|agentic)/],
    ['split', /^eval-ab/],
    ['bench', /^eval-/],
    ['server', /^deploy-(ollama|vllm|tgi|triton|kserve)/],
    ['cloud', /^deploy-/],
    ['list', /^gov-ai-bom/],
    ['card', /^gov-(model|system)/],
    ['scales', /^gov-/],
  ];

  function glyphName(type) {
    const rule = RULES.find((r) => r[1].test(String(type || '')));
    return rule ? rule[0] : 'generic';
  }

  function svg(type, color) {
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="48" height="48">' +
      '<rect width="32" height="32" rx="7" fill="' + (/^#[0-9a-f]{3,8}$/i.test(color) ? color : '#2563a8') + '"/>' +
      '<path transform="translate(4 4)" d="' + G[glyphName(type)] + '" fill="none" stroke="#fff" ' +
      'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  }

  function dataUri(type, color) {
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg(type, color));
  }

  const api = { glyphName: glyphName, svg: svg, dataUri: dataUri, GLYPHS: G };
  root.AimlIcons = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
