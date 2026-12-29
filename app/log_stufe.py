"""Log-Stufe DEBUG gilt nur vorübergehend: Nach FRIST_H Stunden geht sie von selbst auf INFO zurück.

DEBUG füllt den Datenträger und bleibt nach einer Fehlersuche leicht stehen. `takt` läuft im Hintergrund und deckt jeden Weg ab,
auf dem DEBUG eingestellt wird: Oberfläche, eingespieltes Backup und Installationen, die schon vor dieser Regel darauf standen.
Die zählen ab dem ersten Takt.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

import aenderungsprotokoll
import log_manager
import settings_store

log = logging.getLogger("log_stufe")

FRIST_H = 24
BIS = "LOG_DEBUG_BIS"                 # Zeitpunkt des Rücksprungs (ISO, UTC); leer = kein DEBUG


def _zeitpunkt() -> float:
    try:
        return datetime.fromisoformat(str(settings_store.get(BIS))).timestamp()
    except ValueError:
        return 0.0


def bis() -> str:
    """Wann DEBUG endet (ISO, UTC), sonst leer."""
    return str(settings_store.get(BIS) or "") if settings_store.get("LOG_LEVEL") == "DEBUG" else ""


def takt(jetzt: float | None = None) -> None:
    """Frist setzen, abräumen oder zurückspringen. Auch gleich nach dem Speichern aufrufen."""
    jetzt = time.time() if jetzt is None else jetzt
    if settings_store.get("LOG_LEVEL") != "DEBUG":
        if settings_store.get(BIS):
            settings_store.update({BIS: ""})
        return
    ende = _zeitpunkt()
    # Ohne Frist beginnt sie jetzt. Weiter weg als erlaubt heißt: Die Uhr lief falsch oder der Wert ist fremd.
    if not ende or ende > jetzt + FRIST_H * 3600 + 60:
        settings_store.update({BIS: datetime.fromtimestamp(jetzt + FRIST_H * 3600, timezone.utc).isoformat(timespec="seconds")})
        return
    if jetzt < ende:
        return
    settings_store.update({"LOG_LEVEL": "INFO", BIS: ""})
    log_manager.stufe_anwenden()
    aenderungsprotokoll.merke("Einstellungen", f"Log-Stufe zurück auf INFO: DEBUG gilt höchstens {FRIST_H} Stunden", system="Log-Stufe")
    log.info("Log-Stufe zurück auf INFO: DEBUG lief %d Stunden", FRIST_H)
