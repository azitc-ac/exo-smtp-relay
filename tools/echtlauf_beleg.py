#!/usr/bin/env python3
"""Echtlauf-Beleg vor einer Stable-Fassung.

Jede neue Hauptfunktion (Eintrag „Neu“ im CHANGELOG seit der letzten Stable) braucht vor dem Stable-Tag einen Beleg in
`tools/echtlaeufe.tsv`: ein Echtlauf in einer echten Umgebung, nicht nur ein Test mit Nachbauten.

    python tools/echtlauf_beleg.py 0.6.0       prüft die Fassung (nur Stable; Betas werden nicht geprüft)

Format der Belegdatei (Tabulator-getrennt, Zeilen mit # und leere Zeilen zählen nicht):

    funktion<TAB>datum<TAB>umgebung<TAB>ergebnis<TAB>beleg

  funktion   ein zusammenhängender Teil der Überschrift des Eintrags „Neu“ (mindestens 8 Zeichen, Groß/Klein egal)
  datum      JJJJ-MM-TT
  umgebung   wo es lief (z. B. „Windows Server 2025, PS 5.1“, „Raspberry Pi, Docker“)
  ergebnis   bestanden (nur dieser Wert zählt)
  beleg      Fundstelle (Lauf, Protokolldatei, Messung) — nicht leer

Meldungen gehen nach stderr (der Release-Lauf leitet stdout in die Ausgabedatei der Schritte). Aufgerufen von `tools/release.py kanal` (damit vom Release-Lauf, bevor irgendetwas gebaut wird) und vom pre-push-Hook
`tools/hooks/pre-push`.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
BELEGE = WURZEL / "tools" / "echtlaeufe.tsv"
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


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    version = argv[1].lstrip("v")
    if "-beta" in version:
        print(f"{version}: Beta, kein Echtlauf-Beleg nötig", file=sys.stderr)
        return 0
    belege = BELEGE.read_text(encoding="utf-8") if BELEGE.exists() else ""
    fehlt = pruefen(CHANGELOG.read_text(encoding="utf-8"), belege, version)
    if fehlt:
        print(f"Kein Echtlauf-Beleg für {len(fehlt)} neue Funktion(en) in {version} (tools/echtlaeufe.tsv):", file=sys.stderr)
        for z in fehlt:
            print(f"  - {z}", file=sys.stderr)
        return 1
    print(f"{version}: jede neue Funktion hat einen Echtlauf-Beleg", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
