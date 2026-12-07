# CUI // SP-CTI
"""Nothing authenticates from a client-supplied certificate header (R12).

``tools/pki/enforce.py`` was an mTLS "enforcement" middleware that nothing mounted. It
accepted a FULL client certificate from ``X-Client-Cert`` / ``X-SSL-Client-Cert``
request headers and treated a valid one as proof of identity -- but a certificate is
public, so presenting one proves nothing (possession of the private key is proved by
the TLS handshake, which a header cannot carry). It also failed OPEN: with no CA file
configured it let every request through. Dead code with a ready-made bypass for the
next caller, so it is deleted (reviewer recommendation, owner's standing acceptance).
CAC/PIV identity from the TLS proxy goes through ``tools.security.trusted_proxy`` (R5).
This pins that no module reads a full-certificate header or WSGI environ key again.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CERT_HEADERS = {"X-Client-Cert", "X-SSL-Client-Cert", "X-Forwarded-Client-Cert", "SSL_CLIENT_CERT"}


def test_the_dead_mtls_middleware_is_gone():
    assert not (ROOT / "tools" / "pki" / "enforce.py").exists()
    assert not (ROOT / "icdev" / "tools" / "pki" / "enforce.py").exists()


def test_no_module_reads_a_full_certificate_header():
    offenders = []
    for top in ("tools", "apps"):
        for path in (ROOT / top).rglob("*.py"):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError, ValueError):
                continue
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "get" and node.args
                        and isinstance(node.args[0], ast.Constant)
                        and node.args[0].value in CERT_HEADERS):
                    offenders.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
    assert offenders == [], offenders


def test_no_stale_references_remain():
    for rel in ("args/integrity_config.yaml", "args/self_root_census.txt",
                "tools/manifest/registration-sweep-i14.md"):
        assert "pki/enforce.py" not in (ROOT / rel).read_text(encoding="utf-8"), rel
