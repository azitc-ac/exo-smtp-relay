"""Das Abzeichen „Vorschau“ und sein Hinweis. Welche Funktionen es tragen, steht in preview_kennzeichen.py.

Eine Funktion ist gekennzeichnet, solange sie noch nicht in einer echten Umgebung durchgelaufen ist. Ist sie erprobt,
wandert ihre Kennung von PREVIEW nach ERPROBT: Abzeichen und Hinweis verschwinden dann überall, ohne dass eine Vorlage
geändert wird.
"""
from __future__ import annotations

from collections.abc import Collection

from markupsafe import Markup

HINWEIS = "Vorschau: noch nicht in allen Umgebungen erprobt. Prüfe das Ergebnis, bevor du dich darauf verlässt."

MARKE = Markup(
    '<span class="preview-marke" title="{}" style="display:inline-block;font-size:10px;font-weight:700;color:#92400e;'
    'background:#fef3c7;border:1px solid #fcd34d;border-radius:4px;padding:1px 6px;margin-left:6px;'
    'vertical-align:middle">Vorschau</span>').format(HINWEIS)
ZEILE = Markup('<p class="hint" style="margin:6px 0 8px">{}</p>').format(HINWEIS)


def wenn_preview(kennung: str, inhalt: Markup, preview: Collection[str], erprobt: Collection[str]) -> Markup:
    """`inhalt`, solange die Funktion gekennzeichnet ist. Eine unbekannte Kennung ist ein Fehler: Ein Tippfehler darf
    nicht wie „erprobt“ aussehen."""
    if kennung in erprobt:
        return Markup("")
    if kennung not in preview:
        raise KeyError(kennung)
    return inhalt
