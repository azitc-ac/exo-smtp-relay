"""Die Tests laufen gegen genau die Paketfassungen, die ausgeliefert werden (app/requirements.lock).

Sonst prüft ein lokaler Lauf eine andere Bibliothek als die, die beim Betreiber läuft — etwa ein
anderes Verhalten von starlette bei abgebrochenen Anfragen. Abgleichen:
    .venv/bin/pip install --require-hashes --only-binary :all: -r app/requirements.lock
"""
from __future__ import annotations

import re
from importlib import metadata
from pathlib import Path

LOCK = Path(__file__).resolve().parent.parent / "app" / "requirements.lock"


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def test_installierte_fassungen_wie_lock():
    gefordert = {_norm(n): v for n, v in re.findall(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)", LOCK.read_text(encoding="utf-8"), flags=re.M)}
    assert gefordert, "Lock-Datei ohne Einträge? Muster prüfen"
    assert all(re.fullmatch(r"[0-9][0-9A-Za-z.+!-]*", v) for v in gefordert.values()), \
        "Fassung mit Resten der Plattformmarke gelesen (z. B. „0.4.6;“) — Muster prüfen"
    abweichend = {}
    for name, soll in gefordert.items():
        try:
            ist = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue                # nur unter einer Plattform gebraucht (Markierung in der Lock-Datei)
        if ist != soll:
            abweichend[name] = f"{ist} statt {soll}"
    assert not abweichend, f"Umgebung weicht von der Lock-Datei ab: {abweichend}"
