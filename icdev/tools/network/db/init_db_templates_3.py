"""Network canvas topology template seeds, part 3 of 6.

Imported by ``init_db``, which is the entry point; do not import this directly.
"""

import json

from icdev.tools.network.db.init_db_seed_helpers import _edge, _node

TEMPLATES_PART_3 = [
    # 34 ─ Azure SACA Hub-Spoke (VDSS / VDMS)
    {
        "id": "tpl-scca-azure",
        "name": "Azure SACA Hub-Spoke",
        "category": "SCCA / Landing Zone",
        "description": "Azure Secure Azure Computing Architecture (SACA) hub-spoke topology. Hub VNet with Azure Firewall, App Gateway WAF, and Bastion; identity via Entra ID and Key Vault; Sentinel/Defender monitoring; Prod and Dev spoke VNets peered to hub; ExpressRoute to BCAP with VPN backup. IL4/IL5 Azure Government.",
        "tags": json.dumps(["scca", "saca", "azure", "government", "hub-spoke", "vdss", "vdms", "il4", "il5"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Hub VNet — VDSS perimeter
                    _node(
                        "hub-vnet",
                        "Hub VNet",
                        "azure-vnet",
                        500,
                        60,
                        {"config": {"cidr": "10.0.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node(
                        "az-fw",
                        "Azure Firewall (Premium)",
                        "azure-firewall",
                        300,
                        160,
                        {"config": {"sku": "Premium", "idps_mode": "Alert and Deny"}},
                    ),
                    _node("agw-waf", "App Gateway + WAF v2", "azure-appgw", 500, 160),
                    _node("bastion", "Azure Bastion", "azure-bastion", 700, 160),
                    _node("ddos", "DDoS Protection Plan", "azure-ddos", 900, 60),
                    # Identity — VDMS
                    _node("entra", "Entra ID (CAC/PIV)", "azure-entra", 200, 260),
                    _node(
                        "kv",
                        "Key Vault (FIPS 140-2 L3)",
                        "azure-keyvault",
                        400,
                        260,
                        {"config": {"sku": "premium", "purge_protection": True}},
                    ),
                    # Monitoring
                    _node("sentinel", "Microsoft Sentinel", "azure-sentinel", 600, 260),
                    _node("defender", "Defender for Cloud", "azure-defender", 800, 260),
                    _node("monitor", "Azure Monitor", "azure-monitor", 1000, 260),
                    # Shared services
                    _node("policy", "Azure Policy", "azure-policy", 200, 60),
                    _node("nsg", "NSG (Hub)", "azure-nsg", 900, 160),
                    # Spoke VNet — Prod
                    _node(
                        "spoke-prod",
                        "Spoke VNet (Prod)",
                        "azure-vnet",
                        300,
                        460,
                        {"config": {"cidr": "10.1.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("prod-app", "Prod App Subnet", "azure-subnet", 200, 560),
                    _node("prod-data", "Prod Data Subnet", "azure-subnet", 400, 560),
                    # Spoke VNet — Dev
                    _node(
                        "spoke-dev",
                        "Spoke VNet (Dev)",
                        "azure-vnet",
                        700,
                        460,
                        {"config": {"cidr": "10.2.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("dev-app", "Dev App Subnet", "azure-subnet", 700, 560),
                    # Connectivity
                    _node(
                        "er",
                        "ExpressRoute to BCAP",
                        "azure-expressroute",
                        400,
                        660,
                        {"config": {"bandwidth": "10G", "peering": "private", "fastpath_enabled": True}},
                    ),
                    _node(
                        "vpn-gw",
                        "VPN Gateway (Backup)",
                        "azure-vpn",
                        700,
                        660,
                        {"config": {"sku": "VpnGw2AZ", "active_active": True}},
                    ),
                    # On-prem / BCAP
                    _node(
                        "bcap",
                        "BCAP / On-Prem Edge",
                        "router",
                        400,
                        760,
                        {"config": {"asn": "65100", "bfd_enabled": True}},
                    ),
                    _node("onprem-fw", "On-Prem Firewall", "firewall", 700, 760),
                ],
                "edges": [
                    # Hub internals
                    _edge("hub-vnet", "az-fw", "Forced Tunnel", ""),
                    _edge("hub-vnet", "agw-waf", "L7 Ingress", ""),
                    _edge("hub-vnet", "bastion", "Mgmt Plane", ""),
                    _edge("hub-vnet", "nsg", "NSG Rules", ""),
                    _edge("hub-vnet", "ddos", "DDoS", ""),
                    # Identity & security
                    _edge("hub-vnet", "entra", "AAD Auth", "SAML"),
                    _edge("hub-vnet", "kv", "Secrets", "TLS"),
                    _edge("sentinel", "defender", "Threat Feed", ""),
                    _edge("sentinel", "monitor", "Diagnostics", ""),
                    _edge("policy", "hub-vnet", "Governance", ""),
                    _edge("policy", "spoke-prod", "Governance", ""),
                    _edge("policy", "spoke-dev", "Governance", ""),
                    # Hub-Spoke peering
                    _edge("hub-vnet", "spoke-prod", "VNet Peering", ""),
                    _edge("hub-vnet", "spoke-dev", "VNet Peering", ""),
                    # Spoke internals
                    _edge("spoke-prod", "prod-app", "", ""),
                    _edge("spoke-prod", "prod-data", "", ""),
                    _edge("spoke-dev", "dev-app", "", ""),
                    # Spoke traffic through hub firewall
                    _edge("spoke-prod", "az-fw", "UDR Forced Tunnel", ""),
                    _edge("spoke-dev", "az-fw", "UDR Forced Tunnel", ""),
                    # Connectivity
                    _edge("hub-vnet", "er", "ER Circuit", "BGP"),
                    _edge("hub-vnet", "vpn-gw", "VPN Backup", "IPSec"),
                    _edge("er", "bcap", "ExpressRoute Private", "BGP"),
                    _edge("vpn-gw", "onprem-fw", "IPSec Tunnel", "IPSec"),
                ],
            }
        ),
    },
    # 35 ─ OCI SCCA Landing Zone (SCCAv1)
    {
        "id": "tpl-scca-oci",
        "name": "OCI SCCA Landing Zone",
        "category": "SCCA / Landing Zone",
        "description": "Oracle Cloud Infrastructure SCCA Landing Zone (SCCAv1) reference architecture. VDSS VCN with OCI Network Firewall and WAF, VDMS VCN with Cloud Guard and Vault, Workload VCN with app/data subnets, DRG hub for east-west routing, FastConnect primary with VPN backup. IL4/IL5.",
        "tags": json.dumps(["scca", "oci", "oracle", "drg", "vdss", "vdms", "il4", "il5", "landing-zone"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # VDSS VCN — Perimeter
                    _node("vdss-vcn", "VDSS VCN", "oci-vcn", 200, 60, {"config": {"cidr": "10.0.0.0/16"}}),
                    _node("oci-nfw", "OCI Network Firewall", "oci-nfw", 200, 160),
                    _node("oci-waf", "OCI WAF", "oci-waf", 400, 60),
                    _node("oci-ddos", "DDoS Protection", "oci-ddos", 400, 160),
                    _node("oci-lb", "Load Balancer", "oci-lb", 600, 60),
                    _node("oci-nsg", "NSG (VDSS)", "oci-nsg", 600, 160),
                    # VDMS VCN — Management
                    _node("vdms-vcn", "VDMS VCN", "oci-vcn", 800, 60, {"config": {"cidr": "10.10.0.0/16"}}),
                    _node("cg", "Cloud Guard", "oci-cloudguard", 800, 160),
                    _node(
                        "vault",
                        "OCI Vault (HSM)",
                        "oci-vault",
                        1000,
                        60,
                        {"config": {"key_type": "AES-256", "hsm_backed": True}},
                    ),
                    _node("vscan", "Vulnerability Scanning", "oci-vscan", 1000, 160),
                    _node("iddom", "Identity Domains (CAC)", "oci-identity", 800, 260),
                    _node("audit", "Audit Service", "oci-audit", 1000, 260),
                    # Hub — DRG
                    _node("drg", "Dynamic Routing Gateway", "oci-drg", 500, 360, {"config": {"type": "DRGv2"}}),
                    # Workload VCN
                    _node("wl-vcn", "Workload VCN", "oci-vcn", 500, 460, {"config": {"cidr": "10.20.0.0/16"}}),
                    _node("wl-app", "App Subnet", "oci-subnet", 400, 560),
                    _node("wl-data", "Data Subnet", "oci-subnet", 600, 560),
                    # Connectivity
                    _node(
                        "fc",
                        "FastConnect (10G)",
                        "oci-fastconnect",
                        300,
                        660,
                        {"config": {"bandwidth": "10G", "redundancy": "HA"}},
                    ),
                    _node("vpn-oci", "IPSec VPN Backup", "oci-vpn", 700, 660, {"config": {"tunnels": 2}}),
                    # On-prem
                    _node(
                        "cpe",
                        "CPE (On-Prem Edge)",
                        "router",
                        500,
                        760,
                        {"config": {"asn": "65200", "bfd_enabled": True}},
                    ),
                ],
                "edges": [
                    # VDSS internals
                    _edge("vdss-vcn", "oci-nfw", "Inspection", ""),
                    _edge("vdss-vcn", "oci-waf", "L7 Filter", ""),
                    _edge("vdss-vcn", "oci-ddos", "DDoS", ""),
                    _edge("vdss-vcn", "oci-lb", "Ingress", ""),
                    _edge("vdss-vcn", "oci-nsg", "SL/NSG Rules", ""),
                    # VDMS internals
                    _edge("vdms-vcn", "cg", "Posture Mgmt", ""),
                    _edge("vdms-vcn", "vault", "Key Mgmt", ""),
                    _edge("vdms-vcn", "vscan", "Vuln Scan", ""),
                    _edge("vdms-vcn", "iddom", "IAM", ""),
                    _edge("audit", "vdms-vcn", "Audit Logs", ""),
                    # DRG hub
                    _edge("drg", "vdss-vcn", "VCN Attach", ""),
                    _edge("drg", "vdms-vcn", "VCN Attach", ""),
                    _edge("drg", "wl-vcn", "VCN Attach", ""),
                    # Workload internals
                    _edge("wl-vcn", "wl-app", "", ""),
                    _edge("wl-vcn", "wl-data", "", ""),
                    # Connectivity
                    _edge("drg", "fc", "FastConnect", "BGP"),
                    _edge("drg", "vpn-oci", "IPSec VPN", "IPSec"),
                    _edge("fc", "cpe", "10GbE + BFD", "BGP"),
                    _edge("vpn-oci", "cpe", "IPSec Tunnel", "IPSec"),
                ],
            }
        ),
    },
    # 36 ─ GCP Assured Workloads (IL4/IL5)
    {
        "id": "tpl-scca-gcp",
        "name": "GCP Assured Workloads (IL4/IL5)",
        "category": "SCCA / Landing Zone",
        "description": "GCP IL4 Assured Workloads reference architecture. Shared VPC in a host project with Cloud Router and Cloud NAT, Cloud Armor for L7 protection, Security Command Center, Cloud KMS with EKM, Org Policy constraints, service project (Prod) with app/data subnets, Cloud Interconnect for dedicated connectivity, and Assured Workloads folder for compliance boundary.",
        "tags": json.dumps(["scca", "gcp", "assured-workloads", "shared-vpc", "il4", "il5"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Governance
                    _node(
                        "aw-folder",
                        "Assured Workloads Folder",
                        "gcp-folder",
                        500,
                        60,
                        {"config": {"compliance_regime": "IL4", "restriction": "us-regions-only"}},
                    ),
                    # Host Project — Shared VPC
                    _node("host-proj", "Host Project", "gcp-project", 300, 160),
                    _node(
                        "shared-vpc",
                        "Shared VPC",
                        "gcp-vpc",
                        300,
                        260,
                        {"config": {"cidr": "10.0.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("cloud-rtr", "Cloud Router", "gcp-router", 100, 360, {"config": {"asn": "16550"}}),
                    _node("cloud-nat", "Cloud NAT", "gcp-nat", 100, 260),
                    # Security
                    _node("armor", "Cloud Armor", "gcp-armor", 700, 160),
                    _node("scc", "Security Command Center", "gcp-scc", 700, 260),
                    _node(
                        "cloud-kms",
                        "Cloud KMS (EKM)",
                        "gcp-kms",
                        900,
                        160,
                        {"config": {"protection_level": "HSM", "ekm_enabled": True}},
                    ),
                    _node("org-policy", "Org Policy", "gcp-orgpolicy", 900, 260),
                    # Service Project — Prod
                    _node("svc-proj", "Service Project (Prod)", "gcp-project", 500, 360),
                    _node("prod-app", "Prod App Subnet", "gcp-subnet", 400, 460),
                    _node("prod-data", "Prod Data Subnet", "gcp-subnet", 600, 460),
                    # Logging
                    _node("log-sink", "Log Sink (Cloud Logging)", "gcp-logging", 900, 360),
                    # Connectivity
                    _node(
                        "interconnect",
                        "Cloud Interconnect (Dedicated)",
                        "gcp-interconnect",
                        300,
                        560,
                        {"config": {"bandwidth": "10G", "redundancy": "HA"}},
                    ),
                    _node(
                        "onprem-rtr",
                        "On-Prem Router",
                        "router",
                        300,
                        660,
                        {"config": {"asn": "65300", "bfd_enabled": True}},
                    ),
                ],
                "edges": [
                    # Governance
                    _edge("aw-folder", "host-proj", "Compliance Boundary", ""),
                    _edge("aw-folder", "svc-proj", "Compliance Boundary", ""),
                    _edge("org-policy", "aw-folder", "Constraints", ""),
                    # Host project
                    _edge("host-proj", "shared-vpc", "Shared VPC Host", ""),
                    _edge("shared-vpc", "cloud-rtr", "Dynamic Routes", "BGP"),
                    _edge("shared-vpc", "cloud-nat", "Egress NAT", ""),
                    # Security
                    _edge("shared-vpc", "armor", "L7 WAF", ""),
                    _edge("scc", "shared-vpc", "Threat Detection", ""),
                    _edge("cloud-kms", "svc-proj", "CMEK", ""),
                    _edge("scc", "log-sink", "Findings", ""),
                    # Service project (shared VPC consumer)
                    _edge("shared-vpc", "svc-proj", "Subnet Sharing", ""),
                    _edge("svc-proj", "prod-app", "", ""),
                    _edge("svc-proj", "prod-data", "", ""),
                    # Connectivity
                    _edge("cloud-rtr", "interconnect", "Cloud Interconnect", "BGP"),
                    _edge("interconnect", "onprem-rtr", "Dedicated 10GbE", "BGP"),
                ],
            }
        ),
    },
    # 37 ─ IBM Cloud DoD VPC Landing Zone
    {
        "id": "tpl-scca-ibm",
        "name": "IBM Cloud DoD VPC Landing Zone",
        "category": "SCCA / Landing Zone",
        "description": "IBM Cloud VPC Landing Zone for DoD workloads. Management VPC with Bastion and monitoring, Workload VPC with app/data subnets, Transit Gateway for VPC interconnect, Direct Link for dedicated on-prem connectivity, Security and Compliance Center (SCC), Key Protect and HPCS for key management, and App ID for identity. FedRAMP High.",
        "tags": json.dumps(["scca", "ibm", "vpc", "transit-gateway", "fedramp-high"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Management VPC
                    _node(
                        "mgmt-vpc",
                        "Management VPC",
                        "ibm-vpc",
                        200,
                        60,
                        {"config": {"cidr": "10.0.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("bastion", "Bastion (Teleport)", "ibm-vsi", 200, 160),
                    _node("monitoring", "IBM Monitoring", "ibm-monitoring", 200, 260),
                    # Workload VPC
                    _node(
                        "wl-vpc",
                        "Workload VPC",
                        "ibm-vpc",
                        600,
                        60,
                        {"config": {"cidr": "10.10.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("wl-app", "App Subnet", "ibm-subnet", 500, 160),
                    _node("wl-data", "Data Subnet", "ibm-subnet", 700, 160),
                    # Security
                    _node("scc", "Security & Compliance Center", "ibm-scc", 400, 360),
                    _node("kp", "Key Protect", "ibm-keyprotect", 600, 360, {"config": {"fips_validated": True}}),
                    _node(
                        "hpcs",
                        "HPCS (FIPS 140-2 L4)",
                        "ibm-hpcs",
                        800,
                        360,
                        {"config": {"protection_level": "HSM", "fips_level": "L4"}},
                    ),
                    # Network
                    _node("tgw", "Transit Gateway", "ibm-tgw", 400, 160),
                    _node(
                        "dl",
                        "Direct Link (Dedicated)",
                        "ibm-directlink",
                        400,
                        460,
                        {"config": {"bandwidth": "10G", "redundancy": "HA"}},
                    ),
                    # Identity
                    _node("appid", "App ID (MFA/SSO)", "ibm-appid", 800, 60),
                    # On-prem
                    _node(
                        "onprem-rtr",
                        "On-Prem Router",
                        "router",
                        400,
                        560,
                        {"config": {"asn": "65400", "bfd_enabled": True}},
                    ),
                ],
                "edges": [
                    # Management VPC internals
                    _edge("mgmt-vpc", "bastion", "SSH Jump", "SSH"),
                    _edge("mgmt-vpc", "monitoring", "Sysdig/LogDNA", ""),
                    # Workload VPC internals
                    _edge("wl-vpc", "wl-app", "", ""),
                    _edge("wl-vpc", "wl-data", "", ""),
                    _edge("wl-vpc", "appid", "IAM Auth", "OIDC"),
                    # Transit Gateway connects VPCs
                    _edge("tgw", "mgmt-vpc", "TGW Attach", ""),
                    _edge("tgw", "wl-vpc", "TGW Attach", ""),
                    # Security
                    _edge("scc", "mgmt-vpc", "Compliance Scan", ""),
                    _edge("scc", "wl-vpc", "Compliance Scan", ""),
                    _edge("kp", "wl-vpc", "Envelope Encryption", ""),
                    _edge("hpcs", "kp", "Root Key", ""),
                    # Connectivity
                    _edge("tgw", "dl", "Direct Link", "BGP"),
                    _edge("dl", "onprem-rtr", "Dedicated 10GbE", "BGP"),
                    # Cross-VPC management
                    _edge("bastion", "wl-app", "SSH Mgmt", "SSH"),
                ],
            }
        ),
    },
    # 38 ─ Azure Security Baseline — Hub-Spoke
    {
        "id": "tpl-az-security-baseline",
        "name": "Azure Security Baseline — Hub-Spoke",
        "category": "Well-Architected",
        "description": "Defense-in-depth hub-spoke architecture aligned to the Microsoft Cloud Security Benchmark (MCSB). Hub VNet with Azure Firewall, Bastion, and NSG for perimeter. Microsoft Defender for Cloud and Sentinel for detection. Azure Monitor, Key Vault, and Entra ID for operations. Azure Policy for governance. Spoke VNet with App/Data subnets. ExpressRoute for hybrid connectivity and DDoS Protection at the edge.",
        "tags": json.dumps(["azure", "mcsb", "security-baseline", "hub-spoke", "well-architected"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "hub-vnet",
                        "Hub VNet",
                        "azure-vnet",
                        400,
                        80,
                        {"config": {"cidr": "10.0.0.0/16", "role": "hub"}},
                    ),
                    _node("az-fw", "Azure Firewall", "firewall", 400, 180),
                    _node("bastion", "Azure Bastion", "azure-bastion", 200, 180),
                    _node("nsg", "Network Security Group", "azure-nsg", 600, 180),
                    _node("defender", "Defender for Cloud", "azure-defender", 800, 80),
                    _node("sentinel", "Microsoft Sentinel", "azure-sentinel", 800, 180),
                    _node("monitor", "Azure Monitor", "azure-monitor", 800, 280),
                    _node(
                        "keyvault",
                        "Key Vault (FIPS 140-2)",
                        "azure-keyvault",
                        600,
                        380,
                        {"config": {"fips_validated": True}},
                    ),
                    _node("entra", "Entra ID", "azure-entra", 200, 380),
                    _node("policy", "Azure Policy (CIS)", "azure-policy", 200, 80),
                    _node(
                        "spoke-vnet",
                        "Spoke VNet",
                        "azure-vnet",
                        400,
                        280,
                        {"config": {"cidr": "10.1.0.0/16", "role": "spoke"}},
                    ),
                    _node(
                        "app-sub",
                        "App Subnet",
                        "azure-subnet",
                        300,
                        380,
                        {"config": {"cidr": "10.1.1.0/24", "tier": "app"}},
                    ),
                    _node(
                        "data-sub",
                        "Data Subnet",
                        "azure-subnet",
                        500,
                        380,
                        {"config": {"cidr": "10.1.2.0/24", "tier": "data"}},
                    ),
                    _node("expressroute", "ExpressRoute", "azure-expressroute", 100, 180),
                    _node("ddos", "DDoS Protection", "azure-ddos", 100, 80),
                    _node("monitor-diag", "Diagnostic Settings", "azure-diagnostics", 600, 80),
                ],
                "edges": [
                    _edge("hub-vnet", "az-fw", "Inspection", ""),
                    _edge("hub-vnet", "bastion", "Mgmt Access", "SSH/RDP"),
                    _edge("hub-vnet", "nsg", "Segmentation", ""),
                    _edge("hub-vnet", "spoke-vnet", "VNet Peering", ""),
                    _edge("az-fw", "spoke-vnet", "Filtered Traffic", ""),
                    _edge("spoke-vnet", "app-sub", "", ""),
                    _edge("spoke-vnet", "data-sub", "", ""),
                    _edge("defender", "sentinel", "Alerts", ""),
                    _edge("sentinel", "monitor", "Log Analytics", ""),
                    _edge("keyvault", "data-sub", "Encryption Keys", ""),
                    _edge("entra", "hub-vnet", "IAM Auth", "SAML/OIDC"),
                    _edge("policy", "hub-vnet", "Governance", ""),
                    _edge("expressroute", "hub-vnet", "Hybrid Link", ""),
                    _edge("ddos", "hub-vnet", "DDoS Protect", ""),
                    _edge("monitor-diag", "sentinel", "Activity Logs", ""),
                ],
            }
        ),
    },
    # 39 ─ GCP Security Foundations Baseline
    {
        "id": "tpl-gcp-security-baseline",
        "name": "GCP Security Foundations Baseline",
        "category": "Well-Architected",
        "description": "GCP security foundations architecture based on Google Cloud Security Foundations Guide. Shared VPC with Cloud Router and Cloud NAT for network egress. Cloud Armor for L7 DDoS/WAF, Security Command Center for threat detection, Cloud KMS for encryption, Org Policies for governance guardrails, Assured Workloads for compliance boundary. Service project with App/Data subnets, Log Sink for audit, and Cloud Interconnect for hybrid connectivity.",
        "tags": json.dumps(["gcp", "security-foundations", "shared-vpc", "well-architected"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "shared-vpc",
                        "Shared VPC (Host)",
                        "gcp-vpc",
                        400,
                        80,
                        {"config": {"cidr": "10.0.0.0/16", "role": "host"}},
                    ),
                    _node("cloud-router", "Cloud Router", "gcp-router", 200, 180),
                    _node("cloud-nat", "Cloud NAT", "gcp-nat", 200, 280),
                    _node("cloud-armor", "Cloud Armor (WAF)", "gcp-armor", 600, 80),
                    _node("scc", "Security Command Center", "gcp-scc", 800, 80),
                    _node("cloud-kms", "Cloud KMS (HSM)", "gcp-kms", 800, 180, {"config": {"protection_level": "HSM"}}),
                    _node("org-policy", "Org Policy Service", "gcp-orgpolicy", 200, 80),
                    _node("assured", "Assured Workloads", "gcp-assured", 600, 180),
                    _node("svc-project", "Service Project", "gcp-project", 400, 280),
                    _node(
                        "app-sub",
                        "App Subnet",
                        "gcp-subnet",
                        300,
                        380,
                        {"config": {"cidr": "10.0.1.0/24", "tier": "app"}},
                    ),
                    _node(
                        "data-sub",
                        "Data Subnet",
                        "gcp-subnet",
                        500,
                        380,
                        {"config": {"cidr": "10.0.2.0/24", "tier": "data"}},
                    ),
                    _node("log-sink", "Log Sink (GCS)", "gcp-logsink", 800, 280),
                    _node("interconnect", "Cloud Interconnect", "gcp-interconnect", 100, 180),
                    _node("iap", "Identity-Aware Proxy", "gcp-iap", 600, 280),
                ],
                "edges": [
                    _edge("shared-vpc", "cloud-router", "Routing", "BGP"),
                    _edge("cloud-router", "cloud-nat", "NAT Gateway", ""),
                    _edge("cloud-armor", "shared-vpc", "L7 Protect", ""),
                    _edge("scc", "shared-vpc", "Threat Detection", ""),
                    _edge("cloud-kms", "data-sub", "Encryption Keys", ""),
                    _edge("org-policy", "shared-vpc", "Governance", ""),
                    _edge("assured", "svc-project", "Compliance Boundary", ""),
                    _edge("shared-vpc", "svc-project", "Shared VPC", ""),
                    _edge("svc-project", "app-sub", "", ""),
                    _edge("svc-project", "data-sub", "", ""),
                    _edge("log-sink", "scc", "Audit Logs", ""),
                    _edge("interconnect", "shared-vpc", "Hybrid Link", ""),
                    _edge("iap", "app-sub", "Zero Trust Access", ""),
                ],
            }
        ),
    },
    # 40 ─ OCI Security Posture Baseline
    {
        "id": "tpl-oci-security-baseline",
        "name": "OCI Security Posture Baseline",
        "category": "Well-Architected",
        "description": "OCI security posture architecture aligned to CIS Oracle Cloud Infrastructure Benchmark. VCN with DRG and Network Firewall for perimeter. Cloud Guard for threat detection, OCI Vault (HSM-backed) for key management, VSS for vulnerability scanning, Identity Domains for IAM. Audit service for compliance logging, workload/app/data subnets for segmentation, and FastConnect for hybrid connectivity.",
        "tags": json.dumps(["oci", "cis-benchmark", "cloud-guard", "well-architected"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("vcn", "Production VCN", "oci-vcn", 400, 80, {"config": {"cidr": "10.0.0.0/16"}}),
                    _node("drg", "Dynamic Routing GW", "oci-drg", 200, 80),
                    _node("nfw", "Network Firewall", "oci-nfw", 400, 180),
                    _node("nsg", "Network Security Group", "oci-nsg", 600, 180),
                    _node("cloud-guard", "Cloud Guard", "oci-cloudguard", 800, 80),
                    _node(
                        "vault", "OCI Vault (HSM)", "oci-vault", 800, 180, {"config": {"vault_type": "VIRTUAL_PRIVATE"}}
                    ),
                    _node("vss", "Vulnerability Scanning", "oci-vss", 800, 280),
                    _node("identity", "Identity Domains", "oci-identity", 200, 380),
                    _node("audit", "Audit Service", "oci-audit", 600, 380),
                    _node(
                        "workload-sub",
                        "Workload Subnet",
                        "oci-subnet",
                        300,
                        280,
                        {"config": {"cidr": "10.0.1.0/24", "tier": "workload"}},
                    ),
                    _node(
                        "app-sub",
                        "App Subnet",
                        "oci-subnet",
                        400,
                        380,
                        {"config": {"cidr": "10.0.2.0/24", "tier": "app"}},
                    ),
                    _node(
                        "data-sub",
                        "Data Subnet",
                        "oci-subnet",
                        600,
                        280,
                        {"config": {"cidr": "10.0.3.0/24", "tier": "data"}},
                    ),
                    _node("fastconnect", "FastConnect", "oci-fastconnect", 100, 80),
                    _node("events", "Events Service", "oci-events", 600, 80),
                ],
                "edges": [
                    _edge("drg", "vcn", "Hub Routing", ""),
                    _edge("vcn", "nfw", "Inspection", ""),
                    _edge("nfw", "workload-sub", "Filtered", ""),
                    _edge("vcn", "nsg", "Segmentation", ""),
                    _edge("cloud-guard", "vcn", "Threat Detection", ""),
                    _edge("vault", "data-sub", "Encryption Keys", ""),
                    _edge("vss", "workload-sub", "Vuln Scan", ""),
                    _edge("identity", "vcn", "IAM Auth", ""),
                    _edge("audit", "events", "Audit Trail", ""),
                    _edge("vcn", "app-sub", "", ""),
                    _edge("vcn", "data-sub", "", ""),
                    _edge("fastconnect", "drg", "Hybrid Link", ""),
                    _edge("events", "cloud-guard", "Notifications", ""),
                ],
            }
        ),
    },
    # 41 ─ IBM Cloud Security Baseline
    {
        "id": "tpl-ibm-security-baseline",
        "name": "IBM Cloud Security Baseline",
        "category": "Well-Architected",
        "description": "IBM Cloud security baseline architecture aligned to FedRAMP High and IBM Cloud Framework for Financial Services. Management VPC and Workload VPC connected via Transit Gateway. Security Groups for micro-segmentation, SCC for compliance posture, Key Protect and HPCS for key management, App ID for identity, Activity Tracker for audit. Direct Link for hybrid connectivity with App/Data subnets in workload VPC.",
        "tags": json.dumps(["ibm", "scc", "fedramp-high", "well-architected"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("mgmt-vpc", "Management VPC", "ibm-vpc", 200, 80, {"config": {"role": "management"}}),
                    _node("workload-vpc", "Workload VPC", "ibm-vpc", 600, 80, {"config": {"role": "workload"}}),
                    _node("transit-gw", "Transit Gateway", "ibm-tgw", 400, 80),
                    _node("sg", "Security Groups", "ibm-sg", 400, 180),
                    _node("scc", "Security & Compliance Center", "ibm-scc", 800, 80),
                    _node("key-protect", "Key Protect", "ibm-kp", 800, 180),
                    _node("hpcs", "Hyper Protect Crypto", "ibm-hpcs", 800, 280),
                    _node("appid", "App ID", "ibm-appid", 200, 280),
                    _node("at", "Activity Tracker", "ibm-at", 600, 280),
                    _node("direct-link", "Direct Link", "ibm-dl", 100, 80),
                    _node("app-sub", "App Subnet", "ibm-subnet", 500, 380, {"config": {"zone": "1", "tier": "app"}}),
                    _node("data-sub", "Data Subnet", "ibm-subnet", 700, 380, {"config": {"zone": "2", "tier": "data"}}),
                ],
                "edges": [
                    _edge("mgmt-vpc", "transit-gw", "Peering", ""),
                    _edge("workload-vpc", "transit-gw", "Peering", ""),
                    _edge("sg", "workload-vpc", "Micro-Seg", ""),
                    _edge("sg", "mgmt-vpc", "Micro-Seg", ""),
                    _edge("scc", "workload-vpc", "Compliance Scan", ""),
                    _edge("key-protect", "data-sub", "Encryption Keys", ""),
                    _edge("hpcs", "key-protect", "BYOK / HSM", ""),
                    _edge("appid", "mgmt-vpc", "IAM Auth", "OIDC"),
                    _edge("at", "scc", "Audit Trail", ""),
                    _edge("direct-link", "mgmt-vpc", "Hybrid Link", ""),
                    _edge("workload-vpc", "app-sub", "", ""),
                    _edge("workload-vpc", "data-sub", "", ""),
                ],
            }
        ),
    },
    # 42 ─ AWS Well-Architected Security Baseline
    {
        "id": "tpl-wa-security-baseline",
        "name": "AWS Well-Architected Security Baseline",
        "category": "Well-Architected",
        "description": "Defense-in-depth architecture aligned to the AWS Well-Architected Security Pillar (SEC01-SEC11). VPC with public/private subnets, ALB at edge, Network Firewall for inspection, WAF + Shield for perimeter protection, GuardDuty + Security Hub + Config + Inspector for detection, CloudTrail + CloudWatch for logging, KMS + Secrets Manager for data protection, IAM Identity Center for identity, and VPC Flow Logs for network visibility.",
        "tags": json.dumps(["well-architected", "security-pillar", "defense-in-depth", "sec01-sec11", "aws"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # VPC and subnets
                    _node(
                        "vpc",
                        "Production VPC",
                        "aws-vpc",
                        500,
                        60,
                        {"config": {"cidr": "10.0.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node(
                        "pub-sub",
                        "Public Subnet",
                        "aws-subnet",
                        300,
                        160,
                        {"config": {"cidr": "10.0.1.0/24", "tier": "public"}},
                    ),
                    _node(
                        "app-sub",
                        "App Subnet (Private)",
                        "aws-subnet",
                        500,
                        160,
                        {"config": {"cidr": "10.0.10.0/24", "tier": "private"}},
                    ),
                    _node(
                        "data-sub",
                        "Data Subnet (Private)",
                        "aws-subnet",
                        700,
                        160,
                        {"config": {"cidr": "10.0.20.0/24", "tier": "private"}},
                    ),
                    # Edge / Perimeter (SEC05)
                    _node("alb", "Application LB", "aws-alb", 300, 260),
                    _node("waf", "WAF (Regional)", "aws-waf", 150, 260),
                    _node("shield", "Shield Advanced", "aws-shield", 150, 360),
                    _node("nfw", "Network Firewall", "aws-nfw", 500, 260, {"config": {"stateful_inspection": True}}),
                    # Detection (SEC04)
                    _node("gd", "GuardDuty", "aws-guardduty", 800, 260),
                    _node("sechub", "Security Hub (NIST 800-53)", "aws-securityhub", 800, 360),
                    _node("config", "AWS Config", "aws-config", 1000, 260),
                    _node("inspector", "Inspector", "aws-inspector", 1000, 360),
                    # Logging (SEC04)
                    _node("ct", "CloudTrail", "aws-ct", 800, 460),
                    _node("cw", "CloudWatch", "aws-cloudwatch", 1000, 460),
                    _node("flowlogs", "VPC Flow Logs", "aws-flowlogs", 500, 460),
                    # Data Protection (SEC07/08/09)
                    _node("kms", "KMS (FIPS 140-2)", "aws-kms", 700, 560, {"config": {"fips_validated": True}}),
                    _node("secrets", "Secrets Manager", "aws-secretsmanager", 900, 560),
                    # Identity (SEC02/03)
                    _node("idc", "IAM Identity Center", "aws-idc", 300, 560),
                    # Network visibility
                    _node("vpce", "VPC Endpoints (S3, SSM)", "aws-privatelink", 500, 560),
                ],
                "edges": [
                    # VPC structure
                    _edge("vpc", "pub-sub", "", ""),
                    _edge("vpc", "app-sub", "", ""),
                    _edge("vpc", "data-sub", "", ""),
                    # Edge chain
                    _edge("waf", "alb", "L7 Filter", "HTTPS"),
                    _edge("shield", "alb", "DDoS Protect", ""),
                    _edge("alb", "app-sub", "Forward", "HTTPS"),
                    # Inspection
                    _edge("nfw", "vpc", "Inspection", ""),
                    _edge("nfw", "pub-sub", "Ingress Inspection", ""),
                    # Detection
                    _edge("gd", "sechub", "Findings", ""),
                    _edge("config", "sechub", "Compliance", ""),
                    _edge("inspector", "sechub", "Vuln Findings", ""),
                    # Logging
                    _edge("ct", "cw", "Trail Logs", ""),
                    _edge("flowlogs", "cw", "Flow Data", ""),
                    _edge("vpc", "flowlogs", "VPC Flow Logs", ""),
                    # Data protection
                    _edge("kms", "data-sub", "Encryption Keys", ""),
                    _edge("secrets", "app-sub", "Secrets", ""),
                    # Identity
                    _edge("idc", "vpc", "IAM Auth", "SAML"),
                    # Private endpoints
                    _edge("vpce", "app-sub", "PrivateLink", ""),
                    _edge("vpce", "data-sub", "PrivateLink", ""),
                ],
            }
        ),
    },
    # 43 ─ SCCA IL6 SECRET Multi-Enclave
    {
        "id": "tpl-scca-il6-secret",
        "name": "SCCA IL6 SECRET Multi-Enclave",
        "category": "SCCA / Landing Zone",
        "description": "IL6 SECRET SCCA architecture for AWS Secret Region or Azure Government Secret. Air-gapped with no internet gateway, NSA Type 1 encryption, Cross-Domain Solution (CDS) for classification boundaries, CloudHSM/mHSM for FIPS 140-2 L3, HBSS endpoint security, and SIPRNet demarcation. All traffic encrypted with Type 1 encryptors.",
        "tags": json.dumps(
            ["scca", "il6", "secret", "air-gapped", "type-1", "cds", "cross-domain", "cloudhsm", "hbss", "siprnet"]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Classification Boundary (left column)
                    _node(
                        "sipr-border",
                        "SIPRNet Border Router",
                        "router",
                        60,
                        60,
                        {"config": {"asn": "65500", "bfd_enabled": True}},
                    ),
                    _node(
                        "type1-a",
                        "Type 1 Encryptor (KG-175D)",
                        "encryptor",
                        60,
                        180,
                        {"config": {"encryption": "NSA Type 1", "speed_mbps": 10000}},
                    ),
                    _node(
                        "cds",
                        "Cross-Domain Solution",
                        "firewall",
                        60,
                        300,
                        {"config": {"classification_high": "SECRET", "classification_low": "CUI"}},
                    ),
                    _node("guard", "Content Guard / Filter", "firewall", 60, 420),
                    # VDSS Enclave (center-left)
                    _node(
                        "vdss-vpc",
                        "VDSS Enclave (SECRET)",
                        "aws-vpc",
                        300,
                        60,
                        {"config": {"cidr": "10.100.0.0/16", "flow_logs_enabled": True, "classification": "SECRET"}},
                    ),
                    _node("nfw", "Network Firewall (IDS/IPS)", "aws-nfw", 300, 180),
                    _node("waf", "WAF (L7 Inspection)", "aws-waf", 300, 300),
                    _node("gwlb", "Gateway LB (Inline)", "aws-gwlb", 300, 420),
                    # VDMS Enclave (center)
                    _node(
                        "vdms-vpc",
                        "VDMS Enclave (SECRET)",
                        "aws-vpc",
                        540,
                        60,
                        {"config": {"cidr": "10.101.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node(
                        "hsm",
                        "CloudHSM (FIPS 140-2 L3)",
                        "aws-kms",
                        540,
                        180,
                        {"config": {"fips_level": "140-2 L3", "dedicated": True}},
                    ),
                    _node("ad", "Managed AD (CAC/PIV)", "aws-ad", 540, 300),
                    _node("ssm", "Systems Manager (HBSS)", "aws-ssm", 540, 420),
                    _node("ct", "CloudTrail (Org Trail)", "aws-ct", 540, 540),
                    # Hub
                    _node("tgw", "Transit Gateway (Isolated)", "aws-tgw", 420, 660),
                    # Mission Enclave (center-right)
                    _node(
                        "mission-vpc",
                        "Mission VPC (SECRET)",
                        "aws-vpc",
                        660,
                        60,
                        {"config": {"cidr": "10.200.0.0/16", "flow_logs_enabled": True, "classification": "SECRET"}},
                    ),
                    _node("app-sub", "App Subnet (Private)", "aws-subnet", 660, 180),
                    _node("data-sub", "Data Subnet (Isolated)", "aws-subnet", 660, 300),
                    _node("ep-ssm", "VPC Endpoint (SSM)", "aws-gw-ep", 660, 420),
                    _node("ep-kms", "VPC Endpoint (KMS)", "aws-gw-ep", 660, 540),
                    # Log Archive (right)
                    _node(
                        "log-vpc", "Log Archive (Immutable)", "aws-vpc", 840, 60, {"config": {"cidr": "10.250.0.0/16"}}
                    ),
                    _node(
                        "s3-logs",
                        "S3 Log Bucket (WORM)",
                        "server",
                        840,
                        180,
                        {"config": {"mfa_delete": True, "versioning": True, "object_lock": True}},
                    ),
                    _node("guardduty", "GuardDuty (SECRET)", "aws-guardduty", 840, 300),
                    _node("sechub", "Security Hub", "aws-securityhub", 840, 420),
                    # On-prem
                    _node("onprem-fw", "On-Prem SECRET FW", "firewall", 60, 660),
                ],
                "edges": [
                    # Classification boundary chain
                    _edge("sipr-border", "type1-a", "Encrypted", "Type 1"),
                    _edge("type1-a", "cds", "SECRET→CUI boundary", ""),
                    _edge("cds", "guard", "Content filter", ""),
                    _edge("guard", "vdss-vpc", "Inspected", ""),
                    # VDSS inspection chain
                    _edge("vdss-vpc", "nfw", "Inspection", ""),
                    _edge("nfw", "waf", "L7 Filter", ""),
                    _edge("waf", "gwlb", "Inline", ""),
                    # VDMS management
                    _edge("vdms-vpc", "hsm", "Key Mgmt", ""),
                    _edge("vdms-vpc", "ad", "Directory", "LDAPS"),
                    _edge("vdms-vpc", "ssm", "Endpoint Mgmt", ""),
                    _edge("vdms-vpc", "ct", "Audit Trail", ""),
                    # TGW hub connections
                    _edge("tgw", "vdss-vpc", "Isolated Attach", ""),
                    _edge("tgw", "vdms-vpc", "Isolated Attach", ""),
                    _edge("tgw", "mission-vpc", "Isolated Attach", ""),
                    _edge("tgw", "log-vpc", "Isolated Attach", ""),
                    _edge("gwlb", "tgw", "Inspection Route", ""),
                    # Mission VPC internals
                    _edge("mission-vpc", "app-sub", "", ""),
                    _edge("mission-vpc", "data-sub", "", ""),
                    _edge("mission-vpc", "ep-ssm", "PrivateLink", ""),
                    _edge("mission-vpc", "ep-kms", "PrivateLink", ""),
                    # Log Archive
                    _edge("log-vpc", "s3-logs", "WORM Logs", ""),
                    _edge("log-vpc", "guardduty", "Threat Intel", ""),
                    _edge("log-vpc", "sechub", "Findings", ""),
                    # On-prem connectivity
                    _edge("sipr-border", "onprem-fw", "10GbE", "OSPF"),
                    _edge("onprem-fw", "tgw", "IPSec", "IPSec"),
                ],
            }
        ),
    },
    # 44 ─ DISA BCAP / CNAP Reference Design
    {
        "id": "tpl-scca-bcap-cnap",
        "name": "DISA BCAP / CNAP Reference Design",
        "category": "SCCA / Landing Zone",
        "description": "DISA Cloud Native Access Point (CNAP) reference design — boundary protection between DISN and commercial cloud. Shows BCAP firewall chain, IDS/IPS sensors, traffic aggregation, multi-CSP gateway, and TCCM credential validation at boundary. Based on DISA SCCA FRD §2.1.1.",
        "tags": json.dumps(
            ["scca", "bcap", "cnap", "disa", "disn", "boundary", "ids-ips", "tccm", "multi-csp", "colocation"]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # DISN Side
                    _node(
                        "disn-rtr", "DISN Router", "router", 60, 200, {"config": {"asn": "65000", "network": "DISN"}}
                    ),
                    _node("disn-fw", "DISN Perimeter FW", "firewall", 60, 350),
                    # BCAP Zone
                    _node("bcap-fw-ext", "BCAP External Firewall", "firewall", 300, 100),
                    _node(
                        "bcap-ids",
                        "BCAP IDS/IPS Sensor",
                        "firewall",
                        300,
                        250,
                        {"config": {"mode": "inline", "signatures": "DoD"}},
                    ),
                    _node("bcap-proxy", "Reverse Proxy / TLS Termination", "load-balancer", 300, 400),
                    _node("bcap-fw-int", "BCAP Internal Firewall", "firewall", 300, 550),
                    _node(
                        "tccm-gate",
                        "TCCM Credential Gate",
                        "aws-idc",
                        300,
                        700,
                        {"config": {"purpose": "Validate cloud credentials before DISN connectivity"}},
                    ),
                    _node("bcap-log", "BCAP Syslog Collector", "server", 480, 100),
                    _node("bcap-mgmt", "BCAP Management (OOB)", "server", 480, 250),
                    # Cloud Gateway
                    _node(
                        "dx-a",
                        "DX / ER Circuit A",
                        "aws-dx",
                        600,
                        150,
                        {"config": {"bandwidth": "10G", "bfd_enabled": True}},
                    ),
                    _node(
                        "dx-b",
                        "DX / ER Circuit B (Diverse)",
                        "aws-dx",
                        600,
                        350,
                        {"config": {"bandwidth": "10G", "bfd_enabled": True, "location": "Diverse Path"}},
                    ),
                    _node("vpn-backup", "VPN Backup (IPSec)", "aws-vpn", 600, 550),
                    # Cloud Side
                    _node("tgw-aws", "AWS TGW (GovCloud)", "aws-tgw", 800, 150),
                    _node("vwan-az", "Azure vWAN (Gov)", "az-vwan", 800, 350),
                    _node("drg-oci", "OCI DRG (Gov)", "oci-drg", 800, 550),
                    # Colocation
                    _node("mmr", "Meet-Me Room (Equinix)", "meet-me-room", 480, 400),
                    _node("xconn-a", "Cross-Connect A", "cross-connect", 480, 550),
                    _node("xconn-b", "Cross-Connect B", "cross-connect", 480, 700),
                    # Monitoring
                    _node("siem", "DoD SIEM (Splunk/ArcSight)", "server", 800, 700),
                ],
                "edges": [
                    # DISN to BCAP
                    _edge("disn-rtr", "disn-fw", "10GbE", "OSPF"),
                    _edge("disn-fw", "bcap-fw-ext", "Perimeter", ""),
                    # BCAP inspection chain
                    _edge("bcap-fw-ext", "bcap-ids", "Inline Inspection", ""),
                    _edge("bcap-ids", "bcap-proxy", "TLS Termination", ""),
                    _edge("bcap-proxy", "bcap-fw-int", "Inspected", ""),
                    _edge("bcap-fw-int", "tccm-gate", "Credential Check", ""),
                    # BCAP logging
                    _edge("bcap-fw-ext", "bcap-log", "Syslog", ""),
                    _edge("bcap-ids", "bcap-log", "Alert Feed", ""),
                    _edge("bcap-log", "siem", "SIEM Feed", "TLS"),
                    _edge("bcap-mgmt", "bcap-ids", "OOB Mgmt", "SSH"),
                    # TCCM to colocation
                    _edge("tccm-gate", "mmr", "Authorized", ""),
                    _edge("mmr", "xconn-a", "", ""),
                    _edge("mmr", "xconn-b", "", ""),
                    # Cross-connects to cloud
                    _edge("xconn-a", "dx-a", "SMF", ""),
                    _edge("xconn-b", "dx-b", "SMF", ""),
                    _edge("tccm-gate", "vpn-backup", "IPSec Backup", "IPSec"),
                    # Cloud side
                    _edge("dx-a", "tgw-aws", "Transit VIF", "BGP"),
                    _edge("dx-b", "vwan-az", "ER Circuit", "BGP"),
                    _edge("vpn-backup", "drg-oci", "IPSec", "IPSec"),
                ],
            }
        ),
    },
    # 45 ─ Multi-Cloud SCCA (AWS + Azure)
    {
        "id": "tpl-scca-multicloud-aws-azure",
        "name": "Multi-Cloud SCCA (AWS + Azure)",
        "category": "SCCA / Landing Zone",
        "description": "Coordinated SCCA deployment spanning AWS GovCloud and Azure Government. Shared BCAP boundary, unified TCCM credential federation (IAM Identity Center ↔ Entra ID), cross-CSP logging aggregation, and dual VDSS stacks with synchronized security policies. Connected via Megaport/Equinix Fabric cloud peering.",
        "tags": json.dumps(
            [
                "scca",
                "multi-cloud",
                "aws",
                "azure",
                "govcloud",
                "government",
                "megaport",
                "federation",
                "vdss",
                "vdms",
                "tccm",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # AWS Side
                    _node("aws-tgw", "AWS Transit Gateway", "aws-tgw", 60, 100),
                    _node("aws-nfw", "AWS Network Firewall", "aws-nfw", 60, 250),
                    _node("aws-waf", "AWS WAF", "aws-waf", 60, 400),
                    _node("aws-gd", "GuardDuty", "aws-guardduty", 240, 100),
                    _node("aws-sh", "Security Hub", "aws-securityhub", 240, 250),
                    _node("aws-ct", "CloudTrail", "aws-ct", 240, 400),
                    _node("aws-kms", "KMS (GovCloud)", "aws-kms", 240, 550),
                    _node("aws-idc", "IAM Identity Center", "aws-idc", 60, 550),
                    _node(
                        "aws-mission",
                        "AWS Mission VPC",
                        "aws-vpc",
                        360,
                        100,
                        {"config": {"cidr": "10.1.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("aws-app", "App Subnet", "aws-subnet", 360, 250),
                    _node("aws-data", "Data Subnet", "aws-subnet", 360, 400),
                    # Cloud Peering Bridge (center)
                    _node(
                        "peering",
                        "Cloud Peering (Megaport)",
                        "cloud-peering",
                        480,
                        300,
                        {"config": {"provider": "Megaport", "bandwidth": "10G"}},
                    ),
                    _node(
                        "unified-log",
                        "Unified Log Aggregator",
                        "server",
                        480,
                        500,
                        {"config": {"purpose": "Cross-CSP SIEM correlation"}},
                    ),
                    # Azure Side
                    _node("az-vwan", "Azure Virtual WAN", "az-vwan", 900, 100),
                    _node("az-fw", "Azure Firewall Premium", "az-fw", 900, 250),
                    _node("az-appgw", "App Gateway WAF", "az-appgw", 900, 400),
                    _node("az-def", "Defender for Cloud", "az-defender", 720, 100),
                    _node("az-sen", "Sentinel", "az-sentinel", 720, 250),
                    _node("az-mon", "Monitor", "az-monitor", 720, 400),
                    _node("az-kv", "Key Vault (Gov)", "az-keyvault", 720, 550),
                    _node("az-entra", "Entra ID (Federation)", "az-entra", 900, 550),
                    _node(
                        "az-mission",
                        "Azure Mission VNet",
                        "az-vnet",
                        600,
                        100,
                        {"config": {"cidr": "10.2.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("az-app", "App Subnet", "az-subnet", 600, 250),
                    _node("az-data", "Data Subnet", "az-subnet", 600, 400),
                    # BCAP (bottom center)
                    _node(
                        "bcap",
                        "DISA BCAP (Shared)",
                        "firewall",
                        480,
                        700,
                        {"config": {"purpose": "Shared DISN boundary for both CSPs"}},
                    ),
                ],
                "edges": [
                    # AWS internal
                    _edge("aws-tgw", "aws-nfw", "Inspection", ""),
                    _edge("aws-nfw", "aws-waf", "L7 Filter", ""),
                    _edge("aws-tgw", "aws-mission", "TGW Attach", ""),
                    _edge("aws-mission", "aws-app", "", ""),
                    _edge("aws-mission", "aws-data", "", ""),
                    # AWS security
                    _edge("aws-tgw", "aws-gd", "Threat Intel", ""),
                    _edge("aws-tgw", "aws-sh", "Findings", ""),
                    _edge("aws-sh", "aws-ct", "Trail Logs", ""),
                    _edge("aws-mission", "aws-kms", "Encryption Keys", ""),
                    # Azure internal
                    _edge("az-vwan", "az-fw", "Inspection", ""),
                    _edge("az-fw", "az-appgw", "L7 Filter", ""),
                    _edge("az-vwan", "az-mission", "VNet Attach", ""),
                    _edge("az-mission", "az-app", "", ""),
                    _edge("az-mission", "az-data", "", ""),
                    # Azure security
                    _edge("az-vwan", "az-def", "Threat Intel", ""),
                    _edge("az-def", "az-sen", "Alerts", ""),
                    _edge("az-sen", "az-mon", "Log Analytics", ""),
                    _edge("az-mission", "az-kv", "Encryption Keys", ""),
                    # Bridge — Cloud Peering
                    _edge("aws-tgw", "peering", "Cloud Peering", "BGP"),
                    _edge("peering", "az-vwan", "Cloud Peering", "BGP"),
                    # Federation
                    _edge("aws-idc", "az-entra", "SAML Federation", "SAML"),
                    # Logging
                    _edge("aws-ct", "unified-log", "Log Feed", "TLS"),
                    _edge("az-mon", "unified-log", "Log Feed", "TLS"),
                    # BCAP
                    _edge("bcap", "aws-tgw", "DX", "BGP"),
                    _edge("bcap", "az-vwan", "ER", "BGP"),
                ],
            }
        ),
    },
    # 46 ─ SCCA Disaster Recovery & Continuity
    {
        "id": "tpl-scca-dr-continuity",
        "name": "SCCA Disaster Recovery & Continuity",
        "category": "SCCA / Landing Zone",
        "description": "SCCA-compliant disaster recovery architecture with dual-region VDSS/VDMS replicas, cross-region TGW peering, S3 cross-region replication for immutable logs, mission VPC failover with Route 53 health checks, and BCAP redundant connectivity. Supports RTO <4h / RPO <1h for IL4/IL5 workloads.",
        "tags": json.dumps(
            [
                "scca",
                "disaster-recovery",
                "dr",
                "continuity",
                "dual-region",
                "failover",
                "route53",
                "crr",
                "rto-4h",
                "rpo-1h",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Primary Region (us-gov-west-1)
                    _node("pri-tgw", "TGW Primary (us-gov-west-1)", "aws-tgw", 100, 60),
                    _node("pri-nfw", "Network Firewall (Primary)", "aws-nfw", 100, 200),
                    _node(
                        "pri-vdms",
                        "VDMS VPC (Primary)",
                        "aws-vpc",
                        280,
                        60,
                        {"config": {"cidr": "10.1.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("pri-ad", "Managed AD (Primary)", "aws-ad", 280, 200),
                    _node("pri-sechub", "Security Hub (Primary)", "aws-securityhub", 280, 340),
                    _node(
                        "pri-mission",
                        "Mission VPC (Primary)",
                        "aws-vpc",
                        100,
                        380,
                        {"config": {"cidr": "10.10.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("pri-app", "App Subnet", "aws-subnet", 100, 500),
                    _node("pri-data", "Data Subnet (RDS Multi-AZ)", "aws-subnet", 280, 500),
                    _node(
                        "pri-s3",
                        "Log Bucket (Primary)",
                        "server",
                        280,
                        640,
                        {"config": {"versioning": True, "crr_enabled": True}},
                    ),
                    # DR Region (us-gov-east-1)
                    _node("dr-tgw", "TGW DR (us-gov-east-1)", "aws-tgw", 640, 60),
                    _node("dr-nfw", "Network Firewall (DR)", "aws-nfw", 640, 200),
                    _node(
                        "dr-vdms",
                        "VDMS VPC (DR)",
                        "aws-vpc",
                        820,
                        60,
                        {"config": {"cidr": "10.2.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("dr-ad", "Managed AD (DR Replica)", "aws-ad", 820, 200),
                    _node("dr-sechub", "Security Hub (DR)", "aws-securityhub", 820, 340),
                    _node(
                        "dr-mission",
                        "Mission VPC (DR Standby)",
                        "aws-vpc",
                        640,
                        380,
                        {"config": {"cidr": "10.20.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node("dr-app", "App Subnet (Standby)", "aws-subnet", 640, 500),
                    _node("dr-data", "Data Subnet (RDS Read Replica)", "aws-subnet", 820, 500),
                    _node(
                        "dr-s3",
                        "Log Bucket (DR Replica)",
                        "server",
                        820,
                        640,
                        {"config": {"versioning": True, "crr_target": True}},
                    ),
                    # Shared / Cross-Region
                    _node(
                        "r53",
                        "Route 53 (Health Check + Failover)",
                        "aws-r53",
                        460,
                        60,
                        {"config": {"routing_policy": "failover", "health_check": True}},
                    ),
                    _node(
                        "tgw-peer",
                        "TGW Peering (Cross-Region)",
                        "aws-tgw",
                        460,
                        200,
                        {"config": {"purpose": "Cross-region TGW peering for DR failover"}},
                    ),
                    _node("bcap-pri", "BCAP (Primary Path)", "firewall", 460, 500),
                    _node("bcap-dr", "BCAP (DR Path)", "firewall", 460, 640),
                ],
                "edges": [
                    # Primary internal
                    _edge("pri-tgw", "pri-nfw", "Inspection", ""),
                    _edge("pri-tgw", "pri-vdms", "Attach", ""),
                    _edge("pri-tgw", "pri-mission", "Attach", ""),
                    _edge("pri-vdms", "pri-ad", "Directory", ""),
                    _edge("pri-vdms", "pri-sechub", "Findings", ""),
                    _edge("pri-mission", "pri-app", "", ""),
                    _edge("pri-mission", "pri-data", "", ""),
                    _edge("pri-vdms", "pri-s3", "Log Export", ""),
                    # DR internal
                    _edge("dr-tgw", "dr-nfw", "Inspection", ""),
                    _edge("dr-tgw", "dr-vdms", "Attach", ""),
                    _edge("dr-tgw", "dr-mission", "Attach", ""),
                    _edge("dr-vdms", "dr-ad", "Directory", ""),
                    _edge("dr-vdms", "dr-sechub", "Findings", ""),
                    _edge("dr-mission", "dr-app", "", ""),
                    _edge("dr-mission", "dr-data", "", ""),
                    _edge("dr-vdms", "dr-s3", "Log Export", ""),
                    # Cross-region
                    _edge("pri-tgw", "tgw-peer", "Peering", "BGP"),
                    _edge("tgw-peer", "dr-tgw", "Peering", "BGP"),
                    _edge("pri-s3", "dr-s3", "S3 CRR", "TLS"),
                    _edge("pri-ad", "dr-ad", "AD Replication", ""),
                    # DNS
                    _edge("r53", "pri-mission", "Primary", ""),
                    _edge("r53", "dr-mission", "Failover", ""),
                    # BCAP
                    _edge("bcap-pri", "pri-tgw", "DX", "BGP"),
                    _edge("bcap-dr", "dr-tgw", "DX", "BGP"),
                ],
            }
        ),
    },
    # 47 ─ SCCA Cost-Optimized (Shared Services)
    {
        "id": "tpl-scca-cost-optimized",
        "name": "SCCA Cost-Optimized (Shared Services)",
        "category": "SCCA / Landing Zone",
        "description": "Cost-optimized SCCA architecture with shared VDSS/VDMS serving multiple mission VPCs. Consolidates security stack (single Network Firewall, shared AD, shared Security Hub) across 3 mission owners to reduce per-mission cost. Transit Gateway route tables isolate mission traffic while sharing inspection path. Suitable for IL4 workloads with moderate security requirements.",
        "tags": json.dumps(
            ["scca", "cost-optimized", "shared-services", "multi-mission", "il4", "consolidated", "transit-gateway"]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Shared VDSS/VDMS (top)
                    _node(
                        "tgw",
                        "Transit Gateway (Shared)",
                        "aws-tgw",
                        400,
                        60,
                        {"config": {"route_tables": ["shared-security", "mission-1", "mission-2", "mission-3"]}},
                    ),
                    _node(
                        "nfw",
                        "Network Firewall (Shared)",
                        "aws-nfw",
                        200,
                        60,
                        {"config": {"purpose": "Single NFW serves all missions — cost savings ~60%"}},
                    ),
                    _node("waf", "WAF (Shared Rules)", "aws-waf", 200, 200),
                    _node(
                        "shield",
                        "Shield Advanced (Org)",
                        "aws-shield",
                        400,
                        200,
                        {"config": {"purpose": "Org-wide Shield — $3K/mo covers all accounts"}},
                    ),
                    _node("ad", "Managed AD (Shared)", "aws-ad", 600, 60),
                    _node("sechub", "Security Hub (Aggregator)", "aws-securityhub", 600, 200),
                    _node("kms", "KMS (Shared CMK)", "aws-kms", 400, 340),
                    _node("ct", "CloudTrail (Org Trail)", "aws-ct", 600, 340),
                    # Mission VPC 1
                    _node(
                        "m1-vpc",
                        "Mission 1 VPC",
                        "aws-vpc",
                        100,
                        500,
                        {"config": {"cidr": "10.1.0.0/16", "flow_logs_enabled": True, "owner": "Team Alpha"}},
                    ),
                    _node("m1-app", "M1 App Subnet", "aws-subnet", 100, 640),
                    # Mission VPC 2
                    _node(
                        "m2-vpc",
                        "Mission 2 VPC",
                        "aws-vpc",
                        400,
                        500,
                        {"config": {"cidr": "10.2.0.0/16", "flow_logs_enabled": True, "owner": "Team Bravo"}},
                    ),
                    _node("m2-app", "M2 App Subnet", "aws-subnet", 400, 640),
                    # Mission VPC 3
                    _node(
                        "m3-vpc",
                        "Mission 3 VPC",
                        "aws-vpc",
                        700,
                        500,
                        {"config": {"cidr": "10.3.0.0/16", "flow_logs_enabled": True, "owner": "Team Charlie"}},
                    ),
                    _node("m3-app", "M3 App Subnet", "aws-subnet", 700, 640),
                    # Connectivity
                    _node(
                        "dx",
                        "Direct Connect (Shared)",
                        "aws-dx",
                        200,
                        340,
                        {"config": {"bandwidth": "10G", "bfd_enabled": True}},
                    ),
                    _node("vpn", "VPN Backup", "aws-vpn", 100, 200),
                    # Cost annotations
                    _node(
                        "cost-note",
                        "Cost Savings Notes",
                        "server",
                        700,
                        340,
                        {
                            "config": {
                                "note": "Shared NFW saves ~$0.40/GB vs per-VPC; shared Shield $3K vs $15K; shared AD $0.09/hr vs $0.45/hr"
                            }
                        },
                    ),
                ],
                "edges": [
                    # Hub
                    _edge("tgw", "nfw", "Inspection", ""),
                    _edge("nfw", "waf", "L7", ""),
                    _edge("tgw", "shield", "DDoS", ""),
                    # Shared services
                    _edge("tgw", "ad", "Directory", ""),
                    _edge("tgw", "sechub", "Findings", ""),
                    _edge("sechub", "ct", "Trail Logs", ""),
                    _edge("tgw", "kms", "Encryption", ""),
                    # Missions
                    _edge("tgw", "m1-vpc", "TGW Attach", ""),
                    _edge("tgw", "m2-vpc", "TGW Attach", ""),
                    _edge("tgw", "m3-vpc", "TGW Attach", ""),
                    _edge("m1-vpc", "m1-app", "", ""),
                    _edge("m2-vpc", "m2-app", "", ""),
                    _edge("m3-vpc", "m3-app", "", ""),
                    # Connectivity
                    _edge("dx", "tgw", "DX", "BGP"),
                    _edge("vpn", "tgw", "Backup", "IPSec"),
                    # Cost references
                    _edge("cost-note", "shield", "Ref", ""),
                    _edge("cost-note", "nfw", "Ref", ""),
                ],
            }
        ),
    },
    # 48 ─ DevSecOps Pipeline in SCCA Network
    {
        "id": "tpl-devsecops-scca",
        "name": "DevSecOps Pipeline in SCCA Network",
        "category": "SCCA / Landing Zone",
        "description": "Secure CI/CD pipeline deployed within an SCCA-compliant network. Container build pipeline (CodePipeline → CodeBuild → ECR → EKS) isolated in a DevTools VPC behind VDSS inspection. SAST/DAST scanning gates, SBOM generation, image signing (AWS Signer), and artifact scanning before promotion to mission VPC. All traffic routes through TGW and Network Firewall.",
        "tags": json.dumps(
            [
                "scca",
                "devsecops",
                "cicd",
                "pipeline",
                "sast",
                "sbom",
                "container",
                "eks",
                "security-gate",
                "supply-chain",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # VDSS Inspection (top-left)
                    _node("tgw", "Transit Gateway", "aws-tgw", 100, 60),
                    _node("nfw", "Network Firewall", "aws-nfw", 100, 200),
                    # Security Services (top-right)
                    _node("sechub", "Security Hub", "aws-securityhub", 400, 60),
                    _node("inspector", "Inspector (CVE Scan)", "aws-inspector", 600, 60),
                    _node("guardduty", "GuardDuty", "aws-guardduty", 400, 200),
                    _node("kms", "KMS (Artifact Signing)", "aws-kms", 600, 200),
                    # DevTools VPC (center — pipeline flow)
                    _node(
                        "dev-vpc",
                        "DevTools VPC",
                        "aws-vpc",
                        300,
                        380,
                        {"config": {"cidr": "10.50.0.0/16", "flow_logs_enabled": True, "purpose": "CI/CD pipeline"}},
                    ),
                    _node(
                        "codecommit",
                        "CodeCommit (Source)",
                        "server",
                        100,
                        380,
                        {"config": {"purpose": "Git repository — air-gap safe"}},
                    ),
                    _node(
                        "codebuild",
                        "CodeBuild (Build + SAST)",
                        "server",
                        100,
                        520,
                        {"config": {"purpose": "Build container + run bandit/ruff/SAST"}},
                    ),
                    _node(
                        "ecr",
                        "ECR (Signed Images)",
                        "server",
                        300,
                        520,
                        {"config": {"purpose": "Container registry — image scanning enabled", "scan_on_push": True}},
                    ),
                    _node(
                        "signer",
                        "AWS Signer (Integrity)",
                        "server",
                        500,
                        520,
                        {"config": {"purpose": "Code signing for artifact integrity"}},
                    ),
                    _node(
                        "sbom",
                        "SBOM Generator",
                        "server",
                        300,
                        660,
                        {"config": {"purpose": "CycloneDX SBOM for supply chain compliance"}},
                    ),
                    # Gate (promotion checkpoint)
                    _node(
                        "gate",
                        "Security Gate (Pass/Fail)",
                        "firewall",
                        500,
                        380,
                        {
                            "config": {
                                "purpose": "Blocks deploy if: CAT1 STIG, critical CVE, unsigned image, missing SBOM"
                            }
                        },
                    ),
                    # Mission VPC (right — deployment target)
                    _node(
                        "mission-vpc",
                        "Mission VPC (Prod)",
                        "aws-vpc",
                        700,
                        380,
                        {"config": {"cidr": "10.10.0.0/16", "flow_logs_enabled": True}},
                    ),
                    _node(
                        "eks",
                        "EKS Cluster (Prod)",
                        "server",
                        700,
                        520,
                        {"config": {"purpose": "Production Kubernetes — hardened, read-only rootfs"}},
                    ),
                    _node("alb", "ALB (Internal)", "aws-alb", 700, 660),
                    # Logging
                    _node("ct", "CloudTrail (Pipeline Audit)", "aws-ct", 100, 660),
                    _node("flowlogs", "VPC Flow Logs", "aws-flowlogs", 500, 660),
                ],
                "edges": [
                    # Pipeline flow
                    _edge("codecommit", "codebuild", "Source", ""),
                    _edge("codebuild", "ecr", "Push Image", ""),
                    _edge("ecr", "signer", "Sign", ""),
                    _edge("ecr", "sbom", "Generate SBOM", ""),
                    _edge("signer", "gate", "Verify", ""),
                    _edge("gate", "mission-vpc", "Promote", ""),
                    # VPC
                    _edge("dev-vpc", "codecommit", "Attach", ""),
                    _edge("dev-vpc", "codebuild", "Attach", ""),
                    _edge("dev-vpc", "ecr", "Attach", ""),
                    _edge("dev-vpc", "signer", "Attach", ""),
                    _edge("dev-vpc", "sbom", "Attach", ""),
                    # Security
                    _edge("inspector", "ecr", "CVE Scan", ""),
                    _edge("inspector", "gate", "Findings", ""),
                    _edge("sechub", "gate", "Compliance", ""),
                    _edge("guardduty", "sechub", "Threats", ""),
                    # Mission
                    _edge("mission-vpc", "eks", "", ""),
                    _edge("eks", "alb", "Ingress", ""),
                    # Network
                    _edge("tgw", "nfw", "Inspection", ""),
                    _edge("tgw", "dev-vpc", "Attach", ""),
                    _edge("tgw", "mission-vpc", "Attach", ""),
                    # Audit
                    _edge("codebuild", "ct", "Build Log", ""),
                    _edge("dev-vpc", "flowlogs", "Logging", ""),
                    # Signing
                    _edge("kms", "signer", "Signing Key", ""),
                ],
            }
        ),
    },
    # 49 ─ PCI-DSS v4.0 Network Segmentation
    {
        "id": "tpl-pci-dss-network",
        "name": "PCI-DSS v4.0 Network Segmentation",
        "category": "Compliance",
        "description": "PCI-DSS v4.0 cardholder data environment network with explicit CDE boundary, segmentation controls, and monitoring.",
        "tags": json.dumps(["pci-dss", "compliance", "cde", "segmentation", "payment", "cardholder"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("inet-rtr", "Internet Router", "router", 400, 40),
                    _node("ext-fw", "External Firewall", "firewall", 400, 160),
                    _node("dmz-web", "DMZ Web Server", "server", 200, 280),
                    _node("int-fw", "Internal Firewall", "firewall", 400, 280),
                    _node("cde-sw", "CDE Switch", "switch-l3", 400, 400),
                    _node("pos", "POS Terminal", "server", 200, 520),
                    _node("card-db", "Card Database", "database", 400, 520),
                    _node("qsa", "QSA Audit Server", "server", 600, 520),
                    _node("log-col", "Log Collector", "siem", 600, 280),
                    _node("ids", "IDS/IPS", "firewall", 600, 160),
                ],
                "edges": [
                    _edge("inet-rtr", "ext-fw", "Untrusted", ""),
                    _edge("ext-fw", "dmz-web", "DMZ Zone", "HTTPS"),
                    _edge("ext-fw", "int-fw", "Filtered", ""),
                    _edge("ext-fw", "ids", "Mirror", ""),
                    _edge("int-fw", "cde-sw", "CDE Boundary", ""),
                    _edge("cde-sw", "pos", "POS Traffic", "TLS"),
                    _edge("cde-sw", "card-db", "Card Data", "TLS"),
                    _edge("cde-sw", "qsa", "Audit Access", "TLS"),
                    _edge("ids", "log-col", "Alerts", ""),
                    _edge("int-fw", "log-col", "FW Logs", ""),
                    _edge("card-db", "log-col", "DB Audit", "TLS"),
                ],
            }
        ),
    },
    # 50 ─ HIPAA Network Isolation
    {
        "id": "tpl-hipaa-network",
        "name": "HIPAA Network Isolation",
        "category": "Compliance",
        "description": "HIPAA-compliant network with PHI data isolation, encrypted transit, access logging, and BAA partner connectivity.",
        "tags": json.dumps(["hipaa", "compliance", "phi", "healthcare", "encryption", "baa"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("igw", "Internet Gateway", "router", 400, 40),
                    _node("fw", "Firewall", "firewall", 400, 160),
                    _node("phi-app", "PHI Application Server", "server", 200, 300),
                    _node("phi-db", "PHI Database", "database", 200, 440),
                    _node("vpn-baa", "VPN Gateway (BAA Partner)", "router", 600, 160),
                    _node("audit-log", "Audit Log Server", "siem", 600, 300),
                    _node("enc-gw", "Encryption Gateway", "firewall", 400, 300),
                    _node("nac", "NAC Controller", "server", 400, 440),
                ],
                "edges": [
                    _edge("igw", "fw", "Perimeter", ""),
                    _edge("fw", "enc-gw", "Encrypted Transit", "TLS"),
                    _edge("enc-gw", "phi-app", "PHI Access", "TLS"),
                    _edge("phi-app", "phi-db", "PHI Query", "TLS"),
                    _edge("vpn-baa", "fw", "BAA Tunnel", "IPSec"),
                    _edge("fw", "audit-log", "Access Logs", "TLS"),
                    _edge("phi-app", "audit-log", "PHI Access Log", "TLS"),
                    _edge("phi-db", "audit-log", "DB Audit Log", "TLS"),
                    _edge("nac", "fw", "Policy Enforcement", ""),
                    _edge("nac", "phi-app", "Endpoint Validation", ""),
                ],
            }
        ),
    },
    # 51 ─ Kubernetes CNI Network Architecture
    {
        "id": "tpl-k8s-cni",
        "name": "Kubernetes CNI Network Architecture",
        "category": "Container",
        "description": "Kubernetes cluster networking with CNI (Calico/Cilium), network policies, service mesh, and ingress controller.",
        "tags": json.dumps(["kubernetes", "k8s", "cni", "calico", "cilium", "istio", "service-mesh", "container"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("ingress", "Ingress Controller", "router", 400, 40),
                    _node("api-server", "K8s API Server", "server", 200, 160),
                    _node("coredns", "CoreDNS", "server", 600, 160),
                    _node("cni", "Calico/Cilium CNI", "switch-l3", 400, 280),
                    _node("pod-net", "Pod Network", "cloud", 400, 400),
                    _node("mesh", "Service Mesh (Istio)", "server", 200, 400),
                    _node("ext-lb", "External LB", "router", 400, 520),
                    _node("etcd", "etcd", "database", 600, 400),
                ],
                "edges": [
                    _edge("ingress", "cni", "Ingress-to-Pod", "HTTPS"),
                    _edge("cni", "pod-net", "Pod-to-Pod", ""),
                    _edge("pod-net", "mesh", "Service-to-Service", "mTLS"),
                    _edge("api-server", "etcd", "Cluster State", "TLS"),
                    _edge("api-server", "cni", "Network Policy", ""),
                    _edge("coredns", "pod-net", "DNS Resolution", ""),
                    _edge("ingress", "ext-lb", "External Traffic", "HTTPS"),
                    _edge("mesh", "api-server", "Config Sync", "TLS"),
                    _edge("cni", "coredns", "Service Discovery", ""),
                ],
            }
        ),
    },
]
