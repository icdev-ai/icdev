# ICDEV behind proxies, in and out, on ports that keep changing

Card `rpx` (args/projects.yaml). In production ICDEV sits on an internal network
with a proxy on both sides, and **the proxies' ports change often**:

- **Inbound:** browsers reach ICDEV only through a reverse proxy.
- **Outbound:** every LLM call ICDEV makes, to SaaS providers *and* internally
  hosted models, has to leave through a forward (egress) proxy. See
  [LLM egress](#llm-egress-through-the-forward-proxy) below.

ICDEV must keep working through every port change with no restart and no config
edit.

```
browser ──► reverse proxy (Caddy) 0.0.0.0:<port, changes>     admin API 127.0.0.1:2019
                 └─► ICDEV dashboard 127.0.0.1:5050             (loopback only, never exposed)
                          └─► egress proxy (Squid) 127.0.0.1:<port, changes>
                                   ├─► Ollama 127.0.0.1:11434   (internal LLM, no NO_PROXY bypass)
                                   └─► api.anthropic.com:443, *.openai.com:443, ...  (SaaS LLMs)
```

The reference front door is **Caddy** (Apache-2.0, a single static binary, live
config changes through a loopback admin API, WebSocket proxying with no extra
config). It is installed and run **independently** of ICDEV: its own package,
its own systemd user unit, its own config directory. `/start` and `/stop` never
touch it. Any proxy works if it does the three things in "Proxy contract" below.

## What ICDEV does about it

| Was | Now |
|-----|-----|
| No `X-Forwarded-*` handling: `request.host`/`scheme`/`remote_addr` described the proxy hop, so external URLs leaked `:5050` and audit rows logged the proxy's IP | `ICDEV_TRUSTED_PROXY_HOPS=N` wraps the app in werkzeug `ProxyFix` (`tools/dashboard/app.py::create_app`). Default `0` changes nothing |
| `_is_same_origin_browser` (tools/dashboard/api/auth.py) compared `Origin` with the proxy's `Host`. Behind a Host-rewriting proxy it returned False and **CSRF was silently skipped** | With ProxyFix the host is the browser's again, so CSRF is enforced (`tests/test_proxy_fix.py`) |
| OIDC/SAML redirect URIs came from `ICDEV_BASE_URL`, frozen **at import** (default `http://localhost:5050`). Every port change meant a new value plus a restart. OIDC also built `/auth/oidc/<id>/callback`, which no route serves | `tools/auth/public_url.py::public_base_url()`: `ICDEV_BASE_URL` if set, otherwise derived from the current request. The OIDC callback now points at the route that exists, `/auth/saml/oidc/<id>/callback` |

## Proxy contract (any proxy)

1. Send `X-Forwarded-For`, `X-Forwarded-Proto` and `X-Forwarded-Host` (with the
   public port in it). Either preserve `Host` or don't; ProxyFix restores it.
2. Pass WebSocket upgrades (`/socket.io/`).
3. Don't buffer responses: Server-Sent Events (`/api/events/*`) and streamed chat
   responses must flush on every write.

## Install (this workstation)

```bash
sudo pacman -S --needed caddy          # do NOT enable the system caddy.service
install -Dm644 deploy/proxy/caddy/Caddyfile           ~/.config/icdev-proxy/Caddyfile
install -Dm644 deploy/proxy/caddy/icdev-proxy.service ~/.config/systemd/user/icdev-proxy.service
systemctl --user daemon-reload && systemctl --user enable --now icdev-proxy
loginctl enable-linger "$USER"         # keep it up across logout (optional)
```

ICDEV `.env`:

```
ICDEV_DASHBOARD_HOST=127.0.0.1   # REQUIRED: the proxy is the only way in
ICDEV_TRUSTED_PROXY_HOPS=1       # exactly one proxy in front
# ICDEV_BASE_URL unset           # SSO redirect URIs follow the request
```

Restart the dashboard once to pick up the env var (`/stop`, then `/start`).
After that, port changes need nothing from ICDEV.

**Why loopback matters:** trusting `X-Forwarded-*` is safe only when every
request arrives through the proxy, which overwrites those headers. If the
dashboard listens on `0.0.0.0`, any host on the network can forge a client IP or
a host. `proxy_probe.py`'s `upstream_private` check fails in that case.

## Change the public port (live, no restart)

```bash
python tools/proxy/caddy_port.py --show
python tools/proxy/caddy_port.py --set 8842
python tools/proxy/caddy_port.py --rotate --range 8800-8899 --json
```

The tool finds the Caddy server whose `reverse_proxy` dials `127.0.0.1:5050` and
PATCHes only that server's `listen` through the admin API. Other sites on the
same Caddy are left alone. The unit runs `caddy run --resume`, so the new port
survives a Caddy restart or reboot (autosaved to `~/.local/share/icdev-proxy/caddy/autosave.json`).
To change anything else, edit the Caddyfile and run
`systemctl --user reload icdev-proxy`; that also resets the port to the
Caddyfile's value.

## TLS and a stable hostname (rpx-ops-02)

The front door serves **HTTPS for one stable name, `icdev.internal`**; only the port
rotates. `.internal` is the TLD reserved for private use. Caddy issues the
certificate from its own local CA (`tls internal`); a PKI cert/key drops in instead.

| Piece | Where |
|-------|-------|
| Site | `icdev.internal:<port>, localhost:<port>` with `tls internal` (`deploy/proxy/caddy/Caddyfile`) |
| No `:80` listener | `auto_https disable_redirects` -- the unit runs unprivileged |
| No sudo from a service | `skip_install_trust` -- trusting the CA is a deliberate step, below |
| Local root | `~/.local/share/icdev-proxy/caddy/pki/authorities/local/root.crt` |
| Name resolution | DNS for `icdev.internal`, or `/etc/hosts` on each client |

Operator steps (sudo, once per host / client):

```bash
echo "127.0.0.1 icdev.internal" | sudo tee -a /etc/hosts       # clients: your DNS
XDG_DATA_HOME=~/.local/share/icdev-proxy caddy trust            # system trust store
```

The site is routed by **name**: a request to the bare IP gets no page. Verify with
`proxy_probe.py --port <port> --tls`, which connects to the address and presents and
verifies `icdev.internal` against the local root (`--server-name`, `--cafile` to
override). Port rotation is unchanged -- `caddy_port.py` moves `listen`, the
certificate is for the name.

## Nobody needs to know the port (rpx-ops-03)

**People** bookmark the fixed entry point, `https://icdev.internal:9443`. It never
rotates; Caddy answers it with a `307` to wherever the front door listens right
now. `caddy_port.py` moves the rotating port and rewrites that redirect in ONE
change to Caddy's config, so the entry point never names a closed port. (9443
because 8443 is the SaaS/Open WebUI gateway and the rotation range is 8800-8899;
change both the site and nothing else if your host needs another.)

**Tools** discover it:

| Need | Where it comes from |
|------|--------------------|
| current URL | `caddy_port.py --show` (admin API), and `~/.config/icdev-proxy/front_url`, published on every port change (as Squid's `egress_url`) |
| verify it | `proxy_probe.py` with no `--port`: discovered, TLS switched on for an `https` URL |
| see it | `icdev service status` prints `Front door:` (with the entry point) and `LLM egress:` |

The published file is the fallback when the admin API is down; it can be stale by
at most one rotation that failed half-way, and the probe says which source it used.

## Verify

```bash
python tools/proxy/proxy_probe.py [--port <public port>] [--tls] [--expect-closed <previous port>] [--api-key-env ICDEV_DASHBOARD_API_KEY]
```

| Check | Fails when |
|-------|-----------|
| `health` | `/api/health` doesn't answer through the proxy |
| `no_port_leak` | a redirect or the login page names `:5050`, or a different public port |
| `socketio` | the Socket.IO polling handshake isn't proxied |
| `websocket` | the proxy breaks an upgrade the upstream accepts (a `warn` means the upstream itself declined, and Socket.IO falls back to polling) |
| `sse` | the first event-stream line doesn't arrive within 10 s (proxy buffering). Skipped without an API key |
| `upstream_private` | `:5050` accepts connections on this host's LAN address |
| `old_port_closed` | the previous public port still answers |

Exit `0` pass, `1` a check failed, `2` nothing ran (proxy port refused).

Port-churn simulation, as run for `rpx-sim-01`:

```bash
prev=$(python tools/proxy/caddy_port.py --show --json | python -c 'import json,sys;print(json.load(sys.stdin)["ports"][0])')
for i in 1 2 3 4 5; do
  new=$(python tools/proxy/caddy_port.py --rotate --json | python -c 'import json,sys;print(json.load(sys.stdin)["new_port"])')
  python tools/proxy/proxy_probe.py --port "$new" --expect-closed "$prev" || break
  prev=$new
done
```

## SSO behind a changing port

ICDEV needs no restart: with `ICDEV_BASE_URL` unset it derives each redirect URI
from the request, so it always names `https://icdev.internal:<current port>`.
Register the **stable name** with the IdP. What remains is the port: most IdPs,
Keycloak included, match a redirect URI's port exactly (Keycloak's wildcard is a
trailing `*` on the path, not a port). Two ways to close it:

- register the redirect URI for every port in the rotation range
  (`caddy_port.py --rotate --range LOW-HIGH` bounds it); or
- put a stable-port name in front of the rotating one and set `ICDEV_BASE_URL` to it,
  which pins every redirect to that URL.

## LLM egress through the forward proxy

**Rule:** every LLM call leaves through the egress proxy, whether it goes to a
SaaS provider or an internally hosted model. Nothing is exempted with `NO_PROXY`.

### What ICDEV does

`tools/llm/proxy_resolver.py` already resolved a proxy on every call
(`ICDEV_LLM_PROXY_CMD` > `ICDEV_LLM_PROXY` > `proxy.url`). The problem was how it
applied it: by writing `HTTPS_PROXY` into `os.environ`, which sent **every** HTTP
call in the process through the proxy. With no `NO_PROXY` exemption, that
included ICDEV's own localhost traffic. Now (rpx-egr-01):

| Path | Pinned to the proxy by |
|------|------------------------|
| Anthropic, OpenAI and OpenAI-compatible (vLLM), Azure OpenAI | `http_client=httpx.Client(proxy=…, trust_env=False)` |
| Bedrock | botocore `Config(proxies=…)` |
| Ollama (chat and availability probe) | per-request `proxies=` |
| Embeddings: OpenAI-compatible, Ollama | the same, resolved on every call (`EmbeddingProvider._egress_proxy`) |
| `claude` CLI bridge (subprocess backend) | `HTTPS_PROXY` in the **child's** environment only, `NO_PROXY` removed |
| Gemini, Vertex, OCI, watsonx, mailbox CLI bridge, other embedding providers | cannot be pinned. Refused when egress is required; otherwise the legacy env-wide push |

The router's guard (`LLMRouter._apply_network_guard`) runs before every chat
call (streaming and non-streaming) and before every availability probe. When
the resolved proxy changes, the provider rebuilds its client. The process
environment is left alone (`proxy.scope: llm`, the default).

**Fail closed (rpx-egr-02):** `ICDEV_LLM_EGRESS_REQUIRE_PROXY=1` (or
`proxy.require: true`) refuses any call that can't go through the proxy instead
of sending it direct: no proxy resolves, a provider can't be pinned, or scope is
`process`. The refusal is an `EgressProxyRequired` policy refusal, so the chain
moves on to a model that can be pinned and the refused model isn't penalised.

### Install Squid (this workstation)

```bash
sudo pacman -S --needed squid        # do NOT enable the system squid.service
mkdir -p ~/.local/state/icdev-egress ~/.config/icdev-proxy
echo '127.0.0.1 localhost' > ~/.local/state/icdev-egress/hosts   # see squid.conf: hosts_file
sed "s#@STATE@#$HOME/.local/state/icdev-egress#g" deploy/proxy/squid/squid.conf > ~/.config/icdev-proxy/squid.conf
echo http://127.0.0.1:3128 > ~/.config/icdev-proxy/egress_url
install -Dm644 deploy/proxy/squid/icdev-egress.service ~/.config/systemd/user/icdev-egress.service
systemctl --user daemon-reload && systemctl --user enable --now icdev-egress
```

`squid.conf` accepts clients from this host only, allows **only** LLM
destinations (the SaaS domain list plus internal `127.0.0.1:11434`/`:8000`),
allows CONNECT only to port 443, caches nothing, and writes one `access.log` line
per request. Add your tenant endpoints to the `llm_saas`/`llm_internal_*` ACLs.

`localhost` pitfall, found in the live simulation: `/etc/hosts` maps `localhost`
to both `127.0.0.1` and `::1`. Squid tried `::1` first, didn't fall back to IPv4,
and every Ollama call (Ollama listens on `127.0.0.1` only) failed with
`TCP_MISS_ABORTED/503`. Squid now uses its own `hosts_file` that maps `localhost`
to `127.0.0.1` only. The ACL allows both `127.0.0.1` and `::1`.

ICDEV `.env`:

```
ICDEV_LLM_PROXY_CMD="cat /home/<you>/.config/icdev-proxy/egress_url"
ICDEV_LLM_EGRESS_REQUIRE_PROXY=1
```

Keep the quotes. python-dotenv strips them, but a script that sources `.env` with
bash (`set -a; . .env`) reads an unquoted `NAME=cat <path>` as "run `<path>` with
NAME=cat" -- under `set -e` it exits 126 before it starts anything. That took down
a bash-launched service on the reference host.

### Rotate and verify

```bash
python tools/proxy/squid_port.py --rotate --range 3100-3199   # make-before-break
python tools/proxy/llm_egress_probe.py --rotate               # real calls, checked against access.log
```

`squid_port.py` opens the new port alongside the old one, publishes the new URL
to `egress_url`, waits longer than the resolver's 2 s cache, and only then closes
the old port. No LLM call ever sees a refused port, and ICDEV never restarts.

`llm_egress_probe.py` checks four things:

| Check | Fails when |
|-------|-----------|
| `through_proxy` | a real call doesn't add a line to Squid's `access.log`, i.e. it went somewhere else |
| `env_untouched` | ICDEV set a process-wide `HTTPS_PROXY` |
| `no_direct_path` | the call still succeeds with the proxy pointed at a closed port, meaning a direct route exists |
| `rotation_followed` | after `--rotate`, the same process doesn't resolve and use the new port |

### Calls that bypass the router (rpx-egr-05)

Code that builds its **own** LLM client gets none of the router's pinning or refusal.
Examples are `openai.OpenAI(...)`, a `bedrock-runtime` boto3 client, or a hand-written
POST to Ollama's `/api/chat`. In fail-closed mode, a fallback like that is exactly the
direct path the proxy is meant to forbid.

- `tools/ci/llm_bypass_census.py --check` fails on any such call that
  `args/llm_bypass_census.txt` doesn't name. The census may only shrink
  (`tools/ci/census_growth.py`). It listed **30 sites at adoption**.
- A client you must build yourself should pass
  `**tools.llm.proxy_resolver.direct_llm_client_kwargs()`. That pins it to the proxy,
  leaves it unchanged when no proxy is configured, and raises `EgressRefused` when a
  proxy is required but none resolves.
- A requests-style call (`requests.post`, `tools.http.client.request`, a session)
  passes `**direct_llm_request_kwargs()`; a `urllib` call goes through
  `direct_llm_urlopen(req, timeout)`. Same contract. An explicit `proxies=` wins
  over the process environment, so `NO_PROXY` cannot route an LLM call around it.
- A URL that only looks like Ollama's -- a call to one of ICDEV's own routes, such as
  a Flask test client posting to a blueprint's `/api/chat` -- is marked on that line
  with `# not-llm-egress: <reason>`. A marker without a reason does not count.
- The four memory fallbacks (`embed_memory`, `semantic_search`, `hybrid_search`,
  `maintenance_cron`) were converted first, because every session runs them.
- rpx-egr-06 batch 1 pinned 14 requests-style calls (network canvas, IQE, RAG, redaction,
  writing judge, marketplace, game engine, gameday) and cleared 3 false positives:
  30 -> 13 sites. rpx-egr-07 batch 2 pinned the `urllib` sites (airgap PDF vision,
  DIC vision extractor, marketplace embeddings, pulse researcher) and their `/api/tags`
  / `/v1/models` probes: 13 -> 7. A URL held in a variable counts as pinned only when
  that variable reaches a pinned call in the same function.
- rpx-egr-08 batch 3 pinned the SDK clients -- the SaaS Bedrock proxy's three client
  builders (two were multi-line and the census had never seen them), the agent
  Bedrock client (`**direct_llm_boto_kwargs()`, botocore `Config(proxies=...)`), the
  Azure/OpenAI fine-tune providers and the viz image generator: **7 -> 0**. The census
  is now empty and can only stay empty: any new direct LLM call fails `--check`.
  Code inside a triple-quoted template (e.g. the Bedrock clients in
  `cam_refactor_engine`'s generated migration scripts, which run in the customer's
  account) is text, not an ICDEV call, and is not counted.
- rpx-egr-09: the census also tracks the probes that find or list an LLM's models
  (Ollama `/api/tags`, `/api/ps`, `/api/version`, `/api/show`; OpenAI-compatible
  `/v1/models`). 12 probes were pinned -- including the supervisor's boot-time
  wait for Ollama, which now needs the egress proxy up (it retries for 90 s) --
  and every one reads a refusal as "unavailable". The census stays at 0.
- Open WebUI's own model calls are outside ICDEV's process.

## Rollback

```bash
systemctl --user disable --now icdev-proxy
# .env: ICDEV_TRUSTED_PROXY_HOPS=0  -> restart dashboard; it is still on 127.0.0.1:5050
systemctl --user disable --now icdev-egress
# .env: remove ICDEV_LLM_PROXY_CMD and ICDEV_LLM_EGRESS_REQUIRE_PROXY -> restart dashboard
```

## Not covered

- The SaaS API gateway (`tools/saas/api_gateway.py`, :8443) isn't behind this proxy.
- Server-to-server callers that use `localhost:5050` directly skip the proxy on purpose. The internal port is stable.
