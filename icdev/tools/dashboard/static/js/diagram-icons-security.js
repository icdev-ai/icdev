/* [CUI // SP-CTI] Security canvas icon set (cnvopt-ux-02). Pure functions: no
 * DOM, no JointJS, so tests can run them under node. Loaded before
 * security-canvas.js. Line glyphs on a 24x24 grid drawn for ICDEV; no vendor
 * artwork. The tile colour says which family a node belongs to. */
(function (root) {
  'use strict';

  const G = {
    server: 'M4 4h16v7H4zM4 13h16v7H4zM7 7.5h2M7 16.5h2M13 7.5h4M13 16.5h4',
    database: 'M4 6a8 3 0 1 0 16 0a8 3 0 1 0-16 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',
    api: 'M8 5L3 12l5 7M16 5l5 7-5 7M13.5 5l-3 14',
    webapp: 'M3 4h18v16H3zM3 9h18M6 6.5h.1M9 6.5h.1M7 13h10M7 16h6',
    user: 'M8.5 8a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0-7 0M5 20c0-4.5 3-6.5 7-6.5s7 2 7 6.5',
    desktop: 'M4 5h16v11H4zM2 19h20',
    container: 'M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9',
    func: 'M7 4h3l8 16h2M11.5 10L6 20',
    queue: 'M3 9h4v6H3zM10 9h4v6h-4zM17 9h4v6h-4zM7 12h3M14 12h3',
    storage: 'M4 6h16l-2 14H6zM3 6h18M8 11h8',
    iot: 'M8 8h8v8H8zM10 8V4M14 8V4M10 20v-4M14 20v-4M4 10h4M4 14h4M16 10h4M16 14h4',
    network: 'M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4',
    registry: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 16.5h7M16.5 13v7',
    firewall: 'M3 4h18v16H3zM3 9.3h18M3 14.6h18M12 4v5.300M7.500 9.300v5.300M16.500 9.300v5.300M12 14.600V20',
    idp: 'M3 5h18v14H3zM6.500 10a2 2 0 1 0 4 0a2 2 0 1 0-4 0M6 16c0-3 5-3 5 0M14 10h4M14 14h4',
    mfa: 'M6 3h9v18H6zM9.500 18h2M17 8l2 2 3.500-4',
    lock: 'M5 10h14v11H5zM8 10V7.500a4 4 0 0 1 8 0V10M12 14v3',
    key: 'M3.500 15a4.500 4.500 0 1 0 9 0a4.500 4.500 0 1 0-9 0M11 11.500L20 3M16 7l3 3M13.500 9.500l2 2',
    siem: 'M3 4h18v13H3zM5 12h3l2-5 3 8 2-4h4M9 21h6M12 17v4',
    ids: 'M2 12c4-8 16-8 20 0-4 8-16 8-20 0zM9 12a3 3 0 1 0 6 0a3 3 0 1 0-6 0',
    scanner: 'M4 11a7 7 0 1 0 14 0a7 7 0 1 0-14 0M16 16l5 5M11 4v7l5 3',
    pam: 'M4 19h16M4 19L3 7l5.500 4L12 5l3.500 6L21 7l-1 12',
    dlp: 'M6 3h9l4 4v14H6zM15 3v4h4M9 11l6 6M15 11l-6 6',
    edr: 'M4 5h16v11H4zM2 19h20M12 7l4 1.500c0 3-1.500 5-4 6-2.500-1-4-3-4-6z',
    cspm: 'M7 17a4 4 0 0 1-.5-8A6 6 0 0 1 18 8.500 4.300 4.300 0 0 1 17 17zM9 12.500l2.200 2.200L15.500 10',
    shield: 'M12 3l8 3v5.500c0 5-3.500 8.300-8 9.500-4.500-1.200-8-4.500-8-9.500V6zM8.500 12l2.500 2.500 4.500-5',
    gear: 'M9 12a3 3 0 1 0 6 0a3 3 0 1 0-6 0M12 2.500v3.500M12 18v3.500M2.500 12H6M18 12h3.500M5.300 5.300l2.500 2.500M16.200 16.200l2.500 2.500M18.700 5.300l-2.500 2.500M7.800 16.200l-2.500 2.500',
    spoofing: 'M3 6c6 2 12 2 18 0 0 8-3 13-9 13S3 14 3 6zM7 11h3M14 11h3',
    tampering: 'M4 20l1-5L16 4l4 4L9 19zM13.500 6.500l4 4M13 20h8',
    repudiation: 'M6 3h9l4 4v14H6zM15 3v4h4M9.500 13a3 3 0 1 0 6 0a3 3 0 1 0-6 0M10.400 15.100l4.200-4.200',
    disclosure: 'M2 11c4-7 16-7 20 0-4 7-16 7-20 0zM12 8.500v5M12 16v.1M8 20h8',
    dos: 'M13 2L5 14h6l-1 8 9-13h-6z',
    elevation: 'M5 13l7-7 7 7M5 20l7-7 7 7M5 3h14',
    lateral: 'M3 8h15l-4-4M21 16H6l4 4',
    exfil: 'M13 4H4v16h9M9 12h12M17 8l4 4-4 4',
    malware: 'M8 9a4 4 0 0 1 8 0v6a4 4 0 0 1-8 0zM12 9v10M3 8l5 3M21 8l-5 3M3 14h5M16 14h5M4 21l5-4M20 21l-5-4',
    phishing: 'M15 3v11a5 5 0 0 1-10 0v-2l3 3M13 3h4',
    insider: 'M8.500 7a3.500 3.500 0 1 0 7 0a3.500 3.500 0 1 0-7 0M5 20c0-4.500 3-7 7-7s7 2.500 7 7M12 14v3M12 19.500v.1',
    warning: 'M12 3l10 18H2zM12 9v6M12 18v.1',
    globe: 'M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M3 12h18M12 3c4.500 5 4.500 13 0 18M12 3c-4.500 5-4.500 13 0 18',
    cloud: 'M7 18a4 4 0 0 1-.5-8A6 6 0 0 1 18 9.500 4.300 4.300 0 0 1 17 18z',
    dmz: 'M3 4v16M8 4v16M16 4v16M21 4v16M10 12h4',
    enclave: 'M3 3h5M16 3h5v5M21 16v5h-5M8 21H3v-5M3 8V3M8 11h8v7H8zM10 11V9a2 2 0 0 1 4 0v2',
    building: 'M4 21V4h10v17M14 10h6v11M2 21h20M7 8h1M10 8h1M7 12h1M10 12h1M7 16h1M10 16h1M17 14h.1M17 17h.1',
    tag: 'M3 3h8l10 10-8 8L3 11zM7.500 7.500v.1',
    zone: 'M4 4h4M10 4h4M16 4h4v4M20 10v4M20 16v4h-4M14 20h-4M8 20H4v-4M4 14v-4M4 8V4',
    generic: 'M5 5h14v14H5z',
  };

  /* First match wins; anything else falls back to its family's glyph. */
  const RULES = [
    ['database', /^asset-(database|profile-store)/],
    ['storage', /^asset-storage/],
    ['api', /^asset-api/],
    ['webapp', /^asset-(webapp|app)/],
    ['user', /^asset-user/],
    ['desktop', /^asset-(client|thin-client|endpoint|vdi)/],
    ['container', /^asset-container/],
    ['func', /^asset-(lambda|function)/],
    ['queue', /^asset-queue/],
    ['iot', /^asset-iot/],
    ['network', /^asset-network|^ctrl-(mesh|network|gateway|vdi-gateway)/],
    ['registry', /^asset-registry/],
    ['cloud', /^asset-cloud/],
    ['firewall', /^ctrl-(firewall|waf|ratelimit|ddos)/],
    ['idp', /^ctrl-(idp|iam|identity)/],
    ['mfa', /^ctrl-mfa/],
    ['lock', /^ctrl-encrypt/],
    ['key', /^ctrl-kms/],
    ['siem', /^ctrl-(siem|monitor|audit)/],
    ['ids', /^ctrl-ids/],
    ['scanner', /^ctrl-scanner/],
    ['pam', /^ctrl-pam/],
    ['dlp', /^ctrl-dlp/],
    ['edr', /^ctrl-edr/],
    ['cspm', /^ctrl-cspm/],
    ['gear', /^ctrl-(config|patch|image-hardening|admission|session-policy)/],
    ['spoofing', /^threat-(spoofing|session-hijack)/],
    ['tampering', /^threat-(tampering|profile-tampering)/],
    ['repudiation', /^threat-repudiation/],
    ['disclosure', /^threat-(info-disclosure|data)/],
    ['dos', /^threat-dos/],
    ['elevation', /^threat-(elevation|exploit|gpu-escape)/],
    ['lateral', /^threat-lateral/],
    ['exfil', /^threat-(exfil|clipboard-exfil)/],
    ['malware', /^threat-malware/],
    ['phishing', /^threat-(phishing|social)/],
    ['insider', /^threat-(insider|internal|actor|external)/],
    ['globe', /^boundary-internet/],
    ['cloud', /^boundary-cloud/],
    ['dmz', /^boundary-dmz/],
    ['enclave', /^boundary-(enclave|vdi-session)/],
    ['building', /^boundary-onprem/],
    ['tag', /^boundary-(classify|classification|data)/],
    ['shield', /^boundary-(authorization|auth|bcap)/],
    ['shield', /^ctrl-/],
    ['warning', /^threat-/],
    ['zone', /^boundary-/],
    ['server', /^asset-/],
  ];

  const COLORS = [
    [/^threat-lateral/, '#b9770e'], [/^threat-/, '#c0392b'], [/^ctrl-/, '#1e8449'],
    [/^asset-user/, '#7d3c98'], [/^asset-/, '#2471a3'], [/^boundary-cloud/, '#2471a3'],
    [/^boundary-onprem/, '#7d3c98'], [/^boundary-(classif|data)/, '#9a7d0a'], [/^boundary-/, '#c0304a'],
  ];

  function glyphName(type) {
    const rule = RULES.find((r) => r[1].test(String(type || '')));
    return rule ? rule[0] : 'generic';
  }

  function color(type) {
    const hit = COLORS.find((c) => c[0].test(String(type || '')));
    return hit ? hit[1] : '#566573';
  }

  /* The type only selects a fixed glyph and colour; it is never written out. */
  function svg(type) {
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="48" height="48">' +
      '<rect width="32" height="32" rx="7" fill="' + color(type) + '"/>' +
      '<path transform="translate(4 4)" d="' + G[glyphName(type)] + '" fill="none" stroke="#fff" ' +
      'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  }

  function dataUri(type) {
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg(type));
  }

  const api = { GLYPHS: G, glyphName: glyphName, color: color, svg: svg, dataUri: dataUri };
  root.SecurityIcons = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
