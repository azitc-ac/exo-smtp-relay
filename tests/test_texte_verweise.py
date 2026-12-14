"""Verweise in den Oberflächentexten stimmen mit dem Aufbau der Seiten überein: Die Einstellungen sind in Reiter
geteilt, ein „oben unter Relay“ trifft dort nicht mehr zu; die Frist des Lernmodus steht nicht widersprüchlich
(zwei Stunden im Text, 15 Minuten im Feld); die Tabelle der letzten Einlieferungen bricht die Geräteadresse nicht um."""
from pathlib import Path

T = Path(__file__).resolve().parent.parent / "app" / "webui" / "templates"


def _lesen(name):
    return (T / name).read_text(encoding="utf-8")


def test_einstellungen_verweisen_auf_reiter_statt_auf_oben():
    s = _lesen("einstellungen.html")
    assert "oben unter Relay" not in s
    assert "Hostnamen oben" not in s
    assert "Reiter „Allgemein“, Karte „Relay“" in s
    assert "Einschalten verlangt den Hostnamen" not in s


def test_lernmodus_text_nennt_keine_feste_frist_neben_dem_feld():
    s = _lesen("einrichtung.html")
    assert "in den nächsten zwei Stunden" not in s
    assert "im eingestellten Zeitraum (höchstens zwei Stunden)" in s


def test_geraeteadresse_in_letzten_einlieferungen_bricht_nicht_um():
    s = _lesen("dashboard.html")
    assert "'<td style=\"white-space:nowrap\"><code>' + esc(ev.quelle" in s
