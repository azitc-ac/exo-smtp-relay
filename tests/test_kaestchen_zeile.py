"""Einstellungszeile „Beschriftung, dahinter ein Kästchen“ (style.css, Form KÄSTCHEN).

Das Kästchen steht links neben seiner Beschriftung auf derselben Höhe, ein Knopf der Zeile
rechts daneben, der Erklärtext darunter bündig zur Beschriftung. Gemessen gerendert mit
derselben Messung wie alle Seiten (test_mobil_alle_seiten), an Zeilen in genau dieser Form —
die Seiten dieser Anwendung nutzen meist `label.checkbox-label`, die gemeinsame style.css
gilt aber auch dort, wo die Form vorkommt.
"""
import re
from pathlib import Path

import pytest

from test_layout_breite import anlage  # noqa: F401 — Fixture der gemeinsamen Browser-Fixture
from test_mobil_alle_seiten import (  # noqa: F401
    _ZEILEN_MESSUNG, ZEILEN_BREITEN, ZEILEN_TOLERANZ, _auf_html, browser)

CSS = Path(__file__).resolve().parent.parent / "app" / "webui" / "static" / "style.css"
_REGEL = re.compile(r"\.settings-row:has\(> label:first-child \+ input\[type=checkbox\]\)[^{]*\{[^}]*\}\s*")

ZEILEN = """
<div class="settings-card">
  <div class="settings-row">
    <label for="a">Relay eingeschaltet</label>
    <input type="checkbox" id="a" checked>
    <span class="hint">Abgeschaltet weist der Dienst jede Einlieferung ab — die Geräteliste bleibt erhalten.</span>
  </div>
  <div class="settings-row">
    <label for="b">Stündlich abrufen</label>
    <input type="checkbox" id="b">
    <button class="btn secondary btn-sm">Jetzt abrufen</button>
  </div>
  <div class="settings-row">
    <label for="c">Selbst zustellen</label>
    <input type="checkbox" id="c" disabled>
    <span class="hint">Einschalten verlangt den Hostnamen und offenen Port 25 ausgehend.</span>
  </div>
  <div class="settings-row">
    <label for="d">Tage vor Ablauf</label>
    <input type="number" id="d" value="14">
    <span class="hint">Ab dann wird erneuert.</span>
  </div>
</div>"""


def _messen(browser, css, breite):  # noqa: F811
    ctx = browser.new_context(viewport={"width": breite, "height": 900})
    try:
        pg = ctx.new_page()
        pg.set_content(f"<html><head><link rel='stylesheet' href='/static/style.css'><style>{css}</style></head><body><main>{ZEILEN}</main></body></html>")
        return pg.evaluate(_ZEILEN_MESSUNG, ZEILEN_TOLERANZ)
    finally:
        ctx.close()


@pytest.mark.parametrize("breite", ZEILEN_BREITEN)
def test_kaestchen_neben_beschriftung(browser, breite):  # noqa: F811
    m = _messen(browser, CSS.read_text("utf-8"), breite)
    assert m["kaestchen"] == [] and m["oben"] == [], m


def test_gegenprobe_ohne_regel(browser):  # noqa: F811
    css = CSS.read_text("utf-8")
    ohne, n = _REGEL.subn("", css)
    assert n >= 4, "Regel KÄSTCHEN in style.css nicht gefunden"
    m = _messen(browser, ohne, 1280)
    assert len(m["kaestchen"]) >= 3, m
