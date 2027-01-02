"""Network canvas DDL template, part 1 of 2 (``@@CK<n>@@`` markers unrendered).

Imported by ``init_db``, which is the entry point; do not import this directly.
"""

SCHEMA_PART_1 = """
CREATE TABLE IF NOT EXISTS topologies (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT,
    graph_json  TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    template_id TEXT,
    classification TEXT DEFAULT 'public',
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_templates (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    category      TEXT,
    description   TEXT,
    graph_json    TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    thumbnail_svg TEXT,
    tags          TEXT DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS nc_template_docs (
    id            TEXT PRIMARY KEY,
    template_id   TEXT NOT NULL,
    doc_type      TEXT NOT NULL DEFAULT 'sop',
    title         TEXT NOT NULL,
    body_markdown TEXT NOT NULL DEFAULT '',
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (template_id) REFERENCES nc_templates(id)
);

-- Named nc_simulation_results, not simulation_results: the unprefixed name
-- belongs to the Digital Program Twin (tools/simulation/*, declared in
-- tools/db/init_icdev_db.py with a completely different shape). Both used
-- CREATE TABLE IF NOT EXISTS, so in the shared PostgreSQL database whichever
-- init ran first silently took the name from the other. See migration
-- 327_nc_simulation_results_rename.
CREATE TABLE IF NOT EXISTS nc_simulation_results (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    sim_type    TEXT NOT NULL,
    input_json  TEXT DEFAULT '{}',
    result_json TEXT DEFAULT '{}',
    ran_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_objects (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    object_type TEXT NOT NULL,
    label       TEXT,
    config_json TEXT DEFAULT '{}',
    pos_x       REAL DEFAULT 0,
    pos_y       REAL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS nc_audit (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    action      TEXT NOT NULL,
    entity_type TEXT,
    entity_id   TEXT,
    details     TEXT,
    user_id     TEXT,
    classification TEXT DEFAULT 'CUI // SP-CTI',
    ts          TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_circuits (
    id TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    circuit_id TEXT NOT NULL,
    carrier TEXT,
    circuit_type TEXT,
    bandwidth TEXT,
    handoff_a TEXT,
    handoff_z TEXT,
    customer TEXT,
    site TEXT,
    monthly_cost_usd REAL DEFAULT 0,
    contract_start TEXT,
    contract_end TEXT,
    sla_uptime_pct REAL DEFAULT 99.9,
    install_status TEXT DEFAULT 'planned',
    notes TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_customers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    customer_type TEXT DEFAULT 'customer',
    contact_name TEXT,
    contact_email TEXT,
    contract_ref TEXT,
    notes TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_sites (
    id TEXT PRIMARY KEY,
    customer_id TEXT REFERENCES nc_customers(id),
    name TEXT NOT NULL,
    address TEXT,
    city TEXT,
    state TEXT,
    country TEXT DEFAULT 'US',
    site_type TEXT DEFAULT 'office',
    classification TEXT DEFAULT 'public',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_ipam_blocks (
    id TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    network TEXT NOT NULL,
    address_family TEXT DEFAULT 'ipv4',   -- ipv4, ipv6
    vlan_id INTEGER,
    vrf TEXT DEFAULT 'global',
    description TEXT,
    site_id TEXT,
    gateway TEXT,
    gateway_v6 TEXT,                      -- IPv6 gateway
    utilization_pct REAL DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_cables (
    id TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    cable_id TEXT NOT NULL,
    cable_type TEXT,
    src_device TEXT,
    src_port TEXT,
    dst_device TEXT,
    dst_port TEXT,
    patch_panel TEXT,
    length_m REAL,
    status TEXT DEFAULT 'active',
    notes TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_cross_connects (
    id TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    xconn_id TEXT NOT NULL,
    facility TEXT,
    meet_me_room TEXT,
    src_device TEXT,
    src_port TEXT,
    dst_device TEXT,
    dst_port TEXT,
    media_type TEXT DEFAULT 'SMF',
    bandwidth TEXT,
    provider_a TEXT,
    provider_z TEXT,
    loa_status TEXT DEFAULT 'pending',
    monthly_cost_usd REAL DEFAULT 0,
    install_date TEXT,
    status TEXT DEFAULT 'planned',
    notes TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_versions (
    id TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    version_num INTEGER NOT NULL,
    label TEXT,
    phase TEXT,
    graph_json TEXT NOT NULL,
    created_by TEXT,
    notes TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_compliance_checks (
    id TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    check_type TEXT NOT NULL,
    passed INTEGER DEFAULT 0,
    failed INTEGER DEFAULT 0,
    findings_json TEXT DEFAULT '[]',
    ran_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Topology compliance profile (target regime + declared classification)
CREATE TABLE IF NOT EXISTS nc_compliance_profiles (
    id          TEXT PRIMARY KEY,
    topology_id TEXT UNIQUE REFERENCES topologies(id),
    regimes     TEXT DEFAULT '["fisma_high"]',  -- JSON array of active regime IDs
    classification TEXT DEFAULT 'CUI',          -- CUI, SECRET, TOP SECRET, PUBLIC
    environment TEXT DEFAULT 'IL4',             -- IL2, IL4, IL5, IL6
    auto_audit  INTEGER DEFAULT 1,             -- run audit on every save
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Persistent findings (tracked over time for trend analysis)
CREATE TABLE IF NOT EXISTS nc_compliance_findings (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    audit_id    TEXT REFERENCES nc_compliance_checks(id),
    rule_id     TEXT NOT NULL,                 -- e.g. NET-ENC-001
    regime      TEXT NOT NULL,                 -- fisma_high, stig, fips, zta, cjis, icd503, cnss1253
    severity    TEXT DEFAULT 'CAT2',           -- CAT1, CAT2, CAT3
    title       TEXT NOT NULL,
    description TEXT,
    affected_entity TEXT,                      -- node/edge ID or label
    affected_type TEXT,                        -- node, edge, topology
    status      TEXT DEFAULT 'open',           -- open, remediated, accepted_risk, false_positive
    fix_action  TEXT,                          -- JSON: {action, params} for one-click fix
    remediated_at TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Projects: group multiple topologies, circuits, IPAM under one engagement
CREATE TABLE IF NOT EXISTS nc_projects (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    customer_id TEXT REFERENCES nc_customers(id),
    description TEXT,
    status      TEXT DEFAULT 'draft',  -- draft, in_review, approved, deployed, archived
    owner       TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Link topologies to projects (many-to-many)
CREATE TABLE IF NOT EXISTS nc_project_topologies (
    project_id  TEXT REFERENCES nc_projects(id),
    topology_id TEXT REFERENCES topologies(id),
    PRIMARY KEY (project_id, topology_id)
);

-- CSP Group Containers (nestable visual containers)
CREATE TABLE IF NOT EXISTS nc_groups (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    parent_id   TEXT,                   -- NULL = top-level, else nested inside parent group
    csp         TEXT,                   -- aws, azure, gcp, oci, ibm, custom
    group_type  TEXT DEFAULT 'full',    -- full (with components), outline (high-level only)
    label       TEXT NOT NULL,
    description TEXT,
    auto_nodes_json TEXT DEFAULT '[]',  -- auto-populated node IDs when group_type=full
    pos_x       REAL DEFAULT 0,
    pos_y       REAL DEFAULT 0,
    width       REAL DEFAULT 400,
    height      REAL DEFAULT 300,
    color       TEXT,                   -- override color (default from CSP)
    collapsed   INTEGER DEFAULT 0,     -- 1 = collapsed (hide children)
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Monte Carlo simulation scenarios
CREATE TABLE IF NOT EXISTS nc_mc_scenarios (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    name        TEXT NOT NULL,
    scenario_type TEXT DEFAULT 'random', -- random, named, circuit_change
    description TEXT,
    config_json TEXT DEFAULT '{}',       -- iterations, failure_probs, named_failures, etc.
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Monte Carlo simulation runs (each run = N iterations)
CREATE TABLE IF NOT EXISTS nc_mc_runs (
    id          TEXT PRIMARY KEY,
    scenario_id TEXT REFERENCES nc_mc_scenarios(id),
    topology_id TEXT REFERENCES topologies(id),
    iterations  INTEGER DEFAULT 1000,
    result_json TEXT DEFAULT '{}',       -- risk_score, confidence_intervals, cascading_effects, etc.
    ai_recommendations TEXT,             -- AI-generated resilience recommendations
    ran_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Backup registry (point-in-time restore)
CREATE TABLE IF NOT EXISTS nc_backups (
    id          TEXT PRIMARY KEY,
    backup_type TEXT DEFAULT 'manual',   -- manual, scheduled
    file_path   TEXT NOT NULL,
    file_size_bytes INTEGER DEFAULT 0,
    includes_json TEXT DEFAULT '[]',      -- ["icdev.db", "network_canvas.db", "args/", ...]
    notes       TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ATO Package artifacts generated from topology regions
CREATE TABLE IF NOT EXISTS nc_ato_packages (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    region_id   TEXT,                   -- NULL = full topology, else nc_groups.id
    system_name TEXT NOT NULL,
    classification TEXT DEFAULT 'CUI',
    regimes     TEXT DEFAULT '["fisma_high","stig"]',  -- JSON array
    package_json TEXT NOT NULL DEFAULT '{}',            -- full generated package
    summary_json TEXT NOT NULL DEFAULT '{}',            -- readiness summary
    overall_readiness TEXT DEFAULT 'RED',               -- GREEN, YELLOW, RED
    stig_pass_rate REAL DEFAULT 0,
    compliance_score REAL DEFAULT 0,
    created_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- R36: nc_users (NC-GAP-001) removed -- it was never read by any code, and
-- init_db seeded it with admin/admin; migration 20261207025944_drop_nc_users drops it.

-- STIG XCCDF/CKL import records (links external scan results to topology devices)
CREATE TABLE IF NOT EXISTS nc_stig_imports (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    filename    TEXT NOT NULL,
    format      TEXT NOT NULL,           -- ckl, xccdf
    stig_name   TEXT,
    stig_version TEXT,
    total_hosts INTEGER DEFAULT 0,
    matched_hosts INTEGER DEFAULT 0,
    result_json TEXT DEFAULT '{}',       -- full match/color result
    imported_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Security Boundary Auto-Fencing (enclave zones drawn around devices)
CREATE TABLE IF NOT EXISTS nc_boundaries (
    id              TEXT PRIMARY KEY,
    topology_id     TEXT REFERENCES topologies(id),
    label           TEXT NOT NULL DEFAULT 'Enclave',
    classification  TEXT DEFAULT 'CUI',           -- CUI, SECRET, TOP SECRET, PUBLIC
    color           TEXT DEFAULT '#e94560',        -- zone border/fill color
    fill_opacity    REAL DEFAULT 0.08,
    node_ids        TEXT DEFAULT '[]',             -- JSON array of contained node IDs
    stig_tags       TEXT DEFAULT '[]',             -- JSON array of auto-generated STIG boundary tags
    pos_x           REAL DEFAULT 0,
    pos_y           REAL DEFAULT 0,
    width           REAL DEFAULT 400,
    height          REAL DEFAULT 300,
    snap_grid       INTEGER DEFAULT 10,            -- snap-to-grid size
    notes           TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Intent-Based Validation: user-defined constraint policies
CREATE TABLE IF NOT EXISTS nc_intent_policies (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    name        TEXT NOT NULL,
    description TEXT,
    is_active   INTEGER DEFAULT 1,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Individual constraints within an intent policy
CREATE TABLE IF NOT EXISTS nc_intent_constraints (
    id          TEXT PRIMARY KEY,
    policy_id   TEXT REFERENCES nc_intent_policies(id),
    constraint_type TEXT NOT NULL,  -- bandwidth, redundancy, isolation, latency, encryption, custom
    severity    TEXT DEFAULT 'CAT2',  -- CAT1, CAT2, CAT3
    rule_json   TEXT NOT NULL DEFAULT '{}',
    description TEXT,
    is_active   INTEGER DEFAULT 1,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Validation run results against intent policies
CREATE TABLE IF NOT EXISTS nc_intent_validations (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    policy_id   TEXT REFERENCES nc_intent_policies(id),
    total_constraints INTEGER DEFAULT 0,
    passed      INTEGER DEFAULT 0,
    failed      INTEGER DEFAULT 0,
    violations_json TEXT DEFAULT '[]',
    ran_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Change Request Markup Mode — CAB review workflow
CREATE TABLE IF NOT EXISTS nc_change_requests (
    id              TEXT PRIMARY KEY,
    topology_id     TEXT REFERENCES topologies(id),
    title           TEXT NOT NULL,
    description     TEXT,
    status          TEXT DEFAULT 'draft',  -- draft|submitted|approved|rejected|withdrawn
    submitter_name  TEXT,
    submitted_at    TEXT,
    document_json   TEXT DEFAULT '{}',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_change_request_items (
    id              TEXT PRIMARY KEY,
    cr_id           TEXT REFERENCES nc_change_requests(id) ON DELETE CASCADE,
    topology_id     TEXT REFERENCES topologies(id),
    action_type     TEXT NOT NULL,  -- add|remove|modify
    entity_id       TEXT NOT NULL,  -- node/edge ID on canvas
    entity_type     TEXT DEFAULT 'node',  -- node|edge|group|boundary
    entity_label    TEXT,
    before_json     TEXT DEFAULT '{}',
    after_json      TEXT DEFAULT '{}',
    justification   TEXT,
    created_by      TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- NC-GAP-009: Classification on audit + immutability triggers
-- (classification column added inline above)

-- NC-GAP-013: Audit trail immutability triggers
-- NOTE: These triggers use SQLite-specific syntax (SELECT RAISE).
-- For PostgreSQL, equivalent triggers are created in init_db() via PL/pgSQL.

-- ── Diagram analysis ───────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_diagram_uploads (
    id          TEXT PRIMARY KEY,
    filename    TEXT NOT NULL,
    format      TEXT NOT NULL,
    file_path   TEXT NOT NULL,
    file_hash   TEXT NOT NULL,
    page_count  INTEGER DEFAULT 1,
    topology_id TEXT,
    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS nc_diagram_analyses (
    id                   TEXT PRIMARY KEY,
    upload_id            TEXT NOT NULL,
    industry             TEXT NOT NULL,
    frameworks_json      TEXT DEFAULT '[]',
    cloud_providers_json TEXT DEFAULT '[]',
    topology_mode        TEXT DEFAULT 'unknown',
    status               TEXT NOT NULL DEFAULT 'pending',
    result_json          TEXT DEFAULT '{}',
    created_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS nc_diagram_findings (
    id              TEXT PRIMARY KEY,
    analysis_id     TEXT NOT NULL,
    tab             TEXT NOT NULL,
    severity        TEXT NOT NULL DEFAULT 'info',
    title           TEXT NOT NULL,
    detail          TEXT,
    remediation     TEXT,
    references_json TEXT DEFAULT '[]',
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ── NetBox IPAM Integration ────────────────────────────────────────────────

-- NetBox connection configuration (one row per canvas instance)
CREATE TABLE IF NOT EXISTS nc_netbox_config (
    id          TEXT PRIMARY KEY DEFAULT 'default',
    url         TEXT NOT NULL DEFAULT '',
    token       TEXT NOT NULL DEFAULT '',
    site_filter TEXT DEFAULT '',        -- optional site slug to limit pulls
    timeout_sec INTEGER DEFAULT 15,
    auto_sync   INTEGER DEFAULT 0,      -- 1 = sync on canvas load
    last_tested TEXT,                   -- ISO timestamp of last successful test
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Sync run history
CREATE TABLE IF NOT EXISTS nc_netbox_sync_log (
    id          TEXT PRIMARY KEY,
    direction   TEXT NOT NULL,          -- pull | push
    resource    TEXT NOT NULL,          -- devices | ips | vlans | racks | circuits | all
    topology_id TEXT REFERENCES topologies(id),
    status      TEXT DEFAULT 'ok',      -- ok | error
    records_in  INTEGER DEFAULT 0,      -- records received from NetBox
    records_out INTEGER DEFAULT 0,      -- records written to canvas
    error_msg   TEXT,
    ran_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Object ID mapping: NetBox ID ↔ canvas node ID
CREATE TABLE IF NOT EXISTS nc_netbox_objects (
    id              TEXT PRIMARY KEY,
    topology_id     TEXT REFERENCES topologies(id),
    netbox_id       INTEGER NOT NULL,
    netbox_resource TEXT NOT NULL,      -- device | ip-address | vlan | rack | circuit
    canvas_node_id  TEXT,               -- NULL until placed on canvas
    last_synced     TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Auto-discovery scan results
CREATE TABLE IF NOT EXISTS nc_discovery_scans (
    id              TEXT PRIMARY KEY,
    topology_id     TEXT REFERENCES topologies(id),  -- NULL if standalone scan
    name            TEXT NOT NULL,
    method          TEXT NOT NULL DEFAULT 'snmp',     -- snmp, ssh, ping
    targets         TEXT NOT NULL DEFAULT '[]',       -- JSON array of IPs/CIDRs
    config_json     TEXT DEFAULT '{}',                -- community, credentials ref, etc.
    status          TEXT DEFAULT 'pending',           -- pending, running, completed, failed
    devices_json    TEXT DEFAULT '[]',                -- full discovery records
    graph_json      TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
    stats_json      TEXT DEFAULT '{}',
    error           TEXT,
    started_at      TEXT,
    completed_at    TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Discovery diff results (as-designed vs as-built)
CREATE TABLE IF NOT EXISTS nc_discovery_diffs (
    id              TEXT PRIMARY KEY,
    scan_id         TEXT REFERENCES nc_discovery_scans(id),
    topology_id     TEXT REFERENCES topologies(id),
    diff_json       TEXT NOT NULL DEFAULT '{}',       -- full diff output
    drift_score     REAL DEFAULT 0,                   -- 0-100 percentage
    matched         INTEGER DEFAULT 0,
    designed_only   INTEGER DEFAULT 0,
    discovered_only INTEGER DEFAULT 0,
    with_drift      INTEGER DEFAULT 0,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── P3: Project Milestones ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_project_milestones (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    due_date    TEXT,              -- ISO date (YYYY-MM-DD)
    status      TEXT DEFAULT 'pending',  -- pending, in_progress, completed, missed
    predecessor_id TEXT,           -- dependency: must complete before this one
    notes       TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── P3: Project Notes / Comments ──────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_project_notes (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    author      TEXT,
    body        TEXT NOT NULL,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── P3: Tags (polymorphic — projects and topologies) ──────────────────────
CREATE TABLE IF NOT EXISTS nc_tags (
    id          TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,     -- project, topology
    entity_id   TEXT NOT NULL,
    tag         TEXT NOT NULL,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(entity_type, entity_id, tag)
);

-- ── P3: Project Templates (save reusable project structures) ──────────────
CREATE TABLE IF NOT EXISTS nc_project_templates (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT,
    structure_json TEXT NOT NULL DEFAULT '{}',  -- snapshot of project + topos
    created_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Phase A: Review Board Pipeline ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_review_boards (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    short_name  TEXT NOT NULL,
    description TEXT,
    required_for_status TEXT,
    is_optional INTEGER DEFAULT 0,    -- 0 = required, 1 = optional (team decides)
    sort_order  INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_board_reviews (
    id              TEXT PRIMARY KEY,
    project_id      TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    board_id        TEXT REFERENCES nc_review_boards(id),
    phase           INTEGER DEFAULT 1,
    status          TEXT DEFAULT 'pending',
    scheduled_date  TEXT,
    presented_date  TEXT,
    decision        TEXT,
    decision_notes  TEXT,
    conditions      TEXT DEFAULT '[]',
    reviewer_names  TEXT DEFAULT '[]',
    package_json    TEXT DEFAULT '{}',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_safe_bridge (
    id              TEXT PRIMARY KEY,
    project_id      TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    session_id      TEXT,
    safe_feature_id TEXT,
    roi_json        TEXT DEFAULT '{}',
    justification   TEXT,
    alternatives    TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_project_phases (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    phase_num   INTEGER NOT NULL,
    phase_name  TEXT NOT NULL,
    status      TEXT DEFAULT 'pending',
    entered_at  TEXT,
    completed_at TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Charts Data (P2) ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_compliance_history (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    compliance_pct INTEGER,
    open_findings INTEGER DEFAULT 0,
    cat1_count  INTEGER DEFAULT 0,
    recorded_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Alert Thresholds (P1) ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_alert_rules (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    metric      TEXT NOT NULL,            -- peering_utilization, compliance_pct, eol_months, port_utilization, power_pct, rack_utilization
    operator    TEXT DEFAULT 'gt',        -- gt, lt, eq, gte, lte
    threshold   REAL NOT NULL,
    severity    TEXT DEFAULT 'warning',   -- info, warning, critical
    enabled     INTEGER DEFAULT 1,
    created_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_alert_events (
    id          TEXT PRIMARY KEY,
    rule_id     TEXT REFERENCES nc_alert_rules(id),
    rule_name   TEXT,
    severity    TEXT,
    message     TEXT NOT NULL,
    entity_type TEXT,
    entity_id   TEXT,
    acknowledged INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Favorites/Pinned Views (P2) ──────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_favorites (
    id          TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,            -- project, topology, peering
    entity_id   TEXT NOT NULL,
    label       TEXT,
    user_id     TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(entity_type, entity_id, user_id)
);

-- ── Peering Agreements ────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_peering_agreements (
    id              TEXT PRIMARY KEY,
    peer_name       TEXT NOT NULL,
    peer_asn        TEXT,
    our_asn         TEXT,
    peering_type    TEXT DEFAULT 'settlement_free',  -- settlement_free, paid, transit, partial_transit
    routing_method  TEXT DEFAULT 'bgp',              -- bgp, static, ospf, isis, pbr, l2, none
    status          TEXT DEFAULT 'evaluation',       -- evaluation, negotiation, agreement_signed, technical_design, implemented, operational, decommissioned
    purpose         TEXT,                            -- business reason
    purpose_category TEXT DEFAULT 'connectivity',    -- connectivity, cost_optimization, redundancy, cloud_onramp, customer, partner, regulatory, content_delivery
    business_justification TEXT,
    locations       TEXT DEFAULT '[]',               -- JSON: IXPs/facilities
    port_speed      TEXT,                            -- 1G, 10G, 100G
    contract_start  TEXT,
    contract_end    TEXT,
    monthly_cost    REAL DEFAULT 0,
    traffic_commit  TEXT,                            -- e.g., "10Gbps commit"
    ratio_limit     TEXT,                            -- e.g., "2:1 max"
    sla_latency_ms  REAL,
    sla_packet_loss REAL,
    sla_uptime_pct  REAL DEFAULT 99.9,
    noc_contact     TEXT,
    noc_email       TEXT,
    noc_phone       TEXT,
    legal_entity    TEXT,
    notes           TEXT,
    project_id      TEXT REFERENCES nc_projects(id),
    -- R22b: our side's organisation, and who approved for each party (a member
    -- of that party's organisation, tools/network/org_membership.py)
    our_org         TEXT DEFAULT '',
    our_approver_id TEXT,
    peer_approver_id TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_peering_sessions (
    id              TEXT PRIMARY KEY,
    agreement_id    TEXT REFERENCES nc_peering_agreements(id) ON DELETE CASCADE,
    location        TEXT NOT NULL,                   -- IXP name or facility
    routing_method  TEXT DEFAULT 'bgp',              -- bgp, static, ospf, isis, l2
    our_ip          TEXT,
    peer_ip         TEXT,
    our_ipv6        TEXT,
    peer_ipv6       TEXT,
    our_asn         TEXT,
    peer_asn        TEXT,
    prefix_limit    INTEGER,
    md5_enabled     INTEGER DEFAULT 0,
    local_pref      INTEGER,
    med             INTEGER,
    communities     TEXT DEFAULT '[]',               -- JSON
    static_routes   TEXT DEFAULT '[]',               -- JSON: [{prefix, next_hop}] for static routing
    status          TEXT DEFAULT 'planned',           -- planned, configured, up, down, decommissioned
    port_speed      TEXT,
    notes           TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Partner Registry ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_partners (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    partner_type     TEXT NOT NULL DEFAULT 'isp'
                         @@CK1@@,
    asn              INTEGER,
    noc_email        TEXT DEFAULT '',
    noc_phone        TEXT DEFAULT '',
    legal_entity     TEXT DEFAULT '',
    contract_manager TEXT DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'active'
                         @@CK2@@,
    notes            TEXT DEFAULT '',
    classification   TEXT DEFAULT 'CUI',
    created_at       TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at       TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_nc_partners_status ON nc_partners(status);
CREATE INDEX IF NOT EXISTS idx_nc_partners_asn    ON nc_partners(asn);

-- ── Agreement Amendments (APPEND-ONLY) ────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_agreement_amendments (
    id               TEXT PRIMARY KEY,
    agreement_id     TEXT NOT NULL REFERENCES nc_peering_agreements(id) ON DELETE CASCADE,
    amendment_number INTEGER NOT NULL DEFAULT 1,
    changes_json     TEXT NOT NULL DEFAULT '{}',
    amended_by       TEXT NOT NULL DEFAULT '',
    reason           TEXT DEFAULT '',
    effective_date   TEXT DEFAULT '',
    classification   TEXT DEFAULT 'CUI',
    created_at       TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_nc_agreement_amendments_agreement ON nc_agreement_amendments(agreement_id);

CREATE TABLE IF NOT EXISTS nc_peering_traffic (
    id              TEXT PRIMARY KEY,
    session_id      TEXT REFERENCES nc_peering_sessions(id) ON DELETE CASCADE,
    inbound_mbps    REAL DEFAULT 0,
    outbound_mbps   REAL DEFAULT 0,
    ratio           REAL DEFAULT 1.0,                -- inbound/outbound
    measurement     TEXT DEFAULT 'peak',              -- peak, average, 95th
    measured_at     TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_peering_evaluations (
    id              TEXT PRIMARY KEY,
    peer_name       TEXT NOT NULL,
    peer_asn        TEXT,
    traffic_volume  REAL DEFAULT 0,                  -- Mbps exchanged via transit today
    geographic_overlap TEXT DEFAULT 'medium',          -- low, medium, high
    noc_quality     TEXT DEFAULT 'unknown',            -- poor, fair, good, excellent, unknown
    network_capacity TEXT DEFAULT 'unknown',
    prefix_count    INTEGER DEFAULT 0,
    peering_policy  TEXT,                             -- open, selective, restrictive
    score           REAL DEFAULT 0,                   -- auto-computed
    recommendation  TEXT DEFAULT 'evaluate',           -- peer, defer, decline
    notes           TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Capacity Planning (Port/Slot/Fiber/Circuit) ──────────────────────────
CREATE TABLE IF NOT EXISTS nc_port_inventory (
    id              TEXT PRIMARY KEY,
    device_label    TEXT NOT NULL,
    topology_id     TEXT REFERENCES topologies(id),
    total_ports     INTEGER DEFAULT 0,
    used_ports      INTEGER DEFAULT 0,
    port_breakdown  TEXT DEFAULT '{}',               -- JSON: {"1G": {total:24, used:18}, "10G": {total:4, used:2}}
    last_updated    TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_module_inventory (
    id              TEXT PRIMARY KEY,
    device_label    TEXT NOT NULL,
    topology_id     TEXT REFERENCES topologies(id),
    slot_number     TEXT NOT NULL,
    module_type     TEXT,                            -- empty, 4x10G, 2x100G, 48x1G, etc.
    is_empty        INTEGER DEFAULT 1,
    compatible_modules TEXT DEFAULT '[]',             -- JSON: what can go in this slot
    notes           TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_fiber_inventory (
    id              TEXT PRIMARY KEY,
    path_name       TEXT NOT NULL,                   -- e.g., "DC-East to DC-West"
    path_a          TEXT,                            -- site/facility A
    path_z          TEXT,                            -- site/facility Z
    fiber_type      TEXT DEFAULT 'SMF',              -- SMF, MMF
    total_strands   INTEGER DEFAULT 0,
    lit_strands     INTEGER DEFAULT 0,
    available_strands INTEGER DEFAULT 0,
    total_lambdas   INTEGER DEFAULT 0,               -- DWDM wavelengths
    active_lambdas  INTEGER DEFAULT 0,
    available_lambdas INTEGER DEFAULT 0,
    per_lambda_gbps REAL DEFAULT 100,                -- capacity per wavelength
    conduit_ducts   INTEGER DEFAULT 0,
    conduit_used    INTEGER DEFAULT 0,
    diverse_path    INTEGER DEFAULT 0,               -- 1 = confirmed physically diverse
    notes           TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_carrier_availability (
    id              TEXT PRIMARY KEY,
    carrier         TEXT NOT NULL,
    path_name       TEXT,                            -- same path reference as fiber_inventory
    service_type    TEXT,                            -- DIA, MPLS, wavelength, dark_fiber, Ethernet
    available_bandwidth TEXT,                         -- e.g., "up to 100G"
    lead_time_days  INTEGER DEFAULT 30,
    monthly_cost_est REAL DEFAULT 0,
    contract_term   TEXT,                            -- e.g., "12 months"
    notes           TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Facilities / DCIM ────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_facilities (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    facility_type   TEXT DEFAULT 'datacenter',        -- datacenter, colo, office, pop, hub
    address         TEXT,
    city            TEXT,
    state           TEXT,
    country         TEXT DEFAULT 'US',
    operator        TEXT,                            -- Equinix, QTS, CyrusOne, self-operated
    total_racks     INTEGER DEFAULT 0,
    used_racks      INTEGER DEFAULT 0,
    total_power_kw  REAL DEFAULT 0,
    used_power_kw   REAL DEFAULT 0,
    total_cooling_tons REAL DEFAULT 0,
    used_cooling_tons REAL DEFAULT 0,
    ups_capacity_kva REAL DEFAULT 0,
    ups_load_kva    REAL DEFAULT 0,
    ups_runtime_min REAL DEFAULT 15,
    generator_kw    REAL DEFAULT 0,
    generator_load_kw REAL DEFAULT 0,
    generator_fuel_hours REAL DEFAULT 0,
    notes           TEXT,
    created_by      TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_racks (
    id              TEXT PRIMARY KEY,
    facility_id     TEXT REFERENCES nc_facilities(id) ON DELETE CASCADE,
    rack_name       TEXT NOT NULL,                   -- e.g., "Row-A Rack-12"
    total_ru        INTEGER DEFAULT 42,
    used_ru         INTEGER DEFAULT 0,
    reserved_ru     INTEGER DEFAULT 0,
    power_circuit_a TEXT,                            -- PDU A feed
    power_circuit_b TEXT,                            -- PDU B feed
    max_power_kw    REAL DEFAULT 5.0,
    current_power_kw REAL DEFAULT 0,
    weight_capacity_lbs REAL DEFAULT 2500,
    current_weight_lbs REAL DEFAULT 0,
    notes           TEXT,
    created_by      TEXT,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── NDC Case Workflow (Phase 4) ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nc_case_workflows (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    current_state TEXT DEFAULT 'concept',
    lifecycle_json TEXT NOT NULL,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_case_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id TEXT REFERENCES nc_case_workflows(id),
    from_state  TEXT NOT NULL,
    to_state    TEXT NOT NULL,
    changed_by  TEXT,
    comment     TEXT,
    changed_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Device Command Profiles (Phase 2 Network Intelligence) ───────────────
CREATE TABLE IF NOT EXISTS nc_device_profiles (
    id          TEXT PRIMARY KEY,
    vendor      TEXT NOT NULL,
    platform    TEXT NOT NULL,           -- IOS, IOS-XE, NX-OS, EOS, JunOS, PAN-OS, FortiOS, etc.
    description TEXT,
    commands_json TEXT NOT NULL DEFAULT '{}',  -- {command_name: {command, parser, timeout_sec}}
    is_builtin  INTEGER DEFAULT 0,
    created_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_hardware_profiles (
    id                  TEXT PRIMARY KEY,
    vendor              TEXT NOT NULL,
    model               TEXT NOT NULL,
    model_family        TEXT,
    device_type         TEXT NOT NULL,
    form_factor         TEXT DEFAULT 'rack',
    rack_units          INTEGER DEFAULT 1,
    weight_kg           REAL,
    depth_mm            INTEGER,
    width_mm            INTEGER,
    height_mm           INTEGER,
    power_typical_w     INTEGER,
    power_max_w         INTEGER,
    psu_count           INTEGER DEFAULT 2,
    psu_type            TEXT,
    operating_temp_min_c INTEGER DEFAULT 0,
    operating_temp_max_c INTEGER DEFAULT 40,
    humidity_min_pct    INTEGER DEFAULT 10,
    humidity_max_pct    INTEGER DEFAULT 85,
    airflow_direction   TEXT,
    altitude_max_m      INTEGER DEFAULT 3000,
    acoustic_dba        REAL,
    throughput_gbps     REAL,
    pps_mpps            REAL,
    routing_table_size  INTEGER,
    arp_table_size      INTEGER,
    mac_table_size      INTEGER,
    nat_sessions        INTEGER,
    vpn_tunnels         INTEGER,
    vlan_count          INTEGER,
    ports_json          TEXT DEFAULT '[]',
    components_json     TEXT DEFAULT '[]',
    mgmt_ports_json     TEXT DEFAULT '[]',
    os_options          TEXT DEFAULT '[]',
    license_model       TEXT,
    eol_date            TEXT,
    eos_date            TEXT,
    replacement_cost    REAL,
    annual_maintenance_pct REAL DEFAULT 0.15,
    datasheet_url       TEXT,
    image_url           TEXT,
    tags                TEXT DEFAULT '[]',
    is_builtin          INTEGER DEFAULT 0,
    created_by          TEXT,
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(vendor, model)
);

CREATE TABLE IF NOT EXISTS nc_naming_conventions (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    description     TEXT,
    pattern         TEXT NOT NULL,
    fields_json     TEXT NOT NULL DEFAULT '[]',
    separator       TEXT DEFAULT '',
    max_length      INTEGER DEFAULT 63,
    case_rule       TEXT DEFAULT 'upper',
    example         TEXT,
    is_builtin      INTEGER DEFAULT 0,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_naming_sequences (
    id              TEXT PRIMARY KEY,
    convention_id   TEXT REFERENCES nc_naming_conventions(id),
    scope_key       TEXT NOT NULL,
    topology_id     TEXT,
    current_value   INTEGER DEFAULT 0,
    UNIQUE(convention_id, scope_key, topology_id)
);

CREATE TABLE IF NOT EXISTS nc_discovery_configs (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    profile_id      TEXT REFERENCES nc_device_profiles(id),
    targets         TEXT NOT NULL DEFAULT '[]',  -- JSON array of IPs/CIDRs
    credential_ref  TEXT,                        -- reference to credential store (never plaintext)
    method          TEXT DEFAULT 'ssh',           -- ssh, snmp, ping
    read_only       INTEGER DEFAULT 1,            -- MUST be 1 for non-intrusive
    rate_limit_per_sec REAL DEFAULT 1.0,
    max_concurrent  INTEGER DEFAULT 5,
    timeout_per_cmd INTEGER DEFAULT 10,
    timeout_per_device INTEGER DEFAULT 60,
    hop_limit       INTEGER DEFAULT 2,
    max_devices     INTEGER DEFAULT 100,
    whitelist_subnets TEXT DEFAULT '[]',
    blacklist_subnets TEXT DEFAULT '[]',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_collected_configs (
    id          TEXT PRIMARY KEY,
    device_ip   TEXT NOT NULL,
    hostname    TEXT,
    profile_id  TEXT REFERENCES nc_device_profiles(id),
    command_name TEXT NOT NULL,
    output_text TEXT NOT NULL,
    parsed_json TEXT DEFAULT '{}',
    collected_at TEXT DEFAULT CURRENT_TIMESTAMP,
    topology_id TEXT REFERENCES topologies(id)
);

-- ── Innovation Flywheel (Phase 7 Network Intelligence) ───────────────────
CREATE TABLE IF NOT EXISTS nc_innovation_ideas (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT,
    category    TEXT DEFAULT 'improvement', -- improvement, cost_reduction, security, automation, new_capability
    submitted_by TEXT,
    impact_score INTEGER DEFAULT 0,         -- 1-10
    feasibility_score INTEGER DEFAULT 0,    -- 1-10
    cost_score  INTEGER DEFAULT 0,          -- 1-10 (10 = cheapest)
    total_score REAL DEFAULT 0,             -- auto-computed weighted
    status      TEXT DEFAULT 'submitted',   -- submitted, under_review, approved, in_progress, completed, rejected
    project_id  TEXT REFERENCES nc_projects(id),
    votes       INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_tech_radar (
    id          TEXT PRIMARY KEY,
    technology  TEXT NOT NULL,
    ring        TEXT DEFAULT 'assess',      -- adopt, trial, assess, hold
    category    TEXT DEFAULT 'networking',   -- networking, security, cloud, automation, observability
    description TEXT,
    moved_from  TEXT,                        -- previous ring (for tracking movement)
    updated_by  TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_lessons_learned (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id),
    title       TEXT NOT NULL,
    category    TEXT DEFAULT 'technical',    -- technical, process, communication, tooling
    what_happened TEXT,
    root_cause  TEXT,
    lesson      TEXT,
    recommendation TEXT,
    submitted_by TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Tech Refresh (Phase 6 Network Intelligence) ──────────────────────────
CREATE TABLE IF NOT EXISTS nc_replacement_map (
    id          TEXT PRIMARY KEY,
    old_vendor  TEXT NOT NULL,
    old_model   TEXT NOT NULL,
    new_vendor  TEXT NOT NULL,
    new_model   TEXT NOT NULL,
    new_cost    REAL DEFAULT 0,
    migration_effort TEXT DEFAULT 'medium', -- low, medium, high
    notes       TEXT,
    is_builtin  INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_refresh_plans (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    device_label TEXT NOT NULL,
    old_model   TEXT,
    eol_date    TEXT,
    priority    TEXT DEFAULT 'medium',    -- critical, high, medium, low
    replacement_model TEXT,
    replacement_cost REAL DEFAULT 0,
    target_year INTEGER,                  -- fiscal year for budget
    status      TEXT DEFAULT 'planned',   -- planned, budgeted, ordered, completed
    notes       TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Device Geolocation (Phase 4 Network Intelligence) ────────────────────
CREATE TABLE IF NOT EXISTS nc_device_geo (
    id          TEXT PRIMARY KEY,
    topology_id TEXT REFERENCES topologies(id),
    node_id     TEXT,
    label       TEXT,
    site_name   TEXT,
    latitude    REAL,
    longitude   REAL,
    city        TEXT,
    state       TEXT,
    country     TEXT DEFAULT 'US',
    facility    TEXT,                     -- data center, colo, office
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ── Routing Table Entries (Phase 3 Network Intelligence) ─────────────────
CREATE TABLE IF NOT EXISTS nc_routing_entries (
    id          TEXT PRIMARY KEY,
    device_ip   TEXT NOT NULL,
    hostname    TEXT,
    prefix      TEXT NOT NULL,           -- e.g., 10.0.0.0/24 or 2001:db8::/32
    next_hop    TEXT,
    protocol    TEXT,                     -- connected, static, ospf, bgp, eigrp, isis
    metric      INTEGER DEFAULT 0,
    admin_distance INTEGER DEFAULT 0,
    interface   TEXT,
    vrf         TEXT DEFAULT 'default',
    address_family TEXT DEFAULT 'ipv4',  -- ipv4 or ipv6
    collected_at TEXT DEFAULT CURRENT_TIMESTAMP,
    topology_id TEXT REFERENCES topologies(id)
);

-- ── ARB/ERB Documentation (Architect Workbench) ──────────────────────────
-- Alternatives Analysis Matrix
CREATE TABLE IF NOT EXISTS nc_alternatives (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    option_name TEXT NOT NULL,
    description TEXT,
    is_recommended INTEGER DEFAULT 0,
    scores_json TEXT DEFAULT '{}',      -- {criterion_name: {score: 1-10, notes: ""}}
    total_score REAL DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nc_alt_criteria (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    weight_pct  INTEGER DEFAULT 20,     -- percentage weight (all should sum to 100)
    sort_order  INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Risk Register
CREATE TABLE IF NOT EXISTS nc_risks (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    category    TEXT DEFAULT 'technical', -- technical, schedule, cost, operational, security
    probability TEXT DEFAULT 'medium',    -- low, medium, high
    impact      TEXT DEFAULT 'medium',    -- low, medium, high, critical
    risk_score  INTEGER DEFAULT 0,        -- auto-computed: prob * impact
    mitigation  TEXT,
    owner       TEXT,
    status      TEXT DEFAULT 'open',      -- open, mitigated, accepted, closed
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Enhanced BOM line items
CREATE TABLE IF NOT EXISTS nc_bom_items (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES nc_projects(id) ON DELETE CASCADE,
    category    TEXT DEFAULT 'hardware',  -- hardware, software, circuit, labor, other
    vendor      TEXT,
    model       TEXT,
    part_number TEXT,
    description TEXT,
    quantity    INTEGER DEFAULT 1,
    unit_cost   REAL DEFAULT 0,
    extended_cost REAL DEFAULT 0,
    annual_maint REAL DEFAULT 0,         -- SmartNet/TAC/support
    license_cost REAL DEFAULT 0,         -- software licensing
    lead_time_days INTEGER DEFAULT 0,
    contract_vehicle TEXT,               -- GSA, SEWP, BPA, direct
    notes       TEXT,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

"""
