#!/usr/bin/env python3
"""Sperre vor dem Push eines Fassungs-Tags (vom pre-push-Hook gerufen, für Beta und Stable).

    python tools/tag_sperre.py v0.8.1-beta.10 <commit>

Prüft am getaggten Commit, nicht am Arbeitsbaum: VERSION nennt die Fassung des Tags, docs/durchsicht/<Fassung>.txt
liegt vor, und die Vermerke dazu sind vollständig (durchsicht_gate.vermerke_sperre; braucht DURCHSICHT_VERMERKE).
Der Release-Lauf bricht ohne Abnahme ohnehin ab — aber erst nach dem Push, und das Tag ist dann vergeben.
Exit 1 mit Grund auf stderr, wenn etwas fehlt.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]


def _datei(commit: str, pfad: str) -> str | None:
    r = subprocess.run(["git", "-C", str(WURZEL), "show", f"{commit}:{pfad}"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def pruefen(tag: str, commit: str) -> list[str]:
    fassung = tag[1:] if tag.startswith("v") else tag
    fehler = []
    version = (_datei(commit, "VERSION") or "").strip()
    if version != fassung:
        fehler.append(f"VERSION am Commit ist „{version or '(fehlt)'}“, das Tag nennt {fassung}")
    if _datei(commit, f"docs/durchsicht/{fassung}.txt") is None:
        fehler.append(f"docs/durchsicht/{fassung}.txt fehlt am Commit (Abnahme der Durchsicht)")
    return fehler


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    tag, commit = argv
    fehler = pruefen(tag, commit)
    if not fehler:
        sys.path.insert(0, str(WURZEL / "tools"))
        import durchsicht_gate
        if durchsicht_gate.vermerke_sperre(tag[1:] if tag.startswith("v") else tag) != 0:
            fehler.append("Vermerke der Durchsicht unvollständig (oder DURCHSICHT_VERMERKE nicht gesetzt)")
    for f in fehler:
        print(f"tag_sperre {tag}: {f}", file=sys.stderr)
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
