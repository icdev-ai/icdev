/* [CUI // SP-CTI] Icons for the design-canvas.js editors (cnvopt-ux-02): Infra,
 * Data, Boundary, Observability and Migration node types. Pure functions plus
 * one DOM helper, so tests can run it under node. */
(function (root) {
  'use strict';

  /* Original line glyphs on a 24x24 grid, drawn for ICDEV; no vendor artwork. */
  const G = {
    server: 'M4 4h16v7H4zM4 13h16v7H4zM7 7.5h2M7 16.5h2M13 7.5h4M13 16.5h4',
    chip: 'M6 6h12v12H6zM10 10h4v4h-4zM9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4',
    stack: 'M12 3l9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5',
    box: 'M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9',
    wheel: 'M12 4a8 8 0 100 16 8 8 0 000-16zM12 10a2 2 0 100 4 2 2 0 000-4zM12 2v8M12 14v8M2 12h8M14 12h8',
    bucket: 'M4 6h16l-2.5 14h-11zM4 6c2-3 14-3 16 0M7 12h10',
    disk: 'M5 4h14v16H5zM12 8a4 4 0 100 8 4 4 0 000-8zM12 12h.1M8 17.5h.1',
    folder: 'M3 6h6l2 3h10v11H3z',
    archive: 'M3 4h18v5H3zM5 9v11h14V9M10 13h4',
    database: 'M5 6c0-4 14-4 14 0s-14 4-14 0v12c0 4 14 4 14 0V6M5 12c0 4 14 4 14 0',
    table: 'M4 4h16v16H4zM4 9h16M4 14.5h16M10 9v11',
    eye: 'M2 12c5-8 15-8 20 0-5 8-15 8-20 0zM12 9a3 3 0 100 6 3 3 0 000-6z',
    column: 'M9 3h6v18H9zM9 8h6M9 16h6M4 5v14M20 5v14',
    bolt: 'M13 2L5 14h6l-1 8 9-13h-6z',
    graph: 'M6 4a2 2 0 100 4 2 2 0 000-4zM18 6a2 2 0 100 4 2 2 0 000-4zM10 16a2 2 0 100 4 2 2 0 000-4zM8 6.5l8 1.5M7 8l4 8M17 10l-4 7',
    chart: 'M4 3v17h17M8 16v-5M12 16V7M16 16v-8M20 16v-3',
    queue: 'M3 8h5v8H3zM9.5 8h5v8h-5zM16 8h5v8h-5z',
    wave: 'M2 9c3-5 6-5 10 0s7 5 10 0M2 16c3-5 6-5 10 0s7 5 10 0',
    flow: 'M3 5h6v5H3zM15 14h6v5h-6zM9 7.5h6v6.5M12.5 11.5L15 14l2.5-2.5',
    api: 'M8 6l-6 6 6 6M16 6l6 6-6 6M14 4l-4 16',
    sync: 'M5 10a7 7 0 0112-4l2 2M19 3v5h-5M19 14a7 7 0 01-12 4l-2-2M5 21v-5h5',
    upload: 'M4 15v5h16v-5M12 15V4M7 9l5-5 5 5',
    crossing: 'M12 2v4M12 10v4M12 18v4M3 8h14l-3-3M21 16H7l3 3',
    func: 'M5 20L12 4l7 16M8.5 13h4',
    brain: 'M9 4a4 4 0 00-4 5 4 4 0 000 7 4 4 0 007 2V6a3 3 0 00-3-2zM15 4a4 4 0 014 5 4 4 0 010 7 4 4 0 01-7 2',
    shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM8.5 12l2.5 2.5 4.5-5',
    wall: 'M3 5h18v14H3zM3 9.7h18M3 14.3h18M9 5v4.7M15 9.7v4.6M9 14.3V19',
    key: 'M8 9a4 4 0 100 8 4 4 0 000-8zM11 11l9-7M17 6l3 3M14.5 8l2.5 2.5',
    lock: 'M5 11h14v10H5zM8 11V7a4 4 0 018 0v4M12 14v4',
    mask: 'M3 6c6 2 12 2 18 0v6c0 5-5 8-9 8s-9-3-9-8zM7 11h3M14 11h3',
    person: 'M12 4a4 4 0 100 8 4 4 0 000-8zM4 21c0-8 16-8 16 0',
    people: 'M9 5a3.5 3.5 0 100 7 3.5 3.5 0 000-7zM2 20c0-7 14-7 14 0M16 6a3 3 0 010 6M18 15c3 1 4 2.5 4 5',
    certificate: 'M4 3h16v13H4zM8 7h8M8 11h5M15 13a3 3 0 100 6 3 3 0 000-6zM13.5 18.5V23l1.5-1.5 1.5 1.5v-4.5',
    log: 'M6 3h9l4 4v14H6zM15 3v4h4M9 11h7M9 14.5h7M9 18h4',
    doc: 'M6 3h9l4 4v14H6zM15 3v4h4M9 13l2.5 2.5L16 10',
    gear: 'M12 9a3 3 0 100 6 3 3 0 000-6zM12 2v4M12 18v4M2 12h4M18 12h4M5 5l2.8 2.8M16.2 16.2L19 19M19 5l-2.8 2.8M7.8 16.2L5 19',
    bell: 'M6 17V11a6 6 0 0112 0v6l2 2H4zM10 21h4M12 3v2',
    ticket: 'M3 7h18v3a2 2 0 000 4v3H3v-3a2 2 0 000-4zM14 7v10',
    monitor: 'M3 4h18v13H3zM6 12l3-4 3 5 2.5-3.5L18 12M8 21h8M12 17v4',
    search: 'M11 4a7 7 0 100 14 7 7 0 000-14zM16 16l5 5M8 11h6',
    trace: 'M3 5h10M7 10h11M10 15h8M13 20h8M3 3v4M7 8v4M10 13v4M13 18v4',
    funnel: 'M3 4h18l-7 8v7l-4 2v-9z',
    network: 'M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4',
    globe: 'M12 3a9 9 0 100 18 9 9 0 000-18zM3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18',
    cloud: 'M7 18a4 4 0 01-.5-8A6 6 0 0118 9.5 4.3 4.3 0 0117 18z',
    gateway: 'M4 21V8l8-5 8 5v13M9 21v-7h6v7',
    mail: 'M3 5h18v14H3zM3 7l9 7 9-7',
    phone: 'M7 3h10v18H7zM11 18h2',
    sensor: 'M9 9h6v6H9zM12 3v6M12 15v6M3 12h6M15 12h6M3 3l3 3M21 21l-3-3',
    building: 'M4 21V3h11v18M15 9h5v12M2 21h20M7 7h2M11 7h1M7 11h2M11 11h1M7 15h2M11 15h1',
    link: 'M10 14l4-4M8 11l-3 3a3.5 3.5 0 005 5l3-3M16 13l3-3a3.5 3.5 0 00-5-5l-3 3',
    code: 'M4 4h16v16H4zM8 9l3 3-3 3M13 16h4',
    twin: 'M8 6a6 6 0 100 12 6 6 0 000-12zM16 6a6 6 0 100 12 6 6 0 000-12z',
    arrow: 'M3 12h16M13 6l6 6-6 6M3 6v12',
    refresh: 'M20 12a8 8 0 11-3-6.2M18 2v5h-5',
    flag: 'M6 21V4h12l-3 4 3 4H6',
    trash: 'M5 7h14M9 7V4h6v3M7 7l1 14h8l1-14M10 11v6M14 11v6',
    undo: 'M9 5L4 10l5 5M4 10h10a6 6 0 010 12h-3',
    check: 'M4 4h16v16H4zM8 12l3 3 5-6',
    group: 'M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 8h8v8H8z',
  };

  /* First match wins, so specific rules sit above general ones. */
  const RULES = [
    ['twin', /^twin-/],
    ['group', /^(bnd|boundary)-|^wave-/],
    ['column', /^col-(pk|fk|data|pii|phi|cui|secret|encrypted|audit)$/],
    ['crossing', /cross-domain|^ctrl-(bcap|cap)$/],
    ['undo', /rollback|retain/],
    ['trash', /retire/],
    ['flag', /milestone/],
    ['check', /(ato|compliance|test)-gate/],
    ['link', /compliance-bridge|dependency|isa-federation|lineage/],
    ['mail', /isa-email|-ses$|notification/],
    ['ticket', /ticket|thehive/],
    ['bell', /alert|-sns$/],
    ['bolt', /cache|redis|memorystore|auto-soar/],
    ['queue', /queue|-sqs$|pubsub|service-bus|-mq$|tasks$/],
    ['wave', /topic|kafka|event-|eventbridge|events$|streaming|timeseries|timestream/],
    ['func', /lambda|functions|-fn$|-ce$/],
    ['brain', /sagemaker|bedrock|comprehend|rekognition|-ml($|-)|openai|cognitive|search-ai|vertex|genai|vision|-ds$|watson|ollama|mlflow|experiment|model-registry|feature-store/],
    ['chip', /gpu|tpu|hpc|-bm$|mainframe|power$|parallel/],
    ['wheel', /eks|aks|gke|oke|-iks$|k8s|openshift|anthos/],
    ['box', /ecr|acr$|gar$|ocir|-cr$|harbor|docker|ecs|fargate|aci$|aca$|cloudrun|apprunner|container|bigbang|data-product|packer/],
    ['bucket', /s3|blob|gcs|-cos$|-os$|object|datalake/],
    ['archive', /backup|data-box|storage-gw|retention/],
    ['folder', /efs|fsx|files|filestore|netapp|nas$|fss|-file($|-)/],
    ['disk', /ebs|-disk|-pd$|-bv$|block|san$|storage/],
    ['eye', /view$/],
    ['table', /table|dynamodb|keyspaces|nosql|collection|firestore|bigtable|cosmos|schema$|contract|catalog|dataset/],
    ['graph', /graph|neptune|vector/],
    ['chart', /redshift|synapse|bigquery|warehouse|opensearch|search$|elastic(search)?$|analy|slo|scorer|readiness|audit-report|grafana/],
    ['database', /rds|aurora|documentdb|sql|postgres|mysql|oracle|mongo|spanner|alloydb|adb|db2|database|managed-db|^ent-domain$/],
    ['lock', /encrypt|fips|tls/],
    ['key', /kms|secret|keyvault|vault$/],
    ['mask', /mask|dlp|classif/],
    ['certificate', /certificate|cato|ato-letter|isa-isa|doc-isa|mou|pps/],
    ['wall', /firewall|ids-ips|proxy|acl|suricata/],
    ['person', /(^|-)(iam|entra|idc|identity)$|rbac|mfa|cognito/],
    ['shield', /security|defender|sentinel|cspm|scc|purview|scan|velociraptor|vulnerability|config$|baseline/],
    ['log', /log|audit|wef|fluentd|filebeat|syslog/],
    ['trace', /trace|jaeger|otel/],
    ['monitor', /metric|prometheus|datadog|splunk|qradar|chronicle|siem|drift|endpoint|plt-/],
    ['funnel', /cribl|logstash|enrichment|etl|collector/],
    ['sync', /replication|sync|flux|argocd|cdc/],
    ['upload', /export|import/],
    ['api', /api|apigee|apim/],
    ['flow', /flow|step-fn|workflow|logic-apps|pipeline|pcap|port$|dfd/],
    ['code', /^iac-|terraform|runbook/],
    ['network', /network|lb$|elb|vpn|dedicated-host|sole|dmz/],
    ['sensor', /iot/],
    ['phone', /mobile/],
    ['globe', /saas|static-web|app-service|app-engine|firebase|beanstalk|signalr|external/],
    ['cloud', /cloud|govcloud|serverless|lightsail/],
    ['gear', /auto|batch|spot|preemptible|mig$|vmss|asg|instance-pool|app-config|microservice|middleware|mid-/],
    ['stack', /hypervisor|hci|monolith|vm$|vsi|dedicated|compute|gce|ec2|container/],
    ['building', /datacenter|enclave|scif|conops|legacy|internal|hipaa|pci/],
    ['server', /server|-vm|src-|tgt-|sys-/],
    ['refresh', /rehost|replatform|refactor|rearchitect|repurchase|strangler/],
    ['arrow', /^(pat|flow|isa)-/],
    ['doc', /^(doc|cmp|plan|ctl|ctrl)-/],
  ];

  const PROVIDER_COLORS = { aws: '#d97b14', az: '#0f6fc4', gcp: '#1e8e62', oci: '#b93a2b',
    ibm: '#4452c4', op: '#7d4f9e' };
  const CATEGORY_TILE = {
    ent: '#2478b5', col: '#128f76', flow: '#c0651a', ctrl: '#23874a', ctl: '#128f76', bnd: '#c13a52',
    boundary: '#c13a52', sys: '#2478b5', isa: '#c0651a', doc: '#5f6f96', src: '#2478b5', plt: '#23874a',
    auto: '#c13a52', cmp: '#128f76', iac: '#23874a', tgt: '#23874a', pat: '#7d4f9e', mid: '#c13a52',
    wave: '#b9770e', plan: '#b9770e', twin: '#5b4bb3',
  };

  function glyphName(type) {
    const rule = RULES.find((r) => r[1].test(type || ''));
    return rule ? rule[0] : 'group';
  }

  function color(type) {
    const prefix = String(type || '').split('-')[0];
    return PROVIDER_COLORS[prefix] || CATEGORY_TILE[prefix] || '#4a6382';
  }

  function svg(type) {
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 30 30" width="40" height="40">' +
      '<rect width="30" height="30" rx="6" fill="' + color(type) + '"/>' +
      '<path transform="translate(3 3)" d="' + G[glyphName(type)] + '" fill="none" stroke="#fff" ' +
      'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  }

  function dataUri(type) {
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg(type));
  }

  /* Put the icon on every palette tile, in place of a lettered badge if any. */
  function decoratePalette(scope) {
    scope.querySelectorAll('.dc-palette-item[data-type]').forEach((tile) => {
      const img = document.createElement('img');
      img.src = dataUri(tile.getAttribute('data-type'));
      img.alt = '';
      img.draggable = false;
      img.width = 18;
      img.height = 18;
      img.style.cssText = 'vertical-align:middle;margin-right:6px';
      const badge = tile.querySelector('.icon');
      if (badge) badge.replaceWith(img);
      else tile.prepend(img);
    });
  }

  const api = { GLYPHS: G, glyphName: glyphName, color: color, svg: svg, dataUri: dataUri,
    decoratePalette: decoratePalette };
  root.DiagramIconsDesign = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
