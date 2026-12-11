"""Doku folgt dem Stand: Jeder Eintrag „Neu“, „Geändert“, „Entfernt“ der letzten Fassungen im CHANGELOG muss in der
Dokumentation (README.md, docs/**/*.md ohne das Änderungsprotokoll) vorkommen.

Schlagwörter eines Eintrags: Begriffe in Backticks (Einstellungen, Kopfzeilen, Dateien) und die langen Wörter
(ab 9 Zeichen) der fett gesetzten Überschrift. Der Eintrag gilt als dokumentiert, wenn mindestens ein Schlagwort in
der Dokumentation steht (Groß-/Kleinschreibung egal). Fehlt jedes, ist der Lauf rot.

Ausnahmen stehen in docs/doku_ausnahmen.txt, je Zeile `Fassung | Anfang der Überschrift | Begründung`; eine Ausnahme
ohne Begründung (mindestens 10 Zeichen) ist selbst ein Fehler.

Zweite Regel: Eine ungefähre Zahl im Eintrag („etwa/ca./rund 5“, „etwa ein Zehntel“, „×“, „Faktor 3“) verlangt im selben
Eintrag das Wort „gemessen“ oder „gerechnet“ — der Kunde liest sonst eine Zahl ohne Beleg. Gilt für alle Arten von
Einträgen (auch „Behoben“); Ausnahmen wie oben.

Aufruf: python tools/doku_folgt_stand.py [Anzahl Fassungen, Vorgabe 3]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
ARTEN = ("Neu", "Geändert", "Entfernt")
STANDARD_FASSUNGEN = 3
LANGES_WORT = 9


def eintraege(changelog: str, fassungen: int = STANDARD_FASSUNGEN) -> list[dict]:
    """→ [{"fassung", "art", "titel", "text"}] der obersten `fassungen` Abschnitte."""
    ergebnis: list[dict] = []
    abschnitte = re.split(r"(?m)^## ", changelog)[1:fassungen + 1]
    for abschnitt in abschnitte:
        fassung = abschnitt.split(" ", 1)[0].strip()
        for block in re.split(r"(?m)^(?=- )", abschnitt):
            m = re.match(r"- \*\*(" + "|".join(ARTEN) + r"): (.*?)\*\*", block, re.S)
            if m:
                ergebnis.append({"fassung": fassung, "art": m.group(1),
                                 "titel": " ".join(m.group(2).split()), "text": block})
    return ergebnis


ZAHL_UNGEFAEHR = re.compile(
    r"\b(?:etwa|ca\.|circa|rund|ungefähr)\s+(?:\d|ein\s+(?:zehntel|fünftel|drittel|viertel|halb)|"
    r"das\s+(?:zwei|drei|vier|fünf|zehn)fache)|×|\bfaktor\s*\d", re.I)
BELEG = re.compile(r"\b(?:gemessen|gerechnet)\b", re.I)


def alle_eintraege(changelog: str, fassungen: int = STANDARD_FASSUNGEN) -> list[dict]:
    """Wie `eintraege`, aber auch „Behoben“ (für die Regel der belegten Zahlen)."""
    ergebnis: list[dict] = []
    for abschnitt in re.split(r"(?m)^## ", changelog)[1:fassungen + 1]:
        fassung = abschnitt.split(" ", 1)[0].strip()
        for block in re.split(r"(?m)^(?=- )", abschnitt):
            m = re.match(r"- \*\*([A-Za-zÄÖÜäöüß]+): (.*?)\*\*", block, re.S)
            if m:
                ergebnis.append({"fassung": fassung, "art": m.group(1),
                                 "titel": " ".join(m.group(2).split()), "text": block})
    return ergebnis


def schlagwoerter(eintrag: dict) -> list[str]:
    wörter = [w for w in re.findall(r"`([^`]+)`", eintrag["text"]) if len(w) >= 4]
    wörter += [w for w in re.findall(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß-]+", eintrag["titel"]) if len(w) >= LANGES_WORT]
    return list(dict.fromkeys(w.lower() for w in wörter))


def doku_text(wurzel: Path = WURZEL) -> str:
    teile = []
    for p in [wurzel / "README.md", *sorted((wurzel / "docs").rglob("*.md"))]:
        if p.is_file() and p.name != "CHANGELOG.md":
            teile.append(p.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(teile).lower()


def ausnahmen(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """→ ([(Fassung, Anfang der Überschrift)], Fehler)."""
    ok, fehler = [], []
    for nr, zeile in enumerate(text.splitlines(), 1):
        if not zeile.strip() or zeile.lstrip().startswith("#"):
            continue
        teile = [t.strip() for t in zeile.split("|")]
        if len(teile) != 3 or len(teile[2]) < 10:
            fehler.append(f"doku_ausnahmen.txt Zeile {nr}: „Fassung | Anfang der Überschrift | Begründung“ mit "
                          f"Begründung (mindestens 10 Zeichen) erwartet")
        else:
            ok.append((teile[0], teile[1].lower()))
    return ok, fehler


def pruefen(changelog: str, doku: str, ausnahmen_text: str = "", fassungen: int = STANDARD_FASSUNGEN) -> list[str]:
    frei, fehler = ausnahmen(ausnahmen_text)
    doku = doku.lower()
    for e in eintraege(changelog, fassungen):
        voll = f"{e['art']}: {e['titel']}".lower()
        if any(e["fassung"] == f and voll.startswith(a) for f, a in frei):
            continue
        woerter = schlagwoerter(e)
        if not woerter:
            fehler.append(f"{e['fassung']} „{e['art']}: {e['titel'][:60]}“: kein Schlagwort (Backticks oder langes "
                          f"Wort in der Überschrift) — Eintrag umformulieren oder Ausnahme begründen")
        elif not any(w in doku for w in woerter):
            fehler.append(f"{e['fassung']} „{e['art']}: {e['titel'][:60]}“: nichts davon steht in README/docs "
                          f"({', '.join(woerter[:4])})")
    for e in alle_eintraege(changelog, fassungen):
        voll = f"{e['art']}: {e['titel']}".lower()
        if any(e["fassung"] == f and voll.startswith(a) for f, a in frei):
            continue
        treffer = ZAHL_UNGEFAEHR.search(e["text"])
        if treffer and not BELEG.search(e["text"]):
            fehler.append(f"{e['fassung']} „{e['art']}: {e['titel'][:60]}“: Zahl „{treffer.group(0)}“ ohne „gemessen“ "
                          f"oder „gerechnet“ im Eintrag")
    return fehler


def main(argv: list[str]) -> int:
    n = int(argv[1]) if len(argv) > 1 else STANDARD_FASSUNGEN
    aus = WURZEL / "docs" / "doku_ausnahmen.txt"
    fehler = pruefen((WURZEL / "CHANGELOG.md").read_text(encoding="utf-8"), doku_text(),
                     aus.read_text(encoding="utf-8") if aus.is_file() else "", n)
    for f in fehler:
        print("DOKU FEHLT:", f)
    print(f"{len(fehler)} Fehler in den letzten {n} Fassungen")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
