"""Testzertifikate: von einer Test-CA ausgestellt (Aussteller ≠ Subjekt) — seit 0.2.67 nimmt das Relay
keine selbstsignierten mehr an und entfernt sie beim Start (tls_cert.altlast_entfernen)."""
from __future__ import annotations

import datetime as _dt


def _schluessel():
    from cryptography.hazmat.primitives.asymmetric import rsa
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def erzeugen(*namen: str, tage: int = 90, selbst: bool = False) -> tuple[bytes, bytes, object, object]:
    """(cert_pem, key_pem, cert, key). `selbst=True` erzeugt ein selbstsigniertes (für Gegenproben)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import NameOID
    namen = [n for n in namen if n] or ["relay.firma.de"]
    jetzt = _dt.datetime.now(_dt.timezone.utc)
    key = _schluessel()
    subjekt = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, namen[0][:64])])
    if selbst:
        aussteller, signierer = subjekt, key
    else:
        aussteller = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Test-CA"),
                                x509.NameAttribute(NameOID.COMMON_NAME, "Test-CA R1")])
        signierer = _schluessel()
    cert = (x509.CertificateBuilder()
            .subject_name(subjekt).issuer_name(aussteller)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(jetzt - _dt.timedelta(minutes=5))
            .not_valid_after(jetzt + _dt.timedelta(days=tage))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in namen]), critical=False)
            .sign(signierer, hashes.SHA256()))
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    return cert_pem, key_pem, cert, key


def ablegen(*namen: str, tage: int = 90, selbst: bool = False) -> dict:
    """Wie eine Ausstellung: über den einen Schreibweg (tls_cert._schreiben). Gibt tls_cert.info()."""
    import tls_cert
    cert_pem, key_pem, _c, _k = erzeugen(*namen, tage=tage, selbst=selbst)
    tls_cert._schreiben(cert_pem, key_pem)
    return tls_cert.info()


def pfx(*namen: str, passwort: str = "", selbst: bool = False) -> bytes:
    from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, NoEncryption, pkcs12
    _cp, _kp, cert, key = erzeugen(*namen, selbst=selbst)
    enc = BestAvailableEncryption(passwort.encode()) if passwort else NoEncryption()
    return pkcs12.serialize_key_and_certificates(b"t", key, cert, None, enc)
