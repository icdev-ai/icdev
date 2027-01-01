/* [CUI // SP-CTI] Original icon set for Workflow Studio step types
 * (cnvopt-ux-05). Every glyph is drawn for this project; no vendor artwork.
 * No DOM: requirable under node.
 */
(function (root) {
  'use strict';

  /* 24x24 stroke paths. */
  const G = {
    tool: 'M14.5 6a4 4 0 00-5 5L3 17.5 6.5 21l6.5-6.5a4 4 0 005-5L15 12.5 11.5 9z',
    human: 'M8 8a4 4 0 108 0 4 4 0 10-8 0M4 21c0-5 4-7 8-7s8 2 8 7',
    approval: 'M6 10a6 6 0 1012 0 6 6 0 10-12 0M9 15l-2 6 5-3 5 3-2-6M9.5 10l2 2 3.5-4',
    mcp: 'M9 3v5M15 3v5M6 8h12v3a6 6 0 01-12 0zM12 17v4',
    agent: 'M6 8h12v10H6zM12 4v4M9 12h.1M15 12h.1M9 15h6M3 12v3M21 12v3',
    loop: 'M19 12a7 7 0 01-12 5M5 12a7 7 0 0112-5M17 3v4h-4M7 21v-4h4',
    branch: 'M12 3l9 9-9 9-9-9zM12 8v5M12 16h.1',
    form: 'M5 3h14v18H5zM8 8h8M8 12h8M8 16h4',
    generic: 'M5 5h14v14H5z',
  };

  /* First match wins, so specific rules sit above general ones. */
  const RULES = [
    ['human', /^human/],
    ['approval', /^approval/],
    ['mcp', /^mcp/],
    ['agent', /^agent/],
    ['loop', /^(loop|retry)/],
    ['branch', /^(decision|condition|branch|gate)/],
    ['form', /^form/],
    ['tool', /^tool/],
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
  root.WorkflowIcons = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
