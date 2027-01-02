"""Network canvas topology template seeds, part 4 of 6.

Imported by ``init_db``, which is the entry point; do not import this directly.
"""

import json

from icdev.tools.network.db.init_db_seed_helpers import _edge, _node

TEMPLATES_PART_4 = [
    # 52 ─ Post-Quantum Cryptography Transition
    {
        "id": "tpl-pqc-transition",
        "name": "Post-Quantum Cryptography Transition",
        "category": "Quantum",
        "description": "Hybrid classical + post-quantum cryptography transition architecture with PQC key exchange, algorithm agility, and migration phases.",
        "tags": json.dumps(["pqc", "post-quantum", "ml-kem", "ml-dsa", "hybrid-tls", "cryptography", "quantum"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("pqc-gw", "PQC Gateway", "firewall", 400, 40),
                    _node("classical", "Classical Crypto (Legacy)", "server", 200, 180),
                    _node("hybrid-tls", "Hybrid TLS Terminator", "firewall", 400, 180),
                    _node("ml-kem", "ML-KEM Key Exchange", "server", 600, 180),
                    _node("ml-dsa", "ML-DSA Signer", "server", 600, 320),
                    _node("ca", "Certificate Authority", "server", 200, 320),
                    _node("kms", "Key Management Server", "database", 400, 320),
                ],
                "edges": [
                    _edge("pqc-gw", "hybrid-tls", "Inbound TLS", "Hybrid-TLS"),
                    _edge("hybrid-tls", "classical", "Classical Fallback", "RSA/ECDH"),
                    _edge("hybrid-tls", "ml-kem", "PQC Key Exchange", "ML-KEM-768"),
                    _edge("ml-kem", "kms", "Key Storage", "TLS"),
                    _edge("ml-dsa", "ca", "PQC Cert Signing", "ML-DSA-65"),
                    _edge("ca", "kms", "Key Material", "TLS"),
                    _edge("ca", "hybrid-tls", "Cert Issuance", ""),
                    _edge("classical", "kms", "Legacy Keys", "TLS"),
                ],
            }
        ),
    },
    # 53 ─ Distributed Cloud Architecture
    {
        "id": "tpl-distributed-cloud",
        "name": "Distributed Cloud Architecture",
        "category": "Hybrid",
        "description": "Multi-site distributed cloud with edge locations, central control plane, and consistent networking across Anthos/Arc/Outposts.",
        "tags": json.dumps(
            ["distributed-cloud", "hybrid", "edge", "anthos", "arc", "outposts", "sd-wan", "multi-site"]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("ctrl", "Central Control Plane", "cloud", 400, 40),
                    _node("edge1", "Edge Location 1", "server", 150, 200),
                    _node("edge2", "Edge Location 2", "server", 650, 200),
                    _node("hub", "Cloud Hub", "cloud", 400, 200),
                    _node("tgw", "Transit Gateway", "router", 400, 340),
                    _node("sdwan", "SD-WAN Controller", "router", 150, 340),
                    _node("glb", "Global LB", "router", 650, 340),
                    _node("mon", "Monitoring", "siem", 400, 460),
                ],
                "edges": [
                    _edge("ctrl", "hub", "Control Plane", "TLS"),
                    _edge("ctrl", "edge1", "Policy Push", "TLS"),
                    _edge("ctrl", "edge2", "Policy Push", "TLS"),
                    _edge("hub", "tgw", "Cloud Routing", ""),
                    _edge("tgw", "edge1", "Site Link", "IPSec"),
                    _edge("tgw", "edge2", "Site Link", "IPSec"),
                    _edge("sdwan", "edge1", "WAN Overlay", ""),
                    _edge("sdwan", "edge2", "WAN Overlay", ""),
                    _edge("glb", "edge1", "Traffic Steering", ""),
                    _edge("glb", "edge2", "Traffic Steering", ""),
                    _edge("mon", "ctrl", "Health Check", "TLS"),
                    _edge("mon", "hub", "Metrics", "TLS"),
                ],
            }
        ),
    },
    # 54 ─ IoT Gateway Security Architecture
    {
        "id": "tpl-iot-gateway",
        "name": "IoT Gateway Security Architecture",
        "category": "IoT",
        "description": "IoT device gateway with protocol translation, edge compute, device identity management, and firmware OTA security.",
        "tags": json.dumps(["iot", "mqtt", "coap", "edge-compute", "ota", "device-identity", "gateway"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("iot1", "IoT Device 1", "server", 100, 40),
                    _node("iot2", "IoT Device 2", "server", 300, 40),
                    _node("iot3", "IoT Device 3", "server", 500, 40),
                    _node("proto-gw", "Protocol Gateway (MQTT/CoAP)", "router", 300, 180),
                    _node("edge", "Edge Compute", "server", 300, 320),
                    _node("cloud", "Cloud Backend", "cloud", 300, 460),
                    _node("dev-id", "Device Identity Service", "server", 600, 180),
                    _node("ota", "Firmware OTA Server", "server", 600, 320),
                    _node("fw", "Firewall", "firewall", 100, 320),
                    _node("siem", "SIEM", "siem", 100, 460),
                ],
                "edges": [
                    _edge("iot1", "proto-gw", "Telemetry", "MQTT"),
                    _edge("iot2", "proto-gw", "Telemetry", "MQTT"),
                    _edge("iot3", "proto-gw", "Telemetry", "CoAP"),
                    _edge("proto-gw", "edge", "Translated", "TLS"),
                    _edge("edge", "cloud", "Aggregated Data", "TLS"),
                    _edge("dev-id", "proto-gw", "Auth Token", "TLS"),
                    _edge("dev-id", "iot1", "Identity", ""),
                    _edge("dev-id", "iot2", "Identity", ""),
                    _edge("dev-id", "iot3", "Identity", ""),
                    _edge("ota", "proto-gw", "FW Update", "TLS"),
                    _edge("fw", "edge", "Inspection", ""),
                    _edge("fw", "siem", "Security Logs", "TLS"),
                    _edge("edge", "siem", "Edge Logs", "TLS"),
                ],
            }
        ),
    },
    # ── VDI / Virtual Desktop Infrastructure Templates ──────────────────────
    # 13 ─ Azure Virtual Desktop (AVD) Hub-Spoke
    {
        "id": "tpl-avd-hub-spoke",
        "name": "Azure Virtual Desktop (AVD) Hub-Spoke",
        "category": "VDI / DaaS",
        "description": "CUI // SP-CTI — AVD host pool with connection broker, FSLogix on Azure Files, Azure Firewall hub, "
        "and ExpressRoute connectivity. Session hosts on dedicated subnet per NIST SC-7.",
        "tags": json.dumps(["vdi", "avd", "azure", "fslogix", "hub-spoke", "expressroute", "cui"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("er", "ExpressRoute Circuit", "az-er", 100, 200),
                    _node("hub-vnet", "Hub VNet", "az-vnet", 300, 200),
                    _node("az-fw", "Azure Firewall", "az-fw", 300, 80),
                    _node("bastion", "Azure Bastion", "az-bastion", 500, 80),
                    _node("spoke-vnet", "AVD Spoke VNet", "az-vnet", 550, 200),
                    _node("avd-sub", "Session Host Subnet", "az-subnet", 550, 320),
                    _node("sh1", "Session Host Pool", "avd-hostpool", 700, 320),
                    _node("broker", "AVD Connection Broker", "vdi-connection-broker", 700, 200),
                    _node("ws", "AVD Workspace", "avd-workspace", 900, 200),
                    _node("fslogix", "FSLogix Profile (Azure Files)", "vdi-profile-server", 700, 440),
                    _node("gw", "AVD Gateway (RD Web)", "vdi-gateway", 900, 80),
                    _node("nsg", "NSG (Session Hosts)", "az-nsg", 400, 320),
                    _node("img", "Compute Gallery (Images)", "vdi-image-store", 550, 440),
                ],
                "edges": [
                    _edge("er", "hub-vnet", "Private Peering", "ExpressRoute"),
                    _edge("hub-vnet", "az-fw", "Default Route", ""),
                    _edge("hub-vnet", "spoke-vnet", "VNet Peering", ""),
                    _edge("spoke-vnet", "avd-sub", "Subnet", ""),
                    _edge("avd-sub", "sh1", "10G", ""),
                    _edge("nsg", "avd-sub", "ACL", ""),
                    _edge("sh1", "broker", "RDP Shortpath", "TLS"),
                    _edge("broker", "ws", "App Group", "TLS"),
                    _edge("sh1", "fslogix", "SMB 3.1.1", "TLS"),
                    _edge("gw", "broker", "HTTPS", "TLS"),
                    _edge("gw", "sh1", "RDP (reverse connect)", "TLS"),
                    _edge("bastion", "sh1", "Admin SSH/RDP", "TLS"),
                    _edge("img", "sh1", "Image Deploy", ""),
                    _edge("az-fw", "spoke-vnet", "Filtered Egress", ""),
                ],
            }
        ),
    },
    # 14 ─ Citrix DaaS Multi-Cloud
    {
        "id": "tpl-citrix-daas-multicloud",
        "name": "Citrix DaaS Multi-Cloud",
        "category": "VDI / DaaS",
        "description": "CUI // SP-CTI — Citrix Cloud delivery controller with Citrix Gateway, session hosts across AWS and Azure, "
        "NetScaler ADC load balancing, and StoreFront for app enumeration.",
        "tags": json.dumps(["vdi", "citrix", "daas", "multi-cloud", "netscaler", "aws", "azure", "cui"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("ctx-cloud", "Citrix Cloud Controller", "citrix-cloud", 500, 60),
                    _node("ctx-gw", "Citrix Gateway", "vdi-gateway", 500, 180),
                    _node("netscaler", "NetScaler ADC", "load-balancer", 300, 180),
                    _node("az-vnet", "Azure VNet (VDA Pool)", "az-vnet", 200, 320),
                    _node("az-sh", "Azure Session Hosts", "vdi-session-host", 200, 440),
                    _node("aws-vpc", "AWS VPC (VDA Pool)", "aws-vpc", 800, 320),
                    _node("aws-sh", "AWS Session Hosts", "vdi-session-host", 800, 440),
                    _node("profile", "Citrix UPM Store", "vdi-profile-server", 500, 440),
                    _node("broker", "Citrix Broker (HA)", "vdi-connection-broker", 650, 60),
                    _node("storefront", "StoreFront", "server", 300, 60),
                    _node("fw-az", "Azure Firewall", "az-fw", 200, 200),
                    _node("fw-aws", "AWS Network FW", "aws-nfw", 800, 200),
                    _node("lic", "Citrix License Server", "vdi-license-server", 650, 180),
                ],
                "edges": [
                    _edge("ctx-cloud", "ctx-gw", "Cloud Connector", "TLS"),
                    _edge("ctx-cloud", "broker", "Brokering", "TLS"),
                    _edge("ctx-gw", "netscaler", "GSLB", "TLS"),
                    _edge("netscaler", "az-sh", "ICA Proxy", "ICA-TLS"),
                    _edge("netscaler", "aws-sh", "ICA Proxy", "ICA-TLS"),
                    _edge("az-vnet", "az-sh", "Subnet", ""),
                    _edge("aws-vpc", "aws-sh", "Subnet", ""),
                    _edge("fw-az", "az-vnet", "Filtered", ""),
                    _edge("fw-aws", "aws-vpc", "Filtered", ""),
                    _edge("az-sh", "profile", "UPM Sync", "TLS"),
                    _edge("aws-sh", "profile", "UPM Sync", "TLS"),
                    _edge("storefront", "ctx-cloud", "App Enum", "TLS"),
                    _edge("lic", "az-sh", "License", ""),
                    _edge("lic", "aws-sh", "License", ""),
                ],
            }
        ),
    },
    # 15 ─ Amazon WorkSpaces Managed DaaS
    {
        "id": "tpl-aws-workspaces",
        "name": "Amazon WorkSpaces Managed DaaS",
        "category": "VDI / DaaS",
        "description": "CUI // SP-CTI — Amazon WorkSpaces in a dedicated VPC with AWS Directory Service, "
        "Direct Connect on-prem link, CloudWatch monitoring, and S3 for user backup.",
        "tags": json.dumps(["vdi", "aws", "workspaces", "daas", "directory-service", "direct-connect", "cui"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("dx", "Direct Connect", "aws-dx", 100, 200),
                    _node("vpc", "WorkSpaces VPC", "aws-vpc", 350, 200),
                    _node("sub-ws", "WorkSpaces Subnet (Private)", "aws-subnet", 350, 320),
                    _node("ws", "WorkSpaces Fleet", "aws-workspaces", 500, 320),
                    _node("ad", "AWS Directory Service (MAD)", "server", 500, 440),
                    _node("nfw", "AWS Network Firewall", "aws-nfw", 200, 200),
                    _node("r53", "Route 53 (Private Zone)", "aws-r53", 700, 200),
                    _node("cw", "CloudWatch", "server", 700, 320),
                    _node("s3", "S3 User Backup", "server", 700, 440),
                    _node("wac", "WorkSpaces Web Client", "vdi-web-client", 500, 80),
                    _node("onprem-ad", "On-Prem AD (Trust)", "server", 100, 320),
                    _node("waf", "AWS WAF", "aws-waf", 350, 80),
                ],
                "edges": [
                    _edge("dx", "vpc", "Private VIF", "IPSec"),
                    _edge("vpc", "sub-ws", "Subnet", ""),
                    _edge("sub-ws", "ws", "ENI", ""),
                    _edge("ws", "ad", "LDAPS Auth", "TLS"),
                    _edge("nfw", "vpc", "Inspection", ""),
                    _edge("ws", "cw", "Metrics/Logs", "TLS"),
                    _edge("ws", "s3", "User Backup", "TLS"),
                    _edge("wac", "ws", "WSP Streaming", "TLS"),
                    _edge("waf", "wac", "WAF Filter", ""),
                    _edge("r53", "vpc", "DNS", ""),
                    _edge("dx", "onprem-ad", "On-Prem Link", "IPSec"),
                    _edge("onprem-ad", "ad", "AD Trust", "TLS"),
                ],
            }
        ),
    },
    # 16 ─ VMware Horizon Cloud on Azure
    {
        "id": "tpl-horizon-cloud-azure",
        "name": "VMware Horizon Cloud on Azure",
        "category": "VDI / DaaS",
        "description": "CUI // SP-CTI — VMware Horizon Cloud pods on Azure VNet with Unified Access Gateway (UAG), "
        "vGPU hosts for graphics workloads, App Volumes, and DEM profile management.",
        "tags": json.dumps(["vdi", "vmware", "horizon", "azure", "uag", "vgpu", "cui"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("hcs", "Horizon Cloud Service", "horizon-cloud", 500, 60),
                    _node("uag", "Unified Access Gateway", "vdi-gateway", 500, 180),
                    _node("az-vnet", "Azure VNet (Horizon)", "az-vnet", 300, 280),
                    _node("mgmt-sub", "Management Subnet", "az-subnet", 200, 380),
                    _node("desktop-sub", "Desktop Subnet", "az-subnet", 500, 380),
                    _node("sh-pool", "Session Host Pool", "vdi-session-host", 500, 500),
                    _node("gpu-host", "vGPU Hosts (NV-series)", "vdi-gpu-host", 700, 500),
                    _node("cs", "Horizon Connection Server", "vdi-connection-broker", 200, 500),
                    _node("dem", "DEM Profile Mgmt", "vdi-profile-server", 350, 620),
                    _node("appvol", "App Volumes", "vdi-image-store", 650, 620),
                    _node("az-fw", "Azure Firewall", "az-fw", 100, 280),
                    _node("nsg", "NSG (Desktop Subnet)", "az-nsg", 700, 380),
                ],
                "edges": [
                    _edge("hcs", "uag", "Horizon Protocol", "TLS"),
                    _edge("uag", "az-vnet", "VNet Link", ""),
                    _edge("az-vnet", "mgmt-sub", "Subnet", ""),
                    _edge("az-vnet", "desktop-sub", "Subnet", ""),
                    _edge("desktop-sub", "sh-pool", "ENI", ""),
                    _edge("desktop-sub", "gpu-host", "ENI", ""),
                    _edge("nsg", "desktop-sub", "ACL", ""),
                    _edge("mgmt-sub", "cs", "Mgmt Traffic", "TLS"),
                    _edge("cs", "sh-pool", "Brokering", "TLS"),
                    _edge("cs", "gpu-host", "Brokering", "TLS"),
                    _edge("sh-pool", "dem", "Profile Sync", "TLS"),
                    _edge("gpu-host", "dem", "Profile Sync", "TLS"),
                    _edge("appvol", "sh-pool", "App Attach", ""),
                    _edge("appvol", "gpu-host", "App Attach", ""),
                    _edge("az-fw", "az-vnet", "Filtered Egress", ""),
                ],
            }
        ),
    },
    # 17 ─ Thin Client Campus (IGEL/Wyse)
    {
        "id": "tpl-thin-client-campus",
        "name": "Thin Client Campus (IGEL/Wyse)",
        "category": "VDI / DaaS",
        "description": "CUI // SP-CTI — Campus deployment with thin clients on 802.1X VLAN, RD Gateway for external access, "
        "RDSH session hosts, FSLogix profile server, and golden image store. Compliant with NIST SC-7, IA-3.",
        "tags": json.dumps(["vdi", "thin-client", "campus", "igel", "wyse", "802.1x", "rdsh", "cui"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node("tc1", "IGEL Thin Client (Bldg A)", "thin-client", 100, 60),
                    _node("tc2", "Wyse Thin Client (Bldg B)", "thin-client", 300, 60),
                    _node("tc3", "Thin Client (Bldg C)", "thin-client", 500, 60),
                    _node("acc-sw", "Access Switch (802.1X)", "switch-l2", 300, 180),
                    _node("dist-sw", "Distribution Switch", "switch-l3", 300, 300),
                    _node("fw", "Perimeter Firewall", "firewall", 100, 300),
                    _node("rdgw", "RD Gateway", "vdi-gateway", 100, 180),
                    _node("broker", "RDS Connection Broker", "vdi-connection-broker", 500, 300),
                    _node("sh1", "RDSH Session Host 1", "vdi-session-host", 500, 420),
                    _node("sh2", "RDSH Session Host 2", "vdi-session-host", 700, 420),
                    _node("profile", "FSLogix Profile Server", "vdi-profile-server", 700, 300),
                    _node("img", "Golden Image Store", "vdi-image-store", 700, 180),
                    _node("lic", "RDS License Server", "vdi-license-server", 500, 180),
                    _node("internet", "Internet", "cloud", 100, 420),
                ],
                "edges": [
                    _edge("tc1", "acc-sw", "802.1X VLAN", ""),
                    _edge("tc2", "acc-sw", "802.1X VLAN", ""),
                    _edge("tc3", "acc-sw", "802.1X VLAN", ""),
                    _edge("acc-sw", "dist-sw", "Trunk", ""),
                    _edge("dist-sw", "broker", "RDP", "TLS"),
                    _edge("broker", "sh1", "Session Assign", "TLS"),
                    _edge("broker", "sh2", "Session Assign", "TLS"),
                    _edge("sh1", "profile", "SMB 3.1.1", "TLS"),
                    _edge("sh2", "profile", "SMB 3.1.1", "TLS"),
                    _edge("img", "sh1", "Image Deploy", ""),
                    _edge("img", "sh2", "Image Deploy", ""),
                    _edge("lic", "broker", "CAL", ""),
                    _edge("fw", "internet", "WAN", "IPSec"),
                    _edge("rdgw", "fw", "HTTPS 443", "TLS"),
                    _edge("rdgw", "broker", "RDP Gateway", "TLS"),
                    _edge("dist-sw", "fw", "Default Route", ""),
                ],
            }
        ),
    },
    # 18 ─ SCCA Network Architecture (AWS GovCloud) — DoD Multi-Account Reference
    {
        "id": "tpl-scca-aws-govcloud",
        "name": "SCCA Network Architecture (AWS GovCloud)",
        "category": "SCCA / Landing Zone",
        "description": "DoD SCCA multi-account network topology — Inspection VPC with "
        "Network Firewall and IDS/IPS in dual AZs, Transit Gateway hub "
        "connecting workload VPCs (Dev/Test/Prod), Shared Services VPC "
        "(Active Directory, container registry), External Access VPC "
        "(public/private subnets, IGW), Direct Connect and VPN "
        "connectivity to on-premises. IL4/IL5 compliant.",
        "tags": json.dumps(
            ["scca", "dod", "bcap", "govcloud", "transit-gateway", "il4", "il5", "multi-account", "inspection", "nfw"]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # ── Network Account — Inspection VPC ──
                    _node("insp-vpc", "Inspection VPC", "aws-vpc", 100, 50),
                    _node("fw-sub-a", "Firewall Subnet AZ-A", "aws-subnet", 100, 150),
                    _node("fw-sub-b", "Firewall Subnet AZ-B", "aws-subnet", 300, 150),
                    _node("nfw", "Network Firewall", "aws-nfw", 200, 250),
                    _node("ids-a", "IDS/IPS (AZ-A)", "firewall", 100, 350),
                    _node("ids-b", "IDS/IPS (AZ-B)", "firewall", 300, 350),
                    _node("insp-priv-a", "Private Subnet AZ-A", "aws-subnet", 100, 450),
                    _node("insp-priv-b", "Private Subnet AZ-B", "aws-subnet", 300, 450),
                    _node("insp-tgw-a", "TGW Subnet AZ-A", "aws-subnet", 100, 540),
                    _node("insp-tgw-b", "TGW Subnet AZ-B", "aws-subnet", 300, 540),
                    # ── Transit Gateway Hub ──
                    _node("tgw", "AWS Transit Gateway", "aws-tgw", 500, 350),
                    # ── External Connectivity ──
                    _node("dx", "Direct Connect Gateway", "aws-dx", 500, 100),
                    _node("vpn-gw", "Virtual Private Gateway", "aws-vpn", 700, 100),
                    _node("onprem-rtr", "On-Premises Router", "router", 700, 220),
                    # ── Production Workload VPC ──
                    _node("prod-vpc", "Production Application VPC", "aws-vpc", 700, 350),
                    _node("app-sub-a", "App Subnet AZ-A", "aws-subnet", 700, 450),
                    _node("app-sub-b", "App Subnet AZ-B", "aws-subnet", 900, 450),
                    _node("data-sub-a", "Data Subnet AZ-A", "aws-subnet", 700, 540),
                    _node("data-sub-b", "Data Subnet AZ-B", "aws-subnet", 900, 540),
                    _node("wl-tgw-a", "TGW Subnet AZ-A", "aws-subnet", 700, 630),
                    _node("wl-tgw-b", "TGW Subnet AZ-B", "aws-subnet", 900, 630),
                    # ── Shared Services Account ──
                    _node("ext-vpc", "External Access VPC", "aws-vpc", 100, 700),
                    _node("ext-pub-a", "Public Subnet AZ-A", "aws-subnet", 100, 790),
                    _node("ext-priv-a", "Private Subnet AZ-A", "aws-subnet", 300, 790),
                    _node("ext-igw", "Internet Gateway", "aws-gw-ep", 200, 880),
                    _node("ext-tgw-a", "TGW Subnet AZ-A", "aws-subnet", 100, 880),
                    _node("shared-vpc", "Shared Services VPC", "aws-vpc", 500, 700),
                    _node("shared-priv-a", "Private Subnet AZ-A", "aws-subnet", 500, 790),
                    _node("shared-priv-b", "Private Subnet AZ-B", "aws-subnet", 700, 790),
                    _node("shared-ad", "Active Directory", "server", 500, 880),
                    _node("shared-ecr", "Container Registry", "server", 700, 880),
                    _node("shared-tgw-a", "TGW Subnet AZ-A", "aws-subnet", 500, 960),
                    _node("shared-tgw-b", "TGW Subnet AZ-B", "aws-subnet", 700, 960),
                    # ── Route 53 ──
                    _node("r53", "Route 53 (Private)", "aws-r53", 900, 350),
                ],
                "edges": [
                    # Inspection VPC internal flow
                    _edge("fw-sub-a", "insp-vpc", "Firewall AZ-A", ""),
                    _edge("fw-sub-b", "insp-vpc", "Firewall AZ-B", ""),
                    _edge("nfw", "fw-sub-a", "Stateful Inspection", ""),
                    _edge("nfw", "fw-sub-b", "Stateful Inspection", ""),
                    _edge("ids-a", "nfw", "IDS Alert Feed", ""),
                    _edge("ids-b", "nfw", "IDS Alert Feed", ""),
                    _edge("insp-priv-a", "ids-a", "Filtered Traffic", ""),
                    _edge("insp-priv-b", "ids-b", "Filtered Traffic", ""),
                    _edge("insp-tgw-a", "insp-priv-a", "TGW Attach AZ-A", ""),
                    _edge("insp-tgw-b", "insp-priv-b", "TGW Attach AZ-B", ""),
                    # Inspection TGW subnets → Transit Gateway
                    _edge("insp-tgw-a", "tgw", "Inspection Route", ""),
                    _edge("insp-tgw-b", "tgw", "Inspection Route", ""),
                    # External connectivity
                    _edge("dx", "tgw", "DISN Circuit", "BGP"),
                    _edge("vpn-gw", "tgw", "VPN Tunnel", "IKEv2"),
                    _edge("onprem-rtr", "dx", "Dedicated 10G", ""),
                    _edge("onprem-rtr", "vpn-gw", "Backup VPN", "IKEv2"),
                    # TGW → Workload VPC
                    _edge("tgw", "wl-tgw-a", "Workload Route", ""),
                    _edge("tgw", "wl-tgw-b", "Workload Route", ""),
                    _edge("wl-tgw-a", "prod-vpc", "TGW Attach", ""),
                    _edge("wl-tgw-b", "prod-vpc", "TGW Attach", ""),
                    # Workload VPC subnets
                    _edge("app-sub-a", "prod-vpc", "App Tier AZ-A", ""),
                    _edge("app-sub-b", "prod-vpc", "App Tier AZ-B", ""),
                    _edge("data-sub-a", "prod-vpc", "Data Tier AZ-A", ""),
                    _edge("data-sub-b", "prod-vpc", "Data Tier AZ-B", ""),
                    # TGW → Shared Services
                    _edge("tgw", "shared-tgw-a", "Shared Svc Route", ""),
                    _edge("tgw", "shared-tgw-b", "Shared Svc Route", ""),
                    _edge("shared-tgw-a", "shared-vpc", "TGW Attach", ""),
                    _edge("shared-tgw-b", "shared-vpc", "TGW Attach", ""),
                    _edge("shared-priv-a", "shared-vpc", "Private AZ-A", ""),
                    _edge("shared-priv-b", "shared-vpc", "Private AZ-B", ""),
                    _edge("shared-ad", "shared-priv-a", "Domain Services", "LDAPS"),
                    _edge("shared-ecr", "shared-priv-b", "Registry Pull", "TLS"),
                    # TGW → External Access
                    _edge("tgw", "ext-tgw-a", "External Route", ""),
                    _edge("ext-tgw-a", "ext-vpc", "TGW Attach", ""),
                    _edge("ext-pub-a", "ext-vpc", "Public AZ-A", ""),
                    _edge("ext-priv-a", "ext-vpc", "Private AZ-A", ""),
                    _edge("ext-igw", "ext-pub-a", "Internet Egress", ""),
                    # DNS
                    _edge("r53", "shared-vpc", "DNS Resolution", ""),
                    _edge("r53", "prod-vpc", "DNS Resolution", ""),
                ],
            }
        ),
    },
    # 19 ─ Azure SCCA Hub-Spoke
    {
        "id": "tpl-scca-azure-hub-spoke",
        "name": "Azure SCCA Hub-Spoke",
        "category": "SCCA / Landing Zone",
        "description": "Azure Government network for SCCA compliance with Azure Firewall hub VNet, "
        "ExpressRoute and VPN connectivity, Bastion jump host, shared services VNet, "
        "and workload spoke VNets peered through the hub.",
        "tags": json.dumps(["scca", "azure-gov", "hub-spoke", "firewall", "expressroute"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Hub VNet
                    _node("hub-vnet", "Hub VNet", "az-vnet", 400, 100),
                    _node("az-fw", "Azure Firewall", "az-fw", 400, 220),
                    _node("bastion", "Bastion", "az-bastion", 600, 100),
                    # Connectivity
                    _node("er", "ExpressRoute", "az-er", 100, 100),
                    _node("vpn-gw", "VPN Gateway", "az-vpn-gw", 100, 220),
                    # Shared
                    _node("shared-vnet", "Shared Services VNet", "az-vnet", 400, 380),
                    _node("priv-dns", "Private DNS", "az-dns", 600, 380),
                    # Spokes
                    _node("spoke1", "Workload Spoke 1", "az-vnet", 200, 380),
                    _node("spoke2", "Workload Spoke 2", "az-vnet", 200, 480),
                    # Security
                    _node("hub-nsg", "Hub NSG", "az-nsg", 600, 220),
                    # Additional spoke
                    _node("spoke3", "Mgmt Spoke", "az-vnet", 600, 480),
                    _node("log-analytics", "Log Analytics", "server", 400, 480),
                ],
                "edges": [
                    _edge("er", "hub-vnet", "ExpressRoute Peering", "BGP"),
                    _edge("vpn-gw", "hub-vnet", "VPN Tunnel", "IKEv2"),
                    _edge("az-fw", "spoke1", "Spoke Peering", ""),
                    _edge("az-fw", "spoke2", "Spoke Peering", ""),
                    _edge("az-fw", "shared-vnet", "Shared Peering", ""),
                    _edge("az-fw", "spoke3", "Mgmt Peering", ""),
                    _edge("bastion", "hub-vnet", "Secure RDP/SSH", "TLS"),
                    _edge("hub-nsg", "hub-vnet", "NSG Rules", ""),
                    _edge("priv-dns", "shared-vnet", "DNS", ""),
                    _edge("log-analytics", "az-fw", "Diagnostics", ""),
                ],
            }
        ),
    },
    # 20 ─ GCP Shared VPC Landing Zone Network
    {
        "id": "tpl-gcp-shared-vpc-lz",
        "name": "GCP Shared VPC Landing Zone Network",
        "category": "SCCA / Landing Zone",
        "description": "GCP network with Shared VPC host project, Cloud Router, Cloud NAT, "
        "Cloud Interconnect and HA VPN for hybrid connectivity, Cloud Armor for "
        "DDoS/WAF, and service project subnets for prod/dev workloads.",
        "tags": json.dumps(["gcp", "shared-vpc", "landing-zone", "interconnect"]),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # Host Project
                    _node("shared-vpc", "Shared VPC (Host)", "gcp-vpc", 400, 100),
                    _node("cloud-rtr", "Cloud Router", "gcp-router", 400, 220),
                    _node("cloud-nat", "Cloud NAT", "gcp-nat", 600, 220),
                    # Connectivity
                    _node("ic", "Cloud Interconnect", "gcp-ic", 100, 100),
                    _node("ha-vpn", "HA VPN", "gcp-vpn", 100, 220),
                    # Security
                    _node("armor", "Cloud Armor", "gcp-armor", 600, 100),
                    _node("priv-dns", "Cloud DNS (Private)", "gcp-dns", 400, 340),
                    # Service Projects
                    _node("prod-subnet", "Prod Subnet", "gcp-subnet", 200, 340),
                    _node("dev-subnet", "Dev Subnet", "gcp-subnet", 600, 340),
                    # Additional
                    _node("fw-rules", "VPC Firewall Rules", "firewall", 200, 220),
                    _node("lb", "Internal LB", "load-balancer", 200, 100),
                ],
                "edges": [
                    _edge("ic", "cloud-rtr", "Interconnect Attach", "BGP"),
                    _edge("ha-vpn", "cloud-rtr", "VPN Tunnel", "IKEv2"),
                    _edge("cloud-rtr", "shared-vpc", "BGP Routes", ""),
                    _edge("armor", "shared-vpc", "DDoS/WAF", ""),
                    _edge("prod-subnet", "shared-vpc", "Shared VPC Link", ""),
                    _edge("dev-subnet", "shared-vpc", "Shared VPC Link", ""),
                    _edge("cloud-nat", "shared-vpc", "NAT Gateway", ""),
                    _edge("priv-dns", "shared-vpc", "Private DNS Zone", ""),
                    _edge("fw-rules", "shared-vpc", "Firewall Policy", ""),
                    _edge("lb", "prod-subnet", "Backend Service", ""),
                ],
            }
        ),
    },
    # ── AWS Direct Connect — SOP / Runbook ────────────────────────────────────
    {
        "id": "tpl-aws-directconnect",
        "name": "AWS Direct Connect — SOP & Runbook",
        "category": "WAN / Hybrid Cloud",
        "description": (
            "End-to-end SOP and runbook for establishing AWS Direct Connect (DX) "
            "1/10/100 Gbps dedicated circuits. Covers customer-side and AWS "
            "provider-side provisioning, BGP peering (ASN 7224), BFD fast failover, "
            "and jumbo frame MTU 9001. Includes Cisco IOS-XE and Juniper JunOS "
            "router configurations. See template docs for full SOP, Mermaid diagrams, "
            "and failure runbook."
        ),
        "tags": json.dumps(
            [
                "aws",
                "direct-connect",
                "dx",
                "hybrid-cloud",
                "bgp",
                "sop",
                "runbook",
                "cisco",
                "juniper",
                "bfd",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "cust-rtr",
                        "Customer Edge Router",
                        "router",
                        100,
                        200,
                        {
                            "config": {
                                "role": "CE router — terminates DX 802.1Q sub-interface",
                                "protocols": "BGP (eBGP to AWS ASN 7224), BFD",
                                "mtu": "9216 physical / 9001 IP (jumbo frames)",
                                "redundancy": "Dual routers recommended (LAG or active/standby)",
                            }
                        },
                    ),
                    _node(
                        "cust-patch",
                        "Customer Patch Panel",
                        "odf",
                        280,
                        200,
                        {
                            "config": {
                                "role": "Customer cage patch panel in colocation facility",
                                "fiber_type": "Single-mode (1000BASE-LX / 10GBASE-LR)",
                                "notes": "Label both A and B strands per LOA-CFA",
                            }
                        },
                    ),
                    _node(
                        "mmr",
                        "Meet-Me Room",
                        "odf",
                        460,
                        200,
                        {
                            "config": {
                                "role": "Colocation meet-me room — cross-connect termination",
                                "owner": "Colocation provider (Equinix, CoreSite, QTS, etc.)",
                                "notes": "Cross-connect built by colo per LOA-CFA",
                            }
                        },
                    ),
                    _node(
                        "aws-dx-port",
                        "AWS DX Port",
                        "odf",
                        640,
                        200,
                        {
                            "config": {
                                "role": "AWS Direct Connect port on AWS cage router",
                                "speed": "1 Gbps / 10 Gbps / 100 Gbps",
                                "notes": "Port ID shown in LOA-CFA document",
                            }
                        },
                    ),
                    _node(
                        "aws-dx-rtr",
                        "AWS DX Router",
                        "router",
                        820,
                        200,
                        {
                            "config": {
                                "role": "AWS-managed DX router — BGP peer (ASN 7224)",
                                "owner": "AWS (managed — no customer access)",
                                "bgp_asn": "7224 (Amazon default) or custom private ASN",
                            }
                        },
                    ),
                    _node(
                        "vgw",
                        "Virtual Private Gateway",
                        "router",
                        820,
                        380,
                        {
                            "config": {
                                "role": "VGW attached to VPC — terminates Private VIF",
                                "alternatives": "Transit Gateway (TGW) for multi-VPC via Transit VIF",
                                "notes": "VGW propagates routes to VPC route tables automatically",
                            }
                        },
                    ),
                    _node(
                        "vpc",
                        "AWS VPC",
                        "aws-vpc",
                        820,
                        520,
                        {
                            "config": {
                                "role": "Target VPC with private subnets",
                                "cidr": "172.16.0.0/16 (example)",
                                "notes": "Enable route propagation on subnet route tables",
                            }
                        },
                    ),
                    _node(
                        "on-prem",
                        "On-Premises Network",
                        "switch-l3",
                        100,
                        380,
                        {
                            "config": {
                                "role": "Corporate LAN / data center network",
                                "cidr": "10.0.0.0/16 (example — advertised to AWS via BGP)",
                                "notes": "Summarize prefixes to avoid route table limits (100 max on VGW)",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("on-prem", "cust-rtr", "Uplink", "OSPF/IS-IS"),
                    _edge("cust-rtr", "cust-patch", "Fiber (SM)", "802.1Q"),
                    _edge("cust-patch", "mmr", "Cross-Connect", ""),
                    _edge("mmr", "aws-dx-port", "Cross-Connect", ""),
                    _edge("aws-dx-port", "aws-dx-rtr", "Internal", ""),
                    _edge("aws-dx-rtr", "vgw", "Private VIF", "eBGP"),
                    _edge("vgw", "vpc", "Route Propagation", ""),
                ],
            }
        ),
    },
    # ── Azure ExpressRoute — SOP / Runbook ────────────────────────────────────
    {
        "id": "tpl-azure-expressroute",
        "name": "Azure ExpressRoute — SOP & Runbook",
        "category": "WAN / Hybrid Cloud",
        "description": (
            "End-to-end SOP and runbook for establishing Azure ExpressRoute (ER) "
            "circuits with primary/secondary paths for 99.95% SLA. Covers customer-side "
            "and provider-side provisioning, BGP peering (Azure ASN 12076), BFD, "
            "Private and Microsoft Peering. Includes Cisco IOS-XE and Juniper JunOS "
            "router configurations. See template docs for full SOP, Mermaid diagrams, "
            "and failure runbook."
        ),
        "tags": json.dumps(
            [
                "azure",
                "expressroute",
                "hybrid-cloud",
                "bgp",
                "msee",
                "sop",
                "runbook",
                "cisco",
                "juniper",
                "bfd",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "cust-rtr-pri",
                        "Customer CE (Primary)",
                        "router",
                        100,
                        160,
                        {
                            "config": {
                                "role": "Primary CE router — BGP to MSEE primary",
                                "protocols": "BGP (eBGP to Azure ASN 12076), BFD",
                                "notes": "MUST be separate device from secondary for Azure SLA",
                            }
                        },
                    ),
                    _node(
                        "cust-rtr-sec",
                        "Customer CE (Secondary)",
                        "router",
                        100,
                        340,
                        {
                            "config": {
                                "role": "Secondary CE router — BGP to MSEE secondary",
                                "protocols": "BGP (eBGP to Azure ASN 12076), BFD",
                                "notes": "Azure requires primary + secondary for 99.95% SLA",
                            }
                        },
                    ),
                    _node(
                        "provider-pe",
                        "Provider PE / Exchange",
                        "mpls-pe",
                        340,
                        250,
                        {
                            "config": {
                                "role": "Connectivity provider PE router or cloud exchange fabric",
                                "models": "Equinix Fabric, Megaport, AT&T NetBond, Verizon, etc.",
                                "notes": "L2 or L3 connectivity depending on provider model",
                            }
                        },
                    ),
                    _node(
                        "msee-pri",
                        "MSEE Primary",
                        "router",
                        580,
                        160,
                        {
                            "config": {
                                "role": "Microsoft Enterprise Edge router — primary",
                                "owner": "Microsoft (managed — no customer access)",
                                "bgp_asn": "12076 (Microsoft)",
                                "peering_types": "Private Peering, Microsoft Peering",
                            }
                        },
                    ),
                    _node(
                        "msee-sec",
                        "MSEE Secondary",
                        "router",
                        580,
                        340,
                        {
                            "config": {
                                "role": "Microsoft Enterprise Edge router — secondary",
                                "owner": "Microsoft (managed)",
                                "bgp_asn": "12076 (Microsoft)",
                                "notes": "Active-active with primary for high availability",
                            }
                        },
                    ),
                    _node(
                        "er-gw",
                        "ExpressRoute Gateway",
                        "router",
                        780,
                        250,
                        {
                            "config": {
                                "role": "VNet Gateway (SKU: ErGw1Az / ErGw2Az / ErGw3Az)",
                                "notes": "Zone-redundant SKUs (*Az) recommended for production",
                                "fastpath": "Enable FastPath on ErGw3Az for bypass (latency reduction)",
                            }
                        },
                    ),
                    _node(
                        "vnet",
                        "Azure VNet",
                        "az-vnet",
                        940,
                        250,
                        {
                            "config": {
                                "role": "Target Virtual Network with GatewaySubnet",
                                "requirements": "GatewaySubnet (/27 minimum), no NSG on GatewaySubnet",
                                "cidr": "172.16.0.0/16 (example)",
                            }
                        },
                    ),
                    _node(
                        "on-prem",
                        "On-Premises Network",
                        "switch-l3",
                        100,
                        500,
                        {
                            "config": {
                                "role": "Corporate LAN / data center",
                                "cidr": "10.0.0.0/16 (advertised to Azure via BGP)",
                                "notes": "Use route filters to limit prefixes advertised to Azure",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("on-prem", "cust-rtr-pri", "Uplink", "OSPF/IS-IS"),
                    _edge("on-prem", "cust-rtr-sec", "Uplink", "OSPF/IS-IS"),
                    _edge("cust-rtr-pri", "provider-pe", "Primary Circuit", "802.1Q"),
                    _edge("cust-rtr-sec", "provider-pe", "Secondary Circuit", "802.1Q"),
                    _edge("provider-pe", "msee-pri", "Primary Path", "L2"),
                    _edge("provider-pe", "msee-sec", "Secondary Path", "L2"),
                    _edge("msee-pri", "er-gw", "Private Peering", "eBGP"),
                    _edge("msee-sec", "er-gw", "Private Peering", "eBGP"),
                    _edge("er-gw", "vnet", "Gateway Connection", ""),
                ],
            }
        ),
    },
    # ── GCP Cloud Interconnect — SOP / Runbook ────────────────────────────────
    {
        "id": "tpl-gcp-interconnect",
        "name": "GCP Cloud Interconnect — SOP & Runbook",
        "category": "WAN / Hybrid Cloud",
        "description": (
            "End-to-end SOP and runbook for establishing GCP Dedicated and Partner "
            "Cloud Interconnect (10/100 Gbps). Covers customer-side and Google "
            "provider-side provisioning, Cloud Router BGP (Google ASN 16550), "
            "link-local 169.254.x.x peering, VLAN attachments. Includes Cisco IOS-XE "
            "and Juniper JunOS router configurations. See template docs for full SOP, "
            "Mermaid diagrams, and failure runbook."
        ),
        "tags": json.dumps(
            [
                "gcp",
                "cloud-interconnect",
                "hybrid-cloud",
                "bgp",
                "sop",
                "runbook",
                "cisco",
                "juniper",
                "dedicated",
                "partner",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "cust-rtr",
                        "Customer Edge Router",
                        "router",
                        100,
                        200,
                        {
                            "config": {
                                "role": "CE router — BGP to Cloud Router (Google ASN 16550)",
                                "protocols": "BGP, link-local 169.254.x.x peer addressing",
                                "mtu": "1440 (GCP Interconnect default)",
                            }
                        },
                    ),
                    _node(
                        "cust-patch",
                        "Customer Patch Panel",
                        "odf",
                        260,
                        200,
                        {
                            "config": {
                                "role": "Customer cage patch panel in colocation",
                                "fiber_type": "Single-mode (10GBASE-LR)",
                            }
                        },
                    ),
                    _node(
                        "mmr",
                        "Meet-Me Room",
                        "odf",
                        420,
                        200,
                        {
                            "config": {
                                "role": "Colocation meet-me room cross-connect",
                                "notes": "Cross-connect per Google LOA",
                            }
                        },
                    ),
                    _node(
                        "gcp-port",
                        "Google Interconnect Port",
                        "odf",
                        580,
                        200,
                        {
                            "config": {
                                "role": "Google peering edge port at colocation",
                                "speed": "10 Gbps (Dedicated) or 50M-50G (Partner)",
                            }
                        },
                    ),
                    _node(
                        "gcp-edge",
                        "Google Peering Edge",
                        "router",
                        740,
                        200,
                        {
                            "config": {
                                "role": "Google-managed peering edge router",
                                "owner": "Google (managed)",
                                "bgp_asn": "16550",
                            }
                        },
                    ),
                    _node(
                        "cloud-rtr",
                        "Cloud Router",
                        "router",
                        740,
                        380,
                        {
                            "config": {
                                "role": "GCP Cloud Router — regional, software-defined",
                                "notes": "Automatically learns and advertises VPC subnet routes",
                                "features": "Custom route advertisements, ASN configuration",
                            }
                        },
                    ),
                    _node(
                        "vpc",
                        "GCP VPC Network",
                        "gcp-vpc",
                        740,
                        520,
                        {
                            "config": {
                                "role": "Target VPC with subnets in interconnect region",
                                "cidr": "172.16.0.0/16 (example)",
                                "notes": "Firewall rules must allow ingress from on-prem CIDRs",
                            }
                        },
                    ),
                    _node(
                        "on-prem",
                        "On-Premises Network",
                        "switch-l3",
                        100,
                        380,
                        {
                            "config": {
                                "role": "Corporate LAN / data center",
                                "cidr": "10.0.0.0/16 (advertised to GCP via BGP)",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("on-prem", "cust-rtr", "Uplink", "OSPF/IS-IS"),
                    _edge("cust-rtr", "cust-patch", "Fiber (SM)", "802.1Q"),
                    _edge("cust-patch", "mmr", "Cross-Connect", ""),
                    _edge("mmr", "gcp-port", "Cross-Connect", ""),
                    _edge("gcp-port", "gcp-edge", "Internal", ""),
                    _edge("gcp-edge", "cloud-rtr", "VLAN Attachment", "eBGP"),
                    _edge("cloud-rtr", "vpc", "Route Propagation", ""),
                ],
            }
        ),
    },
    # ── OCI FastConnect — SOP / Runbook ───────────────────────────────────────
    {
        "id": "tpl-oci-fastconnect",
        "name": "OCI FastConnect — SOP & Runbook",
        "category": "WAN / Hybrid Cloud",
        "description": (
            "End-to-end SOP and runbook for establishing Oracle Cloud FastConnect "
            "(1/10 Gbps) via colocation, provider, or exchange models. Covers "
            "customer-side and Oracle provider-side provisioning, BGP peering "
            "(Oracle ASN 31898), DRG v2 routing. Includes Cisco IOS-XE and Juniper "
            "JunOS router configurations. See template docs for full SOP, Mermaid "
            "diagrams, and failure runbook."
        ),
        "tags": json.dumps(
            [
                "oci",
                "oracle",
                "fastconnect",
                "hybrid-cloud",
                "bgp",
                "drg",
                "sop",
                "runbook",
                "cisco",
                "juniper",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    _node(
                        "cust-rtr",
                        "Customer Edge Router",
                        "router",
                        100,
                        200,
                        {
                            "config": {
                                "role": "CE router — BGP to Oracle edge (ASN 31898)",
                                "protocols": "BGP (eBGP to Oracle ASN 31898)",
                            }
                        },
                    ),
                    _node(
                        "cust-patch",
                        "Customer Patch Panel",
                        "odf",
                        260,
                        200,
                        {
                            "config": {
                                "role": "Customer cage patch panel in colocation",
                                "fiber_type": "Single-mode (1000BASE-LX / 10GBASE-LR)",
                            }
                        },
                    ),
                    _node(
                        "mmr",
                        "Meet-Me Room",
                        "odf",
                        420,
                        200,
                        {
                            "config": {
                                "role": "Colocation meet-me room cross-connect",
                            }
                        },
                    ),
                    _node(
                        "oci-port",
                        "OCI FastConnect Port",
                        "odf",
                        580,
                        200,
                        {
                            "config": {
                                "role": "Oracle edge port at FastConnect location",
                                "speed": "1 Gbps / 10 Gbps",
                            }
                        },
                    ),
                    _node(
                        "oci-edge",
                        "Oracle Edge Router",
                        "router",
                        740,
                        200,
                        {
                            "config": {
                                "role": "Oracle-managed edge router",
                                "owner": "Oracle (managed)",
                                "bgp_asn": "31898",
                            }
                        },
                    ),
                    _node(
                        "drg",
                        "Dynamic Routing Gateway",
                        "router",
                        740,
                        380,
                        {
                            "config": {
                                "role": "DRG — OCI virtual router for hybrid connectivity",
                                "notes": "DRG v2 supports multiple VCN attachments and transit routing",
                                "features": "Route tables, import/export route distributions",
                            }
                        },
                    ),
                    _node(
                        "vcn",
                        "OCI VCN",
                        "oci-vcn",
                        740,
                        520,
                        {
                            "config": {
                                "role": "Target Virtual Cloud Network with private subnets",
                                "cidr": "172.16.0.0/16 (example)",
                                "notes": "Add route rule: on-prem CIDR -> DRG in subnet route table",
                            }
                        },
                    ),
                    _node(
                        "on-prem",
                        "On-Premises Network",
                        "switch-l3",
                        100,
                        380,
                        {
                            "config": {
                                "role": "Corporate LAN / data center",
                                "cidr": "10.0.0.0/16 (advertised to OCI via BGP)",
                            }
                        },
                    ),
                ],
                "edges": [
                    _edge("on-prem", "cust-rtr", "Uplink", "OSPF/IS-IS"),
                    _edge("cust-rtr", "cust-patch", "Fiber (SM)", "802.1Q"),
                    _edge("cust-patch", "mmr", "Cross-Connect", ""),
                    _edge("mmr", "oci-port", "Cross-Connect", ""),
                    _edge("oci-port", "oci-edge", "Internal", ""),
                    _edge("oci-edge", "drg", "Private Virtual Circuit", "eBGP"),
                    _edge("drg", "vcn", "DRG Attachment", ""),
                ],
            }
        ),
    },
    # ══════════════════════════════════════════════════════════════════════════
    # DWDM Metro Ring — Expandable Ring Backbone
    # ══════════════════════════════════════════════════════════════════════════
    # ── DWDM Metro Ring (8-node, expandable) ─────────────────────────��───────
    {
        "id": "tpl-dwdm-metro-ring",
        "name": "DWDM Metro Ring — 8-Node Expandable",
        "category": "Transport / Optical",
        "description": (
            "Scalable 8-node metro DWDM ring with ROADM hubs and OADM access sites. "
            "96-channel C+L band (100G/400G coherent), EDFA amplifiers per span, "
            "bidirectional line-switched ring (BLSR) protection with sub-50ms failover. "
            "Expandable by duplicating OADM site groups and reconnecting ring edges. "
            "See template docs for Mermaid ring diagram, optical parameters, and "
            "expansion procedure."
        ),
        "tags": json.dumps(
            [
                "dwdm",
                "metro",
                "ring",
                "optical",
                "transport",
                "roadm",
                "oadm",
                "edfa",
                "blsr",
                "expandable",
                "scalable",
                "coherent",
                "100g",
                "400g",
            ]
        ),
        "graph_json": json.dumps(
            {
                "nodes": [
                    # ── Site A — ROADM Hub (Top Center) ──
                    _node(
                        "pop-a",
                        "Site A — ROADM Hub",
                        "pop",
                        500,
                        60,
                        {
                            "config": {
                                "role": "Primary hub site — full ROADM, 4-degree capable",
                                "facility": "Carrier POP / Data Center",
                            }
                        },
                    ),
                    _node(
                        "odf-a",
                        "ODF-A",
                        "odf",
                        420,
                        60,
                        {"config": {"role": "Fiber termination — ring East + West trunks"}},
                    ),
                    _node(
                        "roadm-a",
                        "ROADM-A (Hub)",
                        "roadm",
                        500,
                        140,
                        {
                            "config": {
                                "role": "Full ROADM — colorless/directionless add-drop",
                                "degree": "4-degree (2 ring + 2 express/add)",
                                "channels": "96-ch C+L band, 50 GHz grid",
                                "features": "WSS (Wavelength Selective Switch), OCM, VOA",
                            }
                        },
                    ),
                    _node(
                        "txp-a",
                        "Transponders-A",
                        "transponder",
                        580,
                        60,
                        {
                            "config": {
                                "role": "Coherent transponders — 100G/400G client interfaces",
                                "capacity": "Up to 96 wavelengths",
                            }
                        },
                    ),
                    # ── Site B — OADM (Upper Right) ──
                    _node(
                        "pop-b", "Site B — OADM", "pop", 800, 200, {"config": {"role": "Access site — OADM add/drop"}}
                    ),
                    _node("odf-b", "ODF-B", "odf", 880, 200),
                    _node(
                        "oadm-b",
                        "OADM-B",
                        "oadm",
                        800,
                        280,
                        {
                            "config": {
                                "role": "Fixed or flex-grid OADM — add/drop 8-16 channels",
                                "channels": "8-16 ch add/drop, remainder express-through",
                            }
                        },
                    ),
                    _node("txp-b", "Transponders-B", "transponder", 880, 280),
                    # ── Site C — ROADM (Right) ──
                    _node(
                        "pop-c",
                        "Site C — ROADM",
                        "pop",
                        900,
                        440,
                        {"config": {"role": "Secondary ROADM — intermediate hub"}},
                    ),
                    _node("odf-c", "ODF-C", "odf", 980, 440),
                    _node(
                        "roadm-c",
                        "ROADM-C",
                        "roadm",
                        900,
                        520,
                        {
                            "config": {
                                "role": "2-degree ROADM — full add-drop capability",
                                "degree": "2-degree (ring East + West)",
                            }
                        },
                    ),
                    _node("txp-c", "Transponders-C", "transponder", 980, 520),
                    # ── Site D — OADM (Lower Right) ──
                    _node("pop-d", "Site D — OADM", "pop", 800, 640, {"config": {"role": "Access site — OADM"}}),
                    _node("odf-d", "ODF-D", "odf", 880, 640),
                    _node("oadm-d", "OADM-D", "oadm", 800, 720, {"config": {"role": "Fixed OADM — 8 ch add/drop"}}),
                    _node("txp-d", "Transponders-D", "transponder", 880, 720),
                    # ── Site E — ROADM Hub (Bottom Center) ──
                    _node(
                        "pop-e",
                        "Site E — ROADM Hub",
                        "pop",
                        500,
                        780,
                        {
                            "config": {
                                "role": "Secondary hub — ROADM, DC interconnect",
                                "facility": "Disaster Recovery DC / Secondary POP",
                            }
                        },
                    ),
                    _node("odf-e", "ODF-E", "odf", 420, 780),
                    _node(
                        "roadm-e",
                        "ROADM-E (Hub)",
                        "roadm",
                        500,
                        700,
                        {
                            "config": {
                                "role": "Full ROADM — secondary hub for DC interconnect",
                                "degree": "4-degree",
                            }
                        },
                    ),
                    _node("txp-e", "Transponders-E", "transponder", 580, 780),
                    # ── Site F — OADM (Lower Left) ──
                    _node("pop-f", "Site F — OADM", "pop", 200, 640, {"config": {"role": "Access site — OADM"}}),
                    _node("odf-f", "ODF-F", "odf", 120, 640),
                    _node("oadm-f", "OADM-F", "oadm", 200, 720, {"config": {"role": "Fixed OADM — 8 ch add/drop"}}),
                    _node("txp-f", "Transponders-F", "transponder", 120, 720),
                    # ── Site G — OADM (Left) ──
                    _node("pop-g", "Site G — OADM", "pop", 100, 440, {"config": {"role": "Access site — OADM"}}),
                    _node("odf-g", "ODF-G", "odf", 20, 440),
                    _node("oadm-g", "OADM-G", "oadm", 100, 520, {"config": {"role": "Fixed OADM — 8 ch add/drop"}}),
                    _node("txp-g", "Transponders-G", "transponder", 20, 520),
                    # ── Site H — OADM (Upper Left) ──
                    _node("pop-h", "Site H — OADM", "pop", 200, 200, {"config": {"role": "Access site — OADM"}}),
                    _node("odf-h", "ODF-H", "odf", 120, 200),
                    _node("oadm-h", "OADM-H", "oadm", 200, 280, {"config": {"role": "Fixed OADM — 8 ch add/drop"}}),
                    _node("txp-h", "Transponders-H", "transponder", 120, 280),
                    # ── EDFA amplifiers (one per span) ──
                    _node(
                        "edfa-ab",
                        "EDFA A-B",
                        "edfa",
                        660,
                        120,
                        {"config": {"span": "A->B", "distance_km": "40", "gain_db": "22"}},
                    ),
                    _node(
                        "edfa-bc",
                        "EDFA B-C",
                        "edfa",
                        870,
                        360,
                        {"config": {"span": "B->C", "distance_km": "25", "gain_db": "18"}},
                    ),
                    _node(
                        "edfa-cd",
                        "EDFA C-D",
                        "edfa",
                        870,
                        580,
                        {"config": {"span": "C->D", "distance_km": "35", "gain_db": "20"}},
                    ),
                    _node(
                        "edfa-de",
                        "EDFA D-E",
                        "edfa",
                        660,
                        740,
                        {"config": {"span": "D->E", "distance_km": "50", "gain_db": "24"}},
                    ),
                    _node(
                        "edfa-ef",
                        "EDFA E-F",
                        "edfa",
                        340,
                        740,
                        {"config": {"span": "E->F", "distance_km": "30", "gain_db": "19"}},
                    ),
                    _node(
                        "edfa-fg",
                        "EDFA F-G",
                        "edfa",
                        130,
                        580,
                        {"config": {"span": "F->G", "distance_km": "20", "gain_db": "16"}},
                    ),
                    _node(
                        "edfa-gh",
                        "EDFA G-H",
                        "edfa",
                        130,
                        360,
                        {"config": {"span": "G->H", "distance_km": "45", "gain_db": "23"}},
                    ),
                    _node(
                        "edfa-ha",
                        "EDFA H-A",
                        "edfa",
                        340,
                        120,
                        {"config": {"span": "H->A", "distance_km": "35", "gain_db": "20"}},
                    ),
                ],
                "edges": [
                    # ── Internal site wiring ──
                    _edge("pop-a", "odf-a", "Trunk fiber", ""),
                    _edge("odf-a", "roadm-a", "λ1-96", "DWDM"),
                    _edge("roadm-a", "txp-a", "Client 100G/400G", ""),
                    _edge("pop-b", "odf-b", "Trunk fiber", ""),
                    _edge("odf-b", "oadm-b", "λ add/drop", "DWDM"),
                    _edge("oadm-b", "txp-b", "Client", ""),
                    _edge("pop-c", "odf-c", "Trunk fiber", ""),
                    _edge("odf-c", "roadm-c", "λ1-96", "DWDM"),
                    _edge("roadm-c", "txp-c", "Client 100G/400G", ""),
                    _edge("pop-d", "odf-d", "Trunk fiber", ""),
                    _edge("odf-d", "oadm-d", "λ add/drop", "DWDM"),
                    _edge("oadm-d", "txp-d", "Client", ""),
                    _edge("pop-e", "odf-e", "Trunk fiber", ""),
                    _edge("odf-e", "roadm-e", "λ1-96", "DWDM"),
                    _edge("roadm-e", "txp-e", "Client 100G/400G", ""),
                    _edge("pop-f", "odf-f", "Trunk fiber", ""),
                    _edge("odf-f", "oadm-f", "λ add/drop", "DWDM"),
                    _edge("oadm-f", "txp-f", "Client", ""),
                    _edge("pop-g", "odf-g", "Trunk fiber", ""),
                    _edge("odf-g", "oadm-g", "λ add/drop", "DWDM"),
                    _edge("oadm-g", "txp-g", "Client", ""),
                    _edge("pop-h", "odf-h", "Trunk fiber", ""),
                    _edge("odf-h", "oadm-h", "λ add/drop", "DWDM"),
                    _edge("oadm-h", "txp-h", "Client", ""),
                    # ── Ring spans (clockwise: A→B→C→D→E→F→G→H→A) ──
                    _edge("roadm-a", "edfa-ab", "East λ1-96 (40km)", "DWDM BLSR"),
                    _edge("edfa-ab", "oadm-b", "Amplified", ""),
                    _edge("oadm-b", "edfa-bc", "Express λ (25km)", "DWDM BLSR"),
                    _edge("edfa-bc", "roadm-c", "Amplified", ""),
                    _edge("roadm-c", "edfa-cd", "East λ1-96 (35km)", "DWDM BLSR"),
                    _edge("edfa-cd", "oadm-d", "Amplified", ""),
                    _edge("oadm-d", "edfa-de", "Express λ (50km)", "DWDM BLSR"),
                    _edge("edfa-de", "roadm-e", "Amplified", ""),
                    _edge("roadm-e", "edfa-ef", "West λ1-96 (30km)", "DWDM BLSR"),
                    _edge("edfa-ef", "oadm-f", "Amplified", ""),
                    _edge("oadm-f", "edfa-fg", "Express λ (20km)", "DWDM BLSR"),
                    _edge("edfa-fg", "oadm-g", "Amplified", ""),
                    _edge("oadm-g", "edfa-gh", "Express λ (45km)", "DWDM BLSR"),
                    _edge("edfa-gh", "oadm-h", "Amplified", ""),
                    _edge("oadm-h", "edfa-ha", "Express λ (35km)", "DWDM BLSR"),
                    _edge("edfa-ha", "roadm-a", "Amplified (ring close)", ""),
                ],
            }
        ),
    },
]
