"""Das Relay setzt eine EIGENE Schleifen-Markierung, nie X-Sig-Applied.

X-Sig-Applied mit dem Tenant-Wert nähme Relay-Post im selben Tenant von Signatur-Regeln aus,
die auf diese Markierung prüfen. LOOP_HEADER ist fest (FIXED_KEYS): weder Oberfläche noch eine alte
Einstellungsdatei können ihn ändern — auch nicht leer (dann fiele loop_detector auf
X-Sig-Applied zurück)."""
import json

import loop_detector
import settings_store


def _neu_laden(monkeypatch, tmp_path, inhalt):
    datei = tmp_path / "settings.json"
    datei.write_text(json.dumps(inhalt), encoding="utf-8")
    monkeypatch.setattr(settings_store, "SETTINGS_FILE", datei)
    monkeypatch.setattr(settings_store, "_data", {})
    settings_store.init({})


def test_eigene_markierung(monkeypatch, tmp_path):
    _neu_laden(monkeypatch, tmp_path, {})
    assert loop_detector.header_name() == "X-Relay-Applied"


def test_alte_datei_kann_sie_nicht_aendern(monkeypatch, tmp_path):
    for wert in ("X-Sig-Applied", ""):
        _neu_laden(monkeypatch, tmp_path, {"LOOP_HEADER": wert})
        assert loop_detector.header_name() == "X-Relay-Applied", wert


def test_oberflaeche_kann_sie_nicht_aendern():
    uebernommen, verworfen = settings_store.nur_bekannte({"LOOP_HEADER": "X-Sig-Applied"})
    assert "LOOP_HEADER" not in uebernommen
