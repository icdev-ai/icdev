# CUI // SP-CTI
"""CAC/PIV certificate headers are believed only from the trusted proxy (R5).

``tools/saas/auth/middleware.py::_extract_credentials`` authenticated a CAC/PIV user
from ``X-Client-Cert-CN`` (and CRL-checked ``X-Client-Cert-Serial``) -- headers the
TLS-terminating proxy is SUPPOSED to set after validating the client certificate,
but which any client can send. Nothing checked that the request came through that
proxy, so anyone who could reach the SaaS API directly could log in as any CAC user
whose CN they knew (DoD CNs are ``LAST.FIRST.MIDDLE.EDIPI``). The dashboard copied the
same header into ``SecurityContext.mtls_cn``.

Now ``tools.security.trusted_proxy.client_cert`` is the only reader. It returns the
CN/serial only when BOTH hold:
  (a) the immediate peer (``request.remote_addr`` -- never X-Forwarded-For) is in
      ``args/trusted_proxies.yaml`` (empty by default);
  (b) the request carries ``X-ICDEV-Proxy-Secret`` equal to ``$ICDEV_PROXY_SHARED_SECRET``
      (constant-time compare; unset means never).
Otherwise the cert headers are ignored (fail closed), logged once per reason.
Operator decision 2026-12-06 (trusted proxy) + the reviewer's recommendation
(address AND secret), under the operator's standing acceptance.
"""
from __future__ import annotations

import ast
import ipaddress
import logging
from pathlib import Path

import pytest
import yaml
from flask import Flask

from tools.security import trusted_proxy as tp

ROOT = Path(__file__).resolve().parents[1]
PROXY = "10.0.0.5"
SECRET = "s3cret-proxy-token"
CERT = {"X-Client-Cert-CN": "DOE.JANE.Q.1234567890", "X-Client-Cert-Serial": "ABC123"}

app = Flask(__name__)


@pytest.fixture(autouse=True)
def _config(monkeypatch):
    monkeypatch.setattr(tp, "trusted_proxies", lambda path=None: (ipaddress.ip_network("10.0.0.0/24"),))
    monkeypatch.setenv(tp.PROXY_SECRET_ENV, SECRET)
    tp._LOGGED.clear()


def _cert(peer, headers):
    with app.test_request_context(headers=headers, environ_base={"REMOTE_ADDR": peer}):
        from flask import request
        return tp.client_cert(request)


def _creds(peer, headers):
    from tools.saas.auth import middleware as saas_mw
    with app.test_request_context(headers=headers, environ_base={"REMOTE_ADDR": peer}):
        from flask import request
        return saas_mw._extract_credentials(request)


def test_a_direct_request_with_forged_cert_headers_is_unauthenticated():
    assert _creds("203.0.113.9", CERT) is None
    assert _cert("203.0.113.9", CERT) == (None, None)


def test_the_trusted_proxy_with_the_right_secret_authenticates():
    creds = _creds(PROXY, {**CERT, tp.PROXY_SECRET_HEADER: SECRET})
    assert creds == {"method": "cac_piv", "cn": CERT["X-Client-Cert-CN"], "serial": "ABC123"}


@pytest.mark.parametrize("secret", [None, "", "wrong", SECRET + "x"])
def test_the_trusted_proxy_with_a_wrong_or_missing_secret_is_refused(secret):
    headers = dict(CERT)
    if secret is not None:
        headers[tp.PROXY_SECRET_HEADER] = secret
    assert _creds(PROXY, headers) is None


def test_an_untrusted_peer_with_the_right_secret_is_refused():
    assert _creds("203.0.113.9", {**CERT, tp.PROXY_SECRET_HEADER: SECRET}) is None


def test_x_forwarded_for_is_never_the_peer():
    headers = {**CERT, tp.PROXY_SECRET_HEADER: SECRET, "X-Forwarded-For": PROXY}
    assert _creds("203.0.113.9", headers) is None


def test_no_configured_secret_means_never(monkeypatch):
    monkeypatch.delenv(tp.PROXY_SECRET_ENV, raising=False)
    assert _creds(PROXY, {**CERT, tp.PROXY_SECRET_HEADER: ""}) is None


@pytest.mark.parametrize("blank", [" ", "   ", "\t", " \t "])
def test_a_whitespace_secret_is_unset_and_never_matches(monkeypatch, blank):
    """Reviewer, round 10: the same whitespace on both sides used to match."""
    monkeypatch.setenv(tp.PROXY_SECRET_ENV, blank)
    assert _creds(PROXY, {**CERT, tp.PROXY_SECRET_HEADER: blank}) is None


def test_the_secret_is_compared_stripped():
    """A real secret with surrounding whitespace on either side still matches."""
    assert _creds(PROXY, {**CERT, tp.PROXY_SECRET_HEADER: f"  {SECRET}\t"})["cn"] == CERT["X-Client-Cert-CN"]


def test_the_shipped_default_trusts_no_proxy():
    data = yaml.safe_load((ROOT / "args" / "trusted_proxies.yaml").read_text(encoding="utf-8"))
    assert data["trusted_proxies"] == []
    twin = ROOT / "icdev" / "data" / "args" / "trusted_proxies.yaml"
    assert twin.read_bytes() == (ROOT / "args" / "trusted_proxies.yaml").read_bytes()


@pytest.mark.parametrize("text,expected", [
    (None, ()), ("trusted_proxies: [10.0.0.5]\n", ("10.0.0.5/32",)),
    ("trusted_proxies: [10.0.0.0/24, '::1']\n", ("10.0.0.0/24", "::1/128")),
    ("trusted_proxies: [not-an-ip]\n", ()), ("trusted_proxies: 10.0.0.5\n", ()), ("[[\n", ()),
], ids=["missing", "one_ip", "cidr_and_v6", "bad_ip", "not_a_list", "yaml_error"])
def test_the_list_loader_fails_closed(tmp_path, monkeypatch, text, expected):
    monkeypatch.undo()  # the real loader
    path = tmp_path / "tp.yaml"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    assert tuple(str(n) for n in tp.trusted_proxies(path)) == expected


def test_a_refusal_is_logged_once_per_reason(caplog):
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            _cert("203.0.113.9", CERT)
    assert sum("untrusted peer" in r.getMessage() for r in caplog.records) == 1


def test_the_dashboard_mtls_cn_copy_is_held_to_the_same_rule():
    from flask import g, request
    from tools.security.security_context import _extract_from_flask_g

    for peer, headers, expected in ((("203.0.113.9"), CERT, None),
                                    (PROXY, {**CERT, tp.PROXY_SECRET_HEADER: SECRET}, CERT["X-Client-Cert-CN"])):
        with app.test_request_context(headers=headers, environ_base={"REMOTE_ADDR": peer}):
            g.current_user = {"id": "u1", "role": "pm", "clearance_level": "CUI"}
            assert _extract_from_flask_g().mtls_cn == expected
            assert request  # context is live


def test_no_other_module_reads_the_cert_headers():
    offenders = []
    for path in (ROOT / "tools").rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if rel == "tools/security/trusted_proxy.py":
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            continue
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "get" and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and node.args[0].value in ("X-Client-Cert-CN", "X-Client-Cert-Serial")):
                offenders.append(f"{rel}:{node.lineno}")
    assert offenders == [], offenders
