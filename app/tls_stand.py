"""Welches TLS-Zertifikat liegt auf der Platte, welches bedient der Listener?

Jeder Weg zum Zertifikat (DNS-01 von Hand und über die API, HTTP-01 per certbot,
PFX-Import) schreibt nur die Datei `config.SMTP_TLS_CERT`. Web-UI und
SMTP-Listener lesen sie beim START — das neue Zertifikat wirkt erst nach einem
Neustart.

Bis v1.13.16 erfuhr der Betreiber das allein aus der Antwort des Aufrufs, der
das Zertifikat ausgestellt hatte. Riss genau diese Antwort ab (Safari setzte die
Seite während der Ausstellung aus: „Netzwerkfehler: Load failed“, obwohl der
Server 200 geschrieben hatte), sah er einen Fehler, und das alte Zertifikat
blieb unbemerkt in Betrieb. Deshalb hier EINE Quelle für den Stand, die nicht an
einer einzelnen Antwort hängt: die Seite fragt sie nach einem abgerissenen
Abruf und beim Laden ab, und die Aufgabe „Neustart für das neue TLS-Zertifikat“
(aufgaben.py über abnahme._tls_neustart) liest dieselbe Funktion.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import config

log = logging.getLogger(__name__)

# Fingerabdruck des Zertifikats, mit dem die Web-UI gestartet ist:
#   None  = nicht gemerkt (Tests, Werkzeuge außerhalb des Dienstes) → keine Aussage
#   ""    = ohne TLS gestartet (beim Start lag kein Zertifikat vor)
#   "<hex>" = SHA-256 des Blattzertifikats (DER)
_geladen: str | None = None


def fingerabdruck(pfad: str | Path) -> str:
    """SHA-256 (hex) des ersten Zertifikats der Datei, "" wenn nicht lesbar."""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        c = x509.load_pem_x509_certificate(Path(pfad).read_bytes())
        return hashlib.sha256(c.public_bytes(serialization.Encoding.DER)).hexdigest()
    except Exception:                                        # noqa: BLE001
        return ""


def merken_beim_start(mit_tls: bool) -> None:
    """Von main._run_webui VOR uvicorn.run gerufen — mit dem Stand, den uvicorn lädt."""
    global _geladen
    _geladen = fingerabdruck(config.SMTP_TLS_CERT) if mit_tls else ""
    log.info("TLS-Stand beim Start: %s", _geladen[:16] if _geladen else "ohne TLS")


def _datei() -> dict | None:
    pfad = Path(config.SMTP_TLS_CERT)
    if not pfad.exists():
        return None
    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        c = x509.load_pem_x509_certificate(pfad.read_bytes())
        try:
            namen = c.extensions.get_extension_for_class(
                x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        except x509.ExtensionNotFound:
            namen = [a.value for a in c.subject.get_attributes_for_oid(NameOID.COMMON_NAME)]
        aussteller = ", ".join(str(a.value) for a in c.issuer
                               if a.oid in (NameOID.ORGANIZATION_NAME, NameOID.COMMON_NAME))
        return {"namen": list(namen), "not_after": c.not_valid_after_utc.isoformat(),
                "aussteller": aussteller,
                # Let's-Encrypt-Staging nennt sich im Aussteller „(STAGING)“.
                "staging": "STAGING" in aussteller.upper(),
                "fingerabdruck": fingerabdruck(pfad)}
    except Exception as exc:                                 # noqa: BLE001
        return {"fehler": str(exc)[:150]}


def stand() -> dict:
    """{datei, geladen, neustart_noetig}. `neustart_noetig` nur, wenn der Stand
    beim Start bekannt ist und eine lesbare Datei davon abweicht."""
    datei = _datei()
    fp = (datei or {}).get("fingerabdruck") or ""
    noetig = _geladen is not None and bool(fp) and fp != _geladen
    return {"datei": datei, "geladen": _geladen, "neustart_noetig": noetig}
