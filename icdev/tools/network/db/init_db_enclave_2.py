"""Network canvas enclave snippet seeds, part 2 of 2.

Imported by ``init_db``, which is the entry point; do not import this directly.
"""

import json

from icdev.tools.network.db.init_db_seed_helpers import _edge, _node

ENCLAVE_SNIPPETS_PART_2 = [
    # 11 ─ Kubernetes Network Policy
    {
        "id": "snip-k8s-netpol",
        "name": "Kubernetes Network Policy",
        "category": "Container",
        "description": (
            "Kubernetes NetworkPolicy snippet showing default-deny with explicit "
            "allow rules between tiers. Ingress controller forwards to frontend pods, "
            "frontend allowed to backend, backend allowed to database."
        ),
        "classification_level": "CUI",
        "impact_level": "IL4",
        "stig_controls": json.dumps(
            [
                "AC-4",
                "SC-7",
                "SC-7(5)",
                "CM-7",
            ]
        ),
        "tags": json.dumps(["kubernetes", "k8s", "network-policy", "container", "micro-segmentation"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("np-ingress", "Ingress Controller", "router", 300, 40),
                    _node("np-frontend", "Frontend Pod", "server", 300, 180),
                    _node("np-backend", "Backend Pod", "server", 300, 320),
                    _node("np-db", "Database Pod", "database", 300, 460),
                    _node("np-deny", "Deny-All Default Policy", "firewall", 550, 250),
                ],
                "edges": [
                    _edge("np-ingress", "np-frontend", "Allow Ingress", "HTTPS"),
                    _edge("np-frontend", "np-backend", "Allow Frontend→Backend", "gRPC"),
                    _edge("np-backend", "np-db", "Allow Backend→DB", "TCP/5432"),
                    _edge("np-deny", "np-frontend", "Default Deny", ""),
                    _edge("np-deny", "np-backend", "Default Deny", ""),
                    _edge("np-deny", "np-db", "Default Deny", ""),
                ],
            }
        ),
    },
    # 12 ─ PCI CDE Isolation Zone
    {
        "id": "snip-pci-cde-zone",
        "name": "PCI CDE Isolation Zone",
        "category": "Compliance",
        "description": (
            "Complete PCI-DSS Cardholder Data Environment micro-zone. "
            "Dedicated CDE firewall isolates POS devices, card processor, "
            "and HSM for cryptographic key management. All flows encrypted."
        ),
        "classification_level": "CUI",
        "impact_level": "IL4",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-8",
                "SC-8(1)",
                "SC-13",
                "SC-28",
            ]
        ),
        "tags": json.dumps(["pci-dss", "cde", "compliance", "hsm", "payment", "segmentation"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("cde-fw", "CDE Firewall", "firewall", 300, 40),
                    _node("cde-sw", "CDE Switch", "switch-l3", 300, 180),
                    _node("pos-dev", "POS Device", "server", 100, 320),
                    _node("card-proc", "Card Processor", "server", 300, 320),
                    _node("hsm", "HSM", "server", 500, 320),
                ],
                "edges": [
                    _edge("cde-fw", "cde-sw", "CDE Boundary", ""),
                    _edge("cde-sw", "pos-dev", "POS Traffic", "TLS"),
                    _edge("cde-sw", "card-proc", "Transaction", "TLS"),
                    _edge("card-proc", "hsm", "Key Ops", "TLS"),
                    _edge("pos-dev", "card-proc", "Card Data", "TLS"),
                ],
            }
        ),
    },
    # 13 ─ HIPAA PHI Data Flow
    {
        "id": "snip-hipaa-phi-flow",
        "name": "HIPAA PHI Data Flow",
        "category": "Compliance",
        "description": (
            "HIPAA-compliant Protected Health Information data flow. "
            "All PHI flows encrypted end-to-end through an encryption gateway. "
            "Every access logged to audit logger for HIPAA audit trail requirements."
        ),
        "classification_level": "CUI",
        "impact_level": "IL4",
        "stig_controls": json.dumps(
            [
                "SC-8",
                "SC-8(1)",
                "SC-28",
                "AU-2",
                "AU-12",
                "AC-3",
            ]
        ),
        "tags": json.dumps(["hipaa", "phi", "compliance", "encryption", "audit", "healthcare"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("ehr", "EHR System", "server", 100, 200),
                    _node("phi-db", "PHI Database", "database", 400, 200),
                    _node("enc-gw", "Encryption Gateway", "firewall", 250, 60),
                    _node("audit-log", "Audit Logger", "siem", 250, 340),
                ],
                "edges": [
                    _edge("ehr", "enc-gw", "PHI Request", "TLS"),
                    _edge("enc-gw", "phi-db", "Encrypted PHI", "TLS"),
                    _edge("ehr", "audit-log", "Access Log", "TLS"),
                    _edge("phi-db", "audit-log", "Query Log", "TLS"),
                    _edge("enc-gw", "audit-log", "Crypto Log", "TLS"),
                ],
            }
        ),
    },
    # 14 ─ PQC Hybrid Key Exchange
    {
        "id": "snip-pqc-hybrid",
        "name": "PQC Hybrid Key Exchange",
        "category": "Quantum",
        "description": (
            "Post-quantum hybrid key exchange snippet showing algorithm negotiation. "
            "Client connects to PQC-TLS terminator which negotiates ML-KEM with the key server "
            "or falls back to classical ECDH when PQC is unavailable."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "SC-8",
                "SC-8(1)",
                "SC-13",
                "SC-12",
            ]
        ),
        "tags": json.dumps(["pqc", "post-quantum", "ml-kem", "hybrid-tls", "key-exchange", "quantum"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("client", "Client", "server", 100, 200),
                    _node("pqc-tls", "PQC-TLS Terminator", "firewall", 300, 200),
                    _node("ml-kem-srv", "ML-KEM Key Server", "server", 500, 100),
                    _node("classical-fb", "Classical Fallback", "server", 500, 300),
                ],
                "edges": [
                    _edge("client", "pqc-tls", "TLS ClientHello", "Hybrid-TLS"),
                    _edge("pqc-tls", "ml-kem-srv", "PQC Negotiation", "ML-KEM-768"),
                    _edge("pqc-tls", "classical-fb", "ECDH Fallback", "X25519"),
                    _edge("ml-kem-srv", "pqc-tls", "Encapsulated Key", "ML-KEM-768"),
                ],
            }
        ),
    },
    # 15 ─ IoT Device Onboarding
    {
        "id": "snip-iot-onboarding",
        "name": "IoT Device Onboarding",
        "category": "IoT",
        "description": (
            "Secure IoT device provisioning flow. New device contacts bootstrap server, "
            "obtains certificate from CA, registers in device registry, "
            "and receives policy from policy engine before joining the network."
        ),
        "classification_level": "CUI",
        "impact_level": "IL4",
        "stig_controls": json.dumps(
            [
                "IA-3",
                "IA-5",
                "CM-2",
                "CM-8",
                "SC-17",
            ]
        ),
        "tags": json.dumps(["iot", "onboarding", "provisioning", "device-identity", "certificate", "bootstrap"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("new-dev", "New IoT Device", "server", 100, 200),
                    _node("bootstrap", "Bootstrap Server", "server", 300, 100),
                    _node("ca", "Certificate Authority", "server", 500, 100),
                    _node("registry", "Device Registry", "database", 500, 300),
                    _node("policy", "Policy Engine", "server", 300, 300),
                ],
                "edges": [
                    _edge("new-dev", "bootstrap", "Discovery", "CoAP"),
                    _edge("bootstrap", "ca", "Cert Request", "TLS"),
                    _edge("ca", "new-dev", "Device Cert", "TLS"),
                    _edge("bootstrap", "registry", "Register", "TLS"),
                    _edge("registry", "policy", "Device Profile", ""),
                    _edge("policy", "new-dev", "Access Policy", "TLS"),
                ],
            }
        ),
    },
    # 16 ─ SCCA BCAP Network Pattern
    {
        "id": "snip-scca-bcap-network",
        "name": "SCCA BCAP Network Pattern",
        "category": "SCCA",
        "description": (
            "Minimal SCCA Boundary Cloud Access Point network pattern: BCAP firewall, "
            "BCAP router, AWS Network Firewall for deep-packet inspection, and Transit "
            "Gateway hub. Drop onto any GovCloud topology to add SCCA-compliant ingress."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-7(5)",
                "AC-4",
                "SI-4",
                "AU-2",
            ]
        ),
        "tags": json.dumps(["scca", "bcap", "dod", "govcloud", "transit-gateway"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("bcap-fw", "BCAP FW", "firewall", 100, 100),
                    _node("bcap-rtr", "BCAP Router", "router", 300, 100),
                    _node("bcap-nfw", "Network Firewall", "aws-nfw", 500, 100),
                    _node("tgw", "Transit GW", "aws-tgw", 700, 100),
                ],
                "edges": [
                    _edge("bcap-fw", "bcap-rtr", "Filtered", ""),
                    _edge("bcap-rtr", "bcap-nfw", "Inspection", ""),
                    _edge("bcap-nfw", "tgw", "Forwarded", ""),
                ],
            }
        ),
    },
    # 17 ─ Hub-Spoke Network
    {
        "id": "snip-hub-spoke-network",
        "name": "Hub-Spoke Network",
        "category": "Landing Zone",
        "description": (
            "Minimal hub-spoke network pattern with Azure Firewall hub and two spoke VNets. "
            "Use as a starting point for any hub-spoke landing zone design."
        ),
        "classification_level": "CUI",
        "impact_level": "IL4",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "AC-4",
                "SC-7(5)",
            ]
        ),
        "tags": json.dumps(["hub-spoke", "azure", "firewall", "landing-zone"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("hub-fw", "Hub Firewall", "az-fw", 300, 100),
                    _node("spoke1", "Spoke 1", "az-vnet", 100, 280),
                    _node("spoke2", "Spoke 2", "az-vnet", 500, 280),
                ],
                "edges": [
                    _edge("spoke1", "hub-fw", "Spoke Peering", ""),
                    _edge("spoke2", "hub-fw", "Spoke Peering", ""),
                ],
            }
        ),
    },
    # ── AWS Direct Connect GovCloud (IL4/IL5) ─────────────────────────────────
    {
        "id": "snip-aws-dx-govcloud",
        "name": "AWS Direct Connect — GovCloud (IL4/IL5)",
        "category": "Hybrid Cloud",
        "description": (
            "AWS Direct Connect to GovCloud (US) region for CUI workloads. "
            "Includes FIPS 140-2 validated encryption (MACsec or IPsec overlay), "
            "dedicated 10 Gbps connection via GovCloud-approved colocation, "
            "BGP with MD5 authentication, and BFD fast failover. "
            "Compliant with FedRAMP High, DoD IL4/IL5, and NIST 800-53 Rev 5."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-7(4)",
                "SC-8",
                "SC-8(1)",
                "SC-13",
                "AC-4",
                "CA-3",
                "AU-2",
                "AU-12",
                "SI-4",
                "IA-2",
                "IA-7",
            ]
        ),
        "tags": json.dumps(
            [
                "aws",
                "direct-connect",
                "govcloud",
                "il4",
                "il5",
                "cui",
                "fips",
                "fedramp-high",
                "macsec",
                "bgp",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "cust-rtr",
                        "CE Router (FIPS)",
                        "router",
                        100,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                                "fips_mode": "FIPS 140-2 Level 2",
                                "role": "Customer edge — BGP to AWS GovCloud DX (ASN 7224)",
                                "macsec": "MACsec 256-bit AES-GCM (if supported by DX location)",
                                "notes": "If MACsec unavailable, use IPsec VPN overlay for SC-8(1) encryption",
                            }
                        },
                    ),
                    _node(
                        "dx-port",
                        "AWS DX Port (GovCloud)",
                        "odf",
                        340,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "DX port at GovCloud-approved colocation",
                                "locations": "Equinix DC, CoreSite VA, QTS (ITAR/GovCloud approved)",
                                "speed": "1 Gbps / 10 Gbps dedicated",
                            }
                        },
                    ),
                    _node(
                        "dx-rtr",
                        "AWS DX Router (GovCloud)",
                        "router",
                        540,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "owner": "AWS (managed)",
                                "bgp_asn": "7224",
                                "notes": "GovCloud DX endpoints are physically in US only",
                            }
                        },
                    ),
                    _node(
                        "vgw",
                        "VGW / TGW (GovCloud)",
                        "router",
                        540,
                        380,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "Virtual Private Gateway or Transit Gateway in us-gov-west-1",
                                "notes": "TGW recommended for multi-VPC GovCloud architectures",
                            }
                        },
                    ),
                    _node(
                        "vpc",
                        "GovCloud VPC",
                        "aws-vpc",
                        540,
                        520,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "GovCloud VPC (us-gov-west-1 / us-gov-east-1)",
                                "notes": "FedRAMP High authorized, ITAR compliant",
                            }
                        },
                    ),
                    _node(
                        "on-prem",
                        "On-Prem (CUI Enclave)",
                        "switch-l3",
                        100,
                        380,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                                "role": "CUI-authorized on-premises network",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("on-prem", "cust-rtr", "Uplink (encrypted)", "OSPF"),
                    _edge("cust-rtr", "dx-port", "Dedicated DX (MACsec)", "802.1Q"),
                    _edge("dx-port", "dx-rtr", "Internal", ""),
                    _edge("dx-rtr", "vgw", "Private VIF", "eBGP + MD5"),
                    _edge("vgw", "vpc", "Route Propagation", ""),
                ],
            }
        ),
    },
    # ── Azure ExpressRoute Government (IL4/IL5) ──────────────────────────────
    {
        "id": "snip-azure-er-gov",
        "name": "Azure ExpressRoute — Government (IL4/IL5)",
        "category": "Hybrid Cloud",
        "description": (
            "Azure ExpressRoute to Azure Government regions for CUI workloads. "
            "Includes FIPS 140-2 validated encryption (MACsec on ER Direct or IPsec), "
            "dual primary/secondary circuits for 99.95% SLA, BGP with MD5, BFD. "
            "Compliant with FedRAMP High, DoD IL4/IL5, and NIST 800-53 Rev 5."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-7(4)",
                "SC-8",
                "SC-8(1)",
                "SC-13",
                "AC-4",
                "CA-3",
                "AU-2",
                "AU-12",
                "SI-4",
                "IA-2",
                "IA-7",
            ]
        ),
        "tags": json.dumps(
            [
                "azure",
                "expressroute",
                "government",
                "il4",
                "il5",
                "cui",
                "fips",
                "fedramp-high",
                "macsec",
                "bgp",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "ce-pri",
                        "CE Router Primary (FIPS)",
                        "router",
                        100,
                        160,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                                "fips_mode": "FIPS 140-2 Level 2",
                                "role": "Primary CE — BGP to MSEE (Azure ASN 12076)",
                                "macsec": "MACsec on ER Direct (10/100 Gbps) or IPsec overlay",
                            }
                        },
                    ),
                    _node(
                        "ce-sec",
                        "CE Router Secondary (FIPS)",
                        "router",
                        100,
                        340,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                                "fips_mode": "FIPS 140-2 Level 2",
                                "role": "Secondary CE — required for Azure SLA",
                            }
                        },
                    ),
                    _node(
                        "msee-pri",
                        "MSEE Primary (AzGov)",
                        "router",
                        400,
                        160,
                        {
                            "config": {
                                "classification": "CUI",
                                "owner": "Microsoft (managed)",
                                "bgp_asn": "12076",
                                "region": "Azure Government (USGov Virginia / USGov Arizona)",
                            }
                        },
                    ),
                    _node(
                        "msee-sec",
                        "MSEE Secondary (AzGov)",
                        "router",
                        400,
                        340,
                        {
                            "config": {
                                "classification": "CUI",
                                "owner": "Microsoft (managed)",
                                "bgp_asn": "12076",
                            }
                        },
                    ),
                    _node(
                        "er-gw",
                        "ER Gateway (AzGov)",
                        "router",
                        620,
                        250,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "Zone-redundant ER Gateway (ErGw1Az/ErGw2Az/ErGw3Az)",
                                "region": "USGov Virginia / USGov Arizona",
                            }
                        },
                    ),
                    _node(
                        "vnet",
                        "AzGov VNet",
                        "az-vnet",
                        800,
                        250,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "Azure Government VNet (FedRAMP High, IL5 authorized)",
                            }
                        },
                    ),
                    _node(
                        "on-prem",
                        "On-Prem (CUI Enclave)",
                        "switch-l3",
                        100,
                        500,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("on-prem", "ce-pri", "Uplink", "OSPF"),
                    _edge("on-prem", "ce-sec", "Uplink", "OSPF"),
                    _edge("ce-pri", "msee-pri", "Primary (MACsec/IPsec)", "eBGP + MD5"),
                    _edge("ce-sec", "msee-sec", "Secondary (MACsec/IPsec)", "eBGP + MD5"),
                    _edge("msee-pri", "er-gw", "Private Peering", ""),
                    _edge("msee-sec", "er-gw", "Private Peering", ""),
                    _edge("er-gw", "vnet", "Gateway Connection", ""),
                ],
            }
        ),
    },
    # ── GCP Cloud Interconnect Government (IL4/IL5) ──────────────────────────
    {
        "id": "snip-gcp-interconnect-gov",
        "name": "GCP Cloud Interconnect — Assured Workloads (IL4/IL5)",
        "category": "Hybrid Cloud",
        "description": (
            "GCP Dedicated Interconnect to Assured Workloads environment for CUI. "
            "Includes FIPS 140-2 validated encryption via HA VPN overlay on Interconnect, "
            "Cloud Router with custom route advertisements, and BFD-equivalent health checks. "
            "Compliant with FedRAMP High, DoD IL4/IL5, and NIST 800-53 Rev 5. "
            "Note: GCP uses Assured Workloads (not a separate region) for IL4/IL5 compliance."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-7(4)",
                "SC-8",
                "SC-8(1)",
                "SC-13",
                "AC-4",
                "CA-3",
                "AU-2",
                "AU-12",
                "SI-4",
                "IA-2",
                "IA-7",
            ]
        ),
        "tags": json.dumps(
            [
                "gcp",
                "cloud-interconnect",
                "assured-workloads",
                "il4",
                "il5",
                "cui",
                "fips",
                "fedramp-high",
                "bgp",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "cust-rtr",
                        "CE Router (FIPS)",
                        "router",
                        100,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                                "fips_mode": "FIPS 140-2 Level 2",
                                "role": "CE router — BGP to Cloud Router (Google ASN 16550)",
                                "encryption": "HA VPN over Interconnect (IPsec) for SC-8(1) compliance",
                                "notes": "GCP Interconnect does not natively support MACsec; use HA VPN overlay",
                            }
                        },
                    ),
                    _node(
                        "gcp-port",
                        "GCP Interconnect Port",
                        "odf",
                        340,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "Google peering edge at Assured Workloads-approved facility",
                                "speed": "10 Gbps / 100 Gbps dedicated",
                            }
                        },
                    ),
                    _node(
                        "gcp-edge",
                        "Google Peering Edge",
                        "router",
                        540,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "owner": "Google (managed)",
                                "bgp_asn": "16550",
                            }
                        },
                    ),
                    _node(
                        "ha-vpn",
                        "HA VPN Gateway",
                        "fips-140-l3",
                        540,
                        350,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "HA VPN over Interconnect — FIPS-validated IPsec encryption",
                                "encryption": "AES-256-GCM, IKEv2, FIPS 140-2 validated",
                                "notes": "Required for SC-8(1) transit encryption on GCP Interconnect",
                            }
                        },
                    ),
                    _node(
                        "cloud-rtr",
                        "Cloud Router (Assured)",
                        "router",
                        540,
                        500,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "GCP Cloud Router in Assured Workloads folder",
                            }
                        },
                    ),
                    _node(
                        "vpc",
                        "Assured Workloads VPC",
                        "gcp-vpc",
                        740,
                        500,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "VPC in Assured Workloads folder (IL4/IL5)",
                                "notes": "Org policy restricts to US regions, CMEK required",
                            }
                        },
                    ),
                    _node(
                        "on-prem",
                        "On-Prem (CUI Enclave)",
                        "switch-l3",
                        100,
                        400,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("on-prem", "cust-rtr", "Uplink", "OSPF"),
                    _edge("cust-rtr", "gcp-port", "Dedicated Interconnect", "802.1Q"),
                    _edge("gcp-port", "gcp-edge", "Internal", ""),
                    _edge("gcp-edge", "ha-vpn", "HA VPN over Interconnect", "IPsec"),
                    _edge("ha-vpn", "cloud-rtr", "Encrypted Tunnel", "eBGP"),
                    _edge("cloud-rtr", "vpc", "Route Propagation", ""),
                ],
            }
        ),
    },
    # ── OCI FastConnect Government (IL4/IL5) ─────────────────────────────────
    {
        "id": "snip-oci-fc-gov",
        "name": "OCI FastConnect — Government Cloud (IL4/IL5)",
        "category": "Hybrid Cloud",
        "description": (
            "OCI FastConnect to Oracle Government Cloud for CUI workloads. "
            "Includes FIPS 140-2 encryption via IPsec VPN overlay, "
            "DRG v2 with advanced route distribution, and private peering. "
            "Compliant with FedRAMP High, DoD IL4/IL5, DISA STIG, and NIST 800-53 Rev 5. "
            "OCI Government Cloud regions: us-langley-1 (IC Gov), us-luke-1 (DoD), "
            "us-gov-ashburn-1, us-gov-chicago-1, us-gov-phoenix-1."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-7(4)",
                "SC-8",
                "SC-8(1)",
                "SC-13",
                "AC-4",
                "CA-3",
                "AU-2",
                "AU-12",
                "SI-4",
                "IA-2",
                "IA-7",
            ]
        ),
        "tags": json.dumps(
            [
                "oci",
                "oracle",
                "fastconnect",
                "government",
                "il4",
                "il5",
                "cui",
                "fips",
                "fedramp-high",
                "bgp",
                "drg",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "cust-rtr",
                        "CE Router (FIPS)",
                        "router",
                        100,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                                "fips_mode": "FIPS 140-2 Level 2",
                                "role": "CE router — BGP to Oracle Gov edge (ASN 31898)",
                                "encryption": "IPsec VPN overlay for SC-8(1) transit encryption",
                            }
                        },
                    ),
                    _node(
                        "fc-port",
                        "OCI FC Port (Gov)",
                        "odf",
                        340,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "FastConnect port at Gov-approved colocation",
                                "speed": "1 Gbps / 10 Gbps",
                                "locations": "Equinix DC, CoreSite VA (FedRAMP authorized)",
                            }
                        },
                    ),
                    _node(
                        "oci-edge",
                        "Oracle Gov Edge Router",
                        "router",
                        540,
                        200,
                        {
                            "config": {
                                "classification": "CUI",
                                "owner": "Oracle (managed)",
                                "bgp_asn": "31898",
                            }
                        },
                    ),
                    _node(
                        "ipsec-gw",
                        "IPsec VPN Overlay",
                        "fips-140-l3",
                        540,
                        350,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "CPE IPsec tunnel over FastConnect for FIPS encryption",
                                "encryption": "AES-256-GCM, IKEv2, FIPS 140-2",
                                "notes": "OCI FastConnect does not natively encrypt; use IPsec overlay",
                            }
                        },
                    ),
                    _node(
                        "drg",
                        "DRG v2 (Gov Cloud)",
                        "router",
                        540,
                        500,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "Dynamic Routing Gateway in OCI Gov region",
                                "features": "Route distribution policies, multi-VCN attachment",
                                "region": "us-gov-ashburn-1 / us-gov-phoenix-1",
                            }
                        },
                    ),
                    _node(
                        "vcn",
                        "Gov Cloud VCN",
                        "oci-vcn",
                        740,
                        500,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "VCN in OCI Government Cloud (FedRAMP High, IL5)",
                                "notes": "Security lists + NSGs must restrict to CUI-authorized CIDRs",
                            }
                        },
                    ),
                    _node(
                        "on-prem",
                        "On-Prem (CUI Enclave)",
                        "switch-l3",
                        100,
                        400,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("on-prem", "cust-rtr", "Uplink", "OSPF"),
                    _edge("cust-rtr", "fc-port", "FastConnect (Dedicated)", "802.1Q"),
                    _edge("fc-port", "oci-edge", "Internal", ""),
                    _edge("oci-edge", "ipsec-gw", "IPsec over FastConnect", "IPsec"),
                    _edge("ipsec-gw", "drg", "Encrypted Private VC", "eBGP"),
                    _edge("drg", "vcn", "DRG Attachment", ""),
                ],
            }
        ),
    },
    # ── DWDM Ring + MPLS Overlay — CUI/IL5 Compliant ────────────────────────
    {
        "id": "snip-dwdm-mpls-cui",
        "name": "DWDM Ring + MPLS Overlay — CUI (IL4/IL5)",
        "category": "Transport / Optical",
        "description": (
            "DWDM metro ring with MPLS L3VPN overlay for CUI transport. "
            "Layer 1: DWDM 96-channel ring with BLSR protection. "
            "Layer 2: KG-series Type 1 encryptors (FIPS 140-2/3) at every handoff. "
            "Layer 3: MPLS PE routers with VRF isolation, MP-BGP, BFD. "
            "Compliant with NIST 800-53, DISA STIG, FedRAMP High, DoD IL4/IL5."
        ),
        "classification_level": "CUI",
        "impact_level": "IL5",
        "stig_controls": json.dumps(
            [
                "SC-7",
                "SC-7(4)",
                "SC-8",
                "SC-8(1)",
                "SC-12",
                "SC-13",
                "SC-28",
                "AC-4",
                "CA-3",
                "AU-2",
                "AU-12",
                "SI-4",
                "IA-2",
                "IA-7",
                "CM-6",
                "CM-7",
            ]
        ),
        "tags": json.dumps(
            [
                "dwdm",
                "mpls",
                "ring",
                "cui",
                "il4",
                "il5",
                "fips",
                "kg",
                "type-1",
                "blsr",
                "l3vpn",
                "stig",
                "fedramp-high",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # ── DWDM Ring Layer (4 ring nodes) ──
                    _node(
                        "roadm-hub",
                        "ROADM Hub (Site A)",
                        "roadm",
                        400,
                        100,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "Primary ROADM hub — 96-ch C+L band",
                                "degree": "4-degree, WSS",
                                "stig_baseline": "DISA Network STIG V3R9",
                            }
                        },
                    ),
                    _node(
                        "oadm-b",
                        "OADM (Site B)",
                        "oadm",
                        700,
                        300,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "OADM access — 16-ch add/drop",
                            }
                        },
                    ),
                    _node(
                        "roadm-c",
                        "ROADM (Site C)",
                        "roadm",
                        400,
                        500,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "Secondary ROADM — DR site",
                            }
                        },
                    ),
                    _node(
                        "oadm-d",
                        "OADM (Site D)",
                        "oadm",
                        100,
                        300,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "OADM access — 16-ch add/drop",
                            }
                        },
                    ),
                    # EDFA per span
                    _node("edfa-ab", "EDFA A-B", "edfa", 580, 180),
                    _node("edfa-bc", "EDFA B-C", "edfa", 580, 420),
                    _node("edfa-cd", "EDFA C-D", "edfa", 220, 420),
                    _node("edfa-da", "EDFA D-A", "edfa", 220, 180),
                    # ── KG Encryption Layer ──
                    _node(
                        "kg-a",
                        "KG-250 (Site A)",
                        "fips-140-l3",
                        400,
                        210,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "NSA Type 1 encryptor — DWDM to MPLS handoff",
                                "model": "KG-250 (100G inline)",
                                "fips_mode": "FIPS 140-3 Level 3",
                                "stig_baseline": "DISA HAIPE STIG",
                                "encryption": "Suite B / AES-256, Type 1",
                            }
                        },
                    ),
                    _node(
                        "kg-b",
                        "KG-175D (Site B)",
                        "fips-140-l3",
                        600,
                        300,
                        {
                            "config": {
                                "classification": "CUI",
                                "model": "KG-175D (TACLANE, 1-10G)",
                                "fips_mode": "FIPS 140-2 Level 2",
                            }
                        },
                    ),
                    _node(
                        "kg-c",
                        "KG-250 (Site C)",
                        "fips-140-l3",
                        400,
                        390,
                        {
                            "config": {
                                "classification": "CUI",
                                "model": "KG-250 (100G inline)",
                                "fips_mode": "FIPS 140-3 Level 3",
                            }
                        },
                    ),
                    _node(
                        "kg-d",
                        "KG-175D (Site D)",
                        "fips-140-l3",
                        200,
                        300,
                        {
                            "config": {
                                "classification": "CUI",
                                "model": "KG-175D (TACLANE, 1-10G)",
                                "fips_mode": "FIPS 140-2 Level 2",
                            }
                        },
                    ),
                    # ── MPLS PE Layer ──
                    _node(
                        "pe-a",
                        "MPLS PE-A",
                        "mpls-pe",
                        400,
                        310,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                                "role": "MPLS PE — BGP RR client, LDP, VRF",
                                "protocols": "MP-BGP, LDP, OSPF (area 0), BFD",
                            }
                        },
                    ),
                    _node(
                        "pe-b",
                        "MPLS PE-B",
                        "mpls-pe",
                        500,
                        300,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                            }
                        },
                    ),
                    _node(
                        "pe-c",
                        "MPLS PE-C",
                        "mpls-pe",
                        400,
                        500,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                            }
                        },
                    ),
                    _node(
                        "pe-d",
                        "MPLS PE-D",
                        "mpls-pe",
                        300,
                        300,
                        {
                            "config": {
                                "classification": "CUI",
                                "stig_baseline": "DISA Network STIG V3R9",
                            }
                        },
                    ),
                    _node(
                        "rr",
                        "Route Reflector",
                        "route-reflector",
                        400,
                        400,
                        {
                            "config": {
                                "classification": "CUI",
                                "role": "MP-BGP Route Reflector for VPNv4",
                                "stig_baseline": "DISA Network STIG V3R9",
                            }
                        },
                    ),
                ],
                "edges": [
                    # Ring
                    _edge("roadm-hub", "edfa-ab", "East λ (working)", "DWDM"),
                    _edge("edfa-ab", "oadm-b", "Amplified", ""),
                    _edge("oadm-b", "edfa-bc", "Express λ", "DWDM"),
                    _edge("edfa-bc", "roadm-c", "Amplified", ""),
                    _edge("roadm-c", "edfa-cd", "West λ", "DWDM"),
                    _edge("edfa-cd", "oadm-d", "Amplified", ""),
                    _edge("oadm-d", "edfa-da", "Express λ", "DWDM"),
                    _edge("edfa-da", "roadm-hub", "Ring close", ""),
                    # KG encryption
                    _edge("roadm-hub", "kg-a", "100G λ handoff", ""),
                    _edge("oadm-b", "kg-b", "10G λ handoff", ""),
                    _edge("roadm-c", "kg-c", "100G λ handoff", ""),
                    _edge("oadm-d", "kg-d", "10G λ handoff", ""),
                    # KG to MPLS PE
                    _edge("kg-a", "pe-a", "Encrypted 100G", "IPsec Type1"),
                    _edge("kg-b", "pe-b", "Encrypted 10G", "IPsec Type1"),
                    _edge("kg-c", "pe-c", "Encrypted 100G", "IPsec Type1"),
                    _edge("kg-d", "pe-d", "Encrypted 10G", "IPsec Type1"),
                    # MPLS core
                    _edge("pe-a", "rr", "MP-BGP (VPNv4)", "iBGP"),
                    _edge("pe-b", "rr", "MP-BGP (VPNv4)", "iBGP"),
                    _edge("pe-c", "rr", "MP-BGP (VPNv4)", "iBGP"),
                    _edge("pe-d", "rr", "MP-BGP (VPNv4)", "iBGP"),
                ],
            }
        ),
    },
]
