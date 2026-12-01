"""Startmenü-Eintrag der Weboberfläche (nur Windows).

`install.ps1` legt „EXO SMTP Relay.url" an, der Dienst führt ihn bei JEDEM Start nach — passend
zu dem, was die Oberfläche in dieser Laufzeit ausliefert (main: erst das Zertifikat, dann der Link):

  * ohne Zertifikat (HTTP):  http://localhost:<Port>/ — keine Warnseite, der Link wird auf dem
    Server selbst geöffnet.
  * mit Zertifikat (HTTPS):  https://<Name im Zertifikat>:<Port>/ — der öffentliche Hostname, wenn
    das Zertifikat ihn abdeckt, sonst der erste Name darin. Ein anderer Name (Rechnername,
    localhost) gäbe eine Zertifikatswarnung; deshalb NIE ein Rückfall auf ihn.

Bis 0.2.66 fiel der Link auf den Rechnernamen zurück, wenn der Hostname auf dem Server nicht
auflöste. Das passte nur zum selbstsignierten Zertifikat, das den Rechnernamen trug — mit Let's
Encrypt öffnete der Link eine Warnseite (Abnahme 0.2.66-beta). Ob der Name auflöst, prüft jetzt der
Einrichtungsschritt 2 (`dns_pruefung`), nicht dieser Link.
Der Dienst läuft als SYSTEM und darf die Datei im gemeinsamen Startmenü ändern. Fehlt sie (kein
Windows-Installer), passiert nichts.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import config

log = logging.getLogger(__name__)


def _pfad() -> Path:
    basis = os.environ.get("ProgramData", r"C:\ProgramData")
    return Path(basis) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "EXO SMTP Relay.url"


def ziel_url() -> str:
    """Die Adresse, unter der die Oberfläche in DIESER Laufzeit ohne Warnseite erreichbar ist."""
    import settings_store
    import tls_cert
    st = tls_cert.info()
    if not st.get("vorhanden") or st.get("fehler"):
        return f"http://localhost{'' if config.WEBUI_PORT == 80 else f':{config.WEBUI_PORT}'}/"
    port = "" if config.WEBUI_PORT == 443 else f":{config.WEBUI_PORT}"
    namen = [n for n in (st.get("hostnames") or []) if not n.startswith("*.")]
    import re
    kandidaten = [settings_store.get("PUBLIC_HOSTNAME") or ""]
    kandidaten += re.split(r"[,\s;]+", settings_store.get("LE_DOMAIN") or "")
    for kandidat in kandidaten:
        kandidat = kandidat.strip().strip(".").lower()
        if kandidat and not kandidat.startswith("*.") and tls_cert.host_matches(kandidat, st.get("hostnames") or []):
            return f"https://{kandidat}{port}/"
    # Nur Wildcards im Zertifikat: kein Name, der ohne Warnung passt — dann der öffentliche Name.
    return f"https://{namen[0] if namen else (settings_store.get('PUBLIC_HOSTNAME') or 'localhost')}{port}/"


def aktualisieren() -> bool:
    """Zeigt den Startmenü-Link auf `ziel_url()`. True, wenn geändert."""
    if sys.platform != "win32":
        return False
    pfad = _pfad()
    if not pfad.exists():
        return False
    ziel = ziel_url()
    try:
        neu = f"[InternetShortcut]\r\nURL={ziel}\r\n".encode("ascii")   # Bytes: keine Zeilenenden-Umsetzung
        if pfad.read_bytes() == neu:
            return False
        pfad.write_bytes(neu)
        log.info("Startmenü-Link zeigt jetzt auf %s", ziel)
        return True
    except OSError as exc:
        log.warning("Startmenü-Link nicht aktualisiert: %s", exc)
        return False
