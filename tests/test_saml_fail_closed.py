# CUI // SP-CTI
"""SAML refuses every assertion until digest-bound XML-DSig exists (R9a).

``tools/saas/auth/saml_auth.py`` did not implement XML signature verification:
  1. ``_validate_signature`` verified with the certificate EMBEDDED IN THE ASSERTION
     whenever the tenant had none configured (the default ``x509cert`` is ""), so an
     attacker who signed with their own key passed;
  2. there was no Reference/DigestValue check, so the signature did not bind the
     assertion's content (a lifted SignedInfo would vouch for an altered NameID);
  3. ``resolve_saml_config`` deep-merged tenant ``idp_config`` over the defaults, so a
     tenant could set ``want_assertions_signed: false`` and turn signing off;
  4. SignedInfo was checked as raw bytes, without canonicalization.
The SAML blueprint is mounted nowhere, so none of this was reachable -- this makes the
module fail CLOSED before anyone mounts it. R9b replaces the verifier with signxml
(pinned to the configured certificate, references bound to the Assertion ID); until
then ``SAML_VERIFICATION_READY`` is False and every assertion is refused.
"""
from __future__ import annotations

import base64
import datetime
import json
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

from tools.saas.auth import saml_auth as sa

ROOT = Path(__file__).resolve().parents[1]

UNSIGNED_RESPONSE = (
    b'<?xml version="1.0"?>'
    b'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" '
    b'xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" ID="_r1" Version="2.0" '
    b'IssueInstant="2024-01-01T00:00:00Z" InResponseTo="_req1">'
    b'<samlp:Status><samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/></samlp:Status>'
    b'<saml:Assertion ID="_a1" Version="2.0" IssueInstant="2024-01-01T00:00:00Z">'
    b'<saml:Issuer>https://idp.example</saml:Issuer>'
    b'<saml:Subject><saml:NameID>victim</saml:NameID></saml:Subject>'
    b'</saml:Assertion></samlp:Response>'
)


def _config(signed: bool):
    cfg = json.loads(json.dumps(sa.DEFAULT_SAML_CONFIG))
    cfg["security"]["want_assertions_signed"] = signed
    return cfg


@pytest.mark.parametrize("signed", [False, True])
def test_every_assertion_is_refused_until_verification_is_ready(signed):
    """Including the tenant-config case that used to accept an UNSIGNED assertion."""
    assert sa.SAML_VERIFICATION_READY is False
    b64 = base64.b64encode(UNSIGNED_RESPONSE).decode("ascii")
    with pytest.raises(sa.SAMLValidationError, match="R9"):
        sa.parse_saml_response(b64, _config(signed))


def _self_signed_assertion():
    """An assertion signed with an ATTACKER's key, carrying the attacker's cert."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "attacker")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(1)
            .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
            .sign(key, hashes.SHA256()))
    ds = "{" + sa.NS_DS + "}"
    assertion = Element("{" + sa.NS_SAML + "}Assertion", {"ID": "_a1"})
    sig = SubElement(assertion, ds + "Signature")
    signed_info = SubElement(sig, ds + "SignedInfo")
    SubElement(signed_info, ds + "Reference", {"URI": "#_a1"})
    sig_value = SubElement(sig, ds + "SignatureValue")
    x509_cert = SubElement(SubElement(SubElement(sig, ds + "KeyInfo"), ds + "X509Data"),
                           ds + "X509Certificate")
    x509_cert.text = base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()
    sig_value.text = base64.b64encode(
        key.sign(sa._xml_to_bytes(signed_info), padding.PKCS1v15(), hashes.SHA256())).decode()
    return assertion


def test_the_assertions_own_certificate_is_never_trusted(monkeypatch):
    """``_load_public_key_from_cert`` calls ``serialization.load_pem_x509_certificate``,
    which does not exist (it is ``cryptography.x509.load_pem_x509_certificate``), so
    today EVERY signature check raises and returns False -- the embedded-cert hole is
    closed only by that accident. With a working loader (the R9b fix, simulated here)
    it opened: the attacker's own certificate verified the attacker's own signature."""
    monkeypatch.setattr(sa, "_load_public_key_from_cert",
                        lambda pem: x509.load_pem_x509_certificate(pem.encode("utf-8")).public_key())
    cfg = _config(True)
    assert cfg["idp"]["x509cert"] == ""  # the default: no configured IdP certificate
    assert sa._validate_signature(_self_signed_assertion(), cfg) is False


class _Conn:
    def __init__(self, idp_config):
        self.idp_config = idp_config

    def execute(self, *_a, **_k):
        outer = self

        class _Cur:
            def fetchone(self):
                return {"idp_config": json.dumps(outer.idp_config)}
        return _Cur()

    def close(self):
        pass


def test_tenant_config_cannot_turn_signing_off(monkeypatch):
    monkeypatch.setattr("tools.db.storage.get_connection",
                        lambda *a, **k: _Conn({"security": {"want_assertions_signed": False}}))
    assert sa.resolve_saml_config("t1")["security"]["want_assertions_signed"] is True


def test_saml_is_mounted_nowhere_while_verification_is_not_ready():
    """Mounting saml_bp is a deliberate act that comes with R9b: it fails here until
    SAML_VERIFICATION_READY is True."""
    import ast

    mounts = []
    for top in ("tools", "apps"):
        for path in (ROOT / top).rglob("*.py"):
            rel = path.relative_to(ROOT).as_posix()
            if rel.endswith("saas/auth/saml_routes.py"):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError, ValueError):
                continue
            for node in ast.walk(tree):  # code, not comments or docstrings
                hit = ((isinstance(node, ast.ImportFrom) and (node.module or "").endswith("saml_routes"))
                       or (isinstance(node, ast.Import) and any(a.name.endswith("saml_routes") for a in node.names))
                       or (isinstance(node, ast.Name) and node.id == "saml_bp")
                       or (isinstance(node, ast.Attribute) and node.attr == "saml_bp"))
                if hit:
                    mounts.append(f"{rel}:{node.lineno}")
    # Not a skip: once R9b sets SAML_VERIFICATION_READY, mounting is simply allowed.
    assert sa.SAML_VERIFICATION_READY or mounts == [], (
        f"saml_bp is referenced (mounted?) while SAML verification is not ready: {mounts}")
