# Deploy

> Shard of `tools/manifest.md`. See index at `tools/manifest.md`.

## Deploy
| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| BYOC Controller | tools/deploy/byoc_controller.py | BYOC control-plane: register/manage agency IL4/IL5 K8s clusters, push compliance, remote self-healing | --register, --list, --status, --heartbeat, --push-compliance, --heal, --gate, --json | Operation result JSON |


## Reverse proxy front door (rpx)
| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| Caddy Port | tools/proxy/caddy_port.py | Show/set/rotate the public port of the Caddy front door LIVE via its admin API (only the server proxying to the ICDEV upstream). rpx-ops-01 | --show, --set PORT, --rotate, --range LOW-HIGH, --admin, --upstream, --json | Port change JSON |
| Proxy Probe | tools/proxy/proxy_probe.py | End-to-end checks through the reverse proxy: health, no :5050 leak, Socket.IO, WebSocket, SSE flush, upstream not exposed, old port closed. rpx-ops-01 | --port, --host, --upstream, --expect-closed, --api-key-env, --json | Check results JSON, exit 0/1/2 |
| Squid Port | tools/proxy/squid_port.py | Show/set/rotate the Squid LLM egress proxy port make-before-break (open new, publish URL file ICDEV follows via ICDEV_LLM_PROXY_CMD, drain, close old). rpx-egr-03 | --show, --set PORT, --rotate, --range, --conf, --url-file, --drain, --json | Port change JSON, exit 0/1/2 |
| LLM Egress Probe | tools/proxy/llm_egress_probe.py | Real router calls proving LLM egress goes ONLY through the proxy: Squid access.log line per call, process env untouched, call fails with proxy at a closed port, rotation followed with no restart. rpx-egr-04 | --function, --access-log, --rotate, --json | Check results JSON, exit 0/1/2 |
| LLM Bypass Census | tools/ci/llm_bypass_census.py | LLM calls that bypass LLMRouter and so the egress proxy (own SDK client / raw Ollama POST); args/llm_bypass_census.txt may only shrink (census_growth). rpx-egr-05 | --check, --write, --json | Census report, exit 0/1 |
