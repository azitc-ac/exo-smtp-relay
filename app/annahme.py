"""Nimmt das Relay gerade Post an? — die Antwort für die Oberfläche.

Keine eigene Rechnung: gefragt werden dieselben Funktionen und Werte, die auch der Eingang benutzt (handler.py):
Vorfilter `smtp_acl.erlaubt`, Geräteliste `smtp_relay.ist_relay_quelle`, Postfachliste, Rückweg `smarthost.fehlt`,
dazu die Wege ohne Geräteliste (Login auf 587, Exchange Online als Absender). Nur gelesen: kein Netzaufruf, kein
gelerntes Gerät, kein Zähler. tests/test_ui_g_fehler.py hält die Aussage gegen die Antworten des echten Eingangs.

NICHT geprüft: ob Exchange die Post am Ende nimmt (Verbindung, Connector). Das zeigen „Verbindung testen“,
die Testmail und das Band „Zustellfehler“."""
from __future__ import annotations

import exo_mailboxes
import relay_hosts
import settings_store
import smarthost
import smtp_acl
import smtp_relay

# Kennung → (Zustand der Statuszeile, Grund, Name und Ziel des Verweises)
GRUENDE = {
    "aus": ("warnung", "Es ist ausgeschaltet", "", ""),
    "netze": ("fehler", "Bei „Erlaubte Netze“ steht nichts", "", ""),
    "geraete": ("warnung", "Noch kein Gerät ist freigegeben", "Geräteliste", "/relay"),
    "geraete_netz": ("fehler", "Kein freigegebenes Gerät liegt in den „Erlaubten Netzen“", "Geräteliste", "/relay"),
    "adressen": ("fehler", "Keine Postfachadressen sind bekannt", "Adressquelle", "/einstellungen#adressen"),
    "rueckweg": ("fehler", "Die Zustellung an Exchange Online ist nicht eingerichtet", "Zustellung an Exchange", "/einstellungen#rueckweg"),
}


def _geraete_grund() -> str:
    """Was die Einlieferung durch Geräte (Port 25) verhindert; leer, wenn mindestens eines darf."""
    if not settings_store.get("SMTP_RELAY_ENABLED"):
        return "aus"
    if not settings_store.get(smtp_acl.SCHLUESSEL):
        return "netze"
    # Gesperrte auslassen: ist_relay_quelle() schriebe für jedes eine Abweisung ins Protokoll.
    offen = [g["ip"] for g in relay_hosts.liste() if not g["gesperrt"]]
    if any(smtp_acl.erlaubt(ip) and smtp_relay.ist_relay_quelle(ip) for ip in offen):
        return ""
    if smtp_relay.lernmodus_bis() and smtp_relay._lernbereiche():
        return ""                                             # der Lernmodus nimmt neue Geräte auf
    return "geraete_netz" if offen else "geraete"


def _andere_wege() -> list[str]:
    """Wege, die weder Schalter noch Geräteliste noch erlaubte Netze brauchen."""
    import direktweg
    import exo_quelle
    import sende_identitaeten
    import tls_cert
    wege = []
    if settings_store.get("SUBMISSION_ENABLED") and any(i.get("aktiv") for i in sende_identitaeten.liste()):
        tls = tls_cert.info()                                 # ohne Zertifikat bleibt der Port zu
        if tls.get("vorhanden") and not tls.get("fehler"):
            wege.append("mit Login (Port 587)")
    if exo_quelle.annahme_aktiv() and direktweg.bereit():
        wege.append("von Exchange Online")
    return wege


def direktversand_traegt() -> bool:
    """Geht ohne Rückweg wenigstens ein Teil der Post hinaus, weil das Relay ihn selbst zustellt?"""
    import direktweg
    import exo_quelle
    import routing_kern
    if not direktweg.bereit():
        return False
    return exo_quelle.annahme_aktiv() or bool(
        direktweg.aufteilen(["probe@example.invalid", *("probe@" + d for d in routing_kern.routen())])[0])


def stand() -> dict:
    """{nimmt_an, zustand, text, kennung, quelle_text, quelle_href} für die Statuszeile."""
    geraete = _geraete_grund()
    wege = _andere_wege() if geraete else []
    if geraete == "aus" and not wege:
        return _antwort(False, "Relay ist ausgeschaltet — jede Einlieferung wird abgewiesen", geraete)
    if geraete and not wege:
        return _antwort(False, "Relay nimmt keine Post an: " + GRUENDE[geraete][1], geraete)
    if not exo_mailboxes.known_addresses():
        return _antwort(False, "Relay nimmt keine Post an: " + GRUENDE["adressen"][1], "adressen")
    if smarthost.fehlt():
        if direktversand_traegt():
            return _antwort(True, "Relay nimmt nur Post an, die es selbst zustellt: " + GRUENDE["rueckweg"][1], "rueckweg",
                            "warnung")
        return _antwort(False, "Relay nimmt keine Post an: " + GRUENDE["rueckweg"][1], "rueckweg")
    if geraete:
        return _antwort(True, "Relay nimmt nur Post " + " und ".join(wege) + " an, nicht von Geräten: " + GRUENDE[geraete][1],
                        geraete, "warnung")
    return _antwort(True, "Relay nimmt Post an", "", "ok")


def _antwort(nimmt_an: bool, text: str, kennung: str, zustand: str = "") -> dict:
    vorgabe, _grund, quelle, href = GRUENDE.get(kennung, ("ok", "", "", ""))
    return {"nimmt_an": nimmt_an, "zustand": zustand or vorgabe, "text": text, "kennung": kennung,
            "quelle_text": quelle, "quelle_href": href}
