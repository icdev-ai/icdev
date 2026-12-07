# [TEMPLATE: CUI // SP-CTI]

# CAC/PIV behind a trusted proxy (R5)

The SaaS API authenticates a CAC/PIV user from two request headers that the
TLS-terminating proxy sets after it has validated the client certificate:

| Header | Meaning |
|---|---|
| `X-Client-Cert-CN` | the certificate's Common Name, e.g. `DOE.JANE.Q.1234567890` |
| `X-Client-Cert-Serial` | the certificate serial, checked against the CRL |

They are ordinary headers, so a client that reaches the app directly can send any
value. Since R5 the app believes them **only** from the proxy:
`tools/security/trusted_proxy.py::client_cert` returns the CN and serial only when
**both** of these hold:

1. **The immediate peer is a declared proxy.** `request.remote_addr` (the TCP peer,
   never `X-Forwarded-For`) is in `args/trusted_proxies.yaml` (IPs or CIDRs).
2. **It presented the shared secret.** The request carries `X-ICDEV-Proxy-Secret`
   equal to `$ICDEV_PROXY_SHARED_SECRET`, compared in constant time.

Otherwise the certificate headers are ignored: no CAC login, and no
`SecurityContext.mtls_cn` on the dashboard. The reason is logged once per process
(`client-certificate headers ignored: …`).

## What a CAC deployment must configure

**On the app:**

```yaml
# args/trusted_proxies.yaml
trusted_proxies: [10.0.4.10]          # your proxy's address(es) as the app sees them
```

```bash
ICDEV_PROXY_SHARED_SECRET=<long random value>   # e.g. openssl rand -hex 32; keep it in your secret store
```

**On the proxy (nginx example):**

```nginx
# Strip anything the client sent, then set the values from the verified certificate.
proxy_set_header X-Client-Cert-CN     $ssl_client_s_dn_cn;   # or parse from $ssl_client_s_dn
proxy_set_header X-Client-Cert-Serial $ssl_client_serial;
proxy_set_header X-ICDEV-Proxy-Secret "<same value as ICDEV_PROXY_SHARED_SECRET>";
ssl_verify_client on;
```

`proxy_set_header` replaces a client-supplied header of the same name. Make sure
no other location or upstream forwards the client's own `X-Client-Cert-*` or
`X-ICDEV-Proxy-Secret`. The app must also not be reachable except through the
proxy. The two checks are defence in depth, not a substitute for network isolation.

## Upgrading

A deployment that relied on CAC/PIV header login before R5 must set **both**
settings above when it upgrades. With either one missing, CAC logins are refused
(fail closed) and the log says which check failed.

## Not covered here

SAML tenant selection (`saml_routes._resolve_tenant_id`) also reads `X-Tenant-ID`,
and equally a `?tenant_id=` query parameter. That tenant only selects which
tenant's IdP must vouch for the login. The assertion is then validated against that
tenant's IdP signature (`want_assertions_signed` defaults to true), so a forged
tenant gains nothing without that IdP's signature. It is therefore not gated by
this rule.
