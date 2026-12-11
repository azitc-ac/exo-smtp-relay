"""Exchange Online als Quelle am SMTP-Eingang: Zertifikat, Mandant, Schleifenschutz.

Das Relay dient als Smarthost für Exchange Online (Connector „Partner“ → Relay). Drei Fragen, alle ohne
Exchange-Zugriff zu beantworten:

1. Kommt die Verbindung von Exchange Online? Exchange legt beim Einliefern ein Client-Zertifikat vor
   (CN=mail.protection.outlook.com, Aussteller DigiCert SHA2 Secure Server CA → DigiCert Global Root CA).
   OpenSSL prüft die Kette gegen `smtp_clientzert_wurzeln.pem`; hier wird nur der NAME bewertet
   (`zertifikat_von_exo`). Erkannt wird am Namen und an der Kette, nie an einem einzelnen Zertifikat:
   Microsoft wechselt es spätestens zum Ablauf (03.05.2027).
2. Kommt sie aus dem EIGENEN Mandanten? Die Microsoft-Adressbereiche teilen sich alle Mandanten; das
   Zertifikat sagt „aus Exchange Online“, nicht „aus diesem Mandanten“. Exchange stempelt auf dem
   eigenen Connector `X-MS-Exchange-CrossTenant-Id`; ein fremder Mandant kann unsere Kennung nicht setzen
   (`mandant_passt`). Fehlt der Kopf oder weicht er ab, wird abgewiesen.
3. Läuft die Post im Kreis (Relay → Exchange → Relay)? Das Relay stempelt, was es an Exchange übergibt
   (`schleifen_kopf`); trägt Post aus Exchange den Stempel dieser Installation, wird abgewiesen.

⚠️ Ein angefordertes Client-Zertifikat, das sich nicht prüfen lässt, BRICHT den TLS-Aufbau ab (Pythons ssl
kennt kein „anfordern, aber nur bewerten“). Deshalb wird es nur für Verbindungen angefordert, die keine
Geräte aus der Geräteliste sind (`zertifikat_anfordern`).
"""
from __future__ import annotations

import hashlib
import ssl
from email.parser import BytesHeaderParser
from pathlib import Path

import settings_store

EXO_NAME = "mail.protection.outlook.com"
WURZELN = Path(__file__).with_name("smtp_clientzert_wurzeln.pem")
MANDANT_KOPF = "X-MS-Exchange-CrossTenant-Id"
SCHLEIFEN_KOPF = "X-Relay-Durchlauf"


def zertifikat_von_exo(peercert) -> bool:
    """Ist das (von OpenSSL bereits gegen die Wurzeln geprüfte) Zertifikat das von Exchange Online?
    Exakter Name, kein Platzhalter — `*.mail.protection.outlook.com` steht zwar auch im Zertifikat, ist aber
    nicht der Name, auf den Exchange prüft."""
    if not peercert:
        return False
    sans = {v.lower() for k, v in peercert.get("subjectAltName", ()) if k == "DNS"}
    if EXO_NAME in sans:
        return True
    for rdn in peercert.get("subject", ()):
        for k, v in rdn:
            if k == "commonName" and v.lower() == EXO_NAME:
                return True
    return False


def peercert_der_sitzung(session):
    extra = getattr(session, "ssl", None) or {}
    try:
        return extra.get("peercert")
    except AttributeError:
        return None


def clientzert_anfordern(ctx: ssl.SSLContext) -> None:
    """Auf diesem Kontext ein Client-Zertifikat ANFORDERN (nicht verlangen) und gegen certifi plus die
    DigiCert-Wurzel prüfen."""
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:                                       # noqa: BLE001
        ctx.load_default_certs(ssl.Purpose.CLIENT_AUTH)
    ctx.load_verify_locations(cafile=str(WURZELN))
    ctx.verify_mode = ssl.CERT_OPTIONAL


def zertifikat_anfordern(ip: str) -> bool:
    """Soll beim STARTTLS ein Client-Zertifikat angefordert werden? Nicht für Geräte der Geräteliste:
    Ein Gerät mit eigenem, nicht prüfbarem Zertifikat soll nie am Handshake scheitern."""
    if not ip:
        return False
    import smtp_relay
    try:
        return not smtp_relay.ist_relay_quelle(ip)
    except Exception:                                       # noqa: BLE001
        return False


def eigener_mandant() -> str:
    return (settings_store.get("TENANT_ID") or "").strip().lower()


def _kopf(raw: bytes):
    """Nur der Kopfteil wird gelesen (Kosten unabhängig von der Größe der Nachricht)."""
    ende = raw.find(b"\r\n\r\n")
    ende = raw.find(b"\n\n") if ende < 0 else ende
    return BytesHeaderParser().parsebytes(raw if ende < 0 else raw[:ende])


def mandant_kennung(raw: bytes) -> str:
    try:
        kopf = _kopf(raw)
        return str(kopf.get(MANDANT_KOPF) or "").strip().lower()
    except Exception:                                       # noqa: BLE001
        return ""


def mandant_passt(raw: bytes) -> bool:
    """Trägt die Post die Kennung des EIGENEN Mandanten? Ohne eingestellte Mandanten-ID: nein."""
    eigen = eigener_mandant()
    return bool(eigen) and mandant_kennung(raw) == eigen


def _durchlauf_wert() -> str:
    eigen = eigener_mandant()
    return hashlib.sha256(("exo-relay-durchlauf:" + eigen).encode()).hexdigest()[:16]


def schleifen_kopf() -> bytes:
    """Der Stempel, den das Relay beim Übergeben an Exchange Online voranstellt."""
    return f"{SCHLEIFEN_KOPF}: {_durchlauf_wert()}\r\n".encode("ascii")


def ist_schleife(raw: bytes) -> bool:
    """Trägt die Post den Stempel dieser Installation (sie kam schon einmal durch das Relay)?"""
    try:
        kopf = _kopf(raw)
        return _durchlauf_wert() in [str(w).strip() for w in kopf.get_all(SCHLEIFEN_KOPF, [])]
    except Exception:                                       # noqa: BLE001
        return False
