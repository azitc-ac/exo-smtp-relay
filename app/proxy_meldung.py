"""Meldung, wenn eine nicht eingetragene Adresse einen PROXY-Vorspann sendet (Ergänzung zu smtp_proxy.py).

Von einer eingetragenen Adresse liest aiosmtpd den Vorspann vor dem Gruß. Kommt er von einer anderen Adresse,
landet er als Befehl in der Sitzung (`main._LenientSMTP.smtp_PROXY`): Er wird nicht beachtet, aber gezählt und
mit Abhilfe ins Protokoll geschrieben, weil sich sonst eine geänderte Adresse der Weiche nur als abgewiesene
Verbindung zeigt."""
from __future__ import annotations

import logging
import time

import smtp_proxy

log = logging.getLogger(__name__)


_letzte = {"ip": ""}                  # zuletzt gemeldete Adresse (nur Anzeige, geht beim Neustart verloren)
_gemeldet: dict[str, float] = {}      # Adresse → Zeitpunkt der letzten Protokollzeile
MELDE_ABSTAND_S = 300.0               # je Adresse höchstens alle fünf Minuten eine Zeile; gezählt wird jede Verbindung


def unbekannte_quelle(ip: str) -> None:
    """Eine Verbindung von `ip` beginnt mit einem PROXY-Vorspann, die Adresse ist aber nicht eingetragen: zählen,
    merken, mit Abhilfe ins Protokoll. Das passiert, wenn sich die Adresse der Weiche ändert (z. B. nach dem
    Neuanlegen eines Docker-Netzes); der Vorspann wird nicht geglaubt, die Verbindung zählt als fremd."""
    import bilanz
    bilanz.zaehlen("proxy_unbekannt")
    _letzte["ip"] = ip or ""
    jetzt = time.monotonic()
    if jetzt - _gemeldet.get(ip, -MELDE_ABSTAND_S) >= MELDE_ABSTAND_S:
        _gemeldet[ip] = jetzt
        log.warning("SMTP: Die Adresse %s sendet einen PROXY-Vorspann, ist aber nicht in %s eingetragen — er wird "
                    "nicht beachtet. Abhilfe: die Adresse unter Einstellungen → Erweitert → Vorgeschaltete "
                    "Firewall (PROXY-Protokoll) → Adresse der Firewall eintragen, falls das die vorgeschaltete "
                    "Firewall oder Weiche ist.",
                    ip or "?", smtp_proxy.SCHLUESSEL)


def zuletzt() -> str:
    """Zuletzt gemeldete Adresse (leer, wenn seit dem Start keine kam)."""
    return _letzte["ip"]
