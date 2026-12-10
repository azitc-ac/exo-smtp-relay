"""Lange Namen und Pfade in <code> brechen um, statt auf Telefonbreite über den Rand zu ragen
(Datenverzeichnis und Zertifikatspfad auf /backup; breite Schriften verschärfen es).

Im Browser gemessen: eine lange <code>-Zeile in einer schmalen Spalte bleibt innerhalb der Spalte.
Gegenprobe: ohne die Regel ragt dieselbe Zeile hinaus."""
from pathlib import Path

import pytest

STYLE = Path(__file__).resolve().parent.parent / "app" / "webui" / "static" / "style.css"
LANG = "/var/lib/exo-smtp-relay/daten/zertifikate/relay.beispiel-mit-langem-namen.example.com/fullchain.pem"


def _ueberlauf(css: str) -> bool:
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            s = b.new_page(viewport={"width": 320, "height": 600})
            s.set_content(f"<style>{css}</style><div id='spalte' style='width:280px'><code id='c'>{LANG}</code></div>")
            return s.evaluate("document.getElementById('c').getBoundingClientRect().right > document.getElementById('spalte').getBoundingClientRect().right + 1")
        finally:
            b.close()


def test_lange_pfade_in_code_ragen_nicht_hinaus():
    assert _ueberlauf(STYLE.read_text("utf-8")) is False


def test_gegenprobe_ohne_regel_ragt_es_hinaus():
    ohne = STYLE.read_text("utf-8").replace("code { overflow-wrap: anywhere; }", "")
    assert ohne != STYLE.read_text("utf-8")
    assert _ueberlauf(ohne) is True
