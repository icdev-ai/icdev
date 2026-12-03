# CUI // SP-CTI

# flx-az-parity — what floci-az ACTUALLY answers (0.12.0, re-measured on 0.13.0 in §9, 0.14.0 in §10, 0.15.0 in §11 and 0.18.0 in §12)

**Measured 2026-09-05** on this host (Windows 11, Docker Desktop 28.5.1,
`linux/amd64`), against:

```
floci/floci-az:0.12.0
sha256:0c673d49bb75b502ea0750f1c1347777483ffc33945539e1d9254438cb441a03
305 MB · native (Quarkus 3.37.4) · edition "floci-az-always-free"
```

Re-derive everything below with:

```bash
docker run -d --name flx-az-probe -p 4577:4577 \
  -v //var/run/docker.sock:/var/run/docker.sock \
  -e FLOCI_AZ_DEFAULT_REGION=usgovvirginia floci/floci-az:0.12.0
docker logs flx-az-probe            # the enabled-services banner
curl -s http://localhost:4577/_floci/health
```

> **Why this document exists before any code.** `flx-az-01` says: *measure
> parity before claiming anything; 0.12.0 is a young emulator and its parity is
> unknown to us until we look.* Every table here is a recorded HTTP response,
> not a README reading. Three of the card's own premises did not survive the
> measurement — see **[Corrections to the card](#corrections-to-the-card)**.

---

## 1. The finding that changes the design

### A subscription-scoped ARM list returns EMPTY for a populated estate

This is the headline, and it is a fabricated-empty of exactly the
`rmf-disc-02` shape — a surface reporting a clean zero for a question it did
not answer.

Measured, in one uninterrupted sequence against the same container:

| # | Call | Result |
|---|------|--------|
| 1 | `PUT /subscriptions/{sub}/resourcegroups/probe-rg` | **201**, resource group created |
| 2 | `PUT .../resourcegroups/probe-rg/providers/Microsoft.Network/virtualNetworks/probe-vnet` | **200**, returns the vnet with a real resource id |
| 3 | `GET .../resourcegroups/probe-rg/providers/Microsoft.Network/virtualNetworks/probe-vnet` | **200**, the vnet |
| 4 | `GET .../resourcegroups/probe-rg/providers/Microsoft.Network/virtualNetworks` | **200**, `{"value":[ the vnet ]}` |
| 5 | `GET .../resourcegroups/probe-rg/resources` | **200**, `{"value":[ the vnet ]}` |
| 6 | `GET /subscriptions/{sub}/providers/Microsoft.Network/virtualNetworks` | **200, `{"value":[]}`** |
| 7 | `GET /subscriptions/{sub}/resources` | **200, `{"value":[]}`** |

Rows 6 and 7 are `200 OK` with a well-formed empty list, for an estate that
demonstrably holds a virtual network. Nothing in the status code, the body
shape or the headers distinguishes that from a genuinely empty subscription.

**Consequence, and it is binding on every consumer we ship:** an inventory
reader MUST enumerate resource groups first and list **per resource group**.
`tools/cloud/emulator_az.py::SUBSCRIPTION_SCOPED_LIST_IS_EMPTY` states this
once and `floci_az_connector` reads it; a reader that lists at subscription
scope will report ZERO for a full estate and look completely healthy doing it.

The resource-group lane itself is subscription-scoped and **does** work
(`GET /subscriptions/{sub}/resourcegroups` returned `probe-rg`), which is
what makes the per-RG fan-out possible at all.

---

## 2. The startup banner is a CONFIGURATION ECHO, not a health signal

floci-az prints an `Enabled Services:` banner naming 24 services, each marked
`[enabled ]`. It cannot be used to decide what a deployment can serve.

Proof — two containers, one with the host docker socket mounted, one with
`FLOCI_AZ_DOCKER_DOCKER_HOST=unix:///nonexistent/does-not-exist.sock`:

```
  socket mounted:  functions [enabled ]  docker: unix:///var/run/docker.sock
  socket ABSENT:   functions [enabled ]  docker: unix:///nonexistent/does-not-exist.sock
```

**The two banners are otherwise byte-identical**, both reporting all 24
services `[enabled ]`. The banner echoes the configured value back; it never
probed it. A consumer deciding `unsupported_without_docker` from this banner
would call a provably socket-less deployment fully capable.

ICDEV therefore decides docker-backing from **its own** seam
(`emulator_az.docker_backed()`, the tri-state that returns `None` rather than
guessing on Windows), never from the emulator's self-report.

---

## 3. The health endpoint carries NO service map

| Path | Status | Body |
|------|--------|------|
| `/_floci/health` | **200** | `{"status":"UP","edition":"floci-az-always-free","version":"dev"}` |
| `/health` | 200 | same |
| `/_localstack/health` | **501** | blob-handler `NotImplemented` XML |
| `/_floci_az/health` | 501 | blob-handler `NotImplemented` XML |

Three consequences:

1. **floci-az is NOT a LocalStack drop-in.** The AWS emulator (`floci/floci`)
   keeps `/_localstack/health`; this one answers **501** there. The AWS seam's
   `HEALTH_PATH` cannot be reused, and neither can the `LOCALSTACK_*` alias
   layer — there is no compatibility contract to inherit.
2. **There is no `services` map**, so `health` cannot enumerate what is up.
   `FlociAzConnector` therefore has **no `services` table** — the AWS
   connector's `services` table has no counterpart here, and inventing one
   that returned `[]` would be a fabrication.
3. **`version` reads `"dev"`, not `0.12.0`.** The image's own
   `FLOCI_AZ_VERSION=0.12.0` env var carries the real version; the health body
   does not. Do not source a version claim from `/_floci/health`.

### An unknown path never 404s — it becomes a blob request

`AzureRoutingFilter` resolves the first path segment as a **storage account
name** and defaults `serviceType` to `blob`. From the container log for
`GET /_localstack/health`:

```
Resolved accountName: _localstack, serviceType: blob, resourcePath: health
Dispatching to handler: BlobServiceHandler_ClientProxy
```

So an unrouted path returns the blob handler's **501 `NotImplemented`**, not a
404. A reachability probe that treats "not 404" as "route exists" will
misread every unimplemented surface on this emulator.

---

## 4. Which ARM resource providers actually answer

`GET /subscriptions/{sub}/providers/{rp}?api-version=…`, measured on **both**
the socket-mounted and socket-absent containers. **The two columns were
identical for all 25 probes**, so the ARM management plane does not degrade
without docker.

**The control discriminates**, which is what makes the 200s meaningful:
`Microsoft.Nonsense/widgets`, `Contoso.Fake/things` and
`Microsoft.Quantum/workspaces` all returned **404 `Resource not found`** — a
registered provider and an unregistered one are distinguishable.

| Resource provider | Result |
|---|---|
| `Microsoft.Network/virtualNetworks` | **200** |
| `Microsoft.Network/networkSecurityGroups` | **200** |
| `Microsoft.Network/publicIPAddresses` | **200** |
| `Microsoft.Network/networkInterfaces` | **200** |
| `Microsoft.Compute/virtualMachines` | **200** |
| `Microsoft.Storage/storageAccounts` | **200** |
| `Microsoft.KeyVault/vaults` | **200** |
| `Microsoft.Sql/servers` | **200** |
| `Microsoft.Cache/redis` | **200** |
| `Microsoft.ContainerService/managedClusters` | **200** |
| `Microsoft.ContainerInstance/containerGroups` | **200** |
| `Microsoft.ContainerRegistry/registries` | **200** |
| `Microsoft.ManagedIdentity/userAssignedIdentities` | **200** |
| `Microsoft.Communication/communicationServices` | **200** |
| `Microsoft.Web/sites` | **404** |
| `Microsoft.EventHub/namespaces` | **404** |
| `Microsoft.ServiceBus/namespaces` | **404** |
| `Microsoft.EventGrid/topics` | **404** |
| `Microsoft.Insights/components` | **404** |
| `Microsoft.OperationalInsights/workspaces` | **404** |
| `Microsoft.ApiManagement/service` | **404** |
| `Microsoft.AppConfiguration/configurationStores` | **404** |
| `Microsoft.DocumentDB/databaseAccounts` | **404** |
| `Microsoft.Nonsense/widgets` *(control)* | 404 |
| `Contoso.Fake/things` *(control)* | 404 |

**A declared ARM lane that does not answer.** At startup floci-az logs:

```
ARM provider lane: 4 namespaces → [Microsoft.OperationalInsights,
                                   Microsoft.EventGrid, Microsoft.Insights,
                                   Microsoft.ApiManagement]
```

All four of those namespaces returned **404** for the resource types probed
above. The namespace is registered; the resource type is not. This is the
banner problem again one level down — a registration log is not a measurement.

---

## 5. Data planes, measured

| Service | How reached | Result |
|---|---|---|
| **blob** | `PUT /{account}/{container}?restype=container`, `PUT`/`GET` blob, `GET /{account}?comp=list` | **works** — 201 / 201 / 200, content round-trips, XML `EnumerationResults` |
| **queue** | `PUT /{account}-queue/{q}`, `GET /{account}-queue?comp=list` | **works** — 201 / 200 XML |
| **table** | `POST /{account}-table/Tables`, `GET .../Tables` | **works** — 201, and the created table is listed back |
| **cosmos** | `GET /dbs` with `x-ms-version` | **works** — 200 `{"_rid":"","_count":0,"Databases":[]}`; the log confirms a `Java-SDK cosmos root route` |
| **keyvault** | `Host: {vault}.vault.azure.net` + **bearer token** | **works** — 401 without a token; **200** with one, and a `PUT` secret is listed back |
| **entra** | `GET /{tenant}/v2.0/.well-known/openid-configuration` | **works** — 200 OIDC document |
| **managedid / IMDS** | `GET /metadata/identity/oauth2/token` + `Metadata: true` | **works** — 200, issues a real signed JWT (used to satisfy Key Vault above) |
| **graph** | `GET /v1.0/servicePrincipals` | **works** — 200, seeded service principals |
| **ACS email** | `POST /emails:send?api-version=2023-03-31` | **works** — 202 with an operation id (captured in memory; **nothing is delivered**) |
| **appconfig** | every path- and Host-style route tried | **NOT REACHED** — 501 blob handler |
| **eventgrid** | `POST /api/events`, path- and Host-style | **NOT REACHED** — 501 blob handler |
| **monitor** | `Microsoft.Insights/metrics` | 404 |
| **functions** | `Microsoft.Web/sites`, `/admin/functions`, `/_floci/functions` | **NOT REACHED** — 404 / 501 |
| **sql** *(data plane)* | — | banner itself says `data-plane: none` |

`appconfig`, `eventgrid` and `functions` are the sharp cases: all three are
`[enabled ]` in the banner and **none is reachable by any route found**. They
are recorded as `declared_unreachable` — deliberately not merged with "absent",
because the repairs differ (find the route / file upstream, versus do not
design against it at all).

Key Vault's **401-not-501** is the tell that separates "unrouted" from
"routed but unauthenticated": a 501 means the request fell through to the blob
handler, a 401 means a real handler took it.

---

## 6. Ports — measured, and the card was incomplete

The image exposes **only `4577/tcp`**. The ranges below are ports floci-az
forwards to containers it *spawns*, read from the startup banner:

| Service | Banner | Card said |
|---|---|---|
| eventhub | `docker: amqp:5672  ns:emulatorNs1` | AMQP 5672 ✓ |
| **servicebus** | `docker: amqp:5673  (on-demand)` | **omitted — and it is 5673, not 5672** |
| aks | `docker: k3s:rancher/k3s:latest  ports:6443-7443` | 6443-7443 ✓ |
| redis | `docker: image:valkey/valkey:8-alpine  ports:6379-6399` | 6379-6399 ✓ |
| **acr** | `docker: registry:registry:2  ports:5000-5099` | **omitted entirely** |
| Kafka 9093 | **not present in the banner** | claimed "optional Kafka 9093" — not enabled by default |

Per the AWS seam's standing rule these ranges are **declared and deliberately
not published** by every caller: publishing ~1,100 host ports the deployment
cannot serve through declares a capability nothing consumes, and collides with
any local Redis on 6379 and any local registry on 5000.

`aci` and `vm` report `docker: mocked  (no docker)` **even with the socket
mounted** — they are mocked unconditionally, so they are not container-backed
in practice.

---

## 7. Corrections to the card

Recorded because the card asked for measurement rather than a README reading,
and three of its premises did not survive it.

| Card said | Measured |
|---|---|
| "AMQP 5672 and optional Kafka 9093 (Event Hubs)" | Event Hubs AMQP **5672**; Service Bus AMQP **5673**, which the card omits; **no Kafka 9093** in the default banner |
| extra ports are AMQP / k3s / Redis | plus **ACR registry 5000-5099**, omitted by the card |
| "Azure Functions REQUIRES the Docker socket to spawn runtime containers" | Not contradicted, but **unverifiable here**: no Functions route was reachable at all (`Microsoft.Web/sites` 404), so the socket requirement could not be exercised |
| release 0.12.0 | image env says `FLOCI_AZ_VERSION=0.12.0`; **`/_floci/health` reports `"version":"dev"`** |

`FLOCI_AZ_TLS_ENABLED` (the card's protocol-sniffing HTTPS-on-4577 claim) was
**not exercised**. It is recorded as unmeasured, not as working.

---

## 8. What ICDEV ships on this evidence

**Read and inventory only. No IaC execution.** ICDEV has
`tools/cloud/aws_config_executor.py` and **no Azure analogue**, so:

* `FlociAzConnector.capabilities.supports_write` is `False`, and `write()`
  returns a refusal naming the missing executor rather than a generic error;
* `emulator_az.IAC_EXECUTION_SUPPORTED` is `False` and is asserted by a test;
* the twin adapter reads, and simulates a delta against the `azure_gov`
  preset — it applies nothing.

Declaring execution support no executor backs is the declared-but-unconsumed
defect this platform ships most, and it is refused here explicitly.

### Standing guards, carried forward unchanged

Both from `docs/spikes/twx-spk-01-localstack-go-no-go.md`, and neither is
weakened by anything measured above:

* **Never source a performance, cost or capacity claim from emulator timings.**
  An emulator reproduces the API contract, not its performance characteristics.
  The 305 MB / ~13 s startup figures here are provisioning facts, not
  performance evidence about Azure.
* **The IAM-sandbox NO-GO stands, and now covers Entra.** floci-az issues real
  signed JWTs from its IMDS endpoint and serves an OIDC discovery document with
  `validate-tokens:false`. That is a token *issuer*, not an authorization
  decision, and the ABAC engine already answers identity questions offline. A
  partial emulation is a second opinion with no rule for choosing between them.

### Not designed against, on purpose

`appconfig`, `eventgrid`, `functions`, `monitor`, the SQL data plane, Event
Hubs and Service Bus. Every one is either `declared_unreachable` or 404 on the
management plane. A capability declared here that nothing can consume would be
the exact defect this project exists to stop shipping.

---

*Provenance: every figure above was produced by `docker run` + HTTP against
the pinned digest on 2026-09-05. An emulated estate is never evidence about a
real one — snapshots taken through this emulator carry provenance `emulated`
(`twin_core.schema.PROVENANCE_EMULATED`).*

---

## 9. Re-measured against 0.13.0 (2026-09-15, artifact-fresh-d3f3dd3e03)

The pin moved 0.12.0 → 0.13.0 (`artifact_freshness` / xrv-pin-01). Everything
above was spot-checked against the new digest
(`sha256:3a71953fbc0940aa33bbc1c5e88211a320b66812c0840831a9f8558d3d3521c5`)
rather than re-run in full; nothing this seam relies on moved:

* `/_floci/health` is byte-shape identical — `{"status","edition","version"}`,
  still no `services` map, still `"version":"dev"`. Quarkus went 3.37.4 →
  3.39.2; the edition string (`floci-az-always-free`) is unchanged.
* `/_localstack/health` still answers **501** — still not a LocalStack
  drop-in.

**What is new, and NOT designed against (yet), per the standing rule in §8:**

* **Event Hubs changed from mocked to docker-backed.** 0.12.0 logged
  `Event Hubs service mocked — skipping container startup`; 0.13.0 logs
  `Event Hubs service enabled — namespaces start on-demand via PUT
  /{account}-eventhub/namespaces/{ns}`. Driven without the host docker socket
  mounted, that PUT now 500s (`ApacheDockerHttpClientImpl` connect failure)
  instead of being silently absorbed — a real behavior change, but one this
  seam never exercised (§8 already listed Event Hubs as "not designed
  against").
* **Three genuinely new, ARM-registered management-plane lanes**: driven with
  `GET /subscriptions/{sub}/providers/{rp}`, `Microsoft.DBforPostgreSQL/
  flexibleServers`, `Microsoft.DBforMySQL/flexibleServers` and
  `Microsoft.App/containerApps` all now return **200** with a dedicated
  handler in the log (`PostgresHandler`, `MySqlHandler`,
  `ContainerAppsHandler`) — floci-az did not run managed databases or
  Container Apps at all in 0.12.0.
* **Two banner-only additions that are NOT ARM-registered**: `signalr` and
  `apim` show `[enabled ]` in the startup banner but
  `Microsoft.SignalRService/signalR` and `Microsoft.ApiManagement/service`
  both still 404 — the §2 "banner is a configuration echo" finding holds
  exactly as before for these two.

None of this is consumed by `tools/cloud/emulator_az.py`,
`tools/twin_core/adapters/floci_az.py` or `FlociAzConnector` today — the
seam is read/inventory-only and none of the new surfaces are on its
resource-list paths. Recorded here so the next parity pass does not have to
re-discover it, per the same rule that made §7 necessary the first time.

---

## 10. Re-measured against 0.14.0 (2026-10-07, artifact-fresh-6de1bfe08c)

The pin moved 0.13.0 → 0.14.0 (`artifact_freshness` / xrv-pin-01). Unlike §9
this was not a spot check: both digests were run side by side on this host
(no docker socket mounted, `FLOCI_AZ_DEFAULT_REGION=usgovvirginia`), the §1
estate (one resource group holding a vnet, an NSG, a storage account, a key
vault and a user-assigned identity) was written to each with identical PUTs,
and the SHIPPED `FlociAzConnector` read every table in `TABLES` from each.

```
floci/floci-az:0.14.0
sha256:a35e74dfca9a5e811090d8ae98876044fc8990a8874ee525231f524ca56679db
native · Quarkus 3.39.2 → 3.40.1 · edition "floci-az-always-free"
```

| probe | 0.13.0 | 0.14.0 |
|---|---|---|
| `GET /_floci/health` | `{"version":"dev",…,"status":"UP"}` | **`{"version":"0.14.0",…,"status":"UP"}`** |
| `GET /_localstack/health` | 501 | 501 |
| connector `health`, `subscriptions`, `resource_groups` | ok, 1 / 1 / 1 | ok, 1 / 1 / 1 |
| connector `resources` (per-RG) | ok, 5 | ok, 5 |
| connector `virtual_networks`, `network_security_groups`, `storage_accounts`, `key_vaults`, `managed_identities` | ok, 1 each | ok, 1 each |
| subscription-scoped `…/providers/Microsoft.Network/virtualNetworks` and `…/networkSecurityGroups` | **200 `{"value":[]}`** for a populated RG | **200 `{"value":[]}`** — §1 trap unchanged |
| §4 provider table (22 types + 2 controls) | as §4/§9 | identical, type for type |
| banner `ARM provider lane` / routing tables | 4 namespaces; 11 host, 23 suffix, 12 ARM | identical |

**What changed, and what this seam does about it:**

* **The health body now carries the real release.** §3 item 3 and §7 ("reports
  `dev`") held through 0.13.0 and do NOT hold on 0.14.0.
  `emulator_az.HEALTH_REPORTS_REAL_VERSION` moves False → True with the pin;
  it is surfaced by `FlociAzConnector.health_check()` as `version_is_real`,
  which would otherwise have told a reader that a correct version string was
  untrustworthy.
* **`GET /subscriptions` returns a fuller body** — `authorizationSource`,
  `managedByTenants`, `subscriptionPolicies` added, field order changed. A
  superset: every key 0.13.0 returned (`id`, `subscriptionId`, `tenantId`,
  `displayName`, `state`) is still present with the same value.
* **The banner's `arm` line now echoes the seeded subscription id.** Cosmetic;
  §2 still applies — the banner is not a health signal.

**Correction to §1, observed on BOTH 0.13.0 and 0.14.0 (so not a 0.14.0
change):** the subscription-scoped emptiness is per resource TYPE, not
universal. `Microsoft.Network/*` lists at subscription scope still return
empty, but `Microsoft.Storage/storageAccounts`, `Microsoft.KeyVault/vaults`,
`Microsoft.ManagedIdentity/userAssignedIdentities` and the generic
`/subscriptions/{sub}/resources` list all returned the populated estate. The
per-RG fan-out remains correct and is still required (a reader that trusted
subscription scope would still report zero vnets), so
`SUBSCRIPTION_SCOPED_LIST_IS_EMPTY` is unchanged; recorded so the next pass
does not re-derive §1 row 7 as if it still held.

---

## 11. Re-measured against 0.15.0 (2026-10-18, artifact-fresh-95d11e24a8)

The pin moved 0.14.0 → 0.15.0 (`artifact_freshness` / xrv-pin-01). Same method
as §10: both digests run side by side on this host (no docker socket mounted,
`FLOCI_AZ_DEFAULT_REGION=usgovvirginia`), the §1 estate PUT into each with
identical bodies, and the SHIPPED `FlociAzConnector` read every table in
`TABLES` from each. A third container ran 0.15.0 with `FLOCI_AZ_PARITY=azure`.

```
floci/floci-az:0.15.0
sha256:530635d603223e120adbf9221a97560cffc6991d65fa0c72d0f79d1097974c89
native · Quarkus 3.40.1 (unchanged) · edition "floci-az-always-free" · 46 MB (0.14.0: 176 MB)
```

| probe | 0.14.0 | 0.15.0 | 0.15.0, `PARITY=azure` |
|---|---|---|---|
| `GET /_floci/health` | `{"version":"0.14.0",…,"status":"UP"}` | `{"status":"UP","version":"0.15.0",…}` (key order only) | same |
| `GET /_localstack/health` | 501 | 501 | — |
| connector `health`, `subscriptions`, `resource_groups` | ok, 1 / 1 / 1 | ok, 1 / 1 / 1 | ok, 1 / 1 / 1 |
| connector `resources` (per-RG) | ok, 5 | ok, 5 | ok, 5 |
| connector `virtual_networks`, `network_security_groups`, `storage_accounts`, `key_vaults`, `managed_identities` | ok, 1 each | ok, 1 each | ok, 1 each |
| subscription-scoped `Microsoft.Network/*` lists | 200, 0 | 200, 0 — §1 trap unchanged | 200, 0 — **not** fixed by azure parity |
| subscription-scoped Storage / KeyVault / ManagedIdentity / generic `resources` | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 5 |
| `GET /subscriptions` keys | 8 keys (§10) | identical | identical |
| §4 absent providers (Web, EventHub, ServiceBus, SignalR, APIM, DocumentDB, AppConfiguration, Insights, OperationalInsights, EventGrid) | 404 | 404 | — |
| §9 lanes (DBforPostgreSQL, DBforMySQL, App/containerApps) | 200 | 200 | — |
| banner routing tables | 11 host, 23 suffix, 12 ARM | 11 host, 23 suffix, **13 ARM** | — |

**What changed, and what this seam does about it — nothing it reads moved:**

* **A `parity` mode.** The banner now logs `parity: compat (set
  FLOCI_AZ_PARITY=azure for Azure's ARM answers, strict to add its refusals)`.
  `compat` is the default and is what ICDEV runs (`docker-compose.yml` sets no
  `FLOCI_AZ_PARITY`). `azure` was driven too: every connector table and every
  subscription-scope result above is identical, so §1's per-RG fan-out is
  still required under it. `strict` was not driven.
* **An Azure Policy lane** (`policy [enabled ]`, the 13th ARM route):
  `GET /subscriptions/{sub}/providers/Microsoft.Authorization/policyDefinitions`
  is 404 on 0.14.0 and 200 on 0.15.0. Not designed against (§8 rule).
* **Banner echoes more configuration** — `arm … cloud:AzureCloud directory
  storage: memory`, `entra … validate-client-credentials:false`. Still a
  configuration echo (§2), not a health signal.
* **The image is ~4× smaller** (176 MB → 46 MB, same 6 layers, same entrypoint
  and command, still runs as the image default user). Startup 0.184 s → 0.036 s.

`HEALTH_REPORTS_REAL_VERSION` stays True: re-measured, the body's `version`
equals the image's `FLOCI_AZ_VERSION=0.15.0`.

---

## 12. Re-measured against 0.18.0 (2026-12-03, artifact-fresh-1ca4fb9ea9)

The pin moved 0.15.0 → 0.18.0 (`artifact_freshness` / xrv-pin-01; 0.16.0 and
0.17.0 were never pinned). Same method as §11, on a DIFFERENT host: this
checkout's Windows PC no longer runs Docker, so the three containers ran on the
operator's Linux laptop (Docker 29.9.2, `linux/amd64`), published on loopback
only, NO docker socket mounted, `FLOCI_AZ_DEFAULT_REGION=usgovvirginia`. The §1
estate (1 RG; vnet, NSG, storage account, key vault, user-assigned identity) was
PUT into each with identical bodies, and THIS branch's `FlociAzConnector` read
every table in `TABLES` from each through an SSH port-forward. A third container
ran 0.18.0 with `FLOCI_AZ_PARITY=azure`.

```
floci/floci-az:0.18.0
sha256:2fd1b14fb921e5039c81cb4faa1ae6d8c2cb4610c32ac1defc5f3cee8a394cfe
native · Quarkus 3.40.1.1 · edition "floci-az-always-free" · 201 MB unpacked (0.15.0: 178 MB) · 6 layers
same entrypoint and command, still the image default user
```

0.15.0 re-pulled on the same host resolved to the recorded
`sha256:530635d6…7974c89`, so the baseline is the image the tree pinned.

| probe | 0.15.0 | 0.18.0 | 0.18.0, `PARITY=azure` |
|---|---|---|---|
| `GET /_floci/health` | `{"status":"UP","version":"0.15.0","edition":…}` | same keys **plus `cloud` and a 42-entry `services` map** | same |
| `GET /_localstack/health` | 501 | 501 | 501 |
| estate PUTs (RG, vnet, NSG, storage, KV, identity) | 201/200/200/200/200/201 | identical | identical |
| connector `health`, `subscriptions`, `resource_groups` | ok, 1 / 1 / 1 | ok, 1 / 1 / 1 | ok, 1 / 1 / 1 |
| connector `resources` (per-RG) | ok, 5 | ok, 5 | ok, 5 |
| connector `virtual_networks`, `network_security_groups`, `storage_accounts`, `key_vaults`, `managed_identities` | ok, 1 each | ok, 1 each | ok, 1 each |
| subscription-scoped `Microsoft.Network/*` lists | 200, **0** — §1 trap | 200, **1** — **fixed** | 200, 1 |
| subscription-scoped Storage / KeyVault / ManagedIdentity / generic `resources` | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 5 |
| `GET /subscriptions` keys | 8 keys (§10) | identical | identical |
| controls (`Microsoft.Nonsense/widgets`, `Contoso.Fake/things`, `Microsoft.Quantum/workspaces`) | 404 | 404 | — |
| §9 lanes (DBforPostgreSQL, DBforMySQL, App/containerApps) + §11 Policy | 200 | 200 | 200 |
| §4 providers, at the generic `api-version=2023-01-01` this pass used | all 10 → 404 | Web, ServiceBus, ApiManagement, Insights, OperationalInsights, EventGrid → **200**; EventHub, SignalR, DocumentDB, AppConfiguration → 404 | same as 0.18.0 |
| banner routing tables | 11 host, 23 suffix, 13 ARM | **14 host, 24 suffix, 21 ARM**; ARM provider lane 4 → 7 namespaces (+Web, Storage, KeyVault) | same |
| startup | 0.080 s | 0.049 s | 0.029 s |

**What changed, and what this seam does about it:**

* **The subscription-scope trap is FIXED.** `SUBSCRIPTION_SCOPED_LIST_IS_EMPTY`
  is a property of the pinned image, so it is now **False**. Nothing branches
  on it, and `resource_list_paths()` stays per resource group on purpose: that
  shape returns the same rows on 0.15.0, on 0.18.0 and on real Azure, and an
  air-gap host still running an older `docker load`ed bundle stays correct.
  §1 is kept as history; it no longer describes the pinned image.
* **A `services` map in the health body — NOT read, and not trusted.** It lists
  42 services as `running` / `available`, including every container-backed one
  (`functions`, `aks`, `acr`, `redis`, `eventhub`, `servicebus`) as `running`,
  on a container with **no docker socket mounted**, where none of them can
  start. It echoes configuration the way the banner does (§2), so
  `HEALTH_HAS_SERVICE_MAP` **stays False**: "which services are up" is still
  unanswerable here, and the connector still declares no `services` table.
* **Six §4 providers now answer 200** at a generic api-version, and the
  controls still 404, so these are real routes rather than a blanket accept.
  **Not designed against** (§8 rule): `ARM_RESOURCE_TYPES` and
  `DECLARED_UNREACHABLE_SERVICES` are unchanged. Re-deriving them needs each
  provider's own api-version and a data-plane probe, not this pass's management
  GET. That is a named follow-on, not something done here. Until it is done,
  the twin adapter keeps flagging appconfig/eventgrid/functions/monitor as
  unreachable. That over-warns, and over-warning is the safe side.
* **New, and not consumed:** a `deploy` lane (`Microsoft.Resources/deployments`,
  ARM templates) and a web console at `/_floci/ui` that **pulls and starts
  `floci/floci-ui:0.9.0` on demand** (host port 4500). That is a second image
  0.18.0 can fetch at run time, so it is recorded here. ICDEV never requests
  `/_floci/ui`, compose publishes only 4577, and nothing here mounts the socket
  the console would need, so this tree does not pin that image.

`HEALTH_REPORTS_REAL_VERSION` stays True: the body's `version` is `0.18.0`.
