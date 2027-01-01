/* [CUI // SP-CTI] Original icon set for Pipeline Design Canvas node types
 * (cnvopt-ux-02). Every glyph is drawn for this project; no vendor artwork.
 * No DOM: requirable under node. Used by pipeline-canvas-core.js.
 */
(function (root) {
  'use strict';

  /* 24x24 stroke paths. */
  const G = {
    stage: 'M3 5h18v14H3zM3 9h18M8 5v4',
    environment: 'M3 20h18M5 20V9l7-5 7 5v11M10 20v-6h4v6',
    zone: 'M4 4h4M11 4h2M16 4h4v4M20 11v2M20 16v4h-4M13 20h-2M8 20H4v-4M4 13v-2M4 8V4',
    cluster: 'M8 3l4 2.3v4.6L8 12 4 9.900V5.300zM16 3l4 2.3v4.6L16 12l-4-2.1M12 12l4 2.3v4.6L12 21l-4-2.100v-4.600z',
    orchestrate: 'M5 12a2 2 0 104 0 2 2 0 10-4 0M15 6a2 2 0 104 0 2 2 0 10-4 0M15 18a2 2 0 104 0 2 2 0 10-4 0M9 11l6-4M9 13l6 4',
    gitops: 'M19 12a7 7 0 01-12 5M5 12a7 7 0 0112-5M17 3v4h-4M7 21v-4h4',
    branch: 'M5 5a2 2 0 104 0 2 2 0 10-4 0M5 19a2 2 0 104 0 2 2 0 10-4 0M15 8a2 2 0 104 0 2 2 0 10-4 0M7 7v10M17 10c0 4-6 3-10 6',
    build: 'M4 8l8-4 8 4v8l-8 4-8-4zM4 8l8 4 8-4M12 12v8',
    scan: 'M4 10a6 6 0 1012 0 6 6 0 10-12 0M14.500 14.500L20 20M8 10l1.500 1.500L12.500 8.500',
    secret: 'M4 12a4 4 0 108 0 4 4 0 10-8 0M12 12h9M18 12v4M21 12v3',
    list: 'M6 3h9l4 4v14H6zM15 3v4h4M9 11h7M9 14h7M9 17h4',
    sign: 'M6 10a6 6 0 1012 0 6 6 0 10-12 0M9 15l-2 6 5-3 5 3-2-6M9.500 10l2 2 3.500-4',
    registry: 'M3 13h8v7H3zM13 13h8v7h-8zM8 4h8v7H8z',
    gate: 'M4 21V5M20 21V5M4 9h16M4 14h16M8 9l3 5M13 9l3 5',
    policy: 'M12 3l8 3v5c0 5-3.500 8.500-8 10-4.500-1.500-8-5-8-10V6zM8.500 12l2.500 2.500 4.500-5',
    lock: 'M5 11h14v10H5zM8 11V8a4 4 0 018 0v3M12 15v3',
    deploy: 'M12 15V4M7.500 8.500L12 4l4.500 4.500M4 14v6h16v-6',
    kube: 'M12 3l7.800 4.500v9L12 21l-7.800-4.500v-9zM12 8v8M8.500 10l7 4M15.500 10l-7 4',
    monitor: 'M3 13h4l2.500-7 4 13 2.500-6h5',
    compliance: 'M6 5H5v16h14V5h-1M9 3h6v4H9zM8.500 13l2.500 2.500 4.500-5',
    guard: 'M3 4v16M21 4v16M6 12h11M13 8l4 4-4 4',
    offline: 'M5 8a7 3 0 1014 0 7 3 0 10-14 0M5 8v8c0 1.700 3 3 7 3s7-1.300 7-3V8M5 12c0 1.700 3 3 7 3s7-1.300 7-3',
    mesh: 'M12 4v16M4 12h16M6 6l12 12M18 6L6 18',
    gauge: 'M3 17a9 9 0 0118 0M12 17l4.500-5M3 20h18',
    incident: 'M6 17V11a6 6 0 0112 0v6l2 2H4zM10 21h4',
    runbook: 'M4 5c3-1.500 5-1.500 8 0 3-1.500 5-1.500 8 0v14c-3-1.500-5-1.500-8 0-3-1.500-5-1.500-8 0zM12 5v14',
    chaos: 'M13 2L5 14h6l-1 8 9-13h-6z',
    metrics: 'M4 20V4M4 20h16M8 16v-4M12 16V8M16 16v-6',
    image: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M14 8.500h2',
    test: 'M9 3h6M10 3v6l-5 10a1.500 1.500 0 001.400 2h11.200a1.500 1.500 0 001.400-2L14 9V3M8 15h8',
    twin: 'M3 7h11v11H3zM10 7V4h11v11h-7',
    network: 'M9 4h6v5H9zM3 15h6v5H3zM15 15h6v5h-6zM12 9v3M6 15v-3h12v3',
    link: 'M9 15l6-6M8 11l-2 2a3.500 3.500 0 005 5l2-2M16 13l2-2a3.500 3.500 0 00-5-5l-2 2',
    generic: 'M5 5h14v14H5z',
  };

  /* First match wins, so specific rules sit above general ones. */
  const RULES = [
    ['stage', /^(group-stage|boundary-box)$/],
    ['environment', /^group-environment$/],
    ['zone', /^group-zone$/],
    ['cluster', /^group-cluster$/],
    ['network', /^(ndc-|onprem-)/],
    ['image', /^img-/],
    ['test', /^test-/],
    ['twin', /^twin-/],
    ['sign', /^verify-|portieris/],
    ['list', /^sc-|audit/],
    ['link', /^hybrid-/],
    ['secret', /secret(?!s?manager)|gitleaks|trufflehog/],
    ['lock', /cert-manager|sops|hpcs|vault|kms|keyvault|key-|-key|secrets?-?manager|hsm|sealed|external-secrets/],
    ['list', /^(sbom|vex)-/],
    ['sign', /^(sign|attest)-|commit-signing/],
    ['branch', /^(scm|branch)-|repos?$|codecommit|-source$/],
    ['guard', /^(cds-|boundary-|pipeline-)|sneakernet|diode/],
    ['offline', /mirror/],
    ['chaos', /chaos|fis$|fault|litmus|gremlin/],
    ['incident', /incident|pagerduty|opsgenie|soar/],
    ['runbook', /runbook/],
    ['incident', /oncall|statuspage|postmortem/],
    ['gauge', /sli|burn-rate|slo|error-budget|resilience|service-mon/],
    ['metrics', /dora/],
    ['scan', /guardduty|sentinel|securityhub|scc$|^scan-|inspector|codeguru|defender|advisor|artifact-analysis|neuvector/],
    ['registry', /-cr$|^registry-|artifact|ecr|acr|-gar$/],
    ['gate', /^gate-|approval|binary-auth/],
    ['policy', /config|policy|^policy-|opa|kyverno|gatekeeper/],
    ['orchestrate', /pyrra|^cicd-|codepipeline|pipelines|devops|-cd$/],
    ['gitops', /^gitops-|self-heal|^tf-|backstage/],
    ['mesh', /circuit-breaker|retry|bulkhead/],
    ['build', /^build-|codebuild|cloudbuild/],
    ['kube', /k3s|k8s|eks|aks|gke|oke|iks|openshift|rke2|tanzu/],
    ['mesh', /^mesh-/],
    ['deploy', /deploy|lambda|fargate|functions|cloudrun|app-service/],
    ['monitor', /^mon-|monitor|cloudwatch|logging|observability|instana/],
    ['compliance', /^comp-/],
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

  const api = { glyphName: glyphName, svg: svg, dataUri: dataUri };
  root.PipelineIcons = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
