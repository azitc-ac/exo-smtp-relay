"""Das Relay-Repo ist öffentlich: keine Verweise auf private Repos (03.12.2026: azure.py nannte
„<privates Gedächtnis-Repo> <Commit>“ als Beleg — Koordinator). Geprüft wird jede versionierte
Textdatei; das Muster ist zusammengesetzt, damit dieser Test sich nicht selbst findet."""
import re
import subprocess
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
PRIVAT = re.compile("claude" + "-(memory|tools)", re.I)


def test_keine_verweise_auf_private_repos():
    dateien = subprocess.run(["git", "ls-files"], cwd=WURZEL, capture_output=True, text=True,
                             check=True).stdout.split()
    treffer = []
    for name in dateien:
        try:
            text = (WURZEL / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue                               # Binärdateien
        treffer += [f"{name}:{n}" for n, z in enumerate(text.splitlines(), 1) if PRIVAT.search(z)]
    assert not treffer, treffer
