"""Jedes Eingabefeld ist über eine Beschriftung erreichbar.

Ein Feld ohne Verknüpfung lässt sich weder über seine sichtbare Beschriftung
ansprechen (Bildschirmleser, Testwerkzeuge) noch eindeutig zuordnen — etwa wenn
„Kennwort der Weboberfläche“ und „Hostname“ in mehreren Formularen einer Seite
stehen.

Erlaubt: <label for="id">, ein umschließendes <label>, aria-label(ledby) oder
title.
"""
import re
from html.parser import HTMLParser
from pathlib import Path

VORLAGEN = Path(__file__).resolve().parent.parent / "app" / "webui" / "templates"
OHNE = {"hidden", "button", "submit", "reset", "image"}


class _Felder(HTMLParser):
    def __init__(self):
        super().__init__()
        self.felder, self.fors, self.ids, self._label = [], set(), [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.append(a["id"])
        if tag == "label":
            self._label += 1
            if a.get("for"):
                self.fors.add(a["for"])
        if tag in ("input", "select", "textarea") and (a.get("type") or "").lower() not in OHNE:
            benannt = bool(a.get("aria-label") or a.get("aria-labelledby") or a.get("title"))
            self.felder.append((a.get("id"), benannt or self._label > 0, self.getpos()[0]))

    def handle_endtag(self, tag):
        if tag == "label":
            self._label = max(0, self._label - 1)


def _ohne_beschriftung(html: str) -> list[str]:
    p = _Felder()
    p.feed(html)
    return [f"{i}:{z}" for i, ok, z in p.felder if not ok and not (i and i in p.fors)]


def test_vorlagen():
    fehlend = {}
    for datei in sorted(VORLAGEN.glob("*.html")):
        text = re.sub(r"\{[%#].*?[%#]\}", "", datei.read_text(encoding="utf-8"), flags=re.S)
        text = re.sub(r"\{\{.*?\}\}", "X", text, flags=re.S)
        f = _ohne_beschriftung(text)
        if f:
            fehlend[datei.name] = f
    assert not fehlend, fehlend


def test_ohne_beschriftung_wird_erkannt():
    """Gegenprobe: Das Suchmuster findet ein Feld ohne Beschriftung — sonst wäre das Grün leer."""
    assert _ohne_beschriftung('<input id="a" type="text">')
    assert not _ohne_beschriftung('<label for="a">A</label><input id="a">')
    assert not _ohne_beschriftung('<label>A <input id="a"></label>')
    assert not _ohne_beschriftung('<input id="a" aria-label="A">')
