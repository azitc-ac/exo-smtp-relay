"""Plattenplatz des Datenverzeichnisses: Zustand und Warnschwellen.

Das Relay schreibt Protokolle (Zustellprotokoll, Postfix-Protokoll, Sicherungen) in `data/`. Wird die Platte
knapp, bleibt zuerst der Postfix-Container stehen und der Betreiber merkt es spät. Deshalb steht der freie
Platz als Zustand auf dem Dashboard und, sobald er knapp wird, als Band auf jeder Seite.

Schwellen (frei): Warnung unter 15 % oder unter 2 GB, Fehler unter 5 % oder unter 512 MB.
"""
from __future__ import annotations

import shutil
from pathlib import Path

GIB = 1024 ** 3
MIB = 1024 ** 2
WARNUNG_ANTEIL, WARNUNG_BYTES = 0.15, 2 * GIB
FEHLER_ANTEIL, FEHLER_BYTES = 0.05, 512 * MIB


def zustand(frei: int, gesamt: int) -> str:
    if not gesamt:
        return "ok"                      # Größe unbekannt: keine Falschmeldung
    anteil = frei / gesamt
    if anteil < FEHLER_ANTEIL or frei < FEHLER_BYTES:
        return "fehler"
    if anteil < WARNUNG_ANTEIL or frei < WARNUNG_BYTES:
        return "warnung"
    return "ok"


def _gb(b: int) -> str:
    return f"{b / GIB:.1f}".replace(".", ",") + " GB"


def protokoll_bytes(ordner: Path) -> int:
    try:
        return sum(p.stat().st_size for p in ordner.iterdir() if p.is_file())
    except OSError:
        return 0


def stand(pfad: Path | str | None = None, nutzung=shutil.disk_usage) -> dict:
    """→ {frei, gesamt, anteil_frei, zustand, text, protokoll_bytes}; bei Fehler `zustand` = "aus"."""
    import config
    daten = Path(pfad) if pfad else Path(config.DATA_DIR)
    try:
        n = nutzung(str(daten))
    except OSError:
        return {"zustand": "aus", "text": "Speicherplatz nicht lesbar", "frei": 0, "gesamt": 0,
                "anteil_frei": 0.0, "protokoll_bytes": 0}
    z = zustand(n.free, n.total)
    anteil = n.free / n.total if n.total else 1.0
    return {"zustand": z, "frei": n.free, "gesamt": n.total, "anteil_frei": round(anteil, 4),
            "text": f"{_gb(n.free)} frei von {_gb(n.total)} ({round(anteil * 100)} %)",
            "protokoll_bytes": protokoll_bytes(daten / "mta" / "log")}
