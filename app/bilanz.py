"""Empfänger-Bilanz: Jeder Empfänger aus RCPT TO hat genau EIN Ergebnis.

Ergebnisse: zugestellt (Direktversand oder Rückweg zu Exchange, auch früher schon übergeben),
abgewiesen (endgültig abgelehnt: 5xx, mit Unzustellbarkeitsbericht oder Antwort im Dialog),
zurückgehalten (vorläufig abgelehnt: 4xx, die Wiederholung des Geräts bringt ihn erneut). Kein
Ergebnis = Lücke, zwei Ergebnisse = doppelt. Beides ist ein Fehler im Relay, nie ein Normalfall.

`handler.handle_DATA` bucht jeden Empfänger an der Stelle, an der sein Schicksal feststeht, und
prüft am Ende. Bei einer Lücke: `log.error`, Zähler (Dashboard), die Mail wird NICHT verworfen — der
Handler antwortet 451, das Gerät wiederholt. Die Zähler liegen in `data/bilanz_zaehler.json`,
je Tag eine Zeile, 30 Tage; geschrieben wird nur bei einem Ereignis, nicht je Mail.

„Gesehen“ (Dashboard): `quittieren` hält je Zähler den Stand je Tag fest (`data/bilanz_gesehen.json`).
`stand_offen` rechnet je Tag nur, was darüber liegt — so erscheint ein Hinweis erst wieder bei neuen
Ereignissen, und Tage, die aus den 30 Tagen fallen, schieben den Stand nicht durcheinander.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

ZUGESTELLT, ABGEWIESEN, ZURUECKGEHALTEN = "zugestellt", "abgewiesen", "zurückgehalten"
ARTEN = (ZUGESTELLT, ABGEWIESEN, ZURUECKGEHALTEN)

log = logging.getLogger(__name__)

ZAEHLER_DATEI = "bilanz_zaehler.json"
GESEHEN_DATEI = "bilanz_gesehen.json"
HALTEN_TAGE = 30
NAMEN = ("luecke", "doppelt", "abgewiesen", "ndr", "ndr_unterdrueckt", "ndr_gescheitert", "zurueckgehalten", "schleife", "wiederholungen",
         "exo_angenommen", "exo_abgewiesen", "proxy_unbekannt", "zeit_nach_data", "ueberlast",
         "von_fremd", "von_unlesbar")
_lock = threading.Lock()


def _schluessel(adresse: str) -> str:
    return (adresse or "").strip().lower()


class Bilanz:
    def __init__(self, empfaenger: list[str]):
        self.erwartet = [_schluessel(r) for r in empfaenger]
        self.buchungen: list[tuple[str, str, str]] = []          # (empfänger, art, grund)

    def buche(self, empfaenger: str, art: str, grund: str = "") -> None:
        if art not in ARTEN:
            raise ValueError(f"unbekanntes Ergebnis {art!r}")
        self.buchungen.append((_schluessel(empfaenger), art, grund))

    def buche_alle(self, empfaenger: list[str], art: str, grund: str = "") -> None:
        for r in empfaenger:
            self.buche(r, art, grund)

    def pruefen(self) -> dict:
        """→ {"luecke": [...], "doppelt": [...], "fremd": [...]} — alles leer = Bilanz stimmt."""
        gebucht: dict[str, int] = {}
        for r, _art, _g in self.buchungen:
            gebucht[r] = gebucht.get(r, 0) + 1
        soll = set(self.erwartet)
        return {
            "luecke": sorted(soll - set(gebucht)),
            "doppelt": sorted(r for r, n in gebucht.items() if n > 1 and r in soll),
            "fremd": sorted(set(gebucht) - soll),
        }

    def ergebnis(self, empfaenger: str) -> str | None:
        for r, art, _g in self.buchungen:
            if r == _schluessel(empfaenger):
                return art
        return None


def _pfad():
    from pathlib import Path
    import config
    return Path(config.DATA_DIR) / ZAEHLER_DATEI


def _laden() -> dict:
    import json
    try:
        d = json.loads(_pfad().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as exc:                                       # noqa: BLE001
        log.warning("Bilanz-Zähler unlesbar (%s) — neu begonnen", type(exc).__name__)
        return {}


def zaehlen(name: str, n: int = 1, jetzt: float | None = None) -> None:
    """Zähler erhöhen (je Tag, UTC). Unbekannter Name = Programmfehler."""
    if name not in NAMEN:
        raise ValueError(f"unbekannter Zähler {name!r}")
    import secure_io
    tag = datetime.fromtimestamp(time.time() if jetzt is None else jetzt, timezone.utc).strftime("%Y-%m-%d")
    with _lock:
        d = _laden()
        zeile = d.setdefault(tag, {})
        zeile[name] = int(zeile.get(name, 0)) + n
        for alt in sorted(d)[:-HALTEN_TAGE]:
            del d[alt]
        try:
            secure_io.write_secret_json(_pfad(), d)
        except OSError as exc:
            log.warning("Bilanz-Zähler nicht gesichert: %s", exc)


def stand() -> dict:
    """Summen der letzten 30 Tage je Zähler; alle 0 = nichts anzuzeigen."""
    summe = dict.fromkeys(NAMEN, 0)
    for zeile in _laden().values():
        for k in NAMEN:
            summe[k] += int((zeile or {}).get(k, 0))
    return summe


def _gesehen_pfad():
    from pathlib import Path
    import config
    return Path(config.DATA_DIR) / GESEHEN_DATEI


def _gesehen_laden() -> dict:
    import json
    try:
        d = json.loads(_gesehen_pfad().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as exc:                                       # noqa: BLE001
        log.warning("Bilanz-Gesehen unlesbar (%s) — neu begonnen", type(exc).__name__)
        return {}


def quittieren(namen: list[str]) -> None:
    """Hinweise als gesehen vermerken: Je Zähler der Stand je Tag zum Zeitpunkt des Klicks."""
    import secure_io
    for n in namen:
        if n not in NAMEN:
            raise ValueError(f"unbekannter Zähler {n!r}")
    with _lock:
        tage = _laden()
        gesehen = _gesehen_laden()
        for n in namen:
            gesehen[n] = {t: int((z or {}).get(n, 0)) for t, z in tage.items() if int((z or {}).get(n, 0)) > 0}
        try:
            secure_io.write_secret_json(_gesehen_pfad(), gesehen)
        except OSError as exc:
            log.warning("Bilanz-Gesehen nicht gesichert: %s", exc)
            raise


def stand_offen() -> dict:
    """Wie `stand`, aber ohne das, was als gesehen vermerkt ist (je Tag: Zähler minus Vermerk, nie unter 0)."""
    gesehen = _gesehen_laden()
    summe = dict.fromkeys(NAMEN, 0)
    for tag, zeile in _laden().items():
        for k in NAMEN:
            alt = int(((gesehen.get(k) or {}).get(tag)) or 0)
            summe[k] += max(0, int((zeile or {}).get(k, 0)) - alt)
    return summe
