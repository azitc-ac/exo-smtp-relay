"""Erstes Zertifikat → das Relay startet selbst neu und läuft danach über HTTPS.

Die Weboberfläche startet ohne Zertifikat über HTTP (seit 0.2.67 gibt es kein selbstsigniertes
mehr). uvicorn kann einen laufenden HTTP-Listener nicht auf TLS umstellen — dafür braucht es
einen Neustart. Bis 0.2.67 wartete das Relay dafür auf den Knopf im Band „Neustart nötig“; jetzt
startet es von selbst neu, wie die Einrichtungsseite des Gateways (main._schedule_self_restart
nach Let's Encrypt, PFX und DNS-01).

EIN Weg für alle Quellen: Let's Encrypt HTTP-01 (le_certbot), DNS-01 von Hand und über die API
(tls_acme_dns), PFX-Import (tls_cert.install_pfx) — alle schreiben nur die Datei. Die Wache in
main._webui_tls_wache fragt hier alle paar Sekunden nach; keine Route muss daran denken, und
ein künftiger Weg zum Zertifikat schaltet ebenso um.

Kein automatischer Neustart (dann bleibt das Band „Neustart nötig“):
  * Die Oberfläche läuft schon über HTTPS und das neue Zertifikat deckt einen bisherigen Namen
    nicht mehr ab — der Browser würde unter seiner Adresse plötzlich abgewiesen. (Gleiche Namen:
    main._webui_tls_nachladen übernimmt es ohne Neustart.)
  * Von Hand gestartet (Betriebsart „manuell“): niemand startet den Prozess wieder.
  * Zertifikat und Schlüssel passen (noch) nicht zusammen — der nächste Durchlauf prüft erneut,
    statt in einen Neustart zu laufen, nach dem die Oberfläche gar nicht mehr hochkäme.

Exit-Code 3 wie die anderen Selbstneustarts: Windows-Dienst-Wrapper, systemd
(Restart=on-failure) und Docker (restart: unless-stopped) starten den Prozess wieder.
"""
from __future__ import annotations

import logging
import os
import ssl

import config

log = logging.getLogger(__name__)

# Sekunden zwischen Erkennen und Beenden: Die Antwort der Route, die das Zertifikat abgelegt hat,
# soll vorher beim Browser sein (Gateway: _RESTART_DELAY = 2.0).
VERZOEGERUNG = 2.0
EXIT_CODE = 3


def kommt() -> dict | None:
    """Wird die Oberfläche gleich von selbst auf HTTPS umschalten? → {"ziel": url} oder None.

    Für die Antworten der Routen, die ein Zertifikat ablegen: Die Seite wechselt dann auf das
    Ziel, statt auf das Band zu warten. Dieselbe Bedingung wie `faellig` ohne die Schlüsselprobe."""
    import aktualisierung
    import startmenue
    import tls_stand
    st = tls_stand.stand()
    if st.get("geladen") != "" or not st.get("neustart_noetig"):
        return None
    if aktualisierung.betriebsart() == "manuell":
        return None
    return {"ziel": startmenue.ziel_url()}


def _passt() -> bool:
    """Lassen sich Zertifikat und Schlüssel zusammen laden — so, wie uvicorn es beim Start tut?"""
    try:
        ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(
            certfile=config.SMTP_TLS_CERT, keyfile=config.SMTP_TLS_KEY)
        return True
    except (OSError, ssl.SSLError, ValueError) as exc:
        log.info("Erstes TLS-Zertifikat noch nicht ladbar (%s) — prüfe gleich erneut", exc)
        return False


def faellig() -> dict | None:
    """Gestartet ohne TLS, jetzt liegt ein ladbares Zertifikat da, und jemand startet uns wieder?"""
    info = kommt()
    if info is None or not _passt():
        return None
    return info


def pruefen(beenden=os._exit, warten=None) -> bool:
    """Von der Wache gerufen. True = Neustart ausgelöst (in Tests: `beenden` ersetzt)."""
    info = faellig()
    if info is None:
        return False
    log.warning("Erstes TLS-Zertifikat liegt vor — Neustart in %.0f s, danach %s",
                VERZOEGERUNG, info["ziel"])
    if warten is None:
        import time
        warten = time.sleep
    warten(VERZOEGERUNG)
    beenden(EXIT_CODE)
    return True
