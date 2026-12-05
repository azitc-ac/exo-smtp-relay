"""Stylesheets: jede geschweifte Klammer hat ihr Gegenstück.

Eine verwaiste `}` meldet der Browser nicht — er verwirft still die NÄCHSTE
Regel. Steht dort etwa `.log-wrap`, verlieren Protokoll und Konsolenausgaben
ihren dunklen Hintergrund. Die Prüfung arbeitet deshalb auf dem Text.
"""
import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "app" / "webui" / "static"
DATEIEN = sorted(STATIC.glob("*.css"))


def _unpaarig(text: str) -> list[str]:
    """Zeilen mit unpaarigen Klammern (Kommentare und Zeichenketten ausgenommen)."""
    ohne = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    ohne = re.sub(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', '""', ohne)
    offen, funde = [], []
    for nr, zeile in enumerate(ohne.splitlines(), 1):
        for ch in zeile:
            if ch == "{":
                offen.append(nr)
            elif ch == "}":
                if offen:
                    offen.pop()
                else:
                    funde.append(f"Zeile {nr}: '}}' ohne öffnende Klammer")
    funde += [f"Zeile {nr}: '{{' nie geschlossen" for nr in offen]
    return funde


def test_dateien_gefunden():
    namen = {p.name for p in DATEIEN}
    assert {"style.css", "dark-mode.css"} <= namen, namen


@pytest.mark.parametrize("pfad", DATEIEN, ids=lambda p: p.name)
def test_klammern_im_gleichgewicht(pfad):
    assert not _unpaarig(pfad.read_text("utf-8")), (pfad.name, _unpaarig(pfad.read_text("utf-8")))


def test_pruefung_erkennt_verwaiste_klammer():
    """Eine verwaiste oder offene Klammer wird gemeldet; Klammern in Kommentaren
    und Zeichenketten nicht."""
    assert _unpaarig(".a { color: red; }\n\n}\n.log-wrap { x: y; }")
    assert _unpaarig("@media (max-width: 600px) {\n .a { b: c; }\n")
    assert not _unpaarig('/* } */ .a::before { content: "}"; }')
