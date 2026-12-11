"""Suche im Postfix-Protokoll: rückwärts in festen Blöcken, mit Grenzen und Meldung, wenn eine greift.

Reine Funktionen — ohne Einstellungen, ohne Konfiguration, ohne Relay-Umgebung. Der Aufrufer liefert die
Dateien (neueste zuerst) und die Grenzen; hier wird nur gelesen.

Warum rückwärts und blockweise: Das Protokoll wächst mit der Zahl der Zustellungen (rund 540 Byte je Mail,
bei 100.000 Mails am Tag etwa 54 MB je Tagesdatei). Gelesen wird von hinten in Blöcken fester Größe, eine
Datei nie ganz im Speicher; die Suche hört auf, sobald genug Treffer da sind. Greift vorher eine Grenze
(gelesene Menge oder Zeit), steht das im Ergebnis (`unvollstaendig`) — ein stilles Abschneiden würde ältere
Treffer verschweigen.
"""
from __future__ import annotations

import collections
import gzip
import time
from pathlib import Path
from typing import Iterator

BLOCK = 1024 * 1024
MAX_BYTES = 512 * 1024 * 1024        # je Suche höchstens so viel lesen
MAX_SEKUNDEN = 8.0                   # und höchstens so lange


def zeilen_rueckwaerts(pfad: Path, block: int = BLOCK) -> Iterator[bytes]:
    """Die Zeilen einer Datei von hinten nach vorn (ohne Zeilenende, \\n und \\r\\n gleich; leere Zeilen übersprungen)."""
    with pfad.open("rb") as f:
        f.seek(0, 2)
        pos = f.tell()
        rest = b""
        while pos > 0:
            n = min(block, pos)
            pos -= n
            f.seek(pos)
            teile = (f.read(n) + rest).split(b"\n")
            rest = teile[0]                      # der Anfang kann zu einer Zeile gehören, die weiter vorn beginnt
            for z in reversed(teile[1:]):
                if z.strip():
                    yield z.rstrip(b"\r")           # CRLF-Dateien (Windows): kein \r am Zeilenende
        if rest.strip():
            yield rest.rstrip(b"\r")


def zeilen_gz(pfad: Path, block: int = BLOCK) -> Iterator[bytes]:
    """Die Zeilen einer .gz-Datei in ihrer Reihenfolge (alt → neu): gzip lässt sich nicht von hinten lesen."""
    with gzip.open(pfad, "rb") as f:
        rest = b""
        while True:
            daten = f.read(block)
            if not daten:
                break
            teile = (rest + daten).split(b"\n")
            rest = teile.pop()
            for z in teile:
                if z.strip():
                    yield z.rstrip(b"\r")
        if rest.strip():
            yield rest.rstrip(b"\r")


def suchen(dateien: list[Path], suche: str = "", max_zeilen: int = 500, *,
           max_bytes: int = MAX_BYTES, max_sekunden: float = MAX_SEKUNDEN, block: int = BLOCK,
           uhr=time.monotonic) -> dict:
    """→ {zeilen, gekuerzt, unvollstaendig, gelesen}.

    `dateien`: neueste zuerst. `zeilen`: die jüngsten Treffer, älteste zuerst. `gekuerzt`: es gab mehr
    Treffer als `max_zeilen`. `unvollstaendig`: die Suche wurde wegen `max_bytes` oder `max_sekunden`
    beendet, bevor alle Dateien gelesen waren (nur dann, wenn sie sonst noch Treffer hätte finden können)."""
    nadel = (suche or "").strip().lower().encode("utf-8")
    max_zeilen = max(1, int(max_zeilen))
    start = uhr()
    gelesen = 0
    treffer: list[bytes] = []
    gekuerzt = unvollstaendig = gz_abbruch = False
    for p in dateien:
        try:
            if p.name.endswith(".gz"):
                # Vorwärts lesen (gzip): die jüngsten Treffer der Datei bleiben in einem Ring, die Grenze
                # gilt wie bei den unkomprimierten Dateien (entpackte Menge, Zeit).
                ring: collections.deque = collections.deque(maxlen=max_zeilen + 1 - len(treffer))
                abgebrochen = False
                for z in zeilen_gz(p, block):
                    gelesen += len(z) + 1
                    if not nadel or nadel in z.lower():
                        ring.append(z)
                    if gelesen >= max_bytes or (gelesen % 4096 < len(z) + 1 and uhr() - start > max_sekunden):
                        abgebrochen = True
                        break
                gefunden = list(reversed(ring))
                for z in gefunden:
                    if len(treffer) >= max_zeilen:
                        gekuerzt = True
                        break
                    treffer.append(z)
                if abgebrochen:
                    unvollstaendig = gz_abbruch = True      # gelesen wurde der ÄLTERE Teil: auch bei Kürzung unvollständig
                if gekuerzt or unvollstaendig:
                    break
                continue
            for z in zeilen_rueckwaerts(p, block):
                gelesen += len(z) + 1
                if not nadel or nadel in z.lower():
                    if len(treffer) >= max_zeilen:
                        gekuerzt = True
                        break
                    treffer.append(z)
                if gelesen >= max_bytes or (gelesen % 4096 < len(z) + 1 and uhr() - start > max_sekunden):
                    unvollstaendig = True
                    break
        except OSError:
            continue
        if gekuerzt or unvollstaendig:
            break
    treffer.reverse()
    return {"zeilen": [z.decode("utf-8", "replace") for z in treffer], "gekuerzt": gekuerzt,
            "unvollstaendig": unvollstaendig and (gz_abbruch or not gekuerzt), "gelesen": gelesen}
