"""Wiederkehrende Arbeiten — ein Faden, drei Takte.

Alle 5 Minuten: Störungen per Mail melden (stoermeldung.takt).
Stündlich: Postfachliste aus Exchange Online nachladen (wenn eingeschaltet),
           TLS-Zertifikat prüfen und über Let's Encrypt erneuern (`_tls_pruefen`,
           höchstens ein Versuch je Tag), Zertifikat der Azure-DNS-App erneuern
           (`azure_dns_app.taeglich`, ebenfalls höchstens einmal je Tag), auf neue Fassung prüfen (im
           Abstand UPDATE_PRUEF_STUNDEN, aktualisierung.planmaessig_pruefen).
Täglich:   Mail-Protokoll und Tageszähler der Geräte aufräumen, Ausgangsadresse des
           Direktversands nachmessen (direktweg.ausgang_taeglich).

Bewusst ohne Bibliothek: Drei Takte rechtfertigen keinen Zeitplaner mit
eigener Konfiguration. `stop()` beendet den Faden beim Herunterfahren.
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger(__name__)

_stop = threading.Event()
_thread: threading.Thread | None = None

STUNDE = 3600
TAG = 24 * STUNDE


def _stuendlich() -> None:
    # Zuerst der Schlüssel: Läuft er ab, scheitert danach auch die Postfachabfrage.
    # Ohne Netz, solange er nicht fällig ist (Lesen der PFX genügt).
    # Eigener try: Ein Fehler hier darf die Postfachabfrage nicht mitnehmen.
    import auth_cert
    try:
        auth_cert.erneuern()
    except Exception as exc:                                  # noqa: BLE001
        log.error("Erneuerung des Auth-Zertifikats: %s", exc)
    # Vor dem TLS-Zertifikat: Dessen Erneuerung über Azure DNS braucht die DNS-App.
    import azure_dns_app
    try:
        azure_dns_app.taeglich()
    except Exception as exc:                                  # noqa: BLE001
        log.error("Erneuerung des Zertifikats der Azure-DNS-App: %s", exc)
    try:
        _tls_pruefen()
    except Exception as exc:                                  # noqa: BLE001
        log.error("Prüfung des TLS-Zertifikats: %s", exc)
    # Nach dem Herabstufen: messen, bis Exchange es übernommen hat (rechte.py).
    import rechte
    try:
        rechte.nachmessen()
    except Exception as exc:                                  # noqa: BLE001
        log.error("Nachmessen der App-Rechte: %s", exc)
    # DKIM-Wechsel abschließen, sobald der neue Eintrag im DNS steht (nur Docker).
    import direktweg
    try:
        for domain in direktweg.dkim_wechsel_takt():
            log.info("DKIM für %s auf den neuen Schlüssel umgestellt — sein Eintrag steht im DNS", domain)
    except Exception as exc:                                  # noqa: BLE001
        log.error("DKIM-Wechsel: %s", exc)
    # Neue Fassung? Nur Anzeige (Band, Seite) — eingespielt wird nie von selbst.
    import aktualisierung
    try:
        aktualisierung.planmaessig_pruefen()
    except Exception as exc:                                  # noqa: BLE001
        log.error("Prüfung auf neue Fassung: %s", exc)
    import exo_mailboxes
    import settings_store
    if settings_store.get("EXO_ABFRAGE_AN"):
        vorher = exo_mailboxes.zustand()["postfaecher"]
        liste = exo_mailboxes.list_mailboxes(force=True)
        log.info("Postfachliste nachgeladen: %d Postfächer (vorher %d)", len(liste), vorher)


_le_versuch_tag = ""


def _tls_pruefen() -> str:
    """TLS-Zertifikat kurz vor Ablauf über Let's Encrypt erneuern. Rückgabe: was geschah.

    Stündlich statt täglich: Der Tagestakt beginnt erst 24 h nach dem Start —
    ein Relay, das öfter neu startet, käme nie dazu. Versucht wird trotzdem
    höchstens einmal je Tag.

    Erneuert wird über die gemeinsame Quelle `le_certbot` (dieselben
    Verzeichnisse und dieselbe Übernahme wie die Ausstellung). Fehlt certbots
    Konfiguration, obwohl zuletzt über HTTP-01 ausgestellt wurde — so nach einer
    Wiederherstellung aus dem Backup, das `le-config/` nicht enthält
    (backup_manager) —, wird mit den gespeicherten Angaben neu ausgestellt.
    Methodenschalter `LE_METHODE`: bei ``dns01`` erneuert
    `_dns01_erneuern` über die DNS-API (DIESELBE Funktion wie die Ausstellung,
    `tls_acme_dns.automatisch`) — certbot wird dann gar nicht gefragt. DNS-01
    von Hand (kein Provider) und PFX erneuert niemand selbst; dafür steht das
    Band „TLS-Zertifikat läuft ab“ auf jeder Seite (webui/deps.py).
    Einen Neustart braucht es nicht: der Listener lädt das neue Zertifikat bei
    der nächsten Verbindung."""
    global _le_versuch_tag
    import datetime as _dt
    import le_certbot
    import settings_store
    import tls_cert
    st = tls_cert.info()
    if not st.get("vorhanden") or st.get("fehler") or st.get("selbstsigniert"):
        return "kein-le"
    tage = int(st.get("tage_rest", 9999))
    if tage > int(settings_store.get("LE_RENEW_DAYS") or 14):
        return "nicht-faellig"
    # EINE Entscheidung für Zeitplaner und Anzeige: erneuerung.zustand.
    import erneuerung
    z = erneuerung.zustand(st)
    if not z["automatisch"]:
        if z["grund"] == erneuerung.AUS:
            log.warning("TLS-Zertifikat läuft in %d Tagen ab — automatische Erneuerung ist aus", tage)
            return "aus"
        log.warning("TLS-Zertifikat läuft in %d Tagen ab und wird nicht automatisch erneuert "
                    "(%s) — bitte selbst erneuern: %s", tage, z["grund"], z["tun"])
        return "manuell"
    heute = _dt.date.today().isoformat()
    if _le_versuch_tag == heute:
        return "heute-schon"
    _le_versuch_tag = heute

    if z["weg"] == "dns01":
        return _dns01_erneuern(tage)

    if z["weg"] == "neu-ausstellen":
        # certbots Konfiguration fehlt (Wiederherstellung aus dem Backup ohne le-config/)
        domain = (settings_store.get("LE_DOMAIN") or settings_store.get("PUBLIC_HOSTNAME") or "").strip()
        log.info("TLS-Zertifikat läuft in %d Tagen ab — certbot-Konfiguration fehlt, neu ausstellen", tage)
        ok, info = le_certbot.ausstellen(domain, (settings_store.get("LE_EMAIL") or "").strip())
        status = "renewed" if ok else "error"
    else:
        log.info("TLS-Zertifikat läuft in %d Tagen ab — Erneuerung über certbot", tage)
        status, info = le_certbot.erneuern()
    if status == "renewed":
        log.info("TLS-Zertifikat erneuert, gültig bis %s — wird ab der nächsten Verbindung genutzt", info)
        le_certbot.lauf_vermerken(True, f"Erneuert, gültig bis {info}", "http01")
    elif status == "error":
        log.error("Erneuerung des TLS-Zertifikats fehlgeschlagen: %s", info)
        le_certbot.lauf_vermerken(False, f"Erneuerung fehlgeschlagen: {info}", "http01")
    else:
        log.warning("certbot hat nichts erneuert (%s) — Ablauf in %d Tagen", status, tage)
    return status


def _dns01_erneuern(tage: int) -> str:
    """DNS-01 über die DNS-API erneuern. Ob das darf (Provider eingetragen, Zertifikat von
    Let's Encrypt mit allen Namen — ein bewusst importiertes wird nicht überschrieben),
    hat erneuerung.zustand schon entschieden."""
    import asyncio
    import le_certbot
    import settings_store
    import tls_acme_dns
    provider = (settings_store.get("DNS01_PROVIDER") or "").strip()
    namen = tls_acme_dns.namen_aus(settings_store.get("LE_DOMAIN") or settings_store.get("PUBLIC_HOSTNAME") or "")
    log.info("TLS-Zertifikat läuft in %d Tagen ab — Erneuerung über DNS-01 (%s)", tage, provider)
    try:
        info = asyncio.run(tls_acme_dns.automatisch(
            namen, (settings_store.get("LE_EMAIL") or "").strip(), staging=False))
        # Immer Produktion: Staging ist nur eine Probe und wird nie installiert. Mit
        # staging=bool(st["staging"]) bliebe ein Staging-Zertifikat aus älteren Fassungen bis zum Ablauf
        # liegen.
    except Exception as exc:                                  # noqa: BLE001
        log.error("Erneuerung des TLS-Zertifikats über DNS-01 fehlgeschlagen: %s", exc)
        le_certbot.lauf_vermerken(False, f"Erneuerung fehlgeschlagen: {exc}", "dns01", provider)
        return "error"
    import erneuerung
    bis = erneuerung.datum(info.get("not_after")) or "?"
    log.info("TLS-Zertifikat über DNS-01 erneuert, gültig bis %s — ab der nächsten Verbindung genutzt", bis)
    le_certbot.lauf_vermerken(True, f"Erneuert, gültig bis {bis}", "dns01", provider)
    return "renewed"


def _taeglich() -> None:
    import mail_audit
    import relay_hosts
    mail_audit.prune_old_events(mail_audit.aufbewahrung_tage())
    relay_hosts.aufraeumen()
    import aenderungsprotokoll
    import settings_store
    aenderungsprotokoll.aufraeumen(settings_store.frist_tage("AENDERUNGEN_RETENTION_DAYS"))
    # Ausgangsadresse des Direktversands nachmessen (nur Anzeige; gespeichert wird nie automatisch).
    import direktweg
    try:
        m = direktweg.ausgang_taeglich()
        if m and m.get("warnung"):
            log.warning("Direktversand: %s", m["warnung"])
    except Exception as exc:                                  # noqa: BLE001
        log.error("Erkennen der Ausgangsadresse: %s", exc)


def _lauf() -> None:
    import log_stufe
    import relay_sicherung
    import stoermeldung
    naechste_stunde = 0.0                     # sofort beim Start
    naechste_meldung = time.monotonic() + stoermeldung.TAKT_S
    naechster_tag = time.monotonic() + TAG
    while not _stop.is_set():
        jetzt = time.monotonic()
        if jetzt >= naechste_stunde:
            try:
                _stuendlich()
            except Exception as exc:                          # noqa: BLE001
                log.error("Stündlicher Lauf fehlgeschlagen: %s", exc)
            naechste_stunde = jetzt + STUNDE
        if jetzt >= naechster_tag:
            try:
                _taeglich()
            except Exception as exc:                          # noqa: BLE001
                log.error("Täglicher Lauf fehlgeschlagen: %s", exc)
            naechster_tag = jetzt + TAG
        if jetzt >= naechste_meldung:
            try:
                stoermeldung.takt()
            except Exception as exc:                          # noqa: BLE001
                log.error("Störungsmeldung: %s", exc)
            naechste_meldung = jetzt + stoermeldung.TAKT_S
        try:
            relay_sicherung.takt()
        except Exception as exc:                              # noqa: BLE001
            log.error("Automatische Sicherung: %s", exc)
        try:
            log_stufe.takt()
        except Exception as exc:                              # noqa: BLE001
            log.error("Log-Stufe: %s", exc)
        _stop.wait(30)


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_lauf, name="scheduler", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
