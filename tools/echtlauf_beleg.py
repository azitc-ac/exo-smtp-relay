#!/usr/bin/env python3
"""Echtlauf-Beleg vor einer Stable-Fassung.

Jede neue Hauptfunktion (Eintrag „Neu“ im CHANGELOG seit der letzten Stable) braucht vor dem Stable-Tag einen Beleg:
ein Echtlauf in einer echten Umgebung, nicht nur ein Test mit Nachbauten. Die Belegzeilen stehen in Dateien `*.tsv` in dem
Ordner, den die Umgebungsvariable ECHTLAUF_BELEGE nennt (kein Pfad im Code); zusätzlich zählt `tools/echtlaeufe.tsv`.

    python tools/echtlauf_beleg.py 0.6.0            volle Sperre (lokal): Variable gesetzt, jede neue Funktion belegt,
                                                    Siegel vorhanden und passend; sonst Exit 1. Betas: nichts zu prüfen.
    python tools/echtlauf_beleg.py siegel 0.6.0     schreibt docs/echtlauf/0.6.0.txt (nur eine Prüfsumme über die
                                                    genutzten Belegzeilen), wenn die volle Prüfung besteht
    python tools/echtlauf_beleg.py oeffentlich 0.6.0   Prüfung ohne Belegdaten (Release-Lauf): das Siegel muss vorhanden sein

Ohne neue Hauptfunktion in der Fassung ist nichts zu belegen, alle drei Aufrufe sind dann grün.

Format der Belegdateien (Tabulator-getrennt, Zeilen mit # und leere Zeilen zählen nicht):

    funktion<TAB>datum<TAB>umgebung<TAB>ergebnis<TAB>beleg

  funktion   ein zusammenhängender Teil der Überschrift des Eintrags „Neu“ (mindestens 8 Zeichen, Groß/Klein egal)
  datum      JJJJ-MM-TT
  umgebung   wo es lief (z. B. „Windows Server 2025, PS 5.1“, „Raspberry Pi, Docker“)
  ergebnis   bestanden (nur dieser Wert zählt)
  beleg      Fundstelle (Lauf, Protokolldatei, Messung) — nicht leer

Meldungen gehen nach stderr (der Release-Lauf leitet stdout in die Ausgabedatei der Schritte). Aufgerufen von
`tools/release.py kanal` (Variable gesetzt: volle Sperre, sonst die öffentliche Prüfung des Siegels) und vom pre-push-Hook
`tools/hooks/pre-push` (immer die volle Sperre).
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
BELEGE = WURZEL / "tools" / "echtlaeufe.tsv"
SIEGEL = WURZEL / "docs" / "echtlauf"
ORDNER_VARIABLE = "ECHTLAUF_BELEGE"
_SIEGEL_ZEILE = re.compile(r"^(\S+) ([0-9a-f]{64})$")
CHANGELOG = WURZEL / "CHANGELOG.md"

_ABSCHNITT = re.compile(r"^## (\d+\.\d+\.\d+(?:-beta(?:\.\d+)?)?)\b")
_NEU = re.compile(r"^- \*\*Neu\b[^:*]*:\s*(.*?)\*\*", re.S)
_DATUM = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _abschnitte(changelog: str) -> list[tuple[str, list[str]]]:
    """[(Fassung, Zeilen)] in der Reihenfolge der Datei (neueste zuerst)."""
    abschnitte: list[tuple[str, list[str]]] = []
    for zeile in changelog.splitlines():
        m = _ABSCHNITT.match(zeile)
        if m:
            abschnitte.append((m.group(1), []))
        elif abschnitte:
            abschnitte[-1][1].append(zeile)
    return abschnitte


def neue_funktionen(changelog: str, version: str) -> list[tuple[str, str]]:
    """[(Fassung, Überschrift)] aller Einträge „Neu“ von der Fassung `version` (oder, gibt es ihren Abschnitt noch nicht, vom
    obersten Abschnitt) abwärts bis vor die vorige Stable."""
    abschnitte = _abschnitte(changelog)
    start = next((i for i, (f, _) in enumerate(abschnitte) if f == version), 0)
    ergebnis: list[tuple[str, str]] = []
    for i, (fassung, zeilen) in enumerate(abschnitte[start:]):
        if i > 0 and "-beta" not in fassung:
            break                                       # vorige Stable erreicht
        for zeile in zeilen:
            n = _NEU.match(zeile)
            if n:
                ergebnis.append((fassung, " ".join(n.group(1).split())))
    return ergebnis


def belege_lesen(text: str) -> list[dict]:
    zeilen = []
    for roh in text.splitlines():
        if not roh.strip() or roh.lstrip().startswith("#"):
            continue
        teile = [t.strip() for t in roh.split("\t")]
        teile += [""] * (5 - len(teile))
        zeilen.append(dict(zip(("funktion", "datum", "umgebung", "ergebnis", "beleg"), teile[:5])))
    return zeilen


def gueltig(b: dict) -> bool:
    return (len(b["funktion"]) >= 8 and bool(_DATUM.match(b["datum"])) and bool(b["umgebung"])
            and b["ergebnis"].lower() == "bestanden" and bool(b["beleg"]))


def pruefen(changelog: str, belege: str, version: str) -> list[str]:
    """Die Einträge „Neu“ ohne gültigen Beleg (leere Liste = alles belegt). Betas: immer leer."""
    if "-beta" in version:
        return []
    funktionen = neue_funktionen(changelog, version)
    guten = [b for b in belege_lesen(belege) if gueltig(b)]
    fehlt = []
    for fassung, titel in funktionen:
        if not any(b["funktion"].lower() in titel.lower() for b in guten):
            fehlt.append(f"{fassung}: {titel}")
    return fehlt


def belegordner() -> Path | None:
    """Der Ordner aus der Umgebungsvariablen, wenn sie gesetzt ist und auf einen vorhandenen Ordner zeigt."""
    wert = os.environ.get(ORDNER_VARIABLE, "").strip()
    if not wert:
        return None
    ordner = Path(wert).expanduser()
    return ordner if ordner.is_dir() else None


def belege_alle() -> str:
    """Die Belegzeilen aus tools/echtlaeufe.tsv und allen *.tsv im Belegordner."""
    teile = [BELEGE.read_text(encoding="utf-8")] if BELEGE.exists() else []
    ordner = belegordner()
    if ordner is not None:
        teile += [d.read_text(encoding="utf-8") for d in sorted(ordner.glob("*.tsv"))]
    return "\n".join(teile)


def benutzte_zeilen(changelog: str, belege: str, version: str) -> list[str]:
    """Je neuer Funktion die Belegzeile, die sie abdeckt (stabil sortiert) — Grundlage des Siegels."""
    guten = [b for b in belege_lesen(belege) if gueltig(b)]
    aus = []
    for fassung, titel in neue_funktionen(changelog, version):
        b = next((b for b in guten if b["funktion"].lower() in titel.lower()), None)
        if b is not None:
            aus.append("\t".join((titel, b["funktion"], b["datum"], b["umgebung"], b["beleg"])))
    return sorted(aus)


def siegel_wert(changelog: str, belege: str, version: str) -> str:
    return hashlib.sha256("\n".join(benutzte_zeilen(changelog, belege, version)).encode("utf-8")).hexdigest()


def siegel_lesen(version: str) -> str | None:
    datei = SIEGEL / f"{version}.txt"
    if not datei.exists():
        return None
    for zeile in datei.read_text(encoding="utf-8").splitlines():
        m = _SIEGEL_ZEILE.match(zeile.strip())
        if m and m.group(1) == version:
            return m.group(2)
    return None


def _meldung(text: str) -> None:
    print(text, file=sys.stderr)


def volle_pruefung(version: str) -> int:
    """Lokale Sperre vor dem Stable-Tag: Variable, jede neue Funktion belegt, Siegel passt. 0 = frei."""
    changelog = CHANGELOG.read_text(encoding="utf-8")
    if not neue_funktionen(changelog, version):
        _meldung(f"{version}: keine neue Hauptfunktion, nichts zu belegen")
        return 0
    if belegordner() is None:
        _meldung(f"Die Umgebungsvariable {ORDNER_VARIABLE} fehlt oder zeigt auf keinen Ordner: ohne die Belege lässt sich "
                 f"{version} nicht freigeben.")
        return 1
    belege = belege_alle()
    fehlt = pruefen(changelog, belege, version)
    if fehlt:
        _meldung(f"Kein Echtlauf-Beleg für {len(fehlt)} neue Funktion(en) in {version}:")
        for z in fehlt:
            _meldung(f"  - {z}")
        return 1
    if siegel_lesen(version) != siegel_wert(changelog, belege, version):
        _meldung(f"{version}: Siegel docs/echtlauf/{version}.txt fehlt oder passt nicht zu den Belegen — "
                 f"`python tools/echtlauf_beleg.py siegel {version}` schreibt es, danach committen.")
        return 1
    _meldung(f"{version}: jede neue Funktion hat einen Echtlauf-Beleg, das Siegel passt")
    return 0


def oeffentliche_pruefung(version: str) -> int:
    """Ohne Belegdaten (Release-Lauf): die Fassung muss ein Siegel tragen, sobald sie neue Hauptfunktionen hat."""
    if not neue_funktionen(CHANGELOG.read_text(encoding="utf-8"), version):
        _meldung(f"{version}: keine neue Hauptfunktion, nichts zu belegen")
        return 0
    if siegel_lesen(version) is None:
        _meldung(f"{version}: Es fehlt das Siegel docs/echtlauf/{version}.txt (Prüfsumme der Echtlauf-Belege). "
                 f"Es entsteht mit `python tools/echtlauf_beleg.py siegel {version}` aus der vollen Prüfung.")
        return 1
    _meldung(f"{version}: Siegel vorhanden")
    return 0


def siegel_schreiben(version: str) -> int:
    changelog = CHANGELOG.read_text(encoding="utf-8")
    if not neue_funktionen(changelog, version):
        _meldung(f"{version}: keine neue Hauptfunktion, kein Siegel nötig")
        return 0
    if belegordner() is None:
        _meldung(f"Die Umgebungsvariable {ORDNER_VARIABLE} fehlt oder zeigt auf keinen Ordner.")
        return 1
    belege = belege_alle()
    fehlt = pruefen(changelog, belege, version)
    if fehlt:
        _meldung(f"Kein Siegel: {len(fehlt)} neue Funktion(en) ohne Beleg:")
        for z in fehlt:
            _meldung(f"  - {z}")
        return 1
    SIEGEL.mkdir(parents=True, exist_ok=True)
    (SIEGEL / f"{version}.txt").write_text(f"{version} {siegel_wert(changelog, belege, version)}\n", encoding="utf-8")
    _meldung(f"docs/echtlauf/{version}.txt geschrieben")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] in ("siegel", "oeffentlich"):
        modus, version = argv[1], argv[2].lstrip("v")
    elif len(argv) == 2:
        modus, version = "voll", argv[1].lstrip("v")
    else:
        print(__doc__, file=sys.stderr)
        return 2
    if "-beta" in version:
        _meldung(f"{version}: Beta, kein Echtlauf-Beleg nötig")
        return 0
    return {"voll": volle_pruefung, "siegel": siegel_schreiben, "oeffentlich": oeffentliche_pruefung}[modus](version)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
