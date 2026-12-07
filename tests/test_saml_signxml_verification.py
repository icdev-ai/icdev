# CUI // SP-CTI
"""SAML assertions are verified with real XML-DSig, pinned to the IdP's certificate (R9b).

R9a (#2721) made ``tools/saas/auth/saml_auth.py`` refuse every assertion because it did
not implement XML signature verification (it trusted the assertion's own certificate,
never checked the Reference digest, skipped canonicalization, and could not even load a
certificate). R9b replaces it with ``signxml.XMLVerifier``:

* pinned to the tenant's CONFIGURED IdP certificate -- no configured cert, no login;
  an assertion signed by any other key is refused, whatever certificate it embeds;
* digest-bound and canonicalized by signxml, so altering the signed content fails;
* identity is read ONLY from the element signxml verified (``signed_xml``), so an
  unsigned Assertion inserted next to a signed one (signature wrapping) is never used;
* the assertion's ``Issuer`` must be the IdP's ``entity_id``, and ``Conditions`` (time
  window + audience) are REQUIRED, not optional.
These tests sign real assertions with a test IdP key and try each attack.
"""
from __future__ import annotations

import base64
import copy
import datetime
import json
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import signxml
from lxml import etree

from tools.saas.auth import saml_auth as sa

SAML = "urn:oasis:names:tc:SAML:2.0:assertion"
SAMLP = "urn:oasis:names:tc:SAML:2.0:protocol"
IDP_ENTITY = "https://idp.example.mil"


def _keypair(cn):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=1)).sign(key, hashes.SHA256()))
    return (key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()),
            cert.public_bytes(serialization.Encoding.PEM))


IDP_KEY, IDP_CERT = _keypair("idp")
ATTACKER_KEY, ATTACKER_CERT = _keypair("attacker")


def _config(cert=IDP_CERT):
    cfg = json.loads(json.dumps(sa.DEFAULT_SAML_CONFIG))
    cfg["idp"]["entity_id"] = IDP_ENTITY
    cfg["idp"]["x509cert"] = cert.decode() if cert else ""
    cfg["security"]["want_assertions_signed"] = True
    return cfg


_SP_ENTITY = object()


def _assertion(name_id="alice@agency.mil", issuer=IDP_ENTITY, with_conditions=True, aid="_a1",
               in_response_to=None, audience=_SP_ENTITY, valid_from=-1, valid_until=5,
               not_on_or_after=None):
    now = datetime.datetime.now(datetime.timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    a = etree.Element(f"{{{SAML}}}Assertion", ID=aid, Version="2.0", IssueInstant=now.strftime(fmt),
                      nsmap={"saml": SAML})
    etree.SubElement(a, f"{{{SAML}}}Issuer").text = issuer
    subj = etree.SubElement(a, f"{{{SAML}}}Subject")
    etree.SubElement(subj, f"{{{SAML}}}NameID").text = name_id
    if in_response_to:
        sc = etree.SubElement(subj, f"{{{SAML}}}SubjectConfirmation",
                              Method="urn:oasis:names:tc:SAML:2.0:cm:bearer")
        etree.SubElement(sc, f"{{{SAML}}}SubjectConfirmationData", InResponseTo=in_response_to)
    if with_conditions:
        attrs = {"NotBefore": (now + datetime.timedelta(minutes=valid_from)).strftime(fmt)}
        if not_on_or_after != "omit":
            attrs["NotOnOrAfter"] = not_on_or_after or (now + datetime.timedelta(minutes=valid_until)).strftime(fmt)
        cond = etree.SubElement(a, f"{{{SAML}}}Conditions", **attrs)
        if audience is not None:
            aud = etree.SubElement(etree.SubElement(cond, f"{{{SAML}}}AudienceRestriction"), f"{{{SAML}}}Audience")
            aud.text = _config()["sp"]["entity_id"] if audience is _SP_ENTITY else audience
    return a


def _sign(assertion, key=IDP_KEY, cert=IDP_CERT):
    # Exclusive c14n, as SAML IdPs use: the signed Assertion is then embedded in a
    # Response whose namespace declarations must not change its digest.
    return signxml.XMLSigner(method=signxml.methods.enveloped,
                             signature_algorithm="rsa-sha256", digest_algorithm="sha256",
                             c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#").sign(
        assertion, key=key, cert=cert.decode(), reference_uri=assertion.get("ID"))


def _response(*assertions):
    r = etree.Element(f"{{{SAMLP}}}Response", ID="_r1", Version="2.0", nsmap={"samlp": SAMLP, "saml": SAML})
    st = etree.SubElement(r, f"{{{SAMLP}}}Status")
    etree.SubElement(st, f"{{{SAMLP}}}StatusCode", Value="urn:oasis:names:tc:SAML:2.0:status:Success")
    for a in assertions:
        r.append(a)
    return base64.b64encode(etree.tostring(r)).decode()


@pytest.fixture(autouse=True)
def _replay_store(tmp_path, monkeypatch):
    """A fresh replay cache per test, created by the migration's own up()."""
    import importlib.util
    from tools.db.storage import get_connection
    db = str(tmp_path / "replay.db")
    mig = next((Path(__file__).resolve().parents[1] / "tools" / "db" / "migrations").glob("*_saml_replay_cache"))
    spec = importlib.util.spec_from_file_location("replay_up", mig / "up.py")
    up = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(up)
    up.up(get_connection(db_path=db))
    monkeypatch.setattr(sa, "_replay_conn", lambda: get_connection(db_path=db))


def test_verification_is_ready():
    assert sa.SAML_VERIFICATION_READY is True


def test_a_genuine_signed_assertion_is_accepted():
    result = sa.parse_saml_response(_response(_sign(_assertion())), _config())
    assert result["valid"] is True and result["name_id"] == "alice@agency.mil"


def test_no_configured_idp_certificate_means_no_login():
    with pytest.raises(sa.SAMLValidationError):
        sa.parse_saml_response(_response(_sign(_assertion())), _config(cert=None))


def test_an_assertion_signed_by_another_key_is_refused_whatever_cert_it_embeds():
    forged = _sign(_assertion(name_id="victim@agency.mil"), key=ATTACKER_KEY, cert=ATTACKER_CERT)
    with pytest.raises(sa.SAMLValidationError):
        sa.parse_saml_response(_response(forged), _config())


def test_altering_signed_content_breaks_the_signature():
    signed = _sign(_assertion())
    signed.find(f".//{{{SAML}}}NameID").text = "victim@agency.mil"
    with pytest.raises(sa.SAMLValidationError):
        sa.parse_saml_response(_response(signed), _config())


def test_an_unsigned_assertion_is_refused_even_if_tenant_config_says_unsigned_is_fine():
    cfg = _config()
    cfg["security"]["want_assertions_signed"] = False
    with pytest.raises(sa.SAMLValidationError):
        sa.parse_saml_response(_response(_assertion()), cfg)


def test_signature_wrapping_never_yields_the_unsigned_identity():
    """An unsigned Assertion naming the victim, placed before a genuinely signed one."""
    evil = _assertion(name_id="victim@agency.mil", aid="_evil")
    good = _sign(_assertion(name_id="alice@agency.mil"))
    try:
        result = sa.parse_saml_response(_response(evil, copy.deepcopy(good)), _config())
    except sa.SAMLValidationError:
        return  # refusing is fine
    assert result["name_id"] == "alice@agency.mil"


def test_the_issuer_must_be_the_configured_idp():
    signed = _sign(_assertion(issuer="https://some-other-idp.example"))
    with pytest.raises(sa.SAMLValidationError, match="Issuer"):
        sa.parse_saml_response(_response(signed), _config())


def test_conditions_are_required():
    signed = _sign(_assertion(with_conditions=False))
    with pytest.raises(sa.SAMLValidationError, match="Conditions"):
        sa.parse_saml_response(_response(signed), _config())


def test_signxml_is_a_declared_dependency():
    root = Path(__file__).resolve().parents[1]
    assert "signxml" in (root / "requirements.txt").read_text(encoding="utf-8")


# -- replay protection and strict conditions (reviewer, before READY) --------

def test_replaying_the_same_signed_assertion_is_refused():
    response = _response(_sign(_assertion(aid="_once")))
    assert sa.parse_saml_response(response, _config())["name_id"] == "alice@agency.mil"
    with pytest.raises(sa.SAMLValidationError, match="replay"):
        sa.parse_saml_response(response, _config())


def test_an_expired_assertion_is_refused():
    with pytest.raises(sa.SAMLValidationError, match="expired"):
        sa.parse_saml_response(_response(_sign(_assertion(valid_from=-20, valid_until=-10))), _config())


def test_a_not_yet_valid_assertion_is_refused():
    with pytest.raises(sa.SAMLValidationError, match="not yet valid"):
        sa.parse_saml_response(_response(_sign(_assertion(valid_from=10, valid_until=20))), _config())


@pytest.mark.parametrize("noa", ["omit", "not-a-time"])
def test_a_missing_or_unparseable_expiry_is_refused(noa):
    with pytest.raises(sa.SAMLValidationError, match="NotOnOrAfter"):
        sa.parse_saml_response(_response(_sign(_assertion(not_on_or_after=noa))), _config())


@pytest.mark.parametrize("audience", ["https://some-other-sp.example", None])
def test_the_wrong_or_missing_audience_is_refused(audience):
    with pytest.raises(sa.SAMLValidationError, match="Audience"):
        sa.parse_saml_response(_response(_sign(_assertion(audience=audience))), _config())


def test_an_sp_initiated_response_consumes_its_request_once():
    sa.register_authn_request("_req-1")
    first = _response(_sign(_assertion(aid="_a-first", in_response_to="_req-1")))
    assert sa.parse_saml_response(first, _config())["name_id"] == "alice@agency.mil"
    again = _response(_sign(_assertion(aid="_a-second", in_response_to="_req-1")))
    with pytest.raises(sa.SAMLValidationError, match="InResponseTo"):
        sa.parse_saml_response(again, _config())


def test_an_unknown_in_response_to_is_refused():
    with pytest.raises(sa.SAMLValidationError, match="InResponseTo"):
        sa.parse_saml_response(_response(_sign(_assertion(in_response_to="_never-sent"))), _config())


def test_the_login_route_registers_its_request():
    src = (Path(__file__).resolve().parents[1] / "tools" / "saas" / "auth" / "saml_routes.py").read_text(
        encoding="utf-8")
    assert 'register_authn_request(req["id"])' in src

