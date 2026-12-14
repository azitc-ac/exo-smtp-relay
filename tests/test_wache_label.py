"""Der Name eines nicht gespeicherten Abschnitts in der Speicherleiste (`_wacheLabel`): die letzte Überschrift VOR dem
Knopf innerhalb seiner Karte; keine davor → kein Name. Sonst steht bei mehreren Abschnitten in einer Karte der Name des
ersten, oder eine Überschrift hinter dem Knopf."""
from pathlib import Path

import pytest

COMMON = Path(__file__).resolve().parent.parent / "app" / "webui" / "static" / "common.js"

SEITE = """
<h2>Außerhalb</h2>
<div class="settings-card" id="zwei">
  <h3>Erster Abschnitt</h3><input><button id="b1">Speichern</button>
  <h3>Zweiter Abschnitt</h3><input><button id="b2">Speichern</button>
</div>
<div class="settings-card" id="dahinter">
  <button id="b3">Speichern</button><h3>Nur dahinter</h3>
</div>
<div class="settings-card" id="aussen"><button id="b4">Speichern</button></div>
<div class="settings-card"><h3>Eigener Name</h3><button id="b5" data-wache-label="Vorgabe">Speichern</button></div>
"""


def _namen():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            s = b.new_page()
            s.set_content(SEITE)
            s.add_script_tag(content=COMMON.read_text(encoding="utf-8"))
            return s.evaluate("""() => Object.fromEntries(['b1','b2','b3','b4','b5'].map(
                id => [id, _wacheLabel(document.getElementById(id))]))""")
        finally:
            b.close()


def test_name_ist_die_letzte_ueberschrift_vor_dem_knopf_in_der_karte():
    n = _namen()
    assert n["b1"] == "Erster Abschnitt"
    assert n["b2"] == "Zweiter Abschnitt", "zwei Abschnitte in einer Karte: der Knopf im zweiten trägt dessen Namen"
    assert n["b3"] == "", "eine Überschrift hinter dem Knopf zählt nicht"
    assert n["b4"] == "", "eine Überschrift außerhalb der Karte zählt nicht"
    assert n["b5"] == "Vorgabe", "data-wache-label bleibt der ausdrückliche Name"
