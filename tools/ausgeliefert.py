"""Was erreicht den Betreiber? Die EINE Einordnung jedes Pfads der obersten Ebene.

Regel für CHANGELOG und Versionen: Eine neue Fassung und ein Eintrag gibt es nur für Änderungen
an AUSGELIEFERTEN Pfaden: was in den Paketen (update_paket.PAKET_INHALT) oder im Abbild steckt,
oder was Betreiber mit Docker aus dem Repo verwenden (Dockerfile, docker-compose.yml, mta/).
Tests, Werkzeuge, CI und Entwicklerdoku ändern für Betreiber nichts.

Durchgesetzt von tests/test_ausgeliefert.py (jeder Pfad eingeordnet; Pakete, Dockerfile und
compose greifen nur auf Ausgeliefertes zu) und im Release-Lauf von

    python tools/ausgeliefert.py release <tag>

Er bricht ab, wenn seit dem vorigen Release-Tag nur nicht ausgelieferte Pfade geändert wurden.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent

AUSGELIEFERT: frozenset[str] = frozenset({
    "app", "windows", "linux", "mta",
    "VERSION", "CHANGELOG.md", "LICENSE.md", "NOTICE", "README.md",
    "Dockerfile", ".dockerignore", "docker-compose.yml", "docker-entrypoint.sh",
})
NICHT_AUSGELIEFERT: frozenset[str] = frozenset({
    "tests", "tools", "docs", ".github",
    ".gitignore", ".gitattributes", "pytest.ini",
})

_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+(?:-beta(?:\.\d+)?)?$")


def oberster(pfad: str) -> str:
    return pfad.strip().split("/", 1)[0]


def nicht_eingeordnet(pfade) -> list[str]:
    """Oberste Pfade, die in keiner oder in beiden Listen stehen."""
    return sorted({oberster(p) for p in pfade
                   if (oberster(p) in AUSGELIEFERT) == (oberster(p) in NICHT_AUSGELIEFERT)})


def ausgelieferte(pfade) -> list[str]:
    return sorted(p for p in pfade if oberster(p) in AUSGELIEFERT)


def release_pruefen(geaendert: list[str]) -> str | None:
    """Fehlertext, wenn eine neue Fassung nichts Ausgeliefertes ändert — sonst None.
    VERSION und CHANGELOG.md zählen dabei nicht: Sie ändern sich mit jeder Fassung."""
    offen = nicht_eingeordnet(geaendert)
    if offen:
        return f"Nicht eingeordnet (tools/ausgeliefert.py): {', '.join(offen)}"
    inhalt = [p for p in ausgelieferte(geaendert) if p not in ("VERSION", "CHANGELOG.md")]
    if not inhalt:
        return ("Seit dem vorigen Release-Tag ändert sich nichts Ausgeliefertes — dafür gibt es keine "
                "neue Fassung (nur " + (", ".join(sorted(geaendert)) or "nichts") + ")")
    return None


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(WURZEL), *args], capture_output=True, text=True,
                          check=True, timeout=60).stdout


def voriger_tag(tag: str) -> str | None:
    """Der jüngste Release-Tag vor `tag` in dessen Geschichte (ohne `tag` selbst).

    Eine Stable (vX.Y.Z) vergleicht mit der vorigen STABLE: Sie fasst alles seit dieser zusammen. Gegen die Beta
    derselben Nummer zu vergleichen hieße, dass die Beförderung (nur VERSION und CHANGELOG) als „nichts
    Ausgeliefertes“ abgewiesen würde. Eine Beta vergleicht weiter mit dem jüngsten Release-Tag."""
    stable = "-beta" not in tag
    for t in _git("tag", "--merged", f"{tag}^", "--sort=-creatordate").split():
        if _TAG_RE.match(t) and t != tag and not (stable and "-beta" in t):
            return t
    return None


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "release":
        print("Aufruf: python tools/ausgeliefert.py release <tag>", file=sys.stderr)
        return 2
    tag = argv[1]
    vorher = voriger_tag(tag)
    if vorher is None:
        print(f"Kein voriger Release-Tag vor {tag} — nichts zu vergleichen")
        return 0
    geaendert = [p for p in _git("diff", "--name-only", f"{vorher}..{tag}").splitlines() if p.strip()]
    fehler = release_pruefen(geaendert)
    if fehler:
        print(f"FEHLER: {tag} gegenüber {vorher}: {fehler}", file=sys.stderr)
        return 1
    print(f"{tag} gegenüber {vorher}: {len(ausgelieferte(geaendert))} ausgelieferte Pfade geändert")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
