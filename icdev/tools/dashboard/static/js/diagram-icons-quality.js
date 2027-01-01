/* [CUI // SP-CTI] Original icon set for Quality Design Canvas node types
 * (cnvopt-ux-05). Every glyph is drawn for this project; no vendor artwork.
 * No DOM: requirable under node.
 */
(function (root) {
  'use strict';

  /* 24x24 stroke paths. */
  const G = {
    scan: 'M4 10a6 6 0 1012 0 6 6 0 10-12 0M14.5 14.5L20 20M8 10l1.5 1.5L12.5 8.5',
    secret: 'M4 12a4 4 0 108 0 4 4 0 10-8 0M12 12h9M18 12v4M21 12v3',
    test: 'M9 3h6M10 3v6l-5 10a1.5 1.5 0 001.4 2h11.2a1.5 1.5 0 001.4-2L14 9V3M8 15h8',
    review: 'M4 5h16v11h-9l-5 4v-4H4zM8.5 10.5l2 2 4-4',
    gate: 'M4 21V5M20 21V5M4 9h16M4 14h16M8 9l3 5M13 9l3 5',
    repo: 'M5 5a2 2 0 104 0 2 2 0 10-4 0M5 19a2 2 0 104 0 2 2 0 10-4 0M15 8a2 2 0 104 0 2 2 0 10-4 0M7 7v10M17 10c0 4-6 3-10 6',
    pipeline: 'M3 9h5v6H3zM16 9h5v6h-5zM8 12h8M13 9l3 3-3 3',
    box: 'M4 8l8-4 8 4v8l-8 4-8-4zM4 8l8 4 8-4M12 12v8',
    pulse: 'M3 13h4l2.5-7 4 13 2.5-6h5',
    gauge: 'M3 17a9 9 0 0118 0M12 17l4.5-5M3 20h18',
    report: 'M6 3h9l4 4v14H6zM15 3v4h4M9 11h7M9 14h7M9 17h4',
    trend: 'M4 20V4M4 20h16M7 15l4-4 3 3 5-6',
    link: 'M9 15l6-6M8 11l-2 2a3.5 3.5 0 005 5l2-2M16 13l2-2a3.5 3.5 0 00-5-5l-2 2',
    badge: 'M6 10a6 6 0 1012 0 6 6 0 10-12 0M9 15l-2 6 5-3 5 3-2-6M9.5 10l2 2 3.5-4',
    generic: 'M5 5h14v14H5z',
  };

  /* First match wins, so specific rules sit above general ones. */
  const RULES = [
    ['secret', /^gate-secret/],
    ['test', /^(gate-(unit|bdd|e2e|fuzz)|src-testrunner)/],
    ['review', /^gate-review/],
    ['scan', /^(gate-(sast|dast|sca|iast|pentest|container)|src-scanner)/],
    ['gate', /^gate-/],
    ['repo', /^src-repo/],
    ['pipeline', /^src-pipeline/],
    ['box', /^src-registry/],
    ['pulse', /^src-(observability|health)/],
    ['gauge', /^con-uqs/],
    ['trend', /^con-trend/],
    ['report', /^(con-|src-compliance)/],
    ['link', /^xc-/],
    ['badge', /^tgt-/],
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
  root.QualityIcons = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
