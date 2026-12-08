"""Zugriffe auf die Weboberfläche im Protokoll.

uvicorn schreibt seine Zugriffszeilen über einen eigenen Logger, der nicht an den Root-Logger
weitergibt — dort hängen aber der Live-Protokoll-Speicher (Seite „Protokoll“) und die
Protokolldatei. Ohne `log_config=None` beim Start sieht der Betreiber deshalb nie, wer was
abgefragt hat (etwa Suchläufe nach `/.env`).

In das Protokoll kommen nur Zugriffe, die scheitern (Status ab 400: unbekannte Pfade, fehlende
Anmeldung, falsche Methode). Erfolgreiche Abrufe der Oberfläche, die sich selbst im Sekundentakt
aktualisiert, würden sonst die 500 Zeilen des Live-Protokolls verdrängen."""
from __future__ import annotations

import logging

STILL = ("/health", "/api/whoami", "/static/", "/favicon")


class NurFehlschlaege(logging.Filter):
    def filter(self, satz: logging.LogRecord) -> bool:
        if any(p in satz.getMessage() for p in STILL):
            return False
        try:
            return int(satz.args[4]) >= 400          # (Client, Methode, Pfad, HTTP-Version, Status)
        except (TypeError, IndexError, ValueError):
            return True                              # unbekanntes Format: lieber zeigen


def anschliessen() -> None:
    """Filter an den uvicorn-Zugriffslogger hängen (einmal)."""
    lg = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, NurFehlschlaege) for f in lg.filters):
        lg.addFilter(NurFehlschlaege())
