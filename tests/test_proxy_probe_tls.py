# CUI // SP-CTI
"""The proxy probe speaks https to a TLS front door, verifying the NAME (rpx-ops-02).

Caddy's ``tls internal`` site is routed by hostname, so the probe connects to the
proxy's address but presents and verifies ``icdev.internal`` (SNI + Host) against
Caddy's local root. A real TLS server with a throwaway CA stands in for Caddy here.
"""
from __future__ import annotations

import datetime
import http.server
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tools.proxy import proxy_probe


def _cert(subject: str, issuer_key, issuer_name, key, *, ca: bool, sans=()):
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (x509.CertificateBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)]))
               .issuer_name(issuer_name)
               .public_key(key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now - datetime.timedelta(minutes=5))
               .not_valid_after(now + datetime.timedelta(hours=1))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
               # Python 3.13+ verifies with VERIFY_X509_STRICT: real CAs (Caddy's included)
               # carry key usage and key identifiers, so the stand-in must too
               .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=ca, crl_sign=ca,
                                            content_commitment=False, key_encipherment=False,
                                            data_encipherment=False, key_agreement=False,
                                            encipher_only=False, decipher_only=False), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
                              critical=False))
    if not ca:
        builder = builder.add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
                                        critical=False)
    if sans:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in sans]), critical=False)
    return builder.sign(issuer_key, hashes.SHA256())


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    d = tmp_path_factory.mktemp("pki")
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test local root")])
    ca = _cert("test local root", ca_key, ca_name, ca_key, ca=True)
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf = _cert("icdev.internal", ca_key, ca_name, leaf_key, ca=False, sans=("icdev.internal", "localhost"))
    (d / "root.crt").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (d / "leaf.pem").write_bytes(leaf.public_bytes(serialization.Encoding.PEM) + leaf_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    other_key = ec.generate_private_key(ec.SECP256R1())
    other_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "someone else")])
    (d / "other.crt").write_bytes(_cert("someone else", other_key, other_name, other_key, ca=True)
                                  .public_bytes(serialization.Encoding.PEM))
    return d


@pytest.fixture()
def tls_server(pki):
    hosts = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            hosts.append(self.headers.get("Host"))
            body = b'{"status": "ok"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(pki / "leaf.pem"))
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1], hosts
    server.shutdown()
    proxy_probe._TLS.update(port=None, name=None, context=None)


def _health(port, name, cafile):
    proxy_probe._TLS.update(port=port, name=name, context=proxy_probe.tls_context(str(cafile)))
    try:
        return proxy_probe.check_health("127.0.0.1", port)["status"]
    except OSError as exc:  # ssl.SSLError -- run() records it as a failed check
        return f"error:{type(exc).__name__}"


def test_https_to_the_address_verifies_the_name_and_sends_it_as_host(tls_server, pki):
    port, hosts = tls_server
    assert _health(port, "icdev.internal", pki / "root.crt") == "pass"
    assert hosts[-1] == f"icdev.internal:{port}"  # a TLS site is routed by name


def test_the_wrong_name_or_the_wrong_root_is_refused(tls_server, pki):
    port, _ = tls_server
    assert _health(port, "not-icdev.internal", pki / "root.crt").startswith("error:")
    assert _health(port, "icdev.internal", pki / "other.crt").startswith("error:")


def test_plain_http_to_a_tls_port_does_not_pass(tls_server):
    port, _ = tls_server
    proxy_probe._TLS.update(port=None, name=None, context=None)
    try:
        status = proxy_probe.check_health("127.0.0.1", port)["status"]
    except Exception:  # noqa: BLE001 -- a refused handshake is the expected outcome
        status = "error"
    assert status != "pass"


def test_cli_exits_2_when_the_root_cannot_be_loaded(tmp_path):
    assert proxy_probe.main(["--port", "1", "--tls", "--cafile", str(tmp_path / "missing.crt")]) == 2


# --- rpx-ops-03: the probe finds the front door itself ----------------------------


def test_discovery_prefers_the_admin_api_then_the_published_url(monkeypatch, tmp_path):
    from tools.proxy import caddy_port

    monkeypatch.setattr(caddy_port, "show", lambda admin, upstream: {"url": "https://icdev.internal:8834"})
    assert proxy_probe.discover("http://127.0.0.1:2019", "127.0.0.1:5050") == ("https://icdev.internal:8834", "caddy admin API")

    def down(admin, upstream):
        raise caddy_port.AdminUnreachable("down")

    monkeypatch.setattr(caddy_port, "show", down)
    url_file = tmp_path / "front_url"
    monkeypatch.setenv("ICDEV_FRONT_URL_FILE", str(url_file))
    with pytest.raises(LookupError):
        proxy_probe.discover("http://127.0.0.1:2019", "127.0.0.1:5050")
    url_file.write_text("https://icdev.internal:8811\n", encoding="utf-8")
    assert proxy_probe.discover("x", "y") == ("https://icdev.internal:8811", str(url_file))


def test_without_a_port_the_probe_uses_the_discovered_url_and_its_tls(monkeypatch, tls_server, pki):
    port, hosts = tls_server
    monkeypatch.setattr(proxy_probe, "discover", lambda admin, upstream: (f"https://icdev.internal:{port}", "test"))
    seen = {}

    def fake_run(host, p, upstream, expect_closed, api_key, tls=None):
        seen.update(port=p, tls_name=tls[0] if tls else None)
        return 0, []

    monkeypatch.setattr(proxy_probe, "run", fake_run)
    assert proxy_probe.main(["--cafile", str(pki / "root.crt")]) == 0
    assert seen == {"port": port, "tls_name": "icdev.internal"}  # https discovered -> TLS on, verified by name


def test_nothing_to_discover_exits_2(monkeypatch):
    def nothing(admin, upstream):
        raise LookupError("nothing published")

    monkeypatch.setattr(proxy_probe, "discover", nothing)
    assert proxy_probe.main([]) == 2
