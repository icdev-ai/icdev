"""Network canvas topology template seeds, part 6 of 6.

Imported by ``init_db``, which is the entry point; do not import this directly.
"""

import json

from icdev.tools.network.db.init_db_seed_helpers import _edge, _node

TEMPLATES_PART_6 = [
    # ── 2. Azure ExpressRoute Gateway — Multi-Region Global Reach ────────────
    {
        "id": "tpl-az-er-multi-region",
        "name": "Azure ExpressRoute Gateway — Multi-Region + Global Reach",
        "category": "Azure / Hybrid Cloud",
        "description": (
            "ExpressRoute with Global Reach enabling on-premises-to-on-premises "
            "transit via Microsoft backbone. Shows dual ER circuits (primary/secondary), "
            "ExpressRoute Direct (MACsec), multi-region with vWAN hub ER gateways, "
            "FastPath for latency-sensitive workloads, and ER + VPN coexistence. "
            "See template docs for full SOP and Mermaid diagrams."
        ),
        "tags": json.dumps(
            [
                "azure",
                "expressroute",
                "global-reach",
                "multi-region",
                "er-direct",
                "macsec",
                "fastpath",
                "bgp",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # On-Prem Sites
                    _node(
                        "dc-east",
                        "DC East (Primary)",
                        "router",
                        60,
                        250,
                        {"config": {"bgp_asn": "65001", "location": "Equinix DC (Ashburn)"}},
                    ),
                    _node(
                        "dc-west",
                        "DC West (Diverse)",
                        "router",
                        60,
                        450,
                        {"config": {"bgp_asn": "65001", "location": "CoreSite (Santa Clara)"}},
                    ),
                    _node(
                        "dc-europe",
                        "DC Europe",
                        "router",
                        60,
                        650,
                        {"config": {"bgp_asn": "65002", "location": "Equinix LD5 (London)"}},
                    ),
                    # ER Circuits
                    _node(
                        "er-pri",
                        "ER Circuit (Primary)",
                        "az-er",
                        250,
                        250,
                        {
                            "config": {
                                "bandwidth": "10 Gbps",
                                "provider": "Equinix / Megaport",
                                "sku": "Premium (global route access)",
                            }
                        },
                    ),
                    _node(
                        "er-sec",
                        "ER Circuit (Secondary)",
                        "az-er",
                        250,
                        450,
                        {
                            "config": {
                                "bandwidth": "10 Gbps",
                                "provider": "CoreSite / AT&T",
                                "diversity": "Different provider + peering location",
                            }
                        },
                    ),
                    _node(
                        "er-direct",
                        "ER Direct (100G)",
                        "az-er",
                        250,
                        100,
                        {
                            "config": {
                                "bandwidth": "100 Gbps",
                                "macsec": "MACsec 256-bit AES-GCM (ER Direct only)",
                                "notes": "Direct port at Microsoft peering edge — no provider",
                            }
                        },
                    ),
                    _node("er-europe", "ER Circuit (Europe)", "az-er", 250, 650),
                    # Global Reach
                    _node(
                        "global-reach",
                        "ExpressRoute Global Reach",
                        "az-er-global",
                        400,
                        450,
                        {
                            "config": {
                                "role": "On-prem to on-prem transit via Microsoft backbone",
                                "path": "DC East <-> Microsoft backbone <-> DC Europe",
                                "notes": "No VNet traversal — direct on-prem-to-on-prem at MSEE",
                            }
                        },
                    ),
                    # MSEE (Microsoft Edge)
                    _node(
                        "msee-east",
                        "MSEE (East US)",
                        "router",
                        400,
                        250,
                        {"config": {"owner": "Microsoft", "bgp_asn": "12076"}},
                    ),
                    _node(
                        "msee-west",
                        "MSEE (West US)",
                        "router",
                        400,
                        350,
                        {"config": {"owner": "Microsoft", "bgp_asn": "12076"}},
                    ),
                    # Region 1: East US
                    _node(
                        "gw-east",
                        "ER Gateway (East US)",
                        "az-er",
                        600,
                        200,
                        {
                            "config": {
                                "sku": "ErGw3Az (Ultra Performance, zone-redundant)",
                                "fastpath": "Enabled — bypasses gateway for data plane (latency)",
                            }
                        },
                    ),
                    _node(
                        "vnet-prod-east", "Prod VNet (East)", "az-vnet", 760, 150, {"config": {"cidr": "10.1.0.0/16"}}
                    ),
                    _node(
                        "vnet-shared-east",
                        "Shared VNet (East)",
                        "az-vnet",
                        760,
                        250,
                        {"config": {"cidr": "10.0.0.0/16"}},
                    ),
                    # Region 2: West US
                    _node(
                        "gw-west",
                        "ER Gateway (West US)",
                        "az-er",
                        600,
                        400,
                        {"config": {"sku": "ErGw2Az (High Performance, zone-redundant)"}},
                    ),
                    _node(
                        "vnet-prod-west", "Prod VNet (West)", "az-vnet", 760, 350, {"config": {"cidr": "10.3.0.0/16"}}
                    ),
                    _node("vnet-dr-west", "DR VNet (West)", "az-vnet", 760, 450, {"config": {"cidr": "10.4.0.0/16"}}),
                    # Region 3: UK South
                    _node("gw-uk", "ER Gateway (UK South)", "az-er", 600, 600),
                    _node("vnet-eu", "EU VNet (UK South)", "az-vnet", 760, 600, {"config": {"cidr": "10.5.0.0/16"}}),
                    # VPN Backup
                    _node(
                        "vpn-backup",
                        "VPN Gateway (Backup)",
                        "az-vpn-gw",
                        600,
                        100,
                        {
                            "config": {
                                "role": "IPsec VPN backup for ER failure",
                                "sku": "VpnGw2AZ",
                                "coexistence": "ER + VPN on same VNet gateway subnet",
                            }
                        },
                    ),
                    # Monitoring
                    _node("monitor", "Azure Monitor", "az-monitor", 500, 700),
                    _node("netwatcher", "Network Watcher", "az-netwatcher", 650, 700),
                ],
                "edges": [
                    # DC to ER circuits
                    _edge("dc-east", "er-pri", "ER Primary", "BGP (ASN 12076)"),
                    _edge("dc-east", "er-direct", "ER Direct (100G)", "MACsec"),
                    _edge("dc-west", "er-sec", "ER Secondary (diverse)", "BGP"),
                    _edge("dc-europe", "er-europe", "ER Europe", "BGP"),
                    # ER to MSEE
                    _edge("er-pri", "msee-east", "Private Peering", ""),
                    _edge("er-direct", "msee-east", "Direct Peering", ""),
                    _edge("er-sec", "msee-west", "Private Peering", ""),
                    _edge("er-europe", "global-reach", "Global Reach leg", ""),
                    _edge("er-pri", "global-reach", "Global Reach leg", ""),
                    # MSEE to ER Gateways
                    _edge("msee-east", "gw-east", "ER Connection", ""),
                    _edge("msee-west", "gw-west", "ER Connection", ""),
                    # ER Gateways to VNets
                    _edge("gw-east", "vnet-prod-east", "Gateway Connection", ""),
                    _edge("gw-east", "vnet-shared-east", "Gateway Connection", ""),
                    _edge("gw-west", "vnet-prod-west", "Gateway Connection", ""),
                    _edge("gw-west", "vnet-dr-west", "Gateway Connection", ""),
                    _edge("gw-uk", "vnet-eu", "Gateway Connection", ""),
                    # ER Circuit to UK gateway
                    _edge("er-europe", "gw-uk", "ER Connection", ""),
                    # VPN backup
                    _edge("dc-east", "vpn-backup", "IPsec VPN (backup)", "BGP"),
                    _edge("vpn-backup", "vnet-prod-east", "VPN Connection", ""),
                    # Monitoring
                    _edge("monitor", "gw-east", "ER metrics", ""),
                    _edge("netwatcher", "gw-east", "Connection monitor", ""),
                ],
            }
        ),
    },
    # ── 3. Azure VPN Gateway — Multi-Site at Scale ───────────────────────────
    {
        "id": "tpl-az-vpn-at-scale",
        "name": "Azure VPN Gateway — Multi-Site at Scale",
        "category": "Azure / Hybrid Cloud",
        "description": (
            "Azure VPN Gateway at scale using Virtual WAN for 100+ branch sites. "
            "Shows S2S VPN with BGP, P2S VPN for remote users (OpenVPN/IKEv2), "
            "active-active gateways for 99.99% SLA, NAT rules for overlapping "
            "CIDRs, and VPN over ExpressRoute private peering for double encryption. "
            "See template docs for full SOP and Mermaid diagrams."
        ),
        "tags": json.dumps(
            [
                "azure",
                "vpn-gateway",
                "site-to-site",
                "point-to-site",
                "vwan",
                "bgp",
                "active-active",
                "nat-rules",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # vWAN Hub
                    _node(
                        "vwan-hub",
                        "vWAN Hub (East US)",
                        "az-vwan",
                        500,
                        250,
                        {
                            "config": {
                                "role": "Managed hub — integrated VPN + ER + Firewall",
                                "vpn_scale": "Up to 20 Gbps aggregate S2S VPN",
                            }
                        },
                    ),
                    _node(
                        "vpn-gw",
                        "VPN Gateway (vWAN)",
                        "az-vpn-gw",
                        350,
                        250,
                        {
                            "config": {
                                "sku": "Scale units (1 unit = 500 Mbps, max 20 Gbps)",
                                "mode": "Active-Active (99.99% SLA)",
                                "bgp_asn": "65515 (Azure default for vWAN)",
                            }
                        },
                    ),
                    _node(
                        "az-fw",
                        "Azure Firewall",
                        "az-fw",
                        500,
                        160,
                        {"config": {"sku": "Premium", "routing_intent": "Enabled"}},
                    ),
                    _node(
                        "er-gw",
                        "ER Gateway (coexist)",
                        "az-er",
                        650,
                        250,
                        {"config": {"role": "ER + VPN coexistence on same hub"}},
                    ),
                    # P2S (Remote Users)
                    _node(
                        "p2s",
                        "P2S VPN Gateway",
                        "az-vpn-gw",
                        500,
                        60,
                        {
                            "config": {
                                "role": "Point-to-Site VPN for remote/mobile users",
                                "protocols": "OpenVPN, IKEv2",
                                "auth": "Azure AD (Entra ID) / Certificate / RADIUS",
                                "clients": "Up to 10,000 concurrent P2S connections",
                            }
                        },
                    ),
                    _node("remote-users", "Remote Users", "endpoint-pc", 500, -20),
                    # Spoke VNets
                    _node("vnet-prod", "Prod VNet", "az-vnet", 350, 420, {"config": {"cidr": "10.1.0.0/16"}}),
                    _node("vnet-shared", "Shared VNet", "az-vnet", 500, 420, {"config": {"cidr": "10.0.0.0/16"}}),
                    _node("vnet-dev", "Dev VNet", "az-vnet", 650, 420, {"config": {"cidr": "10.2.0.0/16"}}),
                    # Branch Sites (S2S VPN)
                    _node(
                        "hq",
                        "HQ (Active-Active)",
                        "router",
                        60,
                        160,
                        {
                            "config": {
                                "bgp_asn": "65001",
                                "vpn": "2 S2S connections (active-active) = 4 tunnels",
                            }
                        },
                    ),
                    _node("branch-a", "Branch A", "router", 60, 280),
                    _node("branch-b", "Branch B", "router", 60, 360),
                    _node(
                        "branch-c",
                        "Branch C (NAT)",
                        "router",
                        60,
                        440,
                        {
                            "config": {
                                "cidr": "10.1.0.0/16 (overlaps with Prod!)",
                                "notes": "VPN NAT rules translate to 10.200.0.0/16",
                            }
                        },
                    ),
                    _node("branch-d", "Branch D", "router", 160, 500),
                    _node("branch-e", "Branch E", "router", 260, 500),
                    _node("more-branches", "... 95+ more branches", "cloud", 60, 540),
                    # VPN over ER
                    _node(
                        "vpn-over-er",
                        "VPN over ER",
                        "az-vpn-gw",
                        760,
                        160,
                        {
                            "config": {
                                "role": "IPsec over ExpressRoute private peering (double encryption)",
                                "notes": "Customer CE tunnel endpoint to VPN GW via ER private peering",
                            }
                        },
                    ),
                    _node("on-prem-dc", "On-Prem DC", "router", 900, 250, {"config": {"bgp_asn": "65001"}}),
                ],
                "edges": [
                    # Hub internals
                    _edge("vpn-gw", "vwan-hub", "VPN Gateway", ""),
                    _edge("az-fw", "vwan-hub", "Routing Intent", ""),
                    _edge("er-gw", "vwan-hub", "ER Gateway", ""),
                    _edge("p2s", "vwan-hub", "P2S Gateway", ""),
                    _edge("remote-users", "p2s", "OpenVPN / IKEv2", ""),
                    # Spoke connections
                    _edge("vwan-hub", "vnet-prod", "VNet Connection", ""),
                    _edge("vwan-hub", "vnet-shared", "VNet Connection", ""),
                    _edge("vwan-hub", "vnet-dev", "VNet Connection", ""),
                    # Branch VPN connections
                    _edge("hq", "vpn-gw", "S2S VPN (active-active)", "BGP"),
                    _edge("branch-a", "vpn-gw", "S2S VPN", "BGP"),
                    _edge("branch-b", "vpn-gw", "S2S VPN", "BGP"),
                    _edge("branch-c", "vpn-gw", "S2S VPN + NAT rules", "BGP"),
                    _edge("branch-d", "vpn-gw", "S2S VPN", "BGP"),
                    _edge("branch-e", "vpn-gw", "S2S VPN", "BGP"),
                    # VPN over ER (double encryption)
                    _edge("on-prem-dc", "er-gw", "ExpressRoute", "BGP"),
                    _edge("on-prem-dc", "vpn-over-er", "IPsec over ER", "BGP"),
                    _edge("vpn-over-er", "vnet-prod", "Double encrypted path", ""),
                ],
            }
        ),
    },
    # ── 4. Azure Hybrid Connectivity — Art of the Possible ───────────────────
    {
        "id": "tpl-az-hybrid-art-of-possible",
        "name": "Azure Hybrid Connectivity — Art of the Possible",
        "category": "Azure / Hybrid Cloud",
        "description": (
            "Comprehensive Azure hybrid connectivity showing every service: Virtual WAN "
            "(dual-hub), ExpressRoute + Global Reach, VPN Gateway (S2S + P2S), Azure "
            "Firewall with routing intent, Private Link, Application Gateway + WAF, "
            "Front Door, DDoS Protection, Network Watcher, and Sentinel SIEM. "
            "See template docs for full SOP, gateway comparison, and traffic flows."
        ),
        "tags": json.dumps(
            [
                "azure",
                "hybrid",
                "art-of-possible",
                "vwan",
                "expressroute",
                "vpn",
                "firewall",
                "private-link",
                "front-door",
                "sentinel",
                "multi-region",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # On-Prem
                    _node("dc", "Data Center", "router", 60, 350, {"config": {"bgp_asn": "65001"}}),
                    _node("branch", "Branch", "router", 60, 500),
                    _node("partner", "B2B Partner", "router", 60, 200),
                    _node("remote", "Remote Users", "endpoint-pc", 60, 100),
                    # Connectivity
                    _node("er-pri", "ER Primary", "az-er", 220, 300),
                    _node("er-sec", "ER Secondary", "az-er", 220, 400),
                    _node("vpn-s2s", "S2S VPN", "az-vpn-gw", 220, 500),
                    _node("p2s", "P2S VPN", "az-vpn-gw", 220, 100),
                    _node("global-reach", "Global Reach", "az-er-global", 220, 200),
                    # vWAN
                    _node("vwan", "Virtual WAN", "az-vwan", 420, 100),
                    _node("hub-east", "Hub (East US)", "az-vwan", 420, 250),
                    _node("hub-west", "Hub (West US)", "az-vwan", 420, 450),
                    # Firewalls
                    _node("fw-east", "Azure FW (East)", "az-fw", 420, 340),
                    _node("fw-west", "Azure FW (West)", "az-fw", 420, 540),
                    # Region 1 VNets
                    _node("vnet-prod", "Prod VNet", "az-vnet", 620, 180, {"config": {"cidr": "10.1.0.0/16"}}),
                    _node("vnet-shared", "Shared VNet", "az-vnet", 620, 280, {"config": {"cidr": "10.0.0.0/16"}}),
                    _node("vnet-dmz", "DMZ VNet", "az-vnet", 620, 380),
                    # Region 2 VNets
                    _node("vnet-dr", "DR VNet", "az-vnet", 620, 480, {"config": {"cidr": "10.3.0.0/16"}}),
                    _node("vnet-dev", "Dev VNet", "az-vnet", 620, 560),
                    # Application Layer
                    _node(
                        "front-door",
                        "Azure Front Door",
                        "az-front",
                        800,
                        100,
                        {"config": {"role": "Global L7 LB — WAF, SSL offload, CDN"}},
                    ),
                    _node(
                        "appgw",
                        "App Gateway + WAF",
                        "az-appgw",
                        800,
                        200,
                        {"config": {"role": "Regional L7 LB — WAF v2, SSL termination"}},
                    ),
                    _node(
                        "pl-svc",
                        "Private Link Service",
                        "az-privatelink",
                        800,
                        300,
                        {"config": {"role": "Expose service to partner privately"}},
                    ),
                    # Security
                    _node("ddos", "DDoS Protection", "az-ddos", 800, 400),
                    _node("sentinel", "Microsoft Sentinel", "az-sentinel", 800, 480),
                    _node("defender", "Defender for Cloud", "az-defender", 800, 560),
                    _node("entra", "Entra ID (SSO)", "az-entra", 220, 40),
                ],
                "edges": [
                    # On-prem connectivity
                    _edge("dc", "er-pri", "ER Primary", "BGP"),
                    _edge("dc", "er-sec", "ER Secondary (diverse)", "BGP"),
                    _edge("dc", "vpn-s2s", "VPN Backup", "IPsec/BGP"),
                    _edge("branch", "vpn-s2s", "S2S VPN", "IPsec/BGP"),
                    _edge("remote", "p2s", "P2S VPN (OpenVPN)", ""),
                    _edge("remote", "entra", "SSO Auth", ""),
                    _edge("partner", "global-reach", "On-prem transit", ""),
                    # Connectivity to hubs
                    _edge("er-pri", "hub-east", "ER Connection", ""),
                    _edge("er-sec", "hub-west", "ER Connection (diverse)", ""),
                    _edge("vpn-s2s", "hub-east", "VPN Connection", ""),
                    _edge("p2s", "hub-east", "P2S Connection", ""),
                    _edge("global-reach", "er-pri", "Global Reach", ""),
                    # vWAN
                    _edge("vwan", "hub-east", "Hub", ""),
                    _edge("vwan", "hub-west", "Hub", ""),
                    _edge("hub-east", "hub-west", "Inter-hub transit", ""),
                    _edge("fw-east", "hub-east", "Routing Intent", ""),
                    _edge("fw-west", "hub-west", "Routing Intent", ""),
                    # Spoke VNets
                    _edge("hub-east", "vnet-prod", "", ""),
                    _edge("hub-east", "vnet-shared", "", ""),
                    _edge("hub-east", "vnet-dmz", "", ""),
                    _edge("hub-west", "vnet-dr", "", ""),
                    _edge("hub-west", "vnet-dev", "", ""),
                    # Application layer
                    _edge("front-door", "appgw", "Origin", ""),
                    _edge("appgw", "vnet-prod", "Backend pool", ""),
                    _edge("pl-svc", "vnet-prod", "NLB -> targets", ""),
                    _edge("partner", "pl-svc", "Private Endpoint", ""),
                    # Security
                    _edge("ddos", "vnet-prod", "DDoS plan", ""),
                    _edge("sentinel", "fw-east", "Log Analytics", ""),
                    _edge("defender", "vnet-prod", "CSPM", ""),
                ],
            }
        ),
    },
    # ══════════════════════════════════════════════════════════════════════════
    # GCP Cloud Router / NCC / Interconnect / VPN Templates
    # ══════════════════════════════════════════════════════════════════════════
    # ── 1. GCP Network Connectivity Center (NCC) Hub-and-Spoke ───────────────
    {
        "id": "tpl-gcp-ncc-hub-spoke",
        "name": "GCP Network Connectivity Center — Hub-and-Spoke",
        "category": "GCP / Hybrid Cloud",
        "description": (
            "Network Connectivity Center (NCC) as a centralized hub for multi-VPC, "
            "hybrid, and multi-cloud connectivity. Shows hub-and-spoke with VLAN "
            "attachments (Interconnect), HA VPN spokes, Router appliance spokes, "
            "and VPC spokes with Cloud Router BGP. Includes Private Service Connect "
            "for service consumption. See template docs for full SOP."
        ),
        "tags": json.dumps(
            [
                "gcp",
                "ncc",
                "network-connectivity-center",
                "hub-spoke",
                "cloud-router",
                "ha-vpn",
                "interconnect",
                "bgp",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # NCC Hub
                    _node(
                        "ncc",
                        "Network Connectivity Center",
                        "gcp-ncc",
                        500,
                        250,
                        {
                            "config": {
                                "role": "Global hub — any-to-any transit for Interconnect, VPN, and VPC spokes",
                                "features": "Site-to-site data transfer, spoke-to-spoke routing",
                                "routing": "BGP via Cloud Router at each spoke",
                            }
                        },
                    ),
                    # Cloud Routers
                    _node(
                        "cr-east",
                        "Cloud Router (us-east1)",
                        "gcp-router",
                        350,
                        180,
                        {"config": {"region": "us-east1", "bgp_asn": "16550 (Google)"}},
                    ),
                    _node(
                        "cr-west", "Cloud Router (us-west1)", "gcp-router", 650, 180, {"config": {"region": "us-west1"}}
                    ),
                    _node("cr-eu", "Cloud Router (europe-west1)", "gcp-router", 500, 120),
                    # Interconnect Spokes
                    _node(
                        "ic-pri",
                        "Dedicated Interconnect (Primary)",
                        "gcp-ic",
                        180,
                        250,
                        {
                            "config": {
                                "speed": "10 Gbps",
                                "vlan_attach": "VLAN Attachment -> Cloud Router -> NCC spoke",
                            }
                        },
                    ),
                    _node("ic-sec", "Dedicated Interconnect (Secondary)", "gcp-ic", 180, 350),
                    # HA VPN Spokes
                    _node(
                        "vpn-east",
                        "HA VPN (us-east1)",
                        "gcp-vpn",
                        350,
                        400,
                        {
                            "config": {
                                "tunnels": "4 tunnels (2 interfaces x 2 peers) = 99.99% SLA",
                                "throughput": "3 Gbps per tunnel",
                            }
                        },
                    ),
                    _node("vpn-west", "HA VPN (us-west1)", "gcp-vpn", 650, 400),
                    # VPC Spokes
                    _node(
                        "vpc-prod",
                        "Prod VPC (us-east1)",
                        "gcp-vpc",
                        350,
                        520,
                        {"config": {"cidr": "10.1.0.0/16", "spoke_type": "VPC spoke"}},
                    ),
                    _node(
                        "vpc-shared", "Shared Services VPC", "gcp-vpc", 500, 520, {"config": {"cidr": "10.0.0.0/16"}}
                    ),
                    _node("vpc-dev", "Dev VPC (us-west1)", "gcp-vpc", 650, 520, {"config": {"cidr": "10.2.0.0/16"}}),
                    # Private Service Connect
                    _node(
                        "psc-prod",
                        "PSC Producer",
                        "gcp-psc",
                        350,
                        620,
                        {"config": {"role": "Expose internal service via Private Service Connect"}},
                    ),
                    _node(
                        "psc-consumer",
                        "PSC Consumer",
                        "gcp-psc",
                        500,
                        620,
                        {"config": {"role": "Consume Google APIs or partner services privately"}},
                    ),
                    # Security
                    _node("armor", "Cloud Armor", "gcp-armor", 700, 520),
                    _node("scc", "Security Command Center", "gcp-scc", 700, 620),
                    _node("fw-policy", "Hierarchical FW Policy", "gcp-fw", 500, 420),
                    # On-Prem
                    _node("dc", "On-Prem DC", "router", 60, 300, {"config": {"bgp_asn": "65001"}}),
                    _node("branch", "Branch Office", "router", 60, 450),
                ],
                "edges": [
                    # NCC hub connections
                    _edge("cr-east", "ncc", "NCC Spoke (Interconnect)", ""),
                    _edge("cr-west", "ncc", "NCC Spoke (VPN)", ""),
                    _edge("cr-eu", "ncc", "NCC Spoke (VPC)", ""),
                    # Interconnect
                    _edge("dc", "ic-pri", "Interconnect Primary", "802.1Q"),
                    _edge("dc", "ic-sec", "Interconnect Secondary", "802.1Q"),
                    _edge("ic-pri", "cr-east", "VLAN Attachment", "eBGP"),
                    _edge("ic-sec", "cr-east", "VLAN Attachment", "eBGP"),
                    # HA VPN
                    _edge("branch", "vpn-east", "HA VPN (4 tunnels)", "BGP"),
                    _edge("dc", "vpn-west", "HA VPN (backup)", "BGP"),
                    _edge("vpn-east", "cr-east", "VPN Spoke", ""),
                    _edge("vpn-west", "cr-west", "VPN Spoke", ""),
                    # VPC spokes
                    _edge("ncc", "vpc-prod", "VPC Spoke", ""),
                    _edge("ncc", "vpc-shared", "VPC Spoke", ""),
                    _edge("ncc", "vpc-dev", "VPC Spoke", ""),
                    # PSC
                    _edge("vpc-prod", "psc-prod", "Service Attachment", ""),
                    _edge("vpc-shared", "psc-consumer", "PSC Endpoint", ""),
                    # Security
                    _edge("armor", "vpc-prod", "WAF/DDoS", ""),
                    _edge("scc", "vpc-prod", "Findings", ""),
                    _edge("fw-policy", "ncc", "Org policy", ""),
                ],
            }
        ),
    },
    # ── 2. GCP Hybrid Connectivity — Art of the Possible ─────────────────────
    {
        "id": "tpl-gcp-hybrid-art-of-possible",
        "name": "GCP Hybrid Connectivity — Art of the Possible",
        "category": "GCP / Hybrid Cloud",
        "description": (
            "Comprehensive GCP hybrid connectivity showing every service: Network "
            "Connectivity Center (NCC), Dedicated + Partner Interconnect, HA VPN, "
            "Cloud Router, Shared VPC, Private Service Connect, Cloud NAT, Cloud "
            "Armor, hierarchical firewall policies, and Assured Workloads. "
            "See template docs for full SOP, comparison matrix, and traffic flows."
        ),
        "tags": json.dumps(
            [
                "gcp",
                "hybrid",
                "art-of-possible",
                "ncc",
                "interconnect",
                "ha-vpn",
                "cloud-router",
                "shared-vpc",
                "psc",
                "assured-workloads",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # On-Prem
                    _node("dc", "Data Center", "router", 60, 300, {"config": {"bgp_asn": "65001"}}),
                    _node("branch", "Branch Office", "router", 60, 500),
                    _node("partner", "B2B Partner", "router", 60, 150),
                    # Connectivity Layer
                    _node("ic-ded", "Dedicated Interconnect (10G)", "gcp-ic", 220, 250),
                    _node("ic-part", "Partner Interconnect", "gcp-ic", 220, 350),
                    _node("vpn-ha", "HA VPN", "gcp-vpn", 220, 500),
                    # NCC Hub
                    _node(
                        "ncc",
                        "NCC Hub",
                        "gcp-ncc",
                        420,
                        300,
                        {"config": {"role": "Global connectivity hub — all spokes"}},
                    ),
                    # Cloud Routers
                    _node("cr-1", "Cloud Router (us-east1)", "gcp-router", 420, 200),
                    _node("cr-2", "Cloud Router (us-west1)", "gcp-router", 420, 400),
                    # Host/Shared VPC
                    _node(
                        "vpc-host",
                        "Shared VPC (Host)",
                        "gcp-vpc",
                        620,
                        150,
                        {
                            "config": {
                                "role": "Centralized networking — subnets shared to service projects",
                                "cidr": "10.0.0.0/8 (aggregated)",
                            }
                        },
                    ),
                    _node("vpc-prod", "Prod (Service Project)", "gcp-vpc", 780, 100),
                    _node("vpc-dev", "Dev (Service Project)", "gcp-vpc", 780, 200),
                    _node("vpc-data", "Data (Service Project)", "gcp-vpc", 780, 300),
                    # Standalone VPC
                    _node("vpc-dmz", "DMZ VPC (us-east1)", "gcp-vpc", 620, 400),
                    _node("vpc-dr", "DR VPC (us-west1)", "gcp-vpc", 620, 500),
                    # Security
                    _node("fw-org", "Org Firewall Policy", "gcp-fw", 420, 100),
                    _node("armor", "Cloud Armor", "gcp-armor", 780, 400),
                    _node("scc", "Security Command Center", "gcp-scc", 780, 500),
                    # Services
                    _node(
                        "psc",
                        "Private Service Connect",
                        "gcp-psc",
                        620,
                        600,
                        {"config": {"role": "Private access to Google APIs + partner services"}},
                    ),
                    _node("nat", "Cloud NAT", "gcp-nat", 620, 300),
                    _node("lb", "Global External LB", "gcp-lb", 620, 50),
                    _node("dns", "Cloud DNS", "gcp-dns", 780, 600),
                    # Assured Workloads
                    _node(
                        "assured",
                        "Assured Workloads",
                        "gcp-assured",
                        420,
                        600,
                        {"config": {"role": "IL4/IL5 compliance boundary — US data residency"}},
                    ),
                ],
                "edges": [
                    # On-prem connectivity
                    _edge("dc", "ic-ded", "Dedicated IC (10G)", "802.1Q"),
                    _edge("dc", "ic-part", "Partner IC (backup)", ""),
                    _edge("branch", "vpn-ha", "HA VPN (4 tunnels)", "IPsec/BGP"),
                    _edge("partner", "psc", "PSC Endpoint (B2B)", ""),
                    # To Cloud Routers / NCC
                    _edge("ic-ded", "cr-1", "VLAN Attachment", "eBGP"),
                    _edge("ic-part", "cr-1", "VLAN Attachment", "eBGP"),
                    _edge("vpn-ha", "cr-2", "VPN Tunnel", "BGP"),
                    _edge("cr-1", "ncc", "NCC Spoke", ""),
                    _edge("cr-2", "ncc", "NCC Spoke", ""),
                    # NCC to VPCs
                    _edge("ncc", "vpc-host", "VPC Spoke", ""),
                    _edge("ncc", "vpc-dmz", "VPC Spoke", ""),
                    _edge("ncc", "vpc-dr", "VPC Spoke", ""),
                    # Shared VPC
                    _edge("vpc-host", "vpc-prod", "Shared Subnet", ""),
                    _edge("vpc-host", "vpc-dev", "Shared Subnet", ""),
                    _edge("vpc-host", "vpc-data", "Shared Subnet", ""),
                    # Services
                    _edge("lb", "vpc-prod", "Backend service", ""),
                    _edge("armor", "lb", "WAF/DDoS", ""),
                    _edge("nat", "vpc-host", "Egress NAT", ""),
                    _edge("psc", "vpc-prod", "PSC Attachment", ""),
                    _edge("dns", "vpc-host", "Private zones", ""),
                    # Security
                    _edge("fw-org", "ncc", "Org-level rules", ""),
                    _edge("scc", "vpc-prod", "Findings", ""),
                    _edge("assured", "vpc-prod", "Compliance boundary", ""),
                ],
            }
        ),
    },
    # ══════════════════════════════════════════════════════════════════════════
    # OCI DRG v2 / FastConnect / VPN Connect Templates
    # ══════════════════════════════════════════════════════════════════════════
    # ── 1. OCI DRG v2 Hub-and-Spoke ──────────────────────────────────────────
    {
        "id": "tpl-oci-drg-hub-spoke",
        "name": "OCI DRG v2 — Hub-and-Spoke Multi-VCN",
        "category": "OCI / Hybrid Cloud",
        "description": (
            "Dynamic Routing Gateway v2 as a regional hub connecting multiple VCNs "
            "with route distribution policies for segmentation. Shows FastConnect + "
            "IPsec VPN attachments, VCN attachments with import/export route distributions, "
            "Network Firewall in hub VCN, and Service Gateway for Oracle Services Network. "
            "See template docs for full SOP and Mermaid diagrams."
        ),
        "tags": json.dumps(
            [
                "oci",
                "drg",
                "drg-v2",
                "hub-spoke",
                "multi-vcn",
                "fastconnect",
                "vpn-connect",
                "network-firewall",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # DRG Hub
                    _node(
                        "drg",
                        "DRG v2 (Hub)",
                        "oci-drg",
                        500,
                        300,
                        {
                            "config": {
                                "role": "Regional hub — all VCN, FastConnect, and VPN attachments",
                                "features": "Route distributions, import/export policies, transit routing",
                                "limits": "300 VCN attachments, 100 DRG route tables",
                            }
                        },
                    ),
                    # DRG Route Tables
                    _node(
                        "rt-prod",
                        "DRG RT: Production",
                        "oci-subnet",
                        350,
                        200,
                        {
                            "config": {
                                "role": "DRG route table for production VCN attachment",
                                "import_dist": "Import from Hub, Shared, On-Prem (no Dev)",
                            }
                        },
                    ),
                    _node(
                        "rt-dev",
                        "DRG RT: Development",
                        "oci-subnet",
                        650,
                        200,
                        {"config": {"role": "DRG route table for dev VCN — isolated from Prod"}},
                    ),
                    _node(
                        "rt-onprem",
                        "DRG RT: On-Prem",
                        "oci-subnet",
                        500,
                        160,
                        {
                            "config": {
                                "role": "DRG route table for FastConnect/VPN attachments",
                                "import_dist": "Import from all VCN attachments",
                            }
                        },
                    ),
                    # VCNs
                    _node(
                        "vcn-hub",
                        "Hub VCN (Firewall)",
                        "oci-vcn",
                        500,
                        460,
                        {
                            "config": {
                                "cidr": "10.100.0.0/16",
                                "role": "Centralized inspection — all VCN-to-VCN traffic via NFW",
                            }
                        },
                    ),
                    _node("vcn-prod", "Prod VCN", "oci-vcn", 300, 460, {"config": {"cidr": "10.1.0.0/16"}}),
                    _node("vcn-dev", "Dev VCN", "oci-vcn", 700, 460, {"config": {"cidr": "10.2.0.0/16"}}),
                    _node(
                        "vcn-shared",
                        "Shared Services VCN",
                        "oci-vcn",
                        500,
                        560,
                        {
                            "config": {
                                "cidr": "10.0.0.0/16",
                                "services": "DNS, AD, logging, monitoring",
                            }
                        },
                    ),
                    # Network Firewall
                    _node(
                        "nfw",
                        "OCI Network Firewall",
                        "oci-nfw",
                        500,
                        380,
                        {
                            "config": {
                                "role": "Stateful inspection — IDS/IPS, URL filtering",
                                "placement": "Hub VCN — all transit traffic routed through NFW",
                            }
                        },
                    ),
                    # Service Gateway
                    _node(
                        "sgw",
                        "Service Gateway",
                        "oci-subnet",
                        700,
                        560,
                        {
                            "config": {
                                "role": "Access Oracle Services Network (OSN) privately",
                                "services": "Object Storage, Autonomous DB, OCI APIs",
                            }
                        },
                    ),
                    # Connectivity
                    _node(
                        "fc-pri",
                        "FastConnect (Primary)",
                        "oci-fc",
                        250,
                        300,
                        {"config": {"speed": "10 Gbps", "provider": "Equinix / Megaport"}},
                    ),
                    _node("fc-sec", "FastConnect (Secondary)", "oci-fc", 250, 400),
                    _node(
                        "vpn-1",
                        "IPsec VPN (Site 1)",
                        "oci-vpn",
                        750,
                        300,
                        {
                            "config": {
                                "tunnels": "2 tunnels per connection (BGP or static)",
                                "throughput": "250 Mbps per tunnel",
                            }
                        },
                    ),
                    _node("vpn-2", "IPsec VPN (Site 2)", "oci-vpn", 750, 400),
                    # On-Prem
                    _node("dc", "On-Prem DC", "router", 60, 350, {"config": {"bgp_asn": "65001"}}),
                    _node("branch", "Branch Office", "router", 900, 350),
                    # Monitoring
                    _node("cloudguard", "Cloud Guard", "oci-cloudguard", 350, 620),
                    _node("flowlogs", "VCN Flow Logs", "oci-flowlogs", 650, 620),
                ],
                "edges": [
                    # DRG Route Tables
                    _edge("rt-prod", "drg", "Prod RT", ""),
                    _edge("rt-dev", "drg", "Dev RT", ""),
                    _edge("rt-onprem", "drg", "On-Prem RT", ""),
                    # DRG to VCN attachments
                    _edge("drg", "vcn-hub", "VCN Attachment (Hub)", ""),
                    _edge("drg", "vcn-prod", "VCN Attachment (Prod)", ""),
                    _edge("drg", "vcn-dev", "VCN Attachment (Dev)", ""),
                    _edge("drg", "vcn-shared", "VCN Attachment (Shared)", ""),
                    # Firewall
                    _edge("nfw", "vcn-hub", "Hub VCN Firewall", ""),
                    # Service Gateway
                    _edge("vcn-shared", "sgw", "Oracle Services (OSN)", ""),
                    # Connectivity
                    _edge("dc", "fc-pri", "FastConnect Primary", "802.1Q"),
                    _edge("dc", "fc-sec", "FastConnect Secondary", "802.1Q"),
                    _edge("fc-pri", "drg", "FC Attachment (Primary)", "eBGP (ASN 31898)"),
                    _edge("fc-sec", "drg", "FC Attachment (Secondary)", "eBGP"),
                    _edge("branch", "vpn-1", "IPsec VPN", "BGP"),
                    _edge("branch", "vpn-2", "IPsec VPN (redundant)", "BGP"),
                    _edge("vpn-1", "drg", "VPN Attachment", ""),
                    _edge("vpn-2", "drg", "VPN Attachment", ""),
                    # Monitoring
                    _edge("cloudguard", "vcn-prod", "Security posture", ""),
                    _edge("flowlogs", "vcn-prod", "Flow logs", ""),
                ],
            }
        ),
    },
    # ── 2. OCI Hybrid Connectivity — Art of the Possible ─────────────────────
    {
        "id": "tpl-oci-hybrid-art-of-possible",
        "name": "OCI Hybrid Connectivity — Art of the Possible",
        "category": "OCI / Hybrid Cloud",
        "description": (
            "Comprehensive OCI hybrid connectivity showing every service: DRG v2 with "
            "advanced route distributions, FastConnect (colocation + provider), IPsec VPN "
            "Connect, Remote Peering Connection (inter-region), Network Firewall, WAF, "
            "Service Gateway, Cloud Guard, and cross-tenancy peering. "
            "See template docs for full SOP, comparison matrix, and traffic flows."
        ),
        "tags": json.dumps(
            [
                "oci",
                "hybrid",
                "art-of-possible",
                "drg",
                "fastconnect",
                "vpn-connect",
                "remote-peering",
                "network-firewall",
                "waf",
                "multi-region",
                "sop",
                "runbook",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # On-Prem
                    _node("dc", "Data Center", "router", 60, 300, {"config": {"bgp_asn": "65001"}}),
                    _node("branch-1", "Branch 1", "router", 60, 450),
                    _node("branch-2", "Branch 2", "router", 60, 550),
                    # Connectivity
                    _node(
                        "fc-colo",
                        "FastConnect (Colocation)",
                        "oci-fc",
                        220,
                        250,
                        {"config": {"model": "Colocation — direct cross-connect at Equinix/CoreSite"}},
                    ),
                    _node(
                        "fc-prov",
                        "FastConnect (Provider)",
                        "oci-fc",
                        220,
                        350,
                        {"config": {"model": "Provider — via Megaport/AT&T/Verizon"}},
                    ),
                    _node("vpn-1", "VPN Connect (Branch 1)", "oci-vpn", 220, 450),
                    _node("vpn-2", "VPN Connect (Branch 2)", "oci-vpn", 220, 550),
                    # Region 1: Ashburn
                    _node(
                        "drg-1",
                        "DRG v2 (Ashburn)",
                        "oci-drg",
                        420,
                        300,
                        {
                            "config": {
                                "region": "us-ashburn-1",
                                "bgp_asn": "31898",
                            }
                        },
                    ),
                    _node("vcn-hub-1", "Hub VCN (Firewall)", "oci-vcn", 420, 420),
                    _node("nfw-1", "Network Firewall", "oci-nfw", 420, 500),
                    _node("vcn-prod", "Prod VCN", "oci-vcn", 600, 200, {"config": {"cidr": "10.1.0.0/16"}}),
                    _node("vcn-shared", "Shared VCN", "oci-vcn", 600, 300, {"config": {"cidr": "10.0.0.0/16"}}),
                    _node("vcn-db", "DB VCN", "oci-vcn", 600, 400, {"config": {"cidr": "10.10.0.0/16"}}),
                    # Region 2: Phoenix (DR)
                    _node("drg-2", "DRG v2 (Phoenix)", "oci-drg", 420, 650, {"config": {"region": "us-phoenix-1"}}),
                    _node("vcn-dr", "DR VCN", "oci-vcn", 600, 600, {"config": {"cidr": "10.3.0.0/16"}}),
                    _node("vcn-dev", "Dev VCN", "oci-vcn", 600, 700, {"config": {"cidr": "10.2.0.0/16"}}),
                    # Remote Peering (inter-region)
                    _node(
                        "rpc",
                        "Remote Peering Connection",
                        "oci-drg",
                        420,
                        570,
                        {
                            "config": {
                                "role": "Cross-region DRG peering — Ashburn <-> Phoenix",
                                "notes": "Route advertisements propagated between DRGs",
                            }
                        },
                    ),
                    # Application Layer
                    _node("lb-pub", "Public Load Balancer", "oci-lb", 780, 200),
                    _node("waf", "WAF", "oci-waf", 780, 280),
                    _node("sgw", "Service Gateway (OSN)", "oci-subnet", 780, 400),
                    # Security
                    _node("cloudguard", "Cloud Guard", "oci-cloudguard", 780, 500),
                    _node("vault", "OCI Vault (KMS)", "oci-vault", 780, 580),
                    _node("vss", "Vulnerability Scanning", "oci-vss", 780, 660),
                    _node("nsg-prod", "NSG (Prod)", "oci-nsg", 600, 120),
                ],
                "edges": [
                    # On-prem to connectivity
                    _edge("dc", "fc-colo", "FastConnect (Colo)", "802.1Q"),
                    _edge("dc", "fc-prov", "FastConnect (Provider)", ""),
                    _edge("branch-1", "vpn-1", "IPsec VPN", "BGP"),
                    _edge("branch-2", "vpn-2", "IPsec VPN", "BGP"),
                    # To DRG
                    _edge("fc-colo", "drg-1", "FC Attachment", "eBGP"),
                    _edge("fc-prov", "drg-1", "FC Attachment", "eBGP"),
                    _edge("vpn-1", "drg-1", "VPN Attachment", ""),
                    _edge("vpn-2", "drg-1", "VPN Attachment", ""),
                    # DRG-1 to VCNs
                    _edge("drg-1", "vcn-hub-1", "Hub VCN Attachment", ""),
                    _edge("drg-1", "vcn-prod", "Prod Attachment", ""),
                    _edge("drg-1", "vcn-shared", "Shared Attachment", ""),
                    _edge("drg-1", "vcn-db", "DB Attachment", ""),
                    _edge("vcn-hub-1", "nfw-1", "Firewall Subnet", ""),
                    # Inter-region peering
                    _edge("drg-1", "rpc", "RPC (Ashburn side)", ""),
                    _edge("rpc", "drg-2", "RPC (Phoenix side)", ""),
                    # DRG-2 to VCNs
                    _edge("drg-2", "vcn-dr", "DR Attachment", ""),
                    _edge("drg-2", "vcn-dev", "Dev Attachment", ""),
                    # Application layer
                    _edge("lb-pub", "vcn-prod", "Backend set", ""),
                    _edge("waf", "lb-pub", "WAF policy", ""),
                    _edge("vcn-db", "sgw", "Oracle Services (OSN)", ""),
                    _edge("nsg-prod", "vcn-prod", "Network Security Group", ""),
                    # Security
                    _edge("cloudguard", "vcn-prod", "Security posture", ""),
                    _edge("vault", "vcn-prod", "Key management", ""),
                    _edge("vss", "vcn-prod", "Vulnerability scan", ""),
                ],
            }
        ),
    },
    # ── JWICS / C2S / C2E Templates ─────────────────────────────────────────────

    # A1 — DoD Agency → JWICS Connection
    {
        "id": "tpl-jwics-agency-connect",
        "name": "DoD Agency → JWICS Connection",
        "category": "DoD Secret | JWICS",
        "description": (
            "Reference design for a DoD agency connecting to the Joint Worldwide Intelligence "
            "Communications System (JWICS). Shows the complete path from SCIF workstation through "
            "NSA Type 1 encryption (KG-250A/TACLANE), agency JWICS gateway, JWICS backbone, "
            "DIA hub router, and classified services (DNS, mail relay, application server). "
            "Based on DISA JWICS connection requirements and DIA network standards. IL6/SECRET."
        ),
        "tags": json.dumps(["jwics", "secret", "il6", "type1", "scif", "dia", "agency-connect", "ospf", "dod"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("scif-ws",    "SCIF Workstation",         "endpoint-pc",   60,  300, {"config": {"classification": "SECRET", "cac_required": "yes", "hbss_enabled": "yes", "notes": "CAC + PIN required. No removable media. SCIF physical security enforced."}}),
                    _node("t1-enc",     "Type 1 Encryptor (KG-250A)", "fips-140-l3", 240, 300, {"config": {"classification": "SECRET", "device": "KG-250A / TACLANE Flex", "key_fill": "KYK-13 Simple Key Loader", "notes": "NSA Type 1 HAIPE-compliant. Key material loaded via fill device. Alarm monitored by DISA NOC."}}),
                    _node("jwics-gw",   "Agency JWICS Gateway",     "router",        420, 300, {"config": {"classification": "SECRET", "routing_protocol": "OSPF Area 0", "stig_baseline": "DISA Network STIG V3R9", "notes": "Agency-managed DISA-approved router. OSPF adjacency to DIA hub."}}),
                    _node("jwics-bb",   "JWICS Backbone",           "cloud",         600, 300, {"config": {"classification": "SECRET", "managed_by": "DIA / DISA", "circuit_type": "T3/DS3 or OC-3", "notes": "DIA-managed classified backbone. Physically separated from NIPRNet."}}),
                    _node("dia-hub",    "DIA Hub Router",           "router",        780, 300, {"config": {"classification": "SECRET", "asn": "JWICS-AS", "routing_protocol": "OSPF Area 0", "notes": "DIA hub — distributes classified routes across JWICS backbone."}}),
                    _node("jwics-dns",  "JWICS DNS Resolver",       "dod-jwics-dns", 970, 140, {"config": {"classification": "SECRET", "zones": "*.jwics.gov, *.dia.smil.mil", "dnssec": "yes", "notes": "DIA-managed recursive resolver. No Internet DNS. DNSSEC with NSS PKI keys."}}),
                    _node("jwics-mail", "JWICS Mail Relay",         "server",        970, 300, {"config": {"classification": "SECRET", "smime_required": "yes", "hbss_scan": "yes", "notes": "HBSS content scan at each relay hop. S/MIME with NSS PKI cert mandatory. No Internet relay path."}}),
                    _node("app-srv",    "Application Server",       "server",        970, 460, {"config": {"classification": "SECRET", "pki_cert": "NSS CA", "hbss_enabled": "yes", "acas_scanned": "yes"}}),
                    _node("acas-hbss",  "ACAS / HBSS Scanner",     "siem",          780, 480, {"config": {"classification": "SECRET", "purpose": "Vulnerability scanning (ACAS/Nessus) and host-based IDS (HBSS/McAfee ePO)", "scan_frequency": "continuous"}}),
                ],
                "edges": [
                    _edge("scif-ws",   "t1-enc",    "SCIF LAN (FIPS 140-2)",    ""),
                    _edge("t1-enc",    "jwics-gw",  "Encrypted Circuit",        "Type 1 AES-256 HAIPE"),
                    _edge("jwics-gw",  "jwics-bb",  "T3/DS3 Circuit",           "OSPF Area 0"),
                    _edge("jwics-bb",  "dia-hub",   "JWICS Backbone",           "OSPF"),
                    _edge("dia-hub",   "jwics-dns", "DNS Query",                "UDP/53 DNSSEC"),
                    _edge("dia-hub",   "jwics-mail","SMTP Relay",               "SMTP/S 587"),
                    _edge("dia-hub",   "app-srv",   "Application Traffic",      "HTTPS/443"),
                    _edge("t1-enc",    "acas-hbss", "ACAS Probe",               ""),
                    _edge("app-srv",   "jwics-dns", "Reverse DNS",              "UDP/53"),
                    _edge("app-srv",   "acas-hbss", "HBSS Agent",               ""),
                ],
            }
        ),
    },
    # A2 — DoD Agency → C2S (AWS Secret Region)
    {
        "id": "tpl-c2s-agency-connect",
        "name": "DoD Agency → C2S (AWS Secret Region)",
        "category": "DoD Secret | C2S",
        "description": (
            "Reference design for a DoD agency connecting to AWS C2S (Commercial Cloud Services — "
            "AWS Secret Region, us-gov-secret-1) via JWICS and DISA Secret Cloud Access Point (CAP). "
            "Shows SCIF workstation through Type 1 encryption, JWICS backbone, Secret BCAP/CAP, "
            "ClassifiedConnect 10G circuit, C2S Transit Gateway, mission and management VPCs. "
            "All traffic stays within the classified enclave — no Internet path. IL6/SECRET."
        ),
        "tags": json.dumps(["c2s", "aws", "secret", "il6", "jwics", "classifiedconnect", "disa-cap", "tgw", "dod"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("scif-ws2",      "SCIF Workstation",             "endpoint-pc",      60,  310, {"config": {"classification": "SECRET", "cac_required": "yes"}}),
                    _node("t1-enc2",       "Type 1 Encryptor (TACLANE)",   "fips-140-l3",      240, 310, {"config": {"classification": "SECRET", "device": "TACLANE Flex / KG-250A"}}),
                    _node("jwics-gw2",     "Agency JWICS Gateway",         "router",           420, 310, {"config": {"classification": "SECRET", "routing_protocol": "OSPF Area 0"}}),
                    _node("jwics-bb2",     "JWICS Backbone",               "cloud",            600, 310, {"config": {"classification": "SECRET", "managed_by": "DIA / DISA"}}),
                    _node("secret-cap",    "DISA Secret BCAP/CAP",         "firewall",         780, 310, {"config": {"classification": "SECRET", "function": "SCCA boundary inspection at SECRET level", "vdss": "yes", "vdms": "yes", "tccm": "yes", "notes": "Applies full SCCA FRD inspection chain: VDSS → VDMS → TCCM at SECRET classification."}}),
                    _node("c2s-cc",        "C2S ClassifiedConnect",        "aws-dx",           960, 310, {"config": {"classification": "SECRET", "bandwidth": "10G", "bfd_enabled": True, "notes": "ClassifiedConnect = AWS Direct Connect variant for Secret Region. LOA-CFA from AWS Secret team."}}),
                    _node("c2s-tgw2",      "C2S Transit Gateway",          "aws-tgw",         1130, 310, {"config": {"classification": "SECRET", "region": "us-gov-secret-1", "route_tables": "mission, mgmt, shared-svc", "bgp_propagation": True}}),
                    _node("c2s-vpc-m",     "C2S Mission VPC",              "aws-vpc",         1310, 180, {"config": {"classification": "SECRET", "cidr": "10.200.0.0/16", "flow_logs": True, "guardduty": True}}),
                    _node("c2s-vpc-mgmt",  "C2S Mgmt VPC",                 "aws-vpc",         1310, 440, {"config": {"classification": "SECRET", "cidr": "10.201.0.0/16", "purpose": "ACAS, HBSS ePO, patch mgmt, syslog"}}),
                    _node("c2s-guardduty", "C2S GuardDuty / CloudTrail",   "server",          1130, 530, {"config": {"classification": "SECRET", "services": "GuardDuty, CloudTrail, Security Hub, Config"}}),
                ],
                "edges": [
                    _edge("scif-ws2",    "t1-enc2",       "SCIF LAN",                "FIPS 140-2"),
                    _edge("t1-enc2",     "jwics-gw2",     "Encrypted",               "Type 1 AES-256"),
                    _edge("jwics-gw2",   "jwics-bb2",     "T3/DS3 Circuit",          "OSPF Area 0"),
                    _edge("jwics-bb2",   "secret-cap",    "JWICS Circuit",           "BGP"),
                    _edge("secret-cap",  "c2s-cc",        "SCCA Boundary",           ""),
                    _edge("c2s-cc",      "c2s-tgw2",      "ClassifiedConnect 10G",   "BGP eBGP MD5"),
                    _edge("c2s-tgw2",    "c2s-vpc-m",     "Mission VPC Attachment",  ""),
                    _edge("c2s-tgw2",    "c2s-vpc-mgmt",  "Mgmt VPC Attachment",     ""),
                    _edge("c2s-vpc-m",   "c2s-guardduty", "Flow Logs / Findings",    ""),
                    _edge("c2s-vpc-mgmt","c2s-guardduty", "CloudTrail",              ""),
                ],
            }
        ),
    },
    # A3 — DoD Agency → C2E (Azure Government Secret)
    {
        "id": "tpl-c2e-agency-connect",
        "name": "DoD Agency → C2E (Azure Government Secret)",
        "category": "DoD Secret | C2E",
        "description": (
            "Reference design for a DoD agency connecting to Azure C2E (Commercial Cloud Enterprise — "
            "Azure Government Secret) via JWICS and DISA Secret Cloud Access Point. "
            "Shows SCIF workstation through Type 1 encryption, JWICS backbone, Secret BCAP/CAP, "
            "C2E ExpressRoute circuit, ER Gateway, Hub VNet with Azure Firewall Premium, and spoke "
            "workload VNet with Azure Private DNS. IL6/SECRET."
        ),
        "tags": json.dumps(["c2e", "azure", "secret", "il6", "jwics", "expressroute", "disa-cap", "vnet", "dod"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("scif-ws3",    "SCIF Workstation",               "endpoint-pc",   60,  310, {"config": {"classification": "SECRET", "cac_required": "yes"}}),
                    _node("t1-enc3",     "Type 1 Encryptor (KG-250A)",     "fips-140-l3",   240, 310, {"config": {"classification": "SECRET", "device": "KG-250A / TACLANE Flex"}}),
                    _node("jwics-gw3",   "Agency JWICS Gateway",           "router",        420, 310, {"config": {"classification": "SECRET", "routing_protocol": "OSPF Area 0"}}),
                    _node("jwics-bb3",   "JWICS Backbone",                 "cloud",         600, 310, {"config": {"classification": "SECRET", "managed_by": "DIA / DISA"}}),
                    _node("secret-cap3", "DISA Secret BCAP/CAP",           "firewall",      780, 310, {"config": {"classification": "SECRET", "function": "SCCA inspection at SECRET; VDSS+VDMS+TCCM"}}),
                    _node("c2e-er",      "C2E ExpressRoute Circuit",       "server",        960, 310, {"config": {"classification": "SECRET", "bandwidth": "10G", "provider": "DISA / AT&T", "bgp_md5": True, "notes": "NSA Type 1 applied on physical layer. Primary + secondary paths (active/active)."}}),
                    _node("c2e-ergw",    "C2E ER Gateway",                 "server",       1130, 310, {"config": {"classification": "SECRET", "sku": "ErGw3AZ (Ultra Performance)", "fastpath": True, "region": "usgovsecret"}}),
                    _node("c2e-hub",     "C2E Hub VNet",                   "server",       1310, 180, {"config": {"classification": "SECRET", "cidr": "10.210.0.0/16", "azure_firewall": "Premium IDPS", "defender": True}}),
                    _node("c2e-spoke",   "C2E Spoke VNet (Workload)",      "server",       1310, 440, {"config": {"classification": "SECRET", "cidr": "10.211.0.0/24", "peered_to": "c2e-hub"}}),
                    _node("c2e-dns",     "C2E Private DNS Zone",           "server",       1130, 530, {"config": {"classification": "SECRET", "zones": ".c2e.microsoft.com, agency.secret.gov", "private_resolver": True, "disa_forwarder": ".smil.mil"}}),
                    _node("c2e-keyvault","C2E Key Vault (HSM)",            "server",       1310, 310, {"config": {"classification": "SECRET", "sku": "Premium (HSM-backed)", "fips": "FIPS 140-3 Level 3"}}),
                ],
                "edges": [
                    _edge("scif-ws3",    "t1-enc3",      "SCIF LAN",                "FIPS 140-2"),
                    _edge("t1-enc3",     "jwics-gw3",    "Encrypted",               "Type 1 AES-256"),
                    _edge("jwics-gw3",   "jwics-bb3",    "T3/DS3",                  "OSPF Area 0"),
                    _edge("jwics-bb3",   "secret-cap3",  "JWICS Circuit",           "BGP"),
                    _edge("secret-cap3", "c2e-er",       "SCCA Boundary",           ""),
                    _edge("c2e-er",      "c2e-ergw",     "ExpressRoute 10G",        "BGP eBGP MD5"),
                    _edge("c2e-ergw",    "c2e-hub",      "VNet Gateway",            ""),
                    _edge("c2e-hub",     "c2e-spoke",    "VNet Peering",            ""),
                    _edge("c2e-hub",     "c2e-dns",      "Private DNS",             ""),
                    _edge("c2e-spoke",   "c2e-keyvault", "PrivateLink",             ""),
                    _edge("c2e-dns",     "secret-cap3",  "DISA DNS Forward",        "UDP/53"),
                ],
            }
        ),
    },
    # B — DISA Full Network Panorama
    {
        "id": "tpl-disa-full-panorama",
        "name": "DISA Full Network Panorama (NIPR + JWICS + C2S + C2E)",
        "category": "DoD | DISA Full Topology",
        "description": (
            "Complete DISA network panorama showing all three classification tiers in one diagram: "
            "NIPR (unclassified), JWICS (SECRET), and classified commercial cloud (C2S/C2E). "
            "Three-row layout — NIPR/IL4 cloud on top, DISN shared infrastructure in the middle, "
            "JWICS/SECRET cloud on the bottom. Cross-Domain Solution (CDS) bridges the middle "
            "and secret rows. Use this for executive briefings, ATO boundary documentation, "
            "and understanding the full DISA cloud connectivity model. IL6/SECRET (highest tier shown)."
        ),
        "tags": json.dumps(["panorama", "nipr", "jwics", "c2s", "c2e", "bcap", "scca", "disn", "full-topology", "disa", "cds", "dod"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # ── Row 1: NIPR / Unclassified (y=80) ───────────────────────────────────
                    _node("nipr-ws",     "Agency NIPR\nWorkstation",      "endpoint-pc",      60,   80),
                    _node("nipr-onramp", "NIPRNet\nOn-ramp",              "router",           230,  80, {"config": {"managed_by": "DISA"}}),
                    _node("bcap-fw-p",   "DISA BCAP\nFirewall",           "firewall",         400,  80, {"config": {"classification": "CUI", "scca_component": "BCAP"}}),
                    _node("vdss-p",      "VDSS Stack\n(IDS/WAF/TLS)",     "server",           570,  80, {"config": {"classification": "CUI", "scca_component": "VDSS", "tls_inspection": True}}),
                    _node("vdms-p",      "VDMS Stack\n(ACAS/HBSS/Patch)","server",           740,  80, {"config": {"classification": "CUI", "scca_component": "VDMS"}}),
                    _node("tccm-p",      "TCCM\n(IAM/CAC Gate)",         "server",           910,  80, {"config": {"classification": "CUI", "scca_component": "TCCM"}}),
                    _node("aws-gov-il4", "AWS GovCloud\nIL4",             "cloud",           1090,  30, {"config": {"classification": "CUI", "il": "IL4", "region": "us-gov-east-1"}}),
                    _node("az-gov-il4",  "Azure Gov\nIL4",                "cloud",           1090, 130, {"config": {"classification": "CUI", "il": "IL4", "region": "usgovvirginia"}}),
                    # ── Row 2: DISN Shared Infrastructure (y=310) ────────────────────────────
                    _node("disn-bb",     "DISN Backbone\n(DISA-managed)", "router",           430, 310, {"config": {"classification": "CUI", "managed_by": "DISA"}}),
                    _node("disn-ntp",    "DISN NTP\nStratum 1",           "server",           600, 310),
                    _node("disa-siem",   "DISA SIEM\n(Splunk/ArcSight)",  "siem",             770, 310, {"config": {"classification": "CUI", "purpose": "Centralized log aggregation both NIPR and JWICS feeds"}}),
                    _node("disa-acas",   "DISA ACAS\n(Nessus SC)",        "server",           940, 310, {"config": {"classification": "CUI", "purpose": "Vulnerability scanning across NIPR and SECRET enclaves"}}),
                    # ── Cross-Domain Solution (bridges rows 2 and 3) ─────────────────────────
                    _node("cds-p",       "Cross-Domain\nSolution (CDS)",  "fips-140-l3",      250, 470, {"config": {"classification": "SECRET", "device": "Forcepoint / Owl / Everfox", "fips": "FIPS 140-3 L3", "direction": "NIPR→SIPR/JWICS (allowlist)", "notes": "NSA-evaluated. All data flow hardware-enforced. No bidirectional unless dual-CDS."}}),
                    # ── Row 3: SECRET / JWICS (y=600) ────────────────────────────────────────
                    _node("scif-ws-p",   "SCIF Workstation",              "endpoint-pc",      60,  600, {"config": {"classification": "SECRET", "cac_required": "yes"}}),
                    _node("t1-enc-p",    "Type 1 Encryptor\n(KG-250A)",   "fips-140-l3",      230, 600, {"config": {"classification": "SECRET", "device": "KG-250A / TACLANE Flex"}}),
                    _node("jwics-bb-p",  "JWICS Backbone\n(DIA)",         "cloud",            410, 600, {"config": {"classification": "SECRET", "managed_by": "DIA"}}),
                    _node("dia-hub-p",   "DIA Hub\nRouter",               "router",           580, 600, {"config": {"classification": "SECRET", "routing": "OSPF Area 0"}}),
                    _node("secret-cap-p","DISA Secret\nBCAP/CAP",         "firewall",         760, 600, {"config": {"classification": "SECRET", "scca_applied": "yes"}}),
                    _node("c2s-p",       "C2S\n(AWS Secret us-gov-secret-1)", "cloud",       950, 540, {"config": {"classification": "SECRET", "il": "IL6", "region": "us-gov-secret-1"}}),
                    _node("c2e-p",       "C2E\n(Azure Gov Secret)",       "cloud",            950, 660, {"config": {"classification": "SECRET", "il": "IL6", "region": "usgovsecret"}}),
                ],
                "edges": [
                    # Row 1: NIPR flow
                    _edge("nipr-ws",     "nipr-onramp",  "NIPRNet",             ""),
                    _edge("nipr-onramp", "bcap-fw-p",    "DISN On-ramp",        ""),
                    _edge("bcap-fw-p",   "vdss-p",       "Inspection Chain",    ""),
                    _edge("vdss-p",      "vdms-p",       "VDSS→VDMS",     ""),
                    _edge("vdms-p",      "tccm-p",       "TCCM Cred Check",     ""),
                    _edge("tccm-p",      "aws-gov-il4",  "DX/10G",              "BGP"),
                    _edge("tccm-p",      "az-gov-il4",   "ExpressRoute 10G",    "BGP"),
                    # Row 2: DISN shared
                    _edge("nipr-onramp", "disn-bb",      "DISN Routing",        "OSPF"),
                    _edge("disn-bb",     "disn-ntp",     "NTP Sync",            "NTP/123"),
                    _edge("disn-bb",     "disa-siem",    "Syslog",              "syslog-TLS"),
                    _edge("disn-bb",     "disa-acas",    "Scan Traffic",        ""),
                    _edge("vdss-p",      "disa-siem",    "Alert Feed",          ""),
                    _edge("secret-cap-p","disa-siem",    "Secret Syslog",       "syslog-TLS"),
                    # CDS bridge
                    _edge("disn-bb",     "cds-p",        "NIPR→CDS",      ""),
                    _edge("cds-p",       "jwics-bb-p",   "CDS→JWICS",     "Filtered"),
                    # Row 3: SECRET flow
                    _edge("scif-ws-p",   "t1-enc-p",     "SCIF LAN",            ""),
                    _edge("t1-enc-p",    "jwics-bb-p",   "Type 1 Encrypted",    "HAIPE"),
                    _edge("jwics-bb-p",  "dia-hub-p",    "JWICS Backbone",      "OSPF"),
                    _edge("dia-hub-p",   "secret-cap-p", "Secret SCCA Boundary",""),
                    _edge("secret-cap-p","c2s-p",        "ClassifiedConnect 10G","BGP"),
                    _edge("secret-cap-p","c2e-p",        "ExpressRoute 10G",    "BGP"),
                ],
                "_annotationLegend": [
                    {"legend_id": "tier-nipr",   "label": "NIPR / CUI Tier (IL2–IL5)",     "color": "#2ecc71", "nodes": ["nipr-ws","nipr-onramp","bcap-fw-p","vdss-p","vdms-p","tccm-p","aws-gov-il4","az-gov-il4"]},
                    {"legend_id": "tier-disn",   "label": "DISN Shared Infrastructure",         "color": "#3498db", "nodes": ["disn-bb","disn-ntp","disa-siem","disa-acas"]},
                    {"legend_id": "tier-secret", "label": "SECRET Tier (IL6 / JWICS + C2S/C2E)","color": "#e74c3c", "nodes": ["scif-ws-p","t1-enc-p","jwics-bb-p","dia-hub-p","secret-cap-p","c2s-p","c2e-p"]},
                    {"legend_id": "tier-cds",    "label": "Cross-Domain Boundary",              "color": "#f39c12", "nodes": ["cds-p"]},
                ],
            }
        ),
    },
    # S1 — DNS Traffic Flow: JWICS + C2S/C2E Split-Horizon
    {
        "id": "tpl-dns-flow-jwics",
        "name": "DNS Traffic Flow — JWICS + C2S/C2E Split-Horizon",
        "category": "Traffic Flow | DNS",
        "description": (
            "Scenario diagram illustrating split-horizon DNS across three security domains: "
            "NIPR (Internet DNS), JWICS (DIA-managed classified DNS), and C2S (Route 53 PHZ). "
            "Color-coded paths show what is reachable, what is blocked, and where conditional "
            "forwarding applies. Use for troubleshooting DNS, application onboarding, and "
            "explaining classified DNS isolation to new team members. IL6/SECRET."
        ),
        "tags": json.dumps(["dns", "traffic-flow", "jwics", "c2s", "c2e", "split-horizon", "dnssec", "scenario", "dod"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Row 1: NIPR DNS path (y=80)
                    _node("nipr-user",     "NIPR User\n(Workstation)",     "endpoint-pc",  80,  80),
                    _node("nipr-stub",     "Stub Resolver\n(OS)",          "server",       280,  80),
                    _node("nipr-rec",      "NIPR Recursive\nResolver",     "server",       480,  80, {"config": {"resolver": "DISA NIPR resolver or ISP", "zones": "*.mil, *.gov + Internet"}}),
                    _node("inet-root",     "Internet\nRoot DNS",           "cloud",        700,  80, {"config": {"notes": "Available from NIPR. NOT accessible from JWICS or C2S."}}),
                    # Row 2: JWICS DNS path (y=280)
                    _node("scif-user",     "SCIF User\n(JWICS)",           "endpoint-pc",  80,  280, {"config": {"classification": "SECRET"}}),
                    _node("jwics-stub-d",  "Stub Resolver\n(JWICS OS)",    "server",       280, 280, {"config": {"classification": "SECRET", "notes": "Configured to query JWICS resolver only. No Internet DNS entries."}}),
                    _node("jwics-rec",     "JWICS Recursive\nResolver",    "dod-jwics-dns", 480, 280, {"config": {"classification": "SECRET", "managed_by": "DIA", "zones": "*.jwics.gov, *.dia.smil.mil, *.smil.mil", "dnssec": "yes"}}),
                    _node("dia-auth",      "DIA Authoritative\nDNS",       "dod-jwics-dns", 700, 280, {"config": {"classification": "SECRET", "authoritative_for": "*.jwics.gov, *.dia.smil.mil", "dnssec_signed": "yes"}}),
                    # Row 3: C2S DNS path (y=480)
                    _node("c2s-ec2-d",     "C2S Application\n(EC2)",       "server",       80,  480, {"config": {"classification": "SECRET", "region": "us-gov-secret-1"}}),
                    _node("r53-resolver",  "Route 53\nResolver (169.254.169.253)", "server",280, 480, {"config": {"classification": "SECRET", "notes": "VPC+2 address. Evaluates PHZ rules first."}}),
                    _node("r53-phz",       "Route 53 PHZ\n(.c2s.ic.gov)",  "server",       480, 480, {"config": {"classification": "SECRET", "zone": ".c2s.ic.gov", "notes": "Private Hosted Zone — C2S-internal records only."}}),
                    _node("disa-dns-fwd",  "DISA DNS\n(via ClassifiedConnect)", "server",  700, 480, {"config": {"classification": "SECRET", "path": "Resolver Rule forward to DISA DNS — NOT Internet", "resolves": "*.smil.mil, *.dia.mil"}}),
                    # Blocked path marker (visual only)
                    _node("blocked-path",  "⛔ BLOCKED\n(No Cross-Domain DNS)", "server", 480, 390, {"config": {"notes": "JWICS resolver cannot forward to NIPRNet/Internet. CDS required.", "stig": "SC-3, SC-7"}}),
                ],
                "edges": [
                    # NIPR path
                    _edge("nipr-user",    "nipr-stub",    "query",               "UDP/53"),
                    _edge("nipr-stub",    "nipr-rec",     "forward",             "UDP/53"),
                    _edge("nipr-rec",     "inet-root",    "Internet recursive",  "UDP/53 DNSSEC"),
                    # JWICS path
                    _edge("scif-user",    "jwics-stub-d", "JWICS query",         "UDP/53"),
                    _edge("jwics-stub-d", "jwics-rec",    "forward",             "UDP/53"),
                    _edge("jwics-rec",    "dia-auth",     "authoritative lookup","UDP/53 DNSSEC"),
                    # C2S path
                    _edge("c2s-ec2-d",   "r53-resolver", "169.254.169.253:53",  "UDP/53"),
                    _edge("r53-resolver", "r53-phz",      "PHZ match",           ""),
                    _edge("r53-resolver", "disa-dns-fwd", "Resolver Rule forward","UDP/53"),
                    # Blocked indicator
                    _edge("jwics-rec",    "blocked-path", "BLOCKED — no cross-domain", ""),
                    _edge("nipr-rec",     "blocked-path", "BLOCKED — no classified",   ""),
                ],
                "_annotationLegend": [
                    {"legend_id": "dns-nipr",   "label": "NIPR Internet DNS path",     "color": "#95a5a6", "nodes": ["nipr-user","nipr-stub","nipr-rec","inet-root"]},
                    {"legend_id": "dns-jwics",  "label": "JWICS Classified DNS path",  "color": "#2980b9", "nodes": ["scif-user","jwics-stub-d","jwics-rec","dia-auth"]},
                    {"legend_id": "dns-c2s",    "label": "C2S Private DNS path",       "color": "#e67e22", "nodes": ["c2s-ec2-d","r53-resolver","r53-phz","disa-dns-fwd"]},
                    {"legend_id": "dns-block",  "label": "Blocked Cross-Domain paths", "color": "#e74c3c", "nodes": ["blocked-path"]},
                ],
            }
        ),
    },
    # S2 — Email Traffic Flow: JWICS + C2S/C2E
    {
        "id": "tpl-email-flow-jwics",
        "name": "Email Traffic Flow — JWICS + C2S/C2E (S/MIME + PKI)",
        "category": "Traffic Flow | Email",
        "description": (
            "Scenario diagram showing classified email flow on JWICS from SCIF sender to recipient, "
            "including S/MIME signing, NSS PKI certificate lookup, agency SMTP relay, HBSS content "
            "scan, DIA JWICS relay, and final delivery. Also shows C2S and C2E email paths through "
            "DISA Email Gateway. Use for application onboarding, troubleshooting email delivery, "
            "and explaining PKI requirements to new engineers. IL6/SECRET."
        ),
        "tags": json.dumps(["email", "smtp", "smime", "pki", "nss", "hbss", "traffic-flow", "jwics", "c2s", "scenario", "dod"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("sender-ws",    "Sender\n(SCIF Workstation)",    "endpoint-pc",  60,  300, {"config": {"classification": "SECRET", "email_client": "Outlook/Thunderbird + S/MIME plugin"}}),
                    _node("nss-pki",      "NSS PKI\n(DoD CA Hierarchy)",   "server",       280, 130, {"config": {"classification": "SECRET", "ca": "NSS Root CA → DoD CA-59 / DoD EMAIL CA-59", "protocol": "LDAP/636 (LDAPS)", "notes": "Cert lookup and CRL/OCSP validation. Cert must include email EKU."}}),
                    _node("smime-sign",   "S/MIME\nSigning",               "fips-140-l3",  280, 300, {"config": {"classification": "SECRET", "alg": "RSA-2048 / ECC-P384", "notes": "Message signed with sender private key + NSS PKI cert. Encrypt with recipient public key."}}),
                    _node("agency-relay", "Agency\nSMTP Relay",            "server",       480, 300, {"config": {"classification": "SECRET", "port": "587 STARTTLS", "auth": "CAC + LDAP", "notes": "Agency-managed relay. Routes based on recipient MX via JWICS DNS."}}),
                    _node("hbss-scan1",   "HBSS Content\nScan (Agency)",   "siem",         480, 470, {"config": {"classification": "SECRET", "component": "HBSS DLPe + ePO", "notes": "Content scan before forwarding to JWICS gateway. Rejects classified spill triggers."}}),
                    _node("jwics-gw-mail","JWICS Email\nGateway",          "server",       680, 300, {"config": {"classification": "SECRET", "smime_enforcement": "yes", "notes": "Validates S/MIME cert chain against NSS PKI. Rejects unsigned mail."}}),
                    _node("dia-relay",    "DIA JWICS\nMail Relay",         "server",       880, 300, {"config": {"classification": "SECRET", "notes": "Central DIA relay hub. Routes .dia.smil.mil and other JWICS domains."}}),
                    _node("hbss-scan2",   "HBSS Content\nScan (DIA)",      "siem",         880, 470, {"config": {"classification": "SECRET", "notes": "Second HBSS scan at DIA relay hop. Policy: keyword filter + attachment type check."}}),
                    _node("rcpt-relay",   "Recipient Agency\nSMTP Relay",  "server",      1080, 300, {"config": {"classification": "SECRET"}}),
                    _node("rcpt-ws",      "Recipient\n(SCIF Workstation)",  "endpoint-pc", 1280, 300, {"config": {"classification": "SECRET", "notes": "Verifies S/MIME signature against NSS PKI. Decrypts with own private key."}}),
                    # C2S path indicator
                    _node("c2s-ses",      "C2S SES\n(internal endpoint)",  "server",       680, 550, {"config": {"classification": "SECRET", "notes": "Internal SES VPC endpoint (us-gov-secret-1). NOT public SES. Routes to DISA gateway."}}),
                    _node("disa-email-gw","DISA Email\nGateway (C2S)",     "server",       880, 550, {"config": {"classification": "SECRET", "notes": "DISA Email Gateway in C2S. Stamps classification header. Routes to JWICS relay."}}),
                ],
                "edges": [
                    _edge("sender-ws",    "nss-pki",       "Cert/CRL lookup",     "LDAPS/636"),
                    _edge("sender-ws",    "smime-sign",    "compose + sign",      "S/MIME"),
                    _edge("smime-sign",   "agency-relay",  "submit",              "SMTP 587 STARTTLS"),
                    _edge("agency-relay", "hbss-scan1",    "content scan",        ""),
                    _edge("hbss-scan1",   "jwics-gw-mail", "cleared",             "SMTP"),
                    _edge("jwics-gw-mail","dia-relay",     "relay",               "SMTP/S"),
                    _edge("dia-relay",    "hbss-scan2",    "HBSS scan",           ""),
                    _edge("hbss-scan2",   "rcpt-relay",    "forward",             "SMTP"),
                    _edge("rcpt-relay",   "rcpt-ws",       "deliver",             "IMAP/993"),
                    # C2S path
                    _edge("c2s-ses",      "disa-email-gw", "outbound mail",       "SMTP"),
                    _edge("disa-email-gw","dia-relay",     "to JWICS relay",      "SMTP/S"),
                ],
                "_annotationLegend": [
                    {"legend_id": "email-jwics", "label": "JWICS Email path",         "color": "#2980b9", "nodes": ["sender-ws","smime-sign","agency-relay","hbss-scan1","jwics-gw-mail","dia-relay","hbss-scan2","rcpt-relay","rcpt-ws"]},
                    {"legend_id": "email-pki",   "label": "NSS PKI / S/MIME",         "color": "#8e44ad", "nodes": ["nss-pki","smime-sign"]},
                    {"legend_id": "email-c2s",   "label": "C2S Application Email",    "color": "#e67e22", "nodes": ["c2s-ses","disa-email-gw"]},
                ],
            }
        ),
    },
    # S3 — JWICS Troubleshooting Topology
    {
        "id": "tpl-troubleshooting-jwics",
        "name": "JWICS Troubleshooting Topology",
        "category": "Scenario | Troubleshooting",
        "description": (
            "JWICS troubleshooting diagram with annotated failure zones, monitoring hooks, "
            "and diagnostic command references at each hop. Four failure zones: "
            "Zone 1 (Type 1 crypto sync), Zone 2 (BGP/routing), Zone 3 (DNS resolution), "
            "Zone 4 (email relay). Includes SNMP, syslog, and ACAS monitoring paths. "
            "Use during incident response, NOC escalation, and training exercises. IL6/SECRET."
        ),
        "tags": json.dumps(["troubleshooting", "jwics", "c2s", "c2e", "bgp", "dns", "type1", "scenario", "noc", "dod"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Main path
                    _node("ts-scif",    "SCIF Workstation",           "endpoint-pc",  60,  260, {"config": {"classification": "SECRET", "check": "ping <jwics-gw-ip> — if fails: check CAC auth, HBSS agent, SCIF LAN cable"}}),
                    _node("ts-t1",      "Type 1 Encryptor\n(Zone 1)",  "fips-140-l3", 240, 260, {"config": {"classification": "SECRET", "failure_zone": "Zone 1: Crypto Sync", "alarms": "Red LED = key expiry or sync loss; call DISA NOC 1-800-FOR-DISA", "cmds": "Check alarm panel. Reload key via KYK-13. Verify BIT (Built-In-Test) passes.", "stig": "SC-8"}}),
                    _node("ts-gw",      "JWICS Gateway\n(Zone 2)",     "router",      420, 260, {"config": {"classification": "SECRET", "failure_zone": "Zone 2: BGP/Routing", "cmds": "show ospf neighbor; show ip route; ping <dia-hub-ip> source <loopback>", "escalate": "If OSPF down >5min: call DISA NOC + DIA NOC"}}),
                    _node("ts-bb",      "JWICS Backbone",              "cloud",       600, 260, {"config": {"classification": "SECRET", "notes": "If backbone outage: DISA NOC incident # required. Check DIA NOC status page."}}),
                    _node("ts-dia",     "DIA Hub Router",              "router",      780, 260, {"config": {"classification": "SECRET", "cmds": "show ospf database; traceroute <app-ip>; debug ospf events"}}),
                    _node("ts-dns",     "JWICS DNS\n(Zone 3)",         "server",      970, 100, {"config": {"classification": "SECRET", "failure_zone": "Zone 3: DNS Resolution", "cmds": "dig @<resolver-ip> hostname.jwics.gov; dig @<resolver-ip> +dnssec; check /var/log/named/", "escalate": "If zone missing: contact DIA DNS team (dia-dns@dia.smil.mil)"}}),
                    _node("ts-mail",    "JWICS Mail\n(Zone 4)",        "server",      970, 260, {"config": {"classification": "SECRET", "failure_zone": "Zone 4: Email Relay", "cmds": "telnet <relay-ip> 587; openssl s_client -connect <relay>:587; check HBSS DLPe policy logs", "escalate": "If cert expired: emergency re-cert via NSS PKI; contact DIA PKI team"}}),
                    _node("ts-app",     "Application\nServer",         "server",      970, 420, {"config": {"classification": "SECRET", "cmds": "curl -v https://<app>:443; check HBSS agent status; check ACAS scan results"}}),
                    # Monitoring infrastructure
                    _node("ts-snmp",    "SNMP Trap\nCollector",        "siem",        580, 470, {"config": {"classification": "SECRET", "protocol": "SNMP v3 (authPriv)", "traps": "BGP neighbor down, interface down, CPU/memory threshold"}}),
                    _node("ts-syslog",  "Syslog / SIEM",               "server",      580, 600, {"config": {"classification": "SECRET", "protocol": "syslog-TLS/6514", "retention": "1 year (NIST AU-11)"}}),
                    _node("ts-acas",    "ACAS Scanner\n(Nessus SC)",   "server",      780, 500, {"config": {"classification": "SECRET", "scan_frequency": "continuous", "reports_to": "DISA ACAS console"}}),
                    _node("ts-noc",     "DISA/DIA NOC\n1-800-FOR-DISA","server",      200, 500, {"config": {"notes": "24/7 NOC. Escalation tiers: Agency NOC → DISA NOC → DIA NOC → NSA CSS"}}),
                ],
                "edges": [
                    # Main path
                    _edge("ts-scif",  "ts-t1",    "SCIF LAN",             ""),
                    _edge("ts-t1",    "ts-gw",    "Encrypted Circuit",    "Type 1 AES-256"),
                    _edge("ts-gw",    "ts-bb",    "T3/DS3",               "OSPF Area 0"),
                    _edge("ts-bb",    "ts-dia",   "JWICS Backbone",       "OSPF"),
                    _edge("ts-dia",   "ts-dns",   "DNS",                  "UDP/53"),
                    _edge("ts-dia",   "ts-mail",  "SMTP",                 "SMTP/S"),
                    _edge("ts-dia",   "ts-app",   "Application",          "HTTPS/443"),
                    # Monitoring hooks
                    _edge("ts-t1",    "ts-syslog","Alarm/Syslog",         "syslog-TLS"),
                    _edge("ts-gw",    "ts-snmp",  "SNMP trap",            "SNMP v3"),
                    _edge("ts-gw",    "ts-syslog","Syslog",               "syslog-TLS"),
                    _edge("ts-dia",   "ts-snmp",  "SNMP",                 "SNMP v3"),
                    _edge("ts-dia",   "ts-acas",  "ACAS scan",            ""),
                    _edge("ts-app",   "ts-acas",  "Vulnerability scan",   ""),
                    _edge("ts-snmp",  "ts-syslog","SNMP to SIEM",         ""),
                    # NOC escalation
                    _edge("ts-noc",   "ts-t1",    "key resync assist",    ""),
                    _edge("ts-noc",   "ts-gw",    "routing triage",       ""),
                ],
                "_annotationLegend": [
                    {"legend_id": "zone1", "label": "Zone 1: Type 1 Crypto Failure", "color": "#e74c3c", "nodes": ["ts-t1"]},
                    {"legend_id": "zone2", "label": "Zone 2: BGP / Routing Failure",  "color": "#e67e22", "nodes": ["ts-gw"]},
                    {"legend_id": "zone3", "label": "Zone 3: DNS Resolution Failure", "color": "#f39c12", "nodes": ["ts-dns"]},
                    {"legend_id": "zone4", "label": "Zone 4: Email Relay Failure",    "color": "#9b59b6", "nodes": ["ts-mail"]},
                    {"legend_id": "monitoring", "label": "Monitoring / SIEM path",   "color": "#27ae60", "nodes": ["ts-snmp","ts-syslog","ts-acas"]},
                ],
            }
        ),
    },
    # S4 — New Application Onboarding (JWICS / C2S / C2E)
    {
        "id": "tpl-onboarding-new-app-jwics",
        "name": "New Application Onboarding — JWICS / C2S / C2E",
        "category": "Scenario | Onboarding",
        "description": (
            "Step-by-step onboarding diagram for adding a new application to JWICS, C2S, or C2E. "
            "Five phases color-coded: Phase 1 (ATO/ISSO registration), Phase 2 (DNS record), "
            "Phase 3 (Firewall ACL), Phase 4 (PKI certificate), Phase 5 (smoke test + validation). "
            "Each node shows the specific action, responsible team, NIST control, and command. "
            "Use as a visual checklist for new application deployments. IL6/SECRET."
        ),
        "tags": json.dumps(["onboarding", "new-app", "jwics", "c2s", "c2e", "ato", "dns", "pki", "firewall", "scenario", "dod"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Infrastructure
                    _node("ob-scif",   "SCIF Workstation\n(End User)",    "endpoint-pc",  60,  350, {"config": {"classification": "SECRET"}}),
                    _node("ob-t1",     "Type 1\nEncryptor",               "fips-140-l3",  230, 350, {"config": {"classification": "SECRET"}}),
                    _node("ob-gw",     "JWICS\nGateway",                  "router",       400, 350, {"config": {"classification": "SECRET"}}),
                    _node("ob-bb",     "JWICS\nBackbone",                 "cloud",        570, 350, {"config": {"classification": "SECRET"}}),
                    _node("ob-app",    "New Application\nHost",           "server",       820, 350, {"config": {"classification": "SECRET", "phase": "Phase 5 — Smoke Test", "action": "Verify HTTPS/443 reachable. Check HBSS agent installed. Confirm ACAS scan clean.", "nist": "CA-7, SI-3, RA-5"}}),
                    # Phase nodes
                    _node("ob-ato",    "Ph1: ATO\nRegistration",          "server",       400, 130, {"config": {"phase": "Phase 1 — ATO / ISSO", "action": "Submit system registration to eMASS or xACTA. Obtain ATO from DAA/AO. Register in DISA Asset Management.", "team": "ISSO + AO", "nist": "CA-1, CA-2, CA-9", "time_est": "4-12 weeks"}}),
                    _node("ob-dns",    "Ph2: DNS\nRecord Request",        "server",       570, 130, {"config": {"phase": "Phase 2 — DNS Record", "action": "Email dia-dns@dia.smil.mil: request A/AAAA record + PTR. Provide zone name, IP, TTL, SOA. Wait 1-3 business days.", "team": "DIA DNS Admins", "nist": "CM-7, CM-8", "cmd": "dig @<jwics-resolver> <hostname> to verify after creation"}}),
                    _node("ob-fw",     "Ph3: Firewall\nACL Request",      "firewall",     730, 130, {"config": {"phase": "Phase 3 — Firewall Rule", "action": "Submit DISA firewall change request (ITCS ticket). Specify src/dst IP, ports, protocol, justification + ATO reference.", "team": "DISA NOC Firewall Team", "nist": "SC-7, CM-5", "time_est": "1-5 business days"}}),
                    _node("ob-pki",    "Ph4: PKI\nCertificate",           "fips-140-l3",  570, 550, {"config": {"phase": "Phase 4 — NSS PKI Cert", "action": "Submit CSR to NSS PKI (DoD CA). Use server cert template. Install signed cert + DoD CA chain. Configure TLS 1.2+ FIPS cipher suite.", "team": "DoD PKI Office / NSS CA", "nist": "IA-5(2), SC-8, SC-8(1)", "cmd": "openssl verify -CAfile dod-ca-chain.pem server.crt"}}),
                    _node("ob-hbss",   "Ph5: HBSS\nAgent Deploy",        "siem",         820, 550, {"config": {"phase": "Phase 5 — HBSS + ACAS", "action": "Install HBSS McAfee ePO agent. Register with DISA ACAS Nessus SC scanner. Run initial scan; remediate all CAT1 STIGs before go-live.", "team": "HBSS Admins + ISSO", "nist": "SI-3, SI-4, RA-5", "cmd": "nessuscli scan --policy DISA-STIG"}}),
                    _node("ob-syslog", "Ph5: Syslog\nSIEM",              "server",      1020, 350, {"config": {"phase": "Phase 5 — Audit Logging", "action": "Configure rsyslog/syslog-ng to forward to DISA SIEM (syslog-TLS port 6514). Verify log receipt. Set retention = 1 year.", "team": "ISSO + DISA SIEM Team", "nist": "AU-2, AU-9, AU-11"}}),
                ],
                "edges": [
                    _edge("ob-scif", "ob-t1",     "SCIF LAN",          ""),
                    _edge("ob-t1",   "ob-gw",     "Encrypted",         "Type 1"),
                    _edge("ob-gw",   "ob-bb",     "JWICS",             "OSPF"),
                    _edge("ob-bb",   "ob-app",    "Application path",  "HTTPS/443"),
                    # Phase wires
                    _edge("ob-ato",  "ob-app",    "ATO grants access", ""),
                    _edge("ob-dns",  "ob-app",    "DNS name created",  ""),
                    _edge("ob-fw",   "ob-gw",     "ACL rule added",    ""),
                    _edge("ob-pki",  "ob-app",    "Cert installed",    ""),
                    _edge("ob-hbss", "ob-app",    "HBSS agent live",   ""),
                    _edge("ob-app",  "ob-syslog", "Audit logs",        "syslog-TLS/6514"),
                ],
                "_annotationLegend": [
                    {"legend_id": "ph1", "label": "Phase 1: ATO / ISSO Registration",   "color": "#e74c3c", "nodes": ["ob-ato"]},
                    {"legend_id": "ph2", "label": "Phase 2: DNS Record Creation",        "color": "#3498db", "nodes": ["ob-dns"]},
                    {"legend_id": "ph3", "label": "Phase 3: Firewall ACL",               "color": "#e67e22", "nodes": ["ob-fw"]},
                    {"legend_id": "ph4", "label": "Phase 4: PKI Certificate",            "color": "#9b59b6", "nodes": ["ob-pki"]},
                    {"legend_id": "ph5", "label": "Phase 5: Smoke Test + Validation",    "color": "#27ae60", "nodes": ["ob-app","ob-hbss","ob-syslog"]},
                ],
            }
        ),
    },
    # S5 — C2S + C2E Full Architecture (Dual-Cloud Secret)
    {
        "id": "tpl-c2s-c2e-full-architecture",
        "name": "C2S + C2E Full Architecture (Dual-Cloud SECRET)",
        "category": "DoD Secret | Multi-Cloud",
        "description": (
            "Side-by-side architecture showing C2S (AWS Secret Region) and C2E (Azure Government Secret) "
            "both hanging off the same DISA Secret BCAP/CAP, fed by JWICS backbone. "
            "Shows cross-cloud peering path via DISA backbone (not Internet), centralized SIEM "
            "and compliance logging, and the full security stack for each CSP. "
            "Use for multi-cloud ATO planning, capacity decisions, and explaining classified cloud "
            "options to mission owners. IL6/SECRET."
        ),
        "tags": json.dumps(["c2s", "c2e", "dual-cloud", "secret", "il6", "jwics", "disa-cap", "multi-csp", "aws", "azure", "dod"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # JWICS / DISA center
                    _node("dc-jwics",   "JWICS Backbone",               "cloud",      180, 350, {"config": {"classification": "SECRET", "managed_by": "DIA"}}),
                    _node("dc-cap",     "DISA Secret BCAP/CAP",         "firewall",   400, 350, {"config": {"classification": "SECRET", "vdss": "yes", "vdms": "yes", "tccm": "yes", "notes": "Applies SCCA inspection chain at SECRET level to both C2S and C2E traffic."}}),
                    _node("dc-siem",    "DISA SIEM\n(Splunk/ArcSight)", "siem",       400, 130, {"config": {"classification": "SECRET", "feeds": "CloudTrail (C2S) + Azure Monitor (C2E) + JWICS syslog"}}),
                    _node("dc-acas",    "DISA ACAS\n(Nessus SC)",       "server",     400, 570, {"config": {"classification": "SECRET", "purpose": "Cross-cloud vulnerability scanning"}}),
                    # C2S branch (AWS)
                    _node("dc-c2s-dx",  "C2S ClassifiedConnect",        "aws-dx",     640, 180, {"config": {"classification": "SECRET", "bandwidth": "10G", "bfd": True}}),
                    _node("dc-c2s-tgw", "C2S Transit Gateway",          "aws-tgw",    840, 180, {"config": {"classification": "SECRET", "region": "us-gov-secret-1"}}),
                    _node("dc-c2s-vm",  "C2S Mission VPC",              "aws-vpc",   1060, 100, {"config": {"classification": "SECRET", "cidr": "10.200.0.0/16"}}),
                    _node("dc-c2s-mg",  "C2S Mgmt VPC",                 "aws-vpc",   1060, 260, {"config": {"classification": "SECRET", "cidr": "10.201.0.0/16", "purpose": "HBSS ePO, ACAS, patch"}}),
                    _node("dc-c2s-ct",  "C2S CloudTrail\n+ GuardDuty",  "server",     840, 320, {"config": {"classification": "SECRET", "exports_to": "DISA SIEM via ClassifiedConnect"}}),
                    # C2E branch (Azure)
                    _node("dc-c2e-er",  "C2E ExpressRoute",             "server",     640, 520, {"config": {"classification": "SECRET", "bandwidth": "10G", "bgp_md5": True}}),
                    _node("dc-c2e-ergw","C2E ER Gateway",               "server",     840, 520, {"config": {"classification": "SECRET", "sku": "ErGw3AZ"}}),
                    _node("dc-c2e-hub", "C2E Hub VNet\n(Firewall Premium)","server",1060, 430, {"config": {"classification": "SECRET", "cidr": "10.210.0.0/16", "azure_fw": "Premium IDPS"}}),
                    _node("dc-c2e-spk", "C2E Spoke VNet\n(Workload)",   "server",    1060, 620, {"config": {"classification": "SECRET", "cidr": "10.211.0.0/24"}}),
                    _node("dc-c2e-def", "C2E Defender\n+ Azure Monitor","server",     840, 680, {"config": {"classification": "SECRET", "exports_to": "DISA SIEM via ExpressRoute"}}),
                ],
                "edges": [
                    # JWICS to DISA CAP
                    _edge("dc-jwics",  "dc-cap",     "JWICS Circuit",            "BGP"),
                    # DISA CAP to C2S
                    _edge("dc-cap",    "dc-c2s-dx",  "ClassifiedConnect 10G",   "BGP eBGP MD5"),
                    _edge("dc-c2s-dx", "dc-c2s-tgw", "TGW Attachment",          "BGP"),
                    _edge("dc-c2s-tgw","dc-c2s-vm",  "Mission VPC",             ""),
                    _edge("dc-c2s-tgw","dc-c2s-mg",  "Mgmt VPC",                ""),
                    _edge("dc-c2s-tgw","dc-c2s-ct",  "CloudTrail Events",       ""),
                    # DISA CAP to C2E
                    _edge("dc-cap",    "dc-c2e-er",  "ExpressRoute 10G",        "BGP eBGP MD5"),
                    _edge("dc-c2e-er", "dc-c2e-ergw","ER Gateway",              "BGP"),
                    _edge("dc-c2e-ergw","dc-c2e-hub","Hub VNet",                ""),
                    _edge("dc-c2e-hub","dc-c2e-spk", "VNet Peering",            ""),
                    _edge("dc-c2e-hub","dc-c2e-def", "Azure Monitor",           ""),
                    # Logging to DISA SIEM
                    _edge("dc-c2s-ct", "dc-siem",    "CloudTrail/GD Findings",  "TLS"),
                    _edge("dc-c2e-def","dc-siem",    "Defender/Monitor Alerts", "TLS"),
                    # ACAS scanning
                    _edge("dc-acas",   "dc-c2s-mg",  "Nessus scan",             ""),
                    _edge("dc-acas",   "dc-c2e-spk", "Nessus scan",             ""),
                ],
                "_annotationLegend": [
                    {"legend_id": "dc-shared", "label": "DISA Shared (JWICS + CAP + Logging)", "color": "#2c3e50", "nodes": ["dc-jwics","dc-cap","dc-siem","dc-acas"]},
                    {"legend_id": "dc-c2s",    "label": "C2S (AWS Secret Region)",              "color": "#e67e22", "nodes": ["dc-c2s-dx","dc-c2s-tgw","dc-c2s-vm","dc-c2s-mg","dc-c2s-ct"]},
                    {"legend_id": "dc-c2e",    "label": "C2E (Azure Government Secret)",        "color": "#2980b9", "nodes": ["dc-c2e-er","dc-c2e-ergw","dc-c2e-hub","dc-c2e-spk","dc-c2e-def"]},
                ],
            }
        ),
    },
]
