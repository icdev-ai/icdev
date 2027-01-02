"""Network canvas enclave snippet seeds, part 1 of 2.

Imported by ``init_db``, which is the entry point; do not import this directly.
"""

import json

from icdev.tools.network.db.init_db_seed_helpers import _edge, _node

ENCLAVE_SNIPPETS_PART_1 = [
    # ── JWICS / C2S / C2E Enclave Snippets ─────────────────────────────────────

    # JWICS Enclave Starter
    {
        "id": "snip-jwics-enclave",
        "name": "JWICS Enclave Starter",
        "category": "Enclave",
        "description": (
            "Minimal JWICS SECRET enclave: SCIF LAN switch, Type 1 encryptor (KG-250A), "
            "JWICS gateway router, classified DNS resolver, JWICS mail relay, and ACAS/HBSS server. "
            "All STIG CAT I controls pre-populated. DNSSEC and S/MIME required. IL6/SECRET."
        ),
        "classification_level": "SECRET",
        "impact_level": "IL6",
        "stig_controls": json.dumps([
            "SC-8", "SC-8(1)", "SC-28", "AU-2", "AU-9",
            "IA-2", "IA-5(2)", "CA-3", "SI-3", "AC-17", "CM-7",
        ]),
        "tags": json.dumps(["jwics", "secret", "il6", "scif", "type1", "dia", "hbss", "dns", "mail"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("jw-sw",   "SCIF LAN Switch",       "switch-l2",   100, 200, {"config": {"classification": "SECRET", "stig_baseline": "DISA Layer 2 Switch STIG V2R4", "vlan_isolation": "yes", "notes": "SCIF physical boundary. No wireless ports. All ports CAC-authenticated."}}),
                    _node("jw-t1",   "Type 1 Encryptor\n(KG-250A)", "fips-140-l3", 300, 200, {"config": {"classification": "SECRET", "device": "KG-250A / TACLANE Flex", "fips": "FIPS 140-3 Level 3", "key_fill": "KYK-13 Simple Key Loader", "key_rotation": "annually or on compromise", "notes": "NSA Type 1 HAIPE. Alarm annunciation to DISA NOC."}}),
                    _node("jw-rtr",  "JWICS Gateway\nRouter", "router",      500, 200, {"config": {"classification": "SECRET", "stig_baseline": "DISA Network STIG V3R9", "routing_protocol": "OSPF Area 0", "auth": "CAC + TACACS+", "notes": "Agency-managed. DISA-approved platform. OSPF adjacency to DIA hub router."}}),
                    _node("jw-dns",  "JWICS DNS\nResolver",   "server",      300, 380, {"config": {"classification": "SECRET", "software": "BIND 9 (DISA-hardened)", "stig_baseline": "DISA DNS STIG V2R5", "dnssec": "yes", "zones": "*.jwics.gov, *.dia.smil.mil", "forwarders": "DIA authoritative only", "notes": "No Internet forwarders. DNSSEC mandatory."}}),
                    _node("jw-mail", "JWICS Mail\nRelay",     "server",      500, 380, {"config": {"classification": "SECRET", "protocol": "SMTP/S (STARTTLS)", "smime_required": "yes", "hbss_scan": "yes", "pki": "NSS PKI (DoD CA)", "notes": "S/MIME with NSS cert mandatory. HBSS DLPe content scan at relay."}}),
                    _node("jw-acas", "ACAS / HBSS\n(ePO)",   "siem",        700, 290, {"config": {"classification": "SECRET", "components": "HBSS McAfee ePO + Nessus SC (ACAS)", "scan_frequency": "continuous", "reports_to": "DISA ACAS console + SIEM", "notes": "HBSS mandatory for all IL6 hosts. ACAS scans weekly minimum."}}),
                ],
                "edges": [
                    _edge("jw-sw",   "jw-t1",   "SCIF LAN (1GbE)",   ""),
                    _edge("jw-t1",   "jw-rtr",  "Type 1 Encrypted",  "HAIPE AES-256"),
                    _edge("jw-rtr",  "jw-dns",  "DNS Query",         "UDP/53 DNSSEC"),
                    _edge("jw-rtr",  "jw-mail", "SMTP Relay",        "SMTP/S 587"),
                    _edge("jw-dns",  "jw-acas", "HBSS Agent",        ""),
                    _edge("jw-mail", "jw-acas", "HBSS Scan",         ""),
                    _edge("jw-rtr",  "jw-acas", "ACAS Probe",        ""),
                ],
            }
        ),
    },
    # C2S Compartment Starter (AWS Secret Region)
    {
        "id": "snip-c2s-compartment",
        "name": "C2S Compartment Starter (AWS Secret Region)",
        "category": "Cloud",
        "description": (
            "Minimal C2S (AWS Secret Region) compartment: ClassifiedConnect circuit, Transit Gateway, "
            "mission VPC, management VPC, Route 53 Private Hosted Zone, and CloudTrail/GuardDuty. "
            "All IL6 STIG controls pre-populated. No Internet path. IL6/SECRET."
        ),
        "classification_level": "SECRET",
        "impact_level": "IL6",
        "stig_controls": json.dumps([
            "AU-2", "AU-9", "AC-4", "SC-7", "SC-8", "SI-4", "CM-6", "IA-2(1)", "IA-2(2)", "RA-5",
        ]),
        "tags": json.dumps(["c2s", "aws", "secret", "il6", "cloud", "classifiedconnect", "tgw", "vpc", "guardduty"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("cs-cc",   "C2S ClassifiedConnect",   "aws-dx",    100, 200, {"config": {"classification": "SECRET", "bandwidth": "10G", "bfd_enabled": True, "notes": "AWS ClassifiedConnect = Direct Connect for Secret Region. LOA-CFA from AWS Secret team."}}),
                    _node("cs-tgw",  "C2S Transit Gateway",     "aws-tgw",   300, 200, {"config": {"classification": "SECRET", "region": "us-gov-secret-1", "route_tables": "mission, mgmt, shared-svc", "bgp_propagation": True}}),
                    _node("cs-vm",   "C2S Mission VPC",         "aws-vpc",   500, 100, {"config": {"classification": "SECRET", "cidr": "10.200.0.0/16", "flow_logs_enabled": True, "guardduty": True, "notes": "Workload VPC. Flow Logs and GuardDuty mandatory for IL6."}}),
                    _node("cs-mg",   "C2S Mgmt VPC",            "aws-vpc",   500, 300, {"config": {"classification": "SECRET", "cidr": "10.201.0.0/16", "purpose": "ACAS Nessus SC, HBSS ePO, patch management, syslog forwarding"}}),
                    _node("cs-phz",  "C2S Route 53 PHZ\n(.c2s.ic.gov)", "server", 700, 200, {"config": {"classification": "SECRET", "zone": ".c2s.ic.gov", "dnssec": "yes", "forwarder": ".smil.mil → DISA DNS via ClassifiedConnect"}}),
                    _node("cs-ct",   "CloudTrail\n+ GuardDuty\n+ Security Hub", "server", 300, 380, {"config": {"classification": "SECRET", "exports_to": "DISA SIEM via ClassifiedConnect", "trail_type": "multi-region (Secret)", "notes": "CloudTrail must be enabled in all regions. GuardDuty Malware Protection enabled."}}),
                ],
                "edges": [
                    _edge("cs-cc",  "cs-tgw",  "ClassifiedConnect 10G", "BGP eBGP MD5"),
                    _edge("cs-tgw", "cs-vm",   "Mission VPC Attachment",""),
                    _edge("cs-tgw", "cs-mg",   "Mgmt VPC Attachment",   ""),
                    _edge("cs-vm",  "cs-phz",  "Route 53 Resolver",     "UDP/53"),
                    _edge("cs-mg",  "cs-phz",  "DNS Query",             "UDP/53"),
                    _edge("cs-vm",  "cs-ct",   "Flow Logs / Events",    ""),
                    _edge("cs-mg",  "cs-ct",   "CloudTrail",            ""),
                    _edge("cs-ct",  "cs-cc",   "SIEM Export",           "TLS"),
                ],
            }
        ),
    },
    # C2E Cloud Enclave Starter (Azure Government Secret)
    {
        "id": "snip-c2e-cloud-enclave",
        "name": "C2E Enclave Starter (Azure Government Secret)",
        "category": "Cloud",
        "description": (
            "Minimal C2E (Azure Government Secret) enclave: ExpressRoute circuit, ER Gateway, "
            "Hub VNet with Azure Firewall Premium, Spoke VNet for workloads, Azure Private DNS Zone, "
            "Microsoft Defender for Cloud, and HSM-backed Key Vault. IL6/SECRET."
        ),
        "classification_level": "SECRET",
        "impact_level": "IL6",
        "stig_controls": json.dumps([
            "AU-2", "AU-9", "AC-4", "SC-7", "SC-8", "SI-4", "CM-6", "IA-2(1)", "IA-2(2)", "RA-5",
        ]),
        "tags": json.dumps(["c2e", "azure", "secret", "il6", "cloud", "expressroute", "vnet", "defender", "keyvault"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("ce-er",    "C2E ExpressRoute\nCircuit",         "server",   100, 200, {"config": {"classification": "SECRET", "bandwidth": "10G", "bgp_md5": True, "primary_secondary": "active/active", "notes": "NSA Type 1 on physical layer. Primary + diverse secondary paths required."}}),
                    _node("ce-ergw",  "C2E ER Gateway\n(ErGw3AZ)",         "server",   300, 200, {"config": {"classification": "SECRET", "sku": "ErGw3AZ (Ultra Performance)", "fastpath": True, "region": "usgovsecret"}}),
                    _node("ce-hub",   "C2E Hub VNet\n(Azure FW Premium)",  "server",   500, 100, {"config": {"classification": "SECRET", "cidr": "10.210.0.0/16", "azure_firewall_sku": "Premium (IDPS)", "forced_tunnel": True, "notes": "All spoke VNet traffic routes through Hub FW for inspection."}}),
                    _node("ce-spk",   "C2E Spoke VNet\n(Workload)",        "server",   500, 300, {"config": {"classification": "SECRET", "cidr": "10.211.0.0/24", "peered_to": "Hub VNet", "route_table": "UDR → Azure FW"}}),
                    _node("ce-dns",   "C2E Private\nDNS Zone",             "server",   700, 200, {"config": {"classification": "SECRET", "zones": ".c2e.microsoft.com + agency.secret.gov", "private_resolver": True, "conditional_fwd": ".smil.mil → DISA DNS via ExpressRoute"}}),
                    _node("ce-def",   "Defender for Cloud\n+ Azure Monitor","server",  300, 380, {"config": {"classification": "SECRET", "exports_to": "DISA SIEM via ExpressRoute", "workspaces": "Log Analytics (Government Secret)"}}),
                    _node("ce-kv",    "Key Vault\n(Premium HSM)",          "server",   700, 380, {"config": {"classification": "SECRET", "sku": "Premium", "fips": "FIPS 140-3 Level 3", "purge_protection": True, "notes": "All secrets, keys, certs stored in HSM-backed Key Vault. RBAC only (no Vault Access Policies)."}}),
                ],
                "edges": [
                    _edge("ce-er",   "ce-ergw",  "ExpressRoute 10G",  "BGP eBGP MD5"),
                    _edge("ce-ergw", "ce-hub",   "Hub VNet Gateway",  ""),
                    _edge("ce-hub",  "ce-spk",   "VNet Peering",      ""),
                    _edge("ce-hub",  "ce-dns",   "Private DNS",       ""),
                    _edge("ce-spk",  "ce-dns",   "DNS Query",         "UDP/53"),
                    _edge("ce-hub",  "ce-def",   "Azure Monitor",     ""),
                    _edge("ce-spk",  "ce-kv",    "PrivateLink",       ""),
                    _edge("ce-def",  "ce-er",    "SIEM Export",       "TLS"),
                ],
            }
        ),
    },
    # Cross-Domain Solution Boundary (HIGH-to-LOW)
    {
        "id": "snip-cds-boundary",
        "name": "Cross-Domain Solution Boundary (HIGH-to-LOW)",
        "category": "Cross-Domain",
        "description": (
            "Cross-Domain Solution (CDS) boundary snippet for HIGH-to-LOW data transfer "
            "(e.g., SIPR/JWICS → NIPRNet). Shows HIGH-side firewall, CDS appliance "
            "(Forcepoint / Owl Cyber Defense / Everfox), LOW-side firewall, audit log server, "
            "and CDS policy engine. Allowlist-only, hardware-enforced. NSA-evaluated. IL6/SECRET."
        ),
        "classification_level": "SECRET",
        "impact_level": "IL6",
        "stig_controls": json.dumps([
            "SC-8", "SC-10", "AC-4", "AC-4(1)", "AU-9", "CA-3(5)", "SI-3", "CM-7",
        ]),
        "tags": json.dumps(["cds", "cross-domain", "secret", "nipr", "jwics", "sipr", "guard", "il6", "allowlist"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("cds-h-fw",  "HIGH-Side Firewall\n(SECRET)",    "firewall",   100, 200, {"config": {"classification": "SECRET", "zone": "HIGH (SIPR/JWICS)", "stig_baseline": "DISA Network STIG V3R9", "default_deny": True}}),
                    _node("cds-dev",   "CDS Appliance\n(Guard)",          "fips-140-l3",300, 200, {"config": {"classification": "SECRET→CUI", "device": "Forcepoint TGS / Owl OPDS / Everfox HVT", "fips": "FIPS 140-3 Level 3", "evaluation": "NSA CSFC / CC EAL4+", "direction": "HIGH→LOW only (one-way guard)", "filter_policy": "allowlist: approved content types only", "notes": "Hardware-enforced data flow. No bidirectional unless dual-CDS pair."}}),
                    _node("cds-l-fw",  "LOW-Side Firewall\n(CUI/NIPR)",  "firewall",   500, 200, {"config": {"classification": "CUI", "zone": "LOW (NIPRNet/CUI)", "stig_baseline": "DISA Network STIG V3R9"}}),
                    _node("cds-audit", "CDS Audit Log\nServer",           "server",     300, 380, {"config": {"classification": "SECRET", "retention": "7 years (NIST AU-11)", "immutable": True, "stig": "AU-2, AU-9", "notes": "Append-only audit log of all CDS transfer events. Tamper-evident storage."}}),
                    _node("cds-policy","CDS Policy Engine\n(Content Filter)", "server", 500, 380, {"config": {"classification": "SECRET", "policy_type": "allowlist (file type + keyword + size)", "review_cycle": "annual", "approval": "AO + DISA CDS PMO"}}),
                ],
                "edges": [
                    _edge("cds-h-fw",  "cds-dev",    "HIGH traffic",      ""),
                    _edge("cds-dev",   "cds-l-fw",   "Filtered/Approved", "allowlist-only"),
                    _edge("cds-dev",   "cds-audit",  "Audit event",       "syslog-TLS"),
                    _edge("cds-dev",   "cds-policy", "Content check",     ""),
                    _edge("cds-policy","cds-dev",    "Policy enforce",    ""),
                ],
            }
        ),
    },

    # 1 ─ SIPR Enclave Starter
    {
        "id": "snip-sipr-enclave",
        "name": "SIPR Enclave Starter",
        "category": "Enclave",
        "description": (
            "Minimal SECRET-network enclave: perimeter firewall, cross-domain solution (CDS), "
            "IDS/IPS sensor, syslog collector, and admin workstation. "
            "All STIG CAT I controls pre-populated (FIPS 140-2, HBSS, audit logging)."
        ),
        "classification_level": "SECRET",
        "impact_level": "IL6",
        "stig_controls": json.dumps(
            [
                "SC-8",
                "SC-8(1)",
                "AU-2",
                "AU-9",
                "SC-28",
                "CA-3",
                "SI-3",
                "IA-2",
                "AC-17",
                "CM-7",
            ]
        ),
        "tags": json.dumps(["sipr", "secret", "il6", "cds", "hbss", "fips"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "s-fw",
                        "SIPR Perimeter FW",
                        "firewall",
                        300,
                        100,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA Network STIG V3R9",
                                "fips_mode": "FIPS 140-2 Level 2",
                                "hbss_enabled": "yes",
                                "audit_logging": "yes",
                                "stig_cat1_open": "0",
                                "notes": "SIPR perimeter firewall — DISA-approved platform. FIPS 140-2 enforced.",
                            }
                        },
                    ),
                    _node(
                        "s-cds",
                        "Cross-Domain Solution",
                        "fips-140-l3",
                        500,
                        100,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA CDS STIG V2R4",
                                "fips_mode": "FIPS 140-3 Level 3",
                                "approval_authority": "DISA CDS PMO",
                                "data_flow_direction": "high-to-low",
                                "filter_policy": "allowlist",
                                "notes": "NSA-evaluated CDS. Data-flow direction enforced by hardware guard.",
                            }
                        },
                    ),
                    _node(
                        "s-ids",
                        "IDS/IPS Sensor",
                        "siem",
                        300,
                        250,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA HBSS STIG V2R2",
                                "sensor_type": "inline IPS",
                                "hbss_component": "HIPS + DLPe",
                                "alert_destination": "SIPR SIEM",
                                "notes": "Host-Based Security System (HBSS) IDS/IPS — mandatory for DoD IL6.",
                            }
                        },
                    ),
                    _node(
                        "s-log",
                        "Syslog / SIEM Collector",
                        "server",
                        500,
                        250,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA Log Server STIG V1R1",
                                "fips_mode": "FIPS 140-2 Level 1",
                                "log_retention_days": "365",
                                "protocols": "syslog-TLS, SNMP-v3",
                                "notes": "Centralized audit log collection per NIST AU-2/AU-9. Immutable storage.",
                            }
                        },
                    ),
                    _node(
                        "s-aws",
                        "Admin Workstation",
                        "endpoint-pc",
                        700,
                        175,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA Windows 11 STIG V2R2",
                                "fips_mode": "FIPS 140-2 Level 1",
                                "hbss_enabled": "yes",
                                "cac_required": "yes",
                                "notes": "Admin workstation — CAC authentication mandatory. No removable media.",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("s-fw", "s-cds", "Encrypted", "Type 1 / HAIPE"),
                    _edge("s-fw", "s-ids", "Mirror Port", "SPAN"),
                    _edge("s-ids", "s-log", "syslog-TLS/514", "TLS"),
                    _edge("s-fw", "s-log", "syslog-TLS/514", "TLS"),
                    _edge("s-cds", "s-aws", "1GbE", ""),
                    _edge("s-aws", "s-log", "syslog-TLS/514", "TLS"),
                ],
            }
        ),
    },
    # 2 ─ IL5 DMZ Pattern
    {
        "id": "snip-il5-dmz",
        "name": "IL5 DMZ Pattern",
        "category": "Enclave",
        "description": (
            "Dual-firewall DMZ for IL5 (CUI/Dedicated). "
            "Outer firewall faces untrusted networks, DMZ hosts reside between firewalls, "
            "inner firewall guards the internal CUI enclave. "
            "STIG baselines and FIPS 140-2 enforcement pre-populated per DISA Cloud SRG IL5."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-7(3)",
                "SC-8",
                "AC-4",
                "CA-3",
                "SI-4",
                "AU-2",
                "AU-12",
                "RA-5",
                "CM-6",
            ]
        ),
        "tags": json.dumps(["il5", "cui", "dmz", "dual-firewall", "fisma-high"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "d-outer-fw",
                        "Outer Firewall (Untrusted)",
                        "firewall",
                        100,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Firewall SRG V2R1",
                                "impact_level": "IL5",
                                "fips_mode": "FIPS 140-2 Level 2",
                                "zone": "untrusted",
                                "rule_review_cycle": "90 days",
                                "notes": "Outer perimeter firewall — default-deny, allow-list only. Faces Internet/NIPRNet.",
                            }
                        },
                    ),
                    _node(
                        "d-web",
                        "DMZ Web Server",
                        "server",
                        350,
                        120,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Apache Server STIG V3R2",
                                "impact_level": "IL5",
                                "zone": "dmz",
                                "tls_version": "TLS 1.3",
                                "fips_mode": "FIPS 140-2 Level 1",
                                "notes": "DMZ web tier — only 443/TCP inbound. No direct DB access.",
                            }
                        },
                    ),
                    _node(
                        "d-proxy",
                        "Reverse Proxy / WAF",
                        "load-balancer",
                        350,
                        280,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Web Server SRG V3R1",
                                "impact_level": "IL5",
                                "zone": "dmz",
                                "waf_enabled": "yes",
                                "tls_termination": "yes",
                                "notes": "WAF in front of web tier. OWASP top-10 ruleset enabled.",
                            }
                        },
                    ),
                    _node(
                        "d-ids",
                        "DMZ IDS Sensor",
                        "siem",
                        350,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA IDS SRG V1R2",
                                "impact_level": "IL5",
                                "zone": "dmz",
                                "sensor_mode": "passive tap",
                                "notes": "Passive IDS monitoring DMZ segment. Alerts to SIEM.",
                            }
                        },
                    ),
                    _node(
                        "d-inner-fw",
                        "Inner Firewall (CUI Enclave)",
                        "firewall",
                        600,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Firewall SRG V2R1",
                                "impact_level": "IL5",
                                "fips_mode": "FIPS 140-2 Level 2",
                                "zone": "trusted",
                                "micro_segmentation": "yes",
                                "notes": "Inner firewall — enforces east-west micro-segmentation within CUI enclave.",
                            }
                        },
                    ),
                    _node(
                        "d-siem",
                        "SIEM / Log Aggregator",
                        "server",
                        800,
                        120,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Log Server STIG V1R1",
                                "impact_level": "IL5",
                                "fips_mode": "FIPS 140-2 Level 1",
                                "log_retention_days": "365",
                                "notes": "Central SIEM. Receives logs from all zones per NIST AU-2/AU-12.",
                            }
                        },
                    ),
                    _node(
                        "d-app",
                        "Internal App Server",
                        "server",
                        800,
                        280,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Application Server SRG V3R3",
                                "impact_level": "IL5",
                                "zone": "trusted",
                                "fips_mode": "FIPS 140-2 Level 1",
                                "notes": "Internal application tier. Communicates only via inner firewall ACL.",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("d-outer-fw", "d-web", "HTTPS/443", "TLS 1.3"),
                    _edge("d-outer-fw", "d-proxy", "HTTPS/443", "TLS 1.3"),
                    _edge("d-outer-fw", "d-ids", "SPAN", ""),
                    _edge("d-web", "d-inner-fw", "HTTPS/8443", "TLS 1.3"),
                    _edge("d-proxy", "d-inner-fw", "HTTPS/8443", "TLS 1.3"),
                    _edge("d-ids", "d-siem", "syslog-TLS", "TLS"),
                    _edge("d-inner-fw", "d-app", "TCP/8080", ""),
                    _edge("d-inner-fw", "d-siem", "syslog-TLS", "TLS"),
                    _edge("d-app", "d-siem", "syslog-TLS", "TLS"),
                ],
            }
        ),
    },
    # 3 ─ Tactical Edge Kit
    {
        "id": "snip-tactical-edge",
        "name": "Tactical Edge Kit",
        "category": "Enclave",
        "description": (
            "Deployable/expeditionary network kit: tactical router, NSA Type 1 encryptor, "
            "PACE radio, edge firewall, and managed switch. "
            "Supports SIPR/NIPR transport over satellite or tactical comms. "
            "DoD PACE plan, NSA Type 1 crypto, and STIG controls pre-populated."
        ),
        "classification_level": "SECRET",
        "impact_level": "IL6",
        "stig_controls": json.dumps(
            [
                "SC-8",
                "SC-8(1)",
                "IA-3",
                "CM-7",
                "AC-17",
                "SC-28",
                "CP-8",
                "CP-9",
                "AU-2",
                "SI-4",
            ]
        ),
        "tags": json.dumps(["tactical", "expeditionary", "pace", "il6", "type1", "haipe", "satcom"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "t-sat",
                        "SATCOM Terminal",
                        "endpoint-iot",
                        100,
                        200,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA Satellite Terminal STIG V1R1",
                                "pace_priority": "P (Primary)",
                                "frequency_band": "Ka/X-band",
                                "notes": "Primary SATCOM terminal. PACE Priority 1 — Primary transport.",
                            }
                        },
                    ),
                    _node(
                        "t-radio",
                        "Tactical Radio (PACE-2)",
                        "endpoint-iot",
                        100,
                        320,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA WLAN STIG V7R1",
                                "pace_priority": "A (Alternate)",
                                "waveform": "SINCGARS / SRW",
                                "encryption": "NSA Type 1",
                                "notes": "Alternate transport — tactical VHF/UHF radio. PACE Priority 2.",
                            }
                        },
                    ),
                    _node(
                        "t-enc",
                        "KG-175D (TACLANE)",
                        "kg-175d",
                        300,
                        260,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "NSA TACLANE STIG V3R1",
                                "fips_mode": "FIPS 140-2 Level 3",
                                "key_management": "KMI / EKMS",
                                "throughput": "Up to 2 Gbps",
                                "notes": "NSA Type 1 HAIPE encryptor. Protects all RED traffic over BLACK network.",
                            }
                        },
                    ),
                    _node(
                        "t-rtr",
                        "Tactical Router",
                        "router",
                        500,
                        200,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA Cisco Router STIG V3R3",
                                "impact_level": "IL6",
                                "fips_mode": "FIPS 140-2 Level 2",
                                "protocol": "OSPF",
                                "vrf": "SIPR",
                                "notes": "Core tactical router. RED side only — all traffic exits via KG-175D.",
                            }
                        },
                    ),
                    _node(
                        "t-fw",
                        "Edge Firewall",
                        "firewall",
                        500,
                        350,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA Firewall SRG V2R1",
                                "impact_level": "IL6",
                                "fips_mode": "FIPS 140-2 Level 2",
                                "stig_cat1_open": "0",
                                "notes": "Edge stateful firewall. Default-deny. Only DoD-approved traffic permitted.",
                            }
                        },
                    ),
                    _node(
                        "t-sw",
                        "Managed Switch",
                        "switch-l2",
                        700,
                        270,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA L2 Switch STIG V3R3",
                                "impact_level": "IL6",
                                "port_security": "yes",
                                "storm_control": "yes",
                                "stp_bpduguard": "yes",
                                "notes": "Access layer switch. Port security enabled; unused ports shut.",
                            }
                        },
                    ),
                    _node(
                        "t-ws",
                        "Commander Workstation",
                        "endpoint-pc",
                        900,
                        270,
                        {
                            "config": {
                                "classification": "SECRET",
                                "stig_baseline": "DISA Windows 11 STIG V2R2",
                                "impact_level": "IL6",
                                "fips_mode": "FIPS 140-2 Level 1",
                                "hbss_enabled": "yes",
                                "cac_required": "yes",
                                "notes": "Commander workstation — CAC + PIN required. HBSS enforced.",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("t-sat", "t-enc", "BLACK / WAN", "HAIPE"),
                    _edge("t-radio", "t-enc", "BLACK / Radio", "HAIPE"),
                    _edge("t-enc", "t-rtr", "RED / 1GbE", "OSPF"),
                    _edge("t-rtr", "t-fw", "1GbE", ""),
                    _edge("t-rtr", "t-sw", "1GbE", ""),
                    _edge("t-fw", "t-sw", "1GbE", ""),
                    _edge("t-sw", "t-ws", "1GbE", ""),
                ],
            }
        ),
    },
    # 5 ─ Defense-in-Depth Security Stack
    {
        "id": "snip-defense-in-depth",
        "name": "Defense-in-Depth Security Stack",
        "category": "Security",
        "description": (
            "Multi-layer security stack showing edge-to-perimeter-to-app-to-data "
            "protection with encryption and logging at each layer. "
            "WAF at the edge, Shield for DDoS, Firewall for network inspection, "
            "ALB for application distribution, App and Data tiers, "
            "KMS for encryption at rest, and centralized logging."
        ),
        "classification_level": "CUI",
        "impact_level": "IL4",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-8",
                "SC-28",
                "AU-2",
                "AU-12",
                "SI-4",
                "AC-4",
                "SC-13",
            ]
        ),
        "tags": json.dumps(["defense-in-depth", "security-stack", "multi-layer", "waf", "kms"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("did-waf", "WAF (Edge)", "aws-waf", 100, 200),
                    _node("did-shield", "Shield / DDoS", "aws-shield", 250, 200),
                    _node("did-fw", "Firewall", "firewall", 400, 200),
                    _node("did-alb", "Application LB", "aws-alb", 550, 200),
                    _node("did-app", "Application Tier", "server", 700, 200),
                    _node("did-data", "Data Tier", "database", 850, 200),
                    _node("did-kms", "KMS / Encryption", "aws-kms", 850, 340),
                    _node("did-logs", "Centralized Logs", "siem", 100, 340),
                ],
                "edges": [
                    _edge("did-waf", "did-shield", "L7 Filter", "HTTPS"),
                    _edge("did-shield", "did-fw", "DDoS Scrubbed", ""),
                    _edge("did-fw", "did-alb", "Inspected", ""),
                    _edge("did-alb", "did-app", "Forward", "HTTPS"),
                    _edge("did-app", "did-data", "Query", "TLS"),
                    _edge("did-data", "did-kms", "Encryption Keys", ""),
                    _edge("did-app", "did-logs", "App Logs", "TLS"),
                    _edge("did-fw", "did-logs", "FW Logs", "TLS"),
                ],
            }
        ),
    },
    # 6 ─ Zero Trust Network Segment
    {
        "id": "snip-zero-trust-network",
        "name": "Zero Trust Network Segment",
        "category": "Security",
        "description": (
            "Zero Trust Architecture micro-segment with explicit verify at every hop. "
            "Identity provider authenticates, policy engine authorizes, micro-segmentation "
            "firewall enforces, application processes, data store persists, "
            "and audit trail captures all decisions."
        ),
        "classification_level": "CUI",
        "impact_level": "IL4",
        "stig_controls": json.dumps(
            [
                "AC-4",
                "AC-17",
                "IA-2",
                "IA-8",
                "SC-7",
                "AU-2",
            ]
        ),
        "tags": json.dumps(["zero-trust", "zta", "micro-segmentation", "identity", "policy"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("zt-idp", "Identity Provider", "azure-entra", 100, 200),
                    _node("zt-policy", "Policy Engine", "server", 280, 200),
                    _node("zt-msfw", "MicroSeg Firewall", "firewall", 460, 200),
                    _node("zt-app", "Application", "server", 640, 200),
                    _node("zt-data", "Data Store", "database", 820, 200),
                    _node("zt-audit", "Audit Trail", "siem", 460, 340),
                ],
                "edges": [
                    _edge("zt-idp", "zt-policy", "Authenticate", "SAML/OIDC"),
                    _edge("zt-policy", "zt-msfw", "Authorize", ""),
                    _edge("zt-msfw", "zt-app", "Allow/Deny", "mTLS"),
                    _edge("zt-app", "zt-data", "Query", "TLS"),
                    _edge("zt-policy", "zt-audit", "Decision Log", ""),
                    _edge("zt-msfw", "zt-audit", "Access Log", ""),
                ],
            }
        ),
    },
    # 7 ─ SIEM & Centralized Logging
    {
        "id": "snip-siem-logging-stack",
        "name": "SIEM & Centralized Logging",
        "category": "Security",
        "description": (
            "Centralized security monitoring pipeline from source to SIEM to alerting. "
            "Cloud audit trails and flow logs feed into a security hub or SCC, "
            "which forwards to SIEM for correlation and analysis. "
            "SIEM triggers alerts and archives raw logs to object storage."
        ),
        "classification_level": "CUI",
        "impact_level": "IL4",
        "stig_controls": json.dumps(
            [
                "AU-2",
                "AU-6",
                "AU-9",
                "AU-12",
                "SI-4",
                "IR-4",
            ]
        ),
        "tags": json.dumps(["siem", "logging", "audit", "securityhub", "alerting"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("sl-trail", "CloudTrail / Audit", "aws-ct", 100, 200),
                    _node("sl-flow", "Flow Logs", "aws-flowlogs", 100, 340),
                    _node("sl-hub", "SecurityHub / SCC", "aws-securityhub", 350, 270),
                    _node("sl-siem", "SIEM Platform", "siem", 550, 270),
                    _node("sl-alerts", "Alerts & Notifications", "server", 750, 200),
                    _node("sl-archive", "S3 / GCS Archive", "cloud", 750, 340),
                ],
                "edges": [
                    _edge("sl-trail", "sl-hub", "Audit Events", ""),
                    _edge("sl-flow", "sl-hub", "Network Flows", ""),
                    _edge("sl-hub", "sl-siem", "Findings", ""),
                    _edge("sl-siem", "sl-alerts", "Triggered Alerts", ""),
                    _edge("sl-siem", "sl-archive", "Raw Log Archive", ""),
                    _edge("sl-trail", "sl-archive", "Trail Backup", ""),
                ],
            }
        ),
    },
    # 8 ─ SCCA Mission Spoke VPC
    {
        "id": "snip-scca-mission-spoke",
        "name": "SCCA Mission Spoke VPC",
        "category": "SCCA",
        "description": (
            "Reusable SCCA mission owner spoke VPC/VNet/VCN pattern. "
            "Private-only subnets (no IGW), TGW/DRG attachment routing all egress "
            "through VDSS inspection, VPC endpoints for AWS services, flow logs enabled. "
            "Drag onto any SCCA landing zone template and connect to the transit hub."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-7(3)",
                "AC-4",
                "AU-2",
                "AU-12",
                "SC-8",
            ]
        ),
        "tags": json.dumps(["scca", "mission", "spoke", "vpc", "reusable", "no-igw", "tgw-attachment"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "mvpc",
                        "Mission VPC",
                        "aws-vpc",
                        200,
                        60,
                        {
                            "config": {
                                "cidr": "10.x.0.0/16",
                                "flow_logs_enabled": True,
                                "internet_gateway": False,
                            }
                        },
                    ),
                    _node("app", "App Subnet (Private)", "aws-subnet", 100, 200, {"config": {"tier": "application"}}),
                    _node("data", "Data Subnet (Isolated)", "aws-subnet", 300, 200, {"config": {"tier": "database"}}),
                    _node("ep-s3", "VPC Endpoint (S3)", "aws-gw-ep", 100, 340),
                    _node("ep-ssm", "VPC Endpoint (SSM)", "aws-gw-ep", 300, 340),
                    _node(
                        "tgw-att",
                        "TGW Attachment",
                        "aws-tgw",
                        200,
                        460,
                        {
                            "config": {
                                "note": "Connect to SCCA Transit Gateway; default route 0.0.0.0/0 \u2192 TGW",
                            }
                        },
                    ),
                    _node("flowlog", "VPC Flow Logs", "aws-flowlogs", 400, 60),
                ],
                "edges": [
                    _edge("mvpc", "app", "Subnet", ""),
                    _edge("mvpc", "data", "Subnet", ""),
                    _edge("mvpc", "ep-s3", "Endpoint", ""),
                    _edge("mvpc", "ep-ssm", "Endpoint", ""),
                    _edge("mvpc", "tgw-att", "TGW Attach", ""),
                    _edge("mvpc", "flowlog", "Logging", ""),
                    _edge("app", "data", "App\u2192DB", ""),
                ],
            }
        ),
    },
    # 9 ─ SCCA VDSS Security Stack
    {
        "id": "snip-scca-vdss-stack",
        "name": "SCCA VDSS Security Stack",
        "category": "SCCA",
        "description": (
            "Virtual Datacenter Security Stack (VDSS) building block per DISA FRD \u00a72.1.2. "
            "Includes network firewall (IDS/IPS), WAF (L7), DDoS protection, "
            "Gateway LB for inline inspection, and flow logs. "
            "Satisfies FRD requirements 2.1.2.1 through 2.1.2.18."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-7(3)",
                "SC-5",
                "SI-3",
                "SI-4",
                "AU-2",
                "AU-12",
                "SC-8",
            ]
        ),
        "tags": json.dumps(["scca", "vdss", "firewall", "ids-ips", "waf", "ddos", "ppsm", "frd-2.1.2"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "vdss-vpc",
                        "VDSS VPC",
                        "aws-vpc",
                        200,
                        60,
                        {
                            "config": {
                                "cidr": "10.100.0.0/16",
                                "flow_logs_enabled": True,
                                "purpose": "VDSS",
                            }
                        },
                    ),
                    _node(
                        "nfw",
                        "Network Firewall (IDS/IPS)",
                        "aws-nfw",
                        100,
                        200,
                        {
                            "config": {
                                "inspection": "stateful",
                                "tls_inspection": True,
                                "ppsm": True,
                            }
                        },
                    ),
                    _node(
                        "waf",
                        "WAF (HTTP Inspection)",
                        "aws-waf",
                        300,
                        200,
                        {
                            "config": {
                                "managed_rules": [
                                    "AWSManagedRulesCommonRuleSet",
                                    "AWSManagedRulesKnownBadInputsRuleSet",
                                ],
                            }
                        },
                    ),
                    _node("shield", "Shield Advanced", "aws-shield", 200, 340),
                    _node(
                        "gwlb",
                        "Gateway LB (Inline)",
                        "aws-gwlb",
                        200,
                        460,
                        {
                            "config": {
                                "purpose": "Transparent bump-in-wire for third-party appliances",
                            }
                        },
                    ),
                    _node("flowlog", "VPC Flow Logs", "aws-flowlogs", 400, 60),
                    _node(
                        "tgw-att",
                        "TGW Attachment",
                        "aws-tgw",
                        200,
                        580,
                        {
                            "config": {
                                "note": "All mission VPC traffic routes through VDSS for inspection",
                            }
                        },
                    ),
                    _node(
                        "pcap",
                        "Packet Capture (S3)",
                        "server",
                        400,
                        200,
                        {
                            "config": {
                                "purpose": "Full packet capture per FRD \u00a72.1.2.16",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("vdss-vpc", "nfw", "Inspection", ""),
                    _edge("vdss-vpc", "waf", "L7", ""),
                    _edge("vdss-vpc", "shield", "DDoS", ""),
                    _edge("nfw", "gwlb", "Inline", ""),
                    _edge("waf", "gwlb", "Inline", ""),
                    _edge("gwlb", "tgw-att", "To Hub", ""),
                    _edge("vdss-vpc", "flowlog", "Logging", ""),
                    _edge("nfw", "pcap", "Capture", ""),
                ],
            }
        ),
    },
    # 10 ─ SCCA VDMS Managed Services
    {
        "id": "snip-scca-vdms-services",
        "name": "SCCA VDMS Managed Services",
        "category": "SCCA",
        "description": (
            "Virtual Datacenter Managed Services (VDMS) building block per DISA FRD \u00a72.1.3. "
            "Includes ACAS-equivalent scanning (Inspector), HBSS endpoint security (SSM), "
            "identity/CAC auth (Managed AD), patch management, KMS, and centralized logging "
            "(CloudTrail + Security Hub). Satisfies FRD requirements 2.1.3.1 through 2.1.3.9."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "RA-5",
                "SI-2",
                "IA-2",
                "IA-5",
                "SC-12",
                "SC-13",
                "AU-2",
                "AU-12",
                "CM-6",
            ]
        ),
        "tags": json.dumps(["scca", "vdms", "acas", "hbss", "cac-piv", "identity", "logging", "siem", "frd-2.1.3"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "vdms-vpc",
                        "VDMS VPC",
                        "aws-vpc",
                        200,
                        60,
                        {
                            "config": {
                                "cidr": "10.101.0.0/16",
                                "flow_logs_enabled": True,
                                "purpose": "VDMS",
                            }
                        },
                    ),
                    _node(
                        "inspector",
                        "Inspector (ACAS)",
                        "aws-inspector",
                        60,
                        200,
                        {
                            "config": {
                                "purpose": "Continuous vulnerability scanning per FRD \u00a72.1.3.1",
                            }
                        },
                    ),
                    _node(
                        "ssm",
                        "Systems Manager (HBSS)",
                        "aws-ssm",
                        200,
                        200,
                        {
                            "config": {
                                "purpose": "Endpoint security + patch management per FRD \u00a72.1.3.2/2.1.3.4",
                            }
                        },
                    ),
                    _node(
                        "ad",
                        "Managed AD (CAC/PIV)",
                        "aws-ad",
                        340,
                        200,
                        {
                            "config": {
                                "edition": "Enterprise",
                                "mfa": "CAC/PIV",
                                "purpose": "Identity per FRD \u00a72.1.3.3",
                            }
                        },
                    ),
                    _node(
                        "kms",
                        "KMS (FIPS 140-2)",
                        "aws-kms",
                        60,
                        340,
                        {
                            "config": {
                                "fips": "140-2",
                                "purpose": "Key management per FRD \u00a72.1.2.13",
                            }
                        },
                    ),
                    _node(
                        "ct",
                        "CloudTrail (Org)",
                        "aws-ct",
                        200,
                        340,
                        {
                            "config": {
                                "purpose": "API audit logging per FRD \u00a72.1.3.7",
                            }
                        },
                    ),
                    _node(
                        "sechub",
                        "Security Hub (SIEM)",
                        "aws-securityhub",
                        340,
                        340,
                        {
                            "config": {
                                "standards": ["NIST-800-53-v5"],
                                "purpose": "SIEM per FRD \u00a72.1.2.12",
                            }
                        },
                    ),
                    _node(
                        "config",
                        "AWS Config",
                        "aws-config",
                        200,
                        460,
                        {
                            "config": {
                                "purpose": "Compliance monitoring per FRD \u00a72.1.3.1",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("vdms-vpc", "inspector", "Scanning", ""),
                    _edge("vdms-vpc", "ssm", "Management", ""),
                    _edge("vdms-vpc", "ad", "Identity", ""),
                    _edge("vdms-vpc", "kms", "Keys", ""),
                    _edge("vdms-vpc", "ct", "Audit", ""),
                    _edge("vdms-vpc", "sechub", "SIEM", ""),
                    _edge("inspector", "sechub", "Findings", ""),
                    _edge("ssm", "sechub", "Compliance", ""),
                    _edge("ct", "sechub", "Events", ""),
                    _edge("sechub", "config", "Compliance", ""),
                ],
            }
        ),
    },
    # 11 ─ SCCA TCCM Credential Management
    {
        "id": "snip-scca-tccm-credentials",
        "name": "SCCA TCCM Credential Management",
        "category": "SCCA",
        "description": (
            "Trusted Cloud Credential Manager (TCCM) building block per DISA FRD \u00a72.1.4. "
            "Includes centralized IAM/SSO (IAM Identity Center), RBAC with least-privilege "
            "permission sets, API audit trail (CloudTrail), credential rotation "
            "(Secrets Manager), and break-glass emergency access. "
            "Satisfies FRD requirements 2.1.4.1 through 2.1.4.6."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "AC-2",
                "AC-6",
                "IA-2",
                "IA-5",
                "AU-2",
                "AU-12",
            ]
        ),
        "tags": json.dumps(["scca", "tccm", "iam", "sso", "rbac", "credentials", "audit", "break-glass", "frd-2.1.4"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "idc",
                        "IAM Identity Center (SSO)",
                        "aws-idc",
                        200,
                        60,
                        {
                            "config": {
                                "purpose": "Centralized SSO/RBAC per FRD \u00a72.1.4.6",
                                "mfa": "enforced",
                            }
                        },
                    ),
                    _node(
                        "ad",
                        "Directory Service (CAC)",
                        "aws-ad",
                        60,
                        200,
                        {
                            "config": {
                                "federation": "SAML 2.0",
                                "purpose": "CAC/PIV authentication",
                            }
                        },
                    ),
                    _node(
                        "ct",
                        "CloudTrail (Audit)",
                        "aws-ct",
                        340,
                        200,
                        {
                            "config": {
                                "purpose": "Portal activity logging per FRD \u00a72.1.4.2",
                                "org_trail": True,
                            }
                        },
                    ),
                    _node(
                        "secrets",
                        "Secrets Manager",
                        "server",
                        60,
                        340,
                        {
                            "config": {
                                "purpose": "Credential rotation per FRD \u00a72.1.4.5",
                                "auto_rotate": True,
                            }
                        },
                    ),
                    _node(
                        "breakglass",
                        "Break-Glass Role",
                        "server",
                        340,
                        340,
                        {
                            "config": {
                                "purpose": "Emergency access per FRD \u00a72.1.4.6",
                                "requires_approval": True,
                            }
                        },
                    ),
                    _node(
                        "alerts",
                        "CloudWatch Alerts",
                        "server",
                        200,
                        460,
                        {
                            "config": {
                                "purpose": "Forward activity alerts per FRD \u00a72.1.4.3",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("idc", "ad", "Federation", "SAML"),
                    _edge("idc", "ct", "Audit Trail", ""),
                    _edge("idc", "secrets", "Credential Mgmt", ""),
                    _edge("idc", "breakglass", "Emergency", ""),
                    _edge("ct", "alerts", "Alert Fwd", ""),
                    _edge("alerts", "idc", "Notification", ""),
                ],
            }
        ),
    },
]
