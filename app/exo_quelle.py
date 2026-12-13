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


def schleifen_anzahl(raw: bytes) -> int:
    """Wie oft trägt die Post den Stempel dieser Installation? Jeder Weg zu Exchange Online fügt einen hinzu."""
    try:
        kopf = _kopf(raw)
        return sum(1 for w in kopf.get_all(SCHLEIFEN_KOPF, []) if str(w).strip() == _durchlauf_wert())
    except Exception:                                       # noqa: BLE001
        return 0


def ist_schleife(raw: bytes, aus_exo: bool = False) -> bool:
    """Ist das eine Mailschleife (die Post kam schon durch das Relay und darf nicht noch einmal hinein)?

    EINE Rückkehr ist erlaubt, und zwar nur über die Annahme von Exchange Online (`aus_exo`): Ein Gerät sendet
    über eine Domänenroute nach Exchange, ein weiterer Dienst dort (etwa ein Signaturdienst) behält die Kopfzeilen
    samt Stempel und gibt die Post über Exchange an das Relay zurück. Diese Post geht dann nur noch per Direktversand
    hinaus, nie wieder nach Exchange. Jede weitere Rückkehr (zwei Stempel) und jede Post mit Stempel von einem
    anderen Weg ist eine Schleife."""
    n = schleifen_anzahl(raw)
    return n >= 2 or (n == 1 and not aus_exo)


# ── Annahme von Post aus Exchange Online ─────────────────────────────────────

def annahme_aktiv() -> bool:
    """Ist die Annahme von Exchange Online eingeschaltet (Einstellung, nur Docker) UND die Mandanten-ID bekannt?
    Ohne Mandanten-ID wäre das Mandantengate immer zu."""
    import nur_docker
    return bool(settings_store.get("EXO_SMARTHOST_ANNAHME")) and bool(eigener_mandant()) and nur_docker.aktiv()


def quelle_exo(session) -> bool:
    """Kommt diese Sitzung von Exchange Online? Annahme an und ein von OpenSSL geprüftes Client-Zertifikat mit dem
    Namen von Exchange Online. Ohne STARTTLS oder ohne Zertifikat: nein (dann gilt alles wie für Fremde)."""
    try:
        return annahme_aktiv() and zertifikat_von_exo(peercert_der_sitzung(session))
    except Exception:                                       # noqa: BLE001
        return False


def pruefe(absender: str, empfaenger: list[str], mandant_ok: bool = False) -> tuple[bool, str, str]:
    """Darf diese Post aus Exchange Online hinaus? → (erlaubt, Protokollgrund, SMTP-Antwort).

    Absender: der UMSCHLAG (MAIL FROM) muss eine Domäne des Mandanten tragen. Der Kopf-From zählt nicht:
    Exchange leitet Weiterleitungen mit SRS um — der Umschlag nennt dann die Mandantendomäne, der Kopf-From bleibt
    extern. Grenze: DMARC beim Empfänger richtet sich nach dem Kopf-From, die DKIM-Signatur des Relays trägt die
    Mandantendomäne.
    Leerer Umschlag-Absender (MAIL FROM:<>: Unzustellbarkeitsberichte, Zustellbestätigungen, Abwesenheitsnotizen, die
    Testmail der Connector-Prüfung): nur mit Nachweis des Mandanten (`mandant_ok`, vom Aufrufer nach `mandant_passt`
    gesetzt; die Sitzung kommt dann schon nachweislich von Exchange Online). Ohne Nachweis bleibt es bei 550.
    Empfänger: nur externe. Ein Ziel im Mandanten würde zu Exchange zurücklaufen; das Relay stellt hier nie an
    Exchange Online zu."""
    import direktweg
    import exo_mailboxes
    import smtp_relay
    absender = (absender or "").strip().lower()
    if absender == "<>":
        absender = ""
    domain = absender.rsplit("@", 1)[-1] if "@" in absender else ""
    eigene = smtp_relay._eigene_domaenen()
    leer_erlaubt = not absender and mandant_ok is True
    if domain not in eigene and not leer_erlaubt:
        return (False, f"Exchange-Annahme abgelehnt — Umschlag-Absenderdomäne {domain or '(leer)'} gehört nicht zum Mandanten",
                "550 5.7.1 Absenderdomäne gehört nicht zum Mandanten")
    adressen = exo_mailboxes.known_addresses()
    if not adressen:
        return (False, "Exchange-Annahme abgelehnt — die Postfachliste ist (noch) nicht bekannt",
                "451 4.3.2 Relay temporär nicht verfügbar")
    for r in empfaenger:
        ziel = (r or "").strip().lower()
        if smtp_relay.ist_intern(ziel, adressen) or ziel.rsplit("@", 1)[-1] in eigene:
            return (False, f"Exchange-Annahme abgelehnt — Empfänger {r} gehört zum Mandanten (würde zu Exchange zurücklaufen)",
                    "550 5.7.1 Empfänger im Mandanten werden nicht über den Smarthost zugestellt")
    if not direktweg.bereit():
        return (False, f"Exchange-Annahme zurückgestellt — Direktversand nicht bereit ({direktweg.sperre()})",
                "451 4.4.1 Direktversand nicht bereit, bitte später erneut versuchen")
    return True, "", ""


def zustand() -> dict:
    """Für die Oberfläche: Schalter, Voraussetzungen und Zähler der letzten 30 Tage."""
    import bilanz
    import direktweg
    import nur_docker
    st = bilanz.stand()
    mandant = bool(eigener_mandant())
    sperre = ""
    if not nur_docker.aktiv():
        sperre = nur_docker.MELDUNG
    elif not mandant:
        sperre = "Die Mandanten-ID (Tenant-ID) ist noch nicht bekannt — erst die Exchange-Anbindung einrichten."
    return {"aktiv": bool(settings_store.get("EXO_SMARTHOST_ANNAHME")), "docker": nur_docker.aktiv(),
            "mandant": mandant, "sperre": sperre, "direkt_bereit": direktweg.bereit(),
            "angenommen": st.get("exo_angenommen", 0), "abgewiesen": st.get("exo_abgewiesen", 0)}


def speichern(aktiv: bool) -> dict:
    """Schalter setzen. Einschalten nur in Docker und mit bekannter Mandanten-ID (sonst wäre das Mandantengate zu)."""
    import nur_docker
    nur_docker.pruefen()
    if aktiv and not eigener_mandant():
        raise ValueError("Die Mandanten-ID (Tenant-ID) ist noch nicht bekannt — ohne sie ließe sich Post aus dem "
                         "eigenen Mandanten nicht von fremder unterscheiden.")
    settings_store.update({"EXO_SMARTHOST_ANNAHME": bool(aktiv)})
    return zustand()
