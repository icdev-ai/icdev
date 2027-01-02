"""Network canvas DDL template, part 2 of 2 (``@@CK<n>@@`` markers unrendered).

Imported by ``init_db``, which is the entry point; do not import this directly.
"""

SCHEMA_PART_2 = """\
-- Lab Test Results
CREATE TABLE IF NOT EXISTS nc_lab_tests (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    test_name   TEXT NOT NULL,
    category    TEXT DEFAULT 'functional', -- functional, failover, performance, security, interop
    methodology TEXT,
    result      TEXT DEFAULT 'pending',    -- pending, pass, fail, partial
    measurements TEXT DEFAULT '{}',        -- JSON: {convergence_ms, throughput_mbps, etc.}
    firmware_versions TEXT DEFAULT '{}',   -- JSON: {device: version}
    notes       TEXT,
    tested_by   TEXT,
    tested_at   TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Migration/Cutover Plan
CREATE TABLE IF NOT EXISTS nc_migration_phases (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    phase_num   INTEGER NOT NULL,
    title       TEXT NOT NULL,
    description TEXT,
    duration_days INTEGER DEFAULT 0,
    parallel_run INTEGER DEFAULT 0,       -- 1 = parallel operation with old system
    rollback_criteria TEXT,
    maintenance_window TEXT,
    dependencies TEXT DEFAULT '[]',       -- JSON array of predecessor phase IDs
    status      TEXT DEFAULT 'planned',   -- planned, in_progress, completed, rolled_back
    classification TEXT DEFAULT 'CUI'
        @@CK3@@,
    impact_level TEXT DEFAULT 'IL4'
        @@CK4@@,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Topology Snapshots (captured when a migration phase completes)
CREATE TABLE IF NOT EXISTS nc_topology_snapshots (
    id         TEXT PRIMARY KEY,
    topo_id    TEXT NOT NULL REFERENCES topologies(id),
    phase_id   TEXT REFERENCES nc_migration_phases(id),
    label      TEXT,
    graph_json TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now'))
);

-- Capacity Growth Projections
CREATE TABLE IF NOT EXISTS nc_capacity_projections (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    metric_name TEXT NOT NULL,            -- bandwidth_gbps, users, devices, circuits
    current_value REAL DEFAULT 0,
    year1_value REAL DEFAULT 0,
    year3_value REAL DEFAULT 0,
    year5_value REAL DEFAULT 0,
    growth_rate_pct REAL DEFAULT 20,
    threshold_pct REAL DEFAULT 80,        -- upgrade trigger
    notes       TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Bandwidth Capacity Planning Simulations
CREATE TABLE IF NOT EXISTS nc_bw_simulations (
    id              TEXT PRIMARY KEY,
    topology_id     TEXT REFERENCES topologies(id) ON DELETE CASCADE,
    topology_name   TEXT,
    params_json     TEXT DEFAULT '{}',
    result_json     TEXT DEFAULT '{}',
    overall_health  TEXT DEFAULT 'ok',
    bottleneck_count INTEGER DEFAULT 0,
    warning_count    INTEGER DEFAULT 0,
    total_links      INTEGER DEFAULT 0,
    avg_util_pct     REAL DEFAULT 0,
    ran_at          TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Standards Alignment Checklist
CREATE TABLE IF NOT EXISTS nc_standards_checks (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    standard    TEXT NOT NULL,            -- e.g., "Enterprise Ref Arch", "Vendor Approved List"
    check_item  TEXT NOT NULL,
    status      TEXT DEFAULT 'pending',   -- pending, compliant, deviation, waiver
    deviation_reason TEXT,
    waiver_ref  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Resource Plan
CREATE TABLE IF NOT EXISTS nc_resource_plan (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    phase       TEXT,                     -- lifecycle phase this resource is needed
    role        TEXT NOT NULL,            -- Network Engineer, Security Analyst, PM, etc.
    name        TEXT,
    hours       REAL DEFAULT 0,
    rate_per_hour REAL DEFAULT 0,
    is_contractor INTEGER DEFAULT 0,
    skill_requirements TEXT,
    notes       TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Design Pattern Library (Phase 2) ──────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_design_patterns (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    category    TEXT NOT NULL,         -- routing, redundancy, security, cloud, wan, campus, custom
    description TEXT,
    graph_json  TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    is_builtin  INTEGER DEFAULT 0,     -- 1 = shipped with ICDEV, 0 = user-created
    tags        TEXT DEFAULT '[]',
    created_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Phase B: Global Connectivity (Interconnects) ──────────────────────────
CREATE TABLE IF NOT EXISTS nc_interconnects (
    id              TEXT PRIMARY KEY,
    src_project_id  TEXT REFERENCES nc_projects(id),
    src_topology_id TEXT REFERENCES topologies(id),
    src_node_id     TEXT,
    dst_project_id  TEXT REFERENCES nc_projects(id),
    dst_topology_id TEXT REFERENCES topologies(id),
    dst_node_id     TEXT,
    circuit_id      TEXT,
    protocol        TEXT,
    bandwidth       TEXT,
    notes           TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Phase C+: Notifications ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_notifications (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    event_type  TEXT NOT NULL,        -- review_submitted, review_decided, gate_blocked, phase_changed
    title       TEXT NOT NULL,
    body        TEXT,
    is_read     INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── ACAS / Nessus vulnerability overlay ──────────────────────────────────────

CREATE TABLE IF NOT EXISTS nc_vuln_scans (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id) ON DELETE CASCADE,
    scan_name   TEXT NOT NULL DEFAULT '',
    policy      TEXT DEFAULT '',
    scan_start  TEXT DEFAULT '',
    scan_end    TEXT DEFAULT '',
    file_name   TEXT DEFAULT '',
    host_count  INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_vuln_hosts (
    id           TEXT PRIMARY KEY,
    scan_id      TEXT REFERENCES nc_vuln_scans(id) ON DELETE CASCADE,
    ip           TEXT NOT NULL,
    fqdn         TEXT DEFAULT '',
    netbios      TEXT DEFAULT '',
    os           TEXT DEFAULT '',
    cnt_critical INTEGER DEFAULT 0,
    cnt_high     INTEGER DEFAULT 0,
    cnt_medium   INTEGER DEFAULT 0,
    cnt_low      INTEGER DEFAULT 0,
    cnt_info     INTEGER DEFAULT 0,
    node_id      TEXT,                -- matched canvas node id (nullable)
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_vuln_findings (
    id              TEXT PRIMARY KEY,
    host_id         TEXT REFERENCES nc_vuln_hosts(id) ON DELETE CASCADE,
    scan_id         TEXT REFERENCES nc_vuln_scans(id) ON DELETE CASCADE,
    plugin_id       TEXT DEFAULT '',
    plugin_name     TEXT DEFAULT '',
    severity        INTEGER DEFAULT 0,   -- 0=info 1=low 2=medium 3=high 4=critical
    severity_label  TEXT DEFAULT 'info',
    risk_factor     TEXT DEFAULT 'none',
    cve             TEXT DEFAULT '',
    cvss_base_score TEXT DEFAULT '',
    port            TEXT DEFAULT '',
    protocol        TEXT DEFAULT '',
    synopsis        TEXT DEFAULT '',
    description     TEXT DEFAULT '',
    solution        TEXT DEFAULT '',
    plugin_output   TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_vuln_hosts_scan ON nc_vuln_hosts(scan_id);
CREATE INDEX IF NOT EXISTS idx_vuln_hosts_ip ON nc_vuln_hosts(ip);
CREATE INDEX IF NOT EXISTS idx_vuln_hosts_node ON nc_vuln_hosts(node_id);
CREATE INDEX IF NOT EXISTS idx_vuln_findings_host ON nc_vuln_findings(host_id);
CREATE INDEX IF NOT EXISTS idx_vuln_findings_severity ON nc_vuln_findings(severity);

-- Natural Language Query log (append-only: NL questions and answers over topologies)
CREATE TABLE IF NOT EXISTS nc_query_log (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    question    TEXT NOT NULL,
    intent      TEXT DEFAULT 'general',  -- path, failure, neighbor, inventory, compliance, general
    answer      TEXT DEFAULT '',
    engine      TEXT DEFAULT '',         -- path, failure, neighbor, inventory, compliance, llm
    ts          TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_query_log_topo ON nc_query_log(topology_id);
CREATE INDEX IF NOT EXISTS idx_query_log_ts   ON nc_query_log(ts);

-- ── Enclave-in-a-Box Snippets ─────────────────────────────────────────────
-- Pre-built compliance-validated sub-topologies (SIPR, IL5 DMZ, Tactical Edge)
-- Drag onto canvas; all STIG properties pre-populated.

CREATE TABLE IF NOT EXISTS nc_collab_sessions (
    id          TEXT PRIMARY KEY,
    design_id   TEXT NOT NULL REFERENCES topologies(id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL,
    user_name   TEXT NOT NULL DEFAULT '',
    color       TEXT NOT NULL DEFAULT '#3498db',
    joined_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active   INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_nc_collab_design ON nc_collab_sessions(design_id);

CREATE TABLE IF NOT EXISTS nc_enclave_snippets (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    category            TEXT NOT NULL DEFAULT 'Enclave',
    description         TEXT,
    classification_level TEXT DEFAULT 'CUI',   -- CUI, SECRET, TS
    impact_level        TEXT DEFAULT 'IL4',    -- IL2, IL4, IL5, IL6
    graph_json          TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    stig_controls       TEXT DEFAULT '[]',     -- JSON array of NIST/STIG control IDs
    tags                TEXT DEFAULT '[]',
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP
);

-- NDC Runbooks: network incident response playbooks
CREATE TABLE IF NOT EXISTS ndc_runbooks (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    trigger_event   TEXT NOT NULL DEFAULT 'link_failure',
    severity        TEXT NOT NULL DEFAULT 'high',
    owner           TEXT,
    topology_id     TEXT REFERENCES topologies(id),
    description     TEXT,
    steps_json      TEXT NOT NULL DEFAULT '[]',
    classification  TEXT DEFAULT 'CUI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Network Infrastructure Intelligence (NII) ──────────────────────────────

-- Device inventory with EOL tracking and criticality scoring
CREATE TABLE IF NOT EXISTS ni_devices (
    id                      TEXT PRIMARY KEY,
    topology_id             TEXT REFERENCES topologies(id),
    node_id                 TEXT NOT NULL,
    label                   TEXT NOT NULL,
    device_type             TEXT NOT NULL,
    vendor                  TEXT,
    model                   TEXT,
    firmware_version        TEXT,
    eol_date                TEXT,
    eos_date                TEXT,
    purchase_date           TEXT,
    purchase_cost           REAL DEFAULT 0,
    annual_maintenance_cost REAL DEFAULT 0,
    replacement_cost        REAL DEFAULT 0,
    site                    TEXT,
    rack_location           TEXT,
    criticality_score       REAL DEFAULT 0,
    downstream_count        INTEGER DEFAULT 0,
    notes                   TEXT,
    properties_json         TEXT DEFAULT '{}',
    created_at              TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at              TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Cached analysis results (redundancy, EOL, blast radius, capacity, etc.)
CREATE TABLE IF NOT EXISTS ni_analyses (
    id              TEXT PRIMARY KEY,
    topology_id     TEXT REFERENCES topologies(id),
    analysis_type   TEXT NOT NULL,
    query_text      TEXT,
    input_json      TEXT DEFAULT '{}',
    result_json     TEXT DEFAULT '{}',
    result_summary  TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Temporal state snapshots for change tracking
CREATE TABLE IF NOT EXISTS ni_state_snapshots (
    id                  TEXT PRIMARY KEY,
    topology_id         TEXT REFERENCES topologies(id),
    snapshot_type       TEXT DEFAULT 'manual',
    graph_json          TEXT NOT NULL,
    device_count        INTEGER DEFAULT 0,
    link_count          INTEGER DEFAULT 0,
    change_description  TEXT,
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Device configuration version tracking (drift detection + self-provisioning)
CREATE TABLE IF NOT EXISTS ni_device_configs (
    id              TEXT PRIMARY KEY,
    device_id       TEXT REFERENCES ni_devices(id),
    config_type     TEXT NOT NULL,
    config_text     TEXT NOT NULL,
    config_hash     TEXT NOT NULL,
    source          TEXT,
    version         INTEGER DEFAULT 1,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Ingestion subsystem (Phase NDC-Ingest) ──────────────────────────────────

-- Network documents (runbooks, SOPs, as-built docs, change requests)
CREATE TABLE IF NOT EXISTS nc_documents (
    id              TEXT PRIMARY KEY,
    file_name       TEXT NOT NULL,
    file_path       TEXT,
    file_hash       TEXT NOT NULL,
    file_size_bytes INTEGER DEFAULT 0,
    doc_type        TEXT DEFAULT 'general'
        @@CK5@@,
    extracted_text  TEXT DEFAULT '',
    page_count      INTEGER DEFAULT 0,
    provider_used   TEXT DEFAULT '',
    topology_id     TEXT REFERENCES topologies(id),
    project_id      TEXT DEFAULT 'default',
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    status          TEXT DEFAULT 'pending'
        @@CK6@@,
    error           TEXT,
    ingested_at     TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Ingestion audit log (append-only, NIST AU)
CREATE TABLE IF NOT EXISTS nc_ingestion_log (
    id              TEXT PRIMARY KEY,
    channel         TEXT NOT NULL
        @@CK7@@,
    file_name       TEXT,
    file_type       TEXT,
    file_hash       TEXT,
    source_adapter  TEXT,
    status          TEXT DEFAULT 'started'
        @@CK8@@,
    result_json     TEXT DEFAULT '{}',
    error           TEXT,
    topology_id     TEXT,
    project_id      TEXT DEFAULT 'default',
    user_id         TEXT,
    classification  TEXT DEFAULT 'CUI // SP-CTI',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    completed_at    TEXT
);

-- NMS adapter connection configurations
CREATE TABLE IF NOT EXISTS nc_nms_connections (
    id              TEXT PRIMARY KEY,
    adapter_name    TEXT NOT NULL,
    display_name    TEXT,
    connection_json TEXT DEFAULT '{}',
    last_sync_at    TEXT,
    last_sync_status TEXT DEFAULT 'never',
    enabled         INTEGER DEFAULT 1,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── GNS3 / Lab Integration ──────────────────────────────────────────────────

-- Lab run: a single emulation session tied to a topology
CREATE TABLE IF NOT EXISTS nc_lab_runs (
    id          TEXT PRIMARY KEY,
    topology_id TEXT NOT NULL REFERENCES topologies(id) ON DELETE CASCADE,
    name        TEXT NOT NULL DEFAULT '',
    backend     TEXT DEFAULT 'stub',   -- stub, gns3, containerlab, eve-ng
    status      TEXT DEFAULT 'running', -- running, stopped, error
    gns3_project_id TEXT DEFAULT '',   -- GNS3 project UUID if applicable
    started_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    stopped_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_nc_lab_runs_topo ON nc_lab_runs(topology_id);

-- Packet capture: one per link per session
CREATE TABLE IF NOT EXISTS nc_packet_captures (
    id          TEXT PRIMARY KEY,
    link_id     TEXT NOT NULL,          -- JointJS link/edge ID on the canvas
    lab_run_id  TEXT REFERENCES nc_lab_runs(id) ON DELETE SET NULL,
    topology_id TEXT REFERENCES topologies(id) ON DELETE CASCADE,
    src_label   TEXT DEFAULT '',        -- source node label
    dst_label   TEXT DEFAULT '',        -- destination node label
    protocol    TEXT DEFAULT '',        -- link protocol (BGP, OSPF, etc.)
    status      TEXT DEFAULT 'running', -- running, complete, error
    size_bytes  INTEGER DEFAULT 0,
    sha256      TEXT DEFAULT '',
    expiry_at   TEXT,                   -- auto-expire after 7 days
    backend_ref TEXT DEFAULT '{}',      -- JSON: GNS3 node/adapter refs
    pcap_data   BLOB,                   -- stored PCAP bytes (stub/small captures)
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    stopped_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_nc_captures_link ON nc_packet_captures(link_id);
CREATE INDEX IF NOT EXISTS idx_nc_captures_run  ON nc_packet_captures(lab_run_id);

-- ── Design Snapshots ────────────────────────────────────────────────────────
-- Frozen, restorable point-in-time captures of a design (topology + configs).
CREATE TABLE IF NOT EXISTS nc_design_snapshots (
    snap_id TEXT PRIMARY KEY,
    design_id TEXT NOT NULL,
    lab_run_id TEXT,                  -- optional: lab execution that produced snapshot
    manifest_json TEXT NOT NULL,      -- JSON: topology + device configs + lineage
    blob_uri TEXT,                    -- optional: path to .gns3project tarball
    sha256 TEXT NOT NULL,
    classification TEXT DEFAULT 'CUI',
    created_by TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    description TEXT,
    size_bytes INTEGER
);
CREATE INDEX IF NOT EXISTS idx_nc_snapshots_design ON nc_design_snapshots(design_id);
CREATE INDEX IF NOT EXISTS idx_nc_snapshots_created ON nc_design_snapshots(created_at);

-- ── Sanitize → Lab Mode Clones ──────────────────────────────────────────────
-- Redacted clones of production designs for safe lab execution.
CREATE TABLE IF NOT EXISTS nc_lab_clones (
    clone_id TEXT PRIMARY KEY,
    parent_design_id TEXT NOT NULL,
    lineage TEXT NOT NULL,            -- JSON array of parent chain
    redaction_log TEXT NOT NULL,      -- JSON list of redactions
    created_by TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    classification TEXT DEFAULT 'UNCLASSIFIED',
    lab_backend TEXT,                 -- gns3, containerlab, etc.
    lab_project_id TEXT               -- foreign lab system project ID
);
CREATE INDEX IF NOT EXISTS idx_nc_lab_clones_parent ON nc_lab_clones(parent_design_id);

-- ── NDC Standard Operating Procedures (SOPs) ───────────────────────────────
CREATE TABLE IF NOT EXISTS ndc_sops (
    sop_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL,              -- change_window, provisioning, firewall, dns, failover, etc.
    version INTEGER DEFAULT 1,
    status TEXT DEFAULT 'draft',         -- draft, review, approved, deprecated
    description TEXT,
    prerequisites TEXT,                   -- JSON list
    steps TEXT NOT NULL,                  -- JSON list of {number, action, verify, rollback, time_est}
    validation TEXT,                      -- JSON list of validation checks
    rollback TEXT,                        -- JSON rollback plan
    escalation TEXT,                      -- JSON escalation contacts
    classification TEXT DEFAULT 'CUI',
    author TEXT,
    reviewer TEXT,
    approver TEXT,
    approved_at TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ndc_sops_category ON ndc_sops(category);
CREATE INDEX IF NOT EXISTS idx_ndc_sops_status ON ndc_sops(status);

CREATE TABLE IF NOT EXISTS ndc_sop_approval_log (
    id TEXT PRIMARY KEY,
    sop_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,                 -- submitted, reviewed, approved, rejected, deprecated
    comment TEXT,
    timestamp TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ndc_sop_log_sop ON ndc_sop_approval_log(sop_id);

-- ── Cloud Connectivity Patterns Reference ─────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_connectivity_patterns (
    id          TEXT PRIMARY KEY,
    csp_pair    TEXT NOT NULL,
    pattern_key TEXT NOT NULL,
    label       TEXT NOT NULL,
    description TEXT,
    resiliency  TEXT DEFAULT 'high',
    cost_tier   TEXT DEFAULT 'medium',
    use_cases   TEXT DEFAULT '[]',
    node_types  TEXT DEFAULT '[]',
    sop_refs    TEXT DEFAULT '[]',
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_cp_csp ON nc_connectivity_patterns(csp_pair);

-- ── Traffic Flow Walkthroughs (DoD BCAP path analysis) ───────────────────────
CREATE TABLE IF NOT EXISTS nc_traffic_flows (
    id                  TEXT PRIMARY KEY,
    topology_id         TEXT NOT NULL,
    name                TEXT NOT NULL,
    description         TEXT DEFAULT '',
    src_zone            TEXT NOT NULL,
    dst_zone            TEXT NOT NULL,
    app_type            TEXT NOT NULL @@CK9@@,
    protocols           TEXT DEFAULT '[]',
    classification      TEXT DEFAULT 'NIPR' @@CK10@@,
    path_nodes          TEXT DEFAULT '[]',
    phase_id            TEXT REFERENCES nc_migration_phases(id),
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_tf_topology ON nc_traffic_flows(topology_id);

-- Per-node security domain policy overrides
CREATE TABLE IF NOT EXISTS nc_security_domain_policies (
    id              TEXT PRIMARY KEY,
    topology_id     TEXT NOT NULL,
    node_id         TEXT NOT NULL,
    domain_type     TEXT NOT NULL @@CK11@@,
    domain_label    TEXT DEFAULT '',
    security_policy TEXT DEFAULT '{}',
    routing_policy  TEXT DEFAULT '{}',
    vpn_policy      TEXT DEFAULT '{}',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(topology_id, node_id)
);
CREATE INDEX IF NOT EXISTS idx_nc_sdp_topology ON nc_security_domain_policies(topology_id);
CREATE INDEX IF NOT EXISTS idx_nc_sdp_node ON nc_security_domain_policies(node_id);

-- Walkthrough steps generated by TrafficFlowEngine.generate_walkthrough()
CREATE TABLE IF NOT EXISTS nc_flow_walkthrough_steps (
    id              TEXT PRIMARY KEY,
    flow_id         TEXT NOT NULL REFERENCES nc_traffic_flows(id) ON DELETE CASCADE,
    step_number     INTEGER NOT NULL,
    node_id         TEXT DEFAULT '',
    node_label      TEXT DEFAULT '',
    action_type     TEXT NOT NULL @@CK12@@,
    security_detail TEXT DEFAULT '{}',
    network_detail  TEXT DEFAULT '{}',
    narrative       TEXT DEFAULT '',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(flow_id, step_number)
);
CREATE INDEX IF NOT EXISTS idx_nc_fws_flow ON nc_flow_walkthrough_steps(flow_id);

-- Per-step persona narrative responses
CREATE TABLE IF NOT EXISTS nc_step_persona_responses (
    id          TEXT PRIMARY KEY,
    step_id     TEXT NOT NULL REFERENCES nc_flow_walkthrough_steps(id) ON DELETE CASCADE,
    persona_id  TEXT NOT NULL @@CK13@@,
    narrative   TEXT DEFAULT '',
    detail_json TEXT DEFAULT '{}',
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(step_id, persona_id)
);
CREATE INDEX IF NOT EXISTS idx_nc_spr_step ON nc_step_persona_responses(step_id);

-- ── Vendor Stencil Libraries (Cisco, Juniper, AWS, Azure, Custom) ────────────
CREATE TABLE IF NOT EXISTS nc_stencil_libraries (
    id          TEXT PRIMARY KEY,
    vendor      TEXT NOT NULL,          -- cisco | juniper | aws | azure | custom
    name        TEXT NOT NULL,
    category    TEXT DEFAULT '',
    source_url  TEXT DEFAULT '',
    raw_format  TEXT DEFAULT 'vssx',    -- vssx | vss_zip | svg_pack | vsdx
    shape_count INTEGER DEFAULT 0,
    imported_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_nc_sl_vendor ON nc_stencil_libraries(vendor);

CREATE TABLE IF NOT EXISTS nc_stencil_shapes (
    id           TEXT PRIMARY KEY,
    library_id   TEXT NOT NULL REFERENCES nc_stencil_libraries(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    name_u       TEXT DEFAULT '',       -- internal/universal name (NameU in Visio)
    category     TEXT DEFAULT '',
    icon_data    TEXT,                  -- base64-encoded PNG or SVG bytes (may be NULL for text-only fallback)
    icon_type    TEXT DEFAULT 'png' @@CK14@@,
    metadata_json TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_nc_ss_library ON nc_stencil_shapes(library_id);
CREATE INDEX IF NOT EXISTS idx_nc_ss_name ON nc_stencil_shapes(name);

CREATE TABLE IF NOT EXISTS nc_ai_history (
    id           TEXT PRIMARY KEY,
    description  TEXT NOT NULL,
    short_desc   TEXT NOT NULL,
    node_count   INTEGER DEFAULT 0,
    edge_count   INTEGER DEFAULT 0,
    provider     TEXT DEFAULT '',
    is_migration INTEGER DEFAULT 0,
    graph_json   TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nc_ai_history_created ON nc_ai_history(created_at DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
    id           TEXT PRIMARY KEY,
    context_id   TEXT NOT NULL,
    turn_number  INTEGER NOT NULL,
    role         TEXT NOT NULL,
    content      TEXT NOT NULL,
    content_type TEXT,
    created_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_ncmsg_ctx  ON chat_messages(context_id);
CREATE INDEX IF NOT EXISTS idx_ncmsg_turn ON chat_messages(context_id, turn_number);

-- Subnet Calculator: history of CIDR calculations, deduped per project
CREATE TABLE IF NOT EXISTS nc_subnet_calc_history (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL REFERENCES nc_projects(id) ON DELETE CASCADE,
    cidr          TEXT NOT NULL,
    network_addr  TEXT,
    broadcast     TEXT,
    first_host    TEXT,
    last_host     TEXT,
    total_hosts   INTEGER,
    usable_hosts  INTEGER,
    prefix_len    INTEGER,
    subnet_mask   TEXT,
    wildcard_mask TEXT,
    address_family TEXT DEFAULT 'ipv4',
    ip_class      TEXT,
    notes         TEXT,
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(cidr, project_id)
);
CREATE INDEX IF NOT EXISTS idx_nc_subnet_calc_proj ON nc_subnet_calc_history(project_id);

-- Migration Phase Info Box Overrides (user-editable overrides for computed values)
CREATE TABLE IF NOT EXISTS nc_phase_infoboxes (
    id          TEXT PRIMARY KEY,
    topo_id     TEXT NOT NULL,
    phase_key   TEXT NOT NULL,       -- 'current', 'phase-1', 'phase-2', 'final'
    box_id      TEXT NOT NULL,       -- 'device-inventory', 'link-utilization', etc.
    override_json TEXT DEFAULT '{}', -- JSON: {rows: [{label, value, status}], color, title}
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(topo_id, phase_key, box_id)
);
CREATE INDEX IF NOT EXISTS idx_nc_phase_infoboxes_topo ON nc_phase_infoboxes(topo_id);

-- Consolidation Analysis Results (cached per topology)
CREATE TABLE IF NOT EXISTS nc_consolidation_analysis (
    id                   TEXT PRIMARY KEY,
    topo_id              TEXT NOT NULL UNIQUE,
    current_device_count INTEGER DEFAULT 0,
    final_device_count   INTEGER DEFAULT 0,
    devices_removed      INTEGER DEFAULT 0,
    rack_units_freed     INTEGER DEFAULT 0,
    power_saved_watts    INTEGER DEFAULT 0,
    capex_delta          REAL DEFAULT 0,
    opex_annual_delta    REAL DEFAULT 0,
    tco_3yr_delta        REAL DEFAULT 0,
    bw_increase_pct      REAL DEFAULT 0,
    spof_count_before    INTEGER DEFAULT 0,
    spof_count_after     INTEGER DEFAULT 0,
    stig_compliance_before REAL DEFAULT 0,
    stig_compliance_after  REAL DEFAULT 0,
    analysis_json        TEXT DEFAULT '{}',  -- full analysis dict
    created_at           TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at           TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_consolidation_topo ON nc_consolidation_analysis(topo_id);

-- Migration Hub: join table linking documents/runbooks/SOPs to specific phases
CREATE TABLE IF NOT EXISTS nc_phase_documents (
    id              TEXT PRIMARY KEY,
    phase_id        TEXT REFERENCES nc_migration_phases(id) ON DELETE CASCADE,
    project_id      TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    doc_source      TEXT NOT NULL
        @@CK15@@,
    doc_id          TEXT NOT NULL,   -- FK into nc_documents / ndc_runbooks / ndc_sops
    doc_title       TEXT,
    doc_type        TEXT,            -- mirrors type from source table for quick display
    relevance_note  TEXT,            -- why this doc is relevant to this phase
    display_order   INTEGER DEFAULT 0,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_phase_docs_phase ON nc_phase_documents(phase_id);
CREATE INDEX IF NOT EXISTS idx_nc_phase_docs_project ON nc_phase_documents(project_id);

-- CVE Advisory tracking (NQE-sourced + manual)
CREATE TABLE IF NOT EXISTS nc_advisories (
    id              TEXT PRIMARY KEY,
    cve_id          TEXT NOT NULL,
    vendor          TEXT NOT NULL DEFAULT '',
    severity        TEXT NOT NULL DEFAULT 'medium'
                        @@CK16@@,
    published_date  TEXT,
    total_devices   INTEGER DEFAULT 0,
    impacted_devices INTEGER DEFAULT 0,
    remediation_pct REAL DEFAULT 0.0,
    data_source     TEXT DEFAULT 'manual'
                        @@CK17@@,
    hitl_status     TEXT DEFAULT 'pending'
                        @@CK18@@,
    hitl_approved_by TEXT,
    hitl_approved_at TEXT,
    description     TEXT,
    remediation_guidance TEXT,
    status          TEXT DEFAULT 'open'
                        @@CK19@@,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_advisories_cve ON nc_advisories(cve_id);
CREATE INDEX IF NOT EXISTS idx_nc_advisories_severity ON nc_advisories(severity);
CREATE INDEX IF NOT EXISTS idx_nc_advisories_status ON nc_advisories(status);

-- POAM items (Plan of Action & Milestones)
CREATE TABLE IF NOT EXISTS nc_poam_items (
    id              TEXT PRIMARY KEY,
    poam_id         TEXT UNIQUE NOT NULL,
    advisory_id     TEXT REFERENCES nc_advisories(id),
    cve_id          TEXT,
    weakness        TEXT,
    control_id      TEXT,
    severity        TEXT DEFAULT 'medium'
                        @@CK20@@,
    affected_assets_json TEXT DEFAULT '[]',
    scheduled_completion TEXT,
    actual_completion    TEXT,
    status          TEXT DEFAULT 'open'
                        @@CK21@@,
    twin_validated  INTEGER DEFAULT 0,
    responsible_party TEXT,
    milestones_json TEXT DEFAULT '[]',
    resources       TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_poam_advisory ON nc_poam_items(advisory_id);
CREATE INDEX IF NOT EXISTS idx_nc_poam_status ON nc_poam_items(status);

-- Exception registry (ISSO/ISSM/AO approval chain)
CREATE TABLE IF NOT EXISTS nc_exceptions (
    id              TEXT PRIMARY KEY,
    device_id       TEXT,
    device_name     TEXT NOT NULL DEFAULT '',
    exception_type  TEXT NOT NULL DEFAULT 'risk-acceptance'
                        @@CK22@@,
    risk_level      TEXT DEFAULT 'medium'
                        @@CK23@@,
    justification   TEXT,
    expiry_date     TEXT,
    isso_approved   INTEGER DEFAULT 0,
    isso_approved_by TEXT,
    isso_approved_at TEXT,
    issm_approved   INTEGER DEFAULT 0,
    issm_approved_by TEXT,
    issm_approved_at TEXT,
    ao_approved     INTEGER DEFAULT 0,
    ao_approved_by  TEXT,
    ao_approved_at  TEXT,
    status          TEXT DEFAULT 'pending'
                        @@CK24@@,
    advisory_id     TEXT REFERENCES nc_advisories(id),
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_exceptions_status ON nc_exceptions(status);
CREATE INDEX IF NOT EXISTS idx_nc_exceptions_device ON nc_exceptions(device_id);

-- Remediation actions (append-only audit trail)
CREATE TABLE IF NOT EXISTS nc_remediation_actions (
    id              TEXT PRIMARY KEY,
    advisory_id     TEXT REFERENCES nc_advisories(id),
    device_id       TEXT,
    action_type     TEXT NOT NULL DEFAULT 'patch',
    performed_by    TEXT,
    notes           TEXT,
    result          TEXT DEFAULT 'pending'
                        @@CK25@@,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_remediation_advisory ON nc_remediation_actions(advisory_id);

-- HITL conflict resolutions
CREATE TABLE IF NOT EXISTS nc_conflict_resolutions (
    id              TEXT PRIMARY KEY,
    conflict_type   TEXT NOT NULL,
    detail          TEXT NOT NULL,
    severity        TEXT NOT NULL DEFAULT 'medium'
                        @@CK26@@,
    action          TEXT NOT NULL DEFAULT 'acknowledged'
                        @@CK27@@,
    note            TEXT DEFAULT '',
    resolved_by     TEXT DEFAULT '',
    resolved_at     TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_conflict_res_type ON nc_conflict_resolutions(conflict_type);
CREATE INDEX IF NOT EXISTS idx_nc_conflict_res_action ON nc_conflict_resolutions(action);

-- ─────────────────────────────────────────────────────────────────────────────
-- Migration 220: NQE advisory tables (SQLite fresh-install backfill)
-- These tables exist in migrations/220_nqe_advisory.sql for PostgreSQL.
-- ─────────────────────────────────────────────────────────────────────────────

-- Impact assessment results (APPEND-ONLY)
CREATE TABLE IF NOT EXISTS nc_advisory_assessments (
    id                          TEXT PRIMARY KEY,
    advisory_id                 TEXT REFERENCES nc_advisories(id),
    network_id                  TEXT,
    fwd_snapshot_id             TEXT,
    data_source                 TEXT NOT NULL DEFAULT 'icdev-internal'
                                    @@CK28@@,
    nql_total                   TEXT,
    nql_impacted                TEXT,
    nql_ai_generated            TEXT,
    nql_template_based          TEXT,
    total_devices               INTEGER,
    impacted_count              INTEGER,
    impacted_devices_json       TEXT,
    raw_response_total_json     TEXT,
    raw_response_impacted_json  TEXT,
    raw_response_hash           TEXT,
    ai_confidence               REAL,
    cross_validation_delta_pct  REAL,
    cross_validation_warning    INTEGER DEFAULT 0,
    approved_by                 TEXT,
    approved_at                 TEXT,
    created_at                  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_advisory_assessments_advisory
    ON nc_advisory_assessments(advisory_id);
CREATE INDEX IF NOT EXISTS idx_nc_advisory_assessments_created
    ON nc_advisory_assessments(created_at DESC);

-- NQE query cache (NOT append-only — TTL-expired rows prunable)
CREATE TABLE IF NOT EXISTS nc_nqe_cache (
    id          TEXT PRIMARY KEY,
    nql_hash    TEXT NOT NULL,
    network_id  TEXT,
    result_json TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    expires_at  TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_nc_nqe_cache_hash ON nc_nqe_cache(nql_hash);
CREATE INDEX IF NOT EXISTS idx_nc_nqe_cache_expires ON nc_nqe_cache(expires_at);

-- Full audit log (APPEND-ONLY — NIST AU)
CREATE TABLE IF NOT EXISTS nc_nqe_audit_log (
    id                  TEXT PRIMARY KEY,
    session_id          TEXT,
    user_session        TEXT,
    action              TEXT NOT NULL
                            @@CK29@@,
    input_text          TEXT,
    nql_generated       TEXT,
    fwd_snapshot_id     TEXT,
    data_source         TEXT,
    result_summary      TEXT,
    raw_response_hash   TEXT,
    confidence          REAL,
    advisory_id         TEXT,
    assessment_id       TEXT,
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_nqe_audit_advisory ON nc_nqe_audit_log(advisory_id);
CREATE INDEX IF NOT EXISTS idx_nc_nqe_audit_created  ON nc_nqe_audit_log(created_at DESC);

-- ─────────────────────────────────────────────────────────────────────────────
-- Migration 221: PVM — Predictive Vulnerability Management
-- APPEND-ONLY: nc_vuln_predictions, nc_patch_plans
-- Mutable: nc_attack_surface, nc_triage_queue, nc_maintenance_windows
-- ─────────────────────────────────────────────────────────────────────────────

-- Time-series risk scores per CVE (APPEND-ONLY)
CREATE TABLE IF NOT EXISTS nc_vuln_predictions (
    id                      TEXT PRIMARY KEY,
    advisory_id             TEXT NOT NULL,
    assessment_id           TEXT,
    risk_score_composite    REAL NOT NULL CHECK(risk_score_composite BETWEEN 0.0 AND 1.0),
    risk_score_30d          REAL NOT NULL CHECK(risk_score_30d BETWEEN 0.0 AND 1.0),
    risk_score_90d          REAL NOT NULL CHECK(risk_score_90d BETWEEN 0.0 AND 1.0),
    trend                   TEXT NOT NULL @@CK30@@,
    confidence              REAL NOT NULL CHECK(confidence BETWEEN 0.0 AND 1.0),
    cvss_base               REAL,
    exploit_weight          REAL,
    patch_lag_norm          REAL,
    impacted_trend          REAL,
    model_version           TEXT NOT NULL DEFAULT '1.0',
    predicted_at            TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at              TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_vuln_predictions_advisory
    ON nc_vuln_predictions(advisory_id);
CREATE INDEX IF NOT EXISTS idx_nc_vuln_predictions_predicted_at
    ON nc_vuln_predictions(predicted_at DESC);
CREATE INDEX IF NOT EXISTS idx_nc_vuln_predictions_risk
    ON nc_vuln_predictions(risk_score_composite DESC);

-- NQE-correlated attack surface per device×CVE (mutable — refreshed per run)
CREATE TABLE IF NOT EXISTS nc_attack_surface (
    id              TEXT PRIMARY KEY,
    device_id       TEXT,
    device_name     TEXT NOT NULL,
    ip              TEXT,
    cve_id          TEXT NOT NULL,
    advisory_id     TEXT,
    exposure_type   TEXT NOT NULL DEFAULT 'unknown'
                        @@CK31@@,
    reachable       INTEGER NOT NULL DEFAULT 0 CHECK(reachable IN (0,1)),
    bgp_exposed     INTEGER NOT NULL DEFAULT 0 CHECK(bgp_exposed IN (0,1)),
    criticality     INTEGER NOT NULL DEFAULT 3 CHECK(criticality BETWEEN 1 AND 5),
    surface_score   REAL NOT NULL CHECK(surface_score BETWEEN 0.0 AND 1.0),
    nqe_source      TEXT NOT NULL DEFAULT 'local_mapping'
                        @@CK32@@,
    nessus_scan_id  TEXT,
    assessed_at     TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_attack_surface_device ON nc_attack_surface(device_name);
CREATE INDEX IF NOT EXISTS idx_nc_attack_surface_cve    ON nc_attack_surface(cve_id);
CREATE INDEX IF NOT EXISTS idx_nc_attack_surface_score  ON nc_attack_surface(surface_score DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_nc_attack_surface_device_cve
    ON nc_attack_surface(device_name, cve_id);

-- Vulnerability triage queue (mutable — status transitions allowed)
CREATE TABLE IF NOT EXISTS nc_triage_queue (
    id                      TEXT PRIMARY KEY,
    advisory_id             TEXT NOT NULL,
    priority_score          REAL NOT NULL CHECK(priority_score BETWEEN 0.0 AND 1.0),
    kev_exploited           INTEGER NOT NULL DEFAULT 0 CHECK(kev_exploited IN (0,1)),
    asset_criticality_norm  REAL,
    network_exposure_norm   REAL,
    temporal_urgency        REAL,
    rank                    INTEGER,
    rationale_json          TEXT,
    status                  TEXT NOT NULL DEFAULT 'pending'
                                @@CK33@@,
    auto_approved           INTEGER NOT NULL DEFAULT 0 CHECK(auto_approved IN (0,1)),
    approved_by             TEXT,
    approved_at             TEXT,
    created_at              TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at              TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_triage_queue_advisory  ON nc_triage_queue(advisory_id);
CREATE INDEX IF NOT EXISTS idx_nc_triage_queue_status    ON nc_triage_queue(status);
CREATE INDEX IF NOT EXISTS idx_nc_triage_queue_priority  ON nc_triage_queue(priority_score DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_nc_triage_queue_advisory_unique
    ON nc_triage_queue(advisory_id);

-- Operator-configured maintenance windows (mutable)
CREATE TABLE IF NOT EXISTS nc_maintenance_windows (
    id                  TEXT PRIMARY KEY,
    site                TEXT NOT NULL,
    label               TEXT,
    start_utc           TEXT NOT NULL,
    end_utc             TEXT NOT NULL,
    recurrence          TEXT @@CK34@@,
    blackout_days_json  TEXT DEFAULT '[]',
    active              INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_maintenance_windows_site   ON nc_maintenance_windows(site);
CREATE INDEX IF NOT EXISTS idx_nc_maintenance_windows_active ON nc_maintenance_windows(active);

-- AI-generated patch schedules (APPEND-ONLY — immutable once created)
CREATE TABLE IF NOT EXISTS nc_patch_plans (
    id                      TEXT PRIMARY KEY,
    plan_id                 TEXT NOT NULL,
    batch_id                TEXT NOT NULL,
    advisory_id             TEXT,
    device_name             TEXT NOT NULL,
    action                  TEXT NOT NULL,
    scheduled_at            TEXT,
    maintenance_window_id   TEXT,
    blast_radius_json       TEXT,
    simulation_status       TEXT DEFAULT 'pending'
                                @@CK35@@,
    risk_reduction          REAL,
    approved_by             TEXT,
    created_at              TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_patch_plans_plan_id   ON nc_patch_plans(plan_id);
CREATE INDEX IF NOT EXISTS idx_nc_patch_plans_advisory  ON nc_patch_plans(advisory_id);
CREATE INDEX IF NOT EXISTS idx_nc_patch_plans_scheduled ON nc_patch_plans(scheduled_at);

-- ── Migration 222: PNA — Predictive Network Analytics ─────────────────────────

-- Device end-of-life / end-of-support risk predictions (APPEND-ONLY)
CREATE TABLE IF NOT EXISTS nc_eol_predictions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    device_name         TEXT NOT NULL,
    vendor              TEXT,
    model               TEXT,
    os_version          TEXT,
    eos_date            TEXT,
    eol_date            TEXT,
    days_remaining      INTEGER,
    has_active_cves     INTEGER NOT NULL DEFAULT 0 CHECK(has_active_cves IN (0,1)),
    active_cve_count    INTEGER NOT NULL DEFAULT 0,
    risk_score          REAL NOT NULL CHECK(risk_score BETWEEN 0.0 AND 1.0),
    risk_tier           TEXT NOT NULL DEFAULT 'medium'
                            @@CK36@@,
    nqe_source          TEXT NOT NULL DEFAULT 'local_mapping'
                            @@CK37@@,
    model_version       TEXT NOT NULL DEFAULT '1.0',
    predicted_at        TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_eol_predictions_device   ON nc_eol_predictions(device_name);
CREATE INDEX IF NOT EXISTS idx_nc_eol_predictions_risk     ON nc_eol_predictions(risk_score DESC);
CREATE INDEX IF NOT EXISTS idx_nc_eol_predictions_eos_date ON nc_eol_predictions(eos_date ASC);
CREATE INDEX IF NOT EXISTS idx_nc_eol_predictions_vendor   ON nc_eol_predictions(vendor);

-- BGP session event log — rolling window, pruned after 90 days (MUTABLE)
CREATE TABLE IF NOT EXISTS nc_bgp_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_key TEXT NOT NULL,
    device_name TEXT NOT NULL,
    peer_ip     TEXT NOT NULL,
    peer_asn    INTEGER,
    event_type  TEXT NOT NULL @@CK38@@,
    event_at    TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_bgp_events_session ON nc_bgp_events(session_key, event_at DESC);
CREATE INDEX IF NOT EXISTS idx_nc_bgp_events_device  ON nc_bgp_events(device_name, event_at DESC);
CREATE INDEX IF NOT EXISTS idx_nc_bgp_events_type    ON nc_bgp_events(event_type, event_at DESC);

-- BGP session instability forecasts (APPEND-ONLY)
CREATE TABLE IF NOT EXISTS nc_bgp_predictions (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    session_key          TEXT NOT NULL,
    device_name          TEXT NOT NULL,
    peer_ip              TEXT NOT NULL,
    peer_asn             INTEGER,
    stability_score      REAL NOT NULL CHECK(stability_score BETWEEN 0.0 AND 1.0),
    flap_count_24h       INTEGER NOT NULL DEFAULT 0,
    flap_count_7d        INTEGER NOT NULL DEFAULT 0,
    flap_risk            TEXT NOT NULL DEFAULT 'low'
                             @@CK39@@,
    route_count          INTEGER,
    session_state        TEXT,
    predicted_outage_hrs REAL,
    confidence           REAL NOT NULL CHECK(confidence BETWEEN 0.0 AND 1.0),
    model_version        TEXT NOT NULL DEFAULT '1.0',
    predicted_at         TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at           TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_bgp_predictions_session ON nc_bgp_predictions(session_key, predicted_at DESC);
CREATE INDEX IF NOT EXISTS idx_nc_bgp_predictions_device  ON nc_bgp_predictions(device_name);
CREATE INDEX IF NOT EXISTS idx_nc_bgp_predictions_risk    ON nc_bgp_predictions(stability_score ASC);

-- STIG/compliance baseline drift predictions (APPEND-ONLY)
CREATE TABLE IF NOT EXISTS nc_compliance_drift (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_name               TEXT NOT NULL,
    framework                 TEXT NOT NULL,
    last_compliant_score      REAL CHECK(last_compliant_score BETWEEN 0.0 AND 1.0),
    current_score             REAL NOT NULL CHECK(current_score BETWEEN 0.0 AND 1.0),
    drift_delta               REAL NOT NULL,
    drift_rate_per_day        REAL,
    failing_controls          INTEGER NOT NULL DEFAULT 0,
    critical_controls_failing INTEGER NOT NULL DEFAULT 0,
    predicted_fail_date       TEXT,
    days_to_failure           INTEGER,
    risk_score                REAL NOT NULL CHECK(risk_score BETWEEN 0.0 AND 1.0),
    risk_tier                 TEXT NOT NULL DEFAULT 'medium'
                                  @@CK40@@,
    assessed_at               TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at                TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_compliance_drift_device    ON nc_compliance_drift(device_name, assessed_at DESC);
CREATE INDEX IF NOT EXISTS idx_nc_compliance_drift_framework ON nc_compliance_drift(framework);
CREATE INDEX IF NOT EXISTS idx_nc_compliance_drift_risk      ON nc_compliance_drift(risk_score DESC);

-- Bandwidth / capacity exhaustion forecasts (APPEND-ONLY)
CREATE TABLE IF NOT EXISTS nc_capacity_predictions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    device_name         TEXT NOT NULL,
    interface_name      TEXT NOT NULL,
    interface_id        TEXT,
    current_util_pct    REAL NOT NULL CHECK(current_util_pct BETWEEN 0.0 AND 100.0),
    peak_util_pct       REAL CHECK(peak_util_pct BETWEEN 0.0 AND 100.0),
    avg_util_pct_7d     REAL,
    trend_slope         REAL NOT NULL,
    days_to_saturation  INTEGER,
    saturation_date     TEXT,
    confidence          REAL NOT NULL CHECK(confidence BETWEEN 0.0 AND 1.0),
    risk_score          REAL NOT NULL CHECK(risk_score BETWEEN 0.0 AND 1.0),
    risk_tier           TEXT NOT NULL DEFAULT 'low'
                            @@CK41@@,
    nqe_source          TEXT NOT NULL DEFAULT 'local_mapping',
    model_version       TEXT NOT NULL DEFAULT '1.0',
    predicted_at        TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_capacity_predictions_device      ON nc_capacity_predictions(device_name, interface_name, predicted_at DESC);
CREATE INDEX IF NOT EXISTS idx_nc_capacity_predictions_saturation  ON nc_capacity_predictions(days_to_saturation ASC);
CREATE INDEX IF NOT EXISTS idx_nc_capacity_predictions_risk        ON nc_capacity_predictions(risk_score DESC);

-- Pre-change failure probability scoring (APPEND-ONLY)
CREATE TABLE IF NOT EXISTS nc_change_risk (
    id                           INTEGER PRIMARY KEY AUTOINCREMENT,
    change_request_id            TEXT NOT NULL,
    device_name                  TEXT NOT NULL,
    action_type                  TEXT,
    failure_probability          REAL NOT NULL CHECK(failure_probability BETWEEN 0.0 AND 1.0),
    blast_radius_size            INTEGER NOT NULL DEFAULT 0,
    concurrent_change_count      INTEGER NOT NULL DEFAULT 0,
    maintenance_window_compliant INTEGER NOT NULL DEFAULT 1 CHECK(maintenance_window_compliant IN (0,1)),
    device_criticality           INTEGER NOT NULL DEFAULT 3 CHECK(device_criticality BETWEEN 1 AND 5),
    risk_factors_json            TEXT,
    risk_tier                    TEXT NOT NULL DEFAULT 'medium'
                                     @@CK42@@,
    simulation_verdict           TEXT,
    model_version                TEXT NOT NULL DEFAULT '1.0',
    predicted_at                 TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at                   TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_change_risk_change_request ON nc_change_risk(change_request_id);
CREATE INDEX IF NOT EXISTS idx_nc_change_risk_device         ON nc_change_risk(device_name, predicted_at DESC);
CREATE INDEX IF NOT EXISTS idx_nc_change_risk_probability    ON nc_change_risk(failure_probability DESC);

-- Vendor supply-chain risk aggregation (APPEND-ONLY)
CREATE TABLE IF NOT EXISTS nc_supply_chain_risk (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    vendor                TEXT NOT NULL,
    device_count          INTEGER NOT NULL DEFAULT 0,
    model_count           INTEGER NOT NULL DEFAULT 0,
    cve_count             INTEGER NOT NULL DEFAULT 0,
    kev_count             INTEGER NOT NULL DEFAULT 0,
    critical_cve_count    INTEGER NOT NULL DEFAULT 0,
    high_cve_count        INTEGER NOT NULL DEFAULT 0,
    risk_score            REAL NOT NULL CHECK(risk_score BETWEEN 0.0 AND 1.0),
    vendor_risk_rating    TEXT NOT NULL DEFAULT 'medium'
                              @@CK43@@,
    top_cves_json         TEXT,
    nqe_device_sample_json TEXT,
    model_version         TEXT NOT NULL DEFAULT '1.0',
    assessed_at           TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at            TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_supply_chain_risk_vendor ON nc_supply_chain_risk(vendor, assessed_at DESC);
CREATE INDEX IF NOT EXISTS idx_nc_supply_chain_risk_score  ON nc_supply_chain_risk(risk_score DESC);
CREATE INDEX IF NOT EXISTS idx_nc_supply_chain_risk_kev    ON nc_supply_chain_risk(kev_count DESC);

-- ── Config Review Assistant ─────────────────────────────────────────────────
-- These two tables were read by tools/iqe/adapters/ndc.py and by the
-- /network/config-review page, and referenced by migration 211's comments, but
-- had no DDL anywhere: only the test fixture created them. init_db therefore
-- never made them, so the feature could not persist a review.
--
-- config_text_hash, not config_text: a device configuration is sensitive and
-- the review only needs to detect that the same config was submitted again.
CREATE TABLE IF NOT EXISTS nc_config_reviews (
    id                TEXT PRIMARY KEY,
    title             TEXT,
    vendor            TEXT,
    role_key          TEXT,
    answers_json      TEXT DEFAULT '{}',
    config_text_hash  TEXT,
    status            TEXT DEFAULT 'pending',
    result_json       TEXT DEFAULT '{}',
    created_at        TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at        TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_config_reviews_created ON nc_config_reviews(created_at DESC);

CREATE TABLE IF NOT EXISTS nc_config_review_findings (
    id                    TEXT PRIMARY KEY,
    review_id             TEXT REFERENCES nc_config_reviews(id) ON DELETE CASCADE,
    category              TEXT,
    severity              TEXT,
    title                 TEXT,
    detail                TEXT,
    remediation           TEXT,
    sample_config_snippet TEXT,
    references_json       TEXT DEFAULT '[]',
    created_at            TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_nc_config_review_findings_review ON nc_config_review_findings(review_id);
"""
