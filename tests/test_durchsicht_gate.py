"""Durchsicht-Gate (tools/durchsicht_gate.py): der Vergleich mit der Abnahme, ohne Browser.

Gesichert wird, dass das Gate wirklich rot wird: Datei fehlt → rot; eine Seite nach der Abnahme
geändert (Text oder Aussehen) → rot; Rauschen der Schriftglättung → grün. Und dass der Release-Lauf
das Gate ruft und die Freigabe daran hängt.
"""
import importlib.util
import re
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("durchsicht_gate", WURZEL / "tools" / "durchsicht_gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

ZELLEN = gate.RASTER[0] * gate.RASTER[1]


def _bild(stufe=5, text="abc", hoehe=900):
    return {"H": hoehe, "T": text, "S": gate.signatur_packen(bytes([stufe]) * ZELLEN), "ok": True}


def test_abnahme_roundtrip_und_unveraenderter_stand_ist_gruen():
    inhalt = gate.KOPF + gate.zeile("dashboard-light-breit", 900, "abc", _bild()["S"]) + "\tok\n"
    gelesen = gate.zeilen_lesen(inhalt)
    assert gelesen["dashboard-light-breit"]["ok"] is True
    assert gate.vergleichen({"dashboard-light-breit": _bild()}, gelesen) == []


def test_geaenderter_text_wird_rot():
    alt = {"x": _bild(text="abc")}
    assert any("Text geändert" in m for m in gate.vergleichen({"x": _bild(text="abd")}, alt))


def test_geaendertes_aussehen_wird_rot_rauschen_nicht():
    alt = {"x": _bild(stufe=5)}
    assert any("Aussehen geändert" in m for m in gate.vergleichen({"x": _bild(stufe=12)}, alt))
    leicht = bytearray([5]) * ZELLEN
    for i in range(0, ZELLEN, 7):
        leicht[i] = 6                                   # eine Stufe daneben: Schriftglättung
    n = {"x": {**_bild(), "S": gate.signatur_packen(bytes(leicht))}}
    assert gate.vergleichen(n, alt) == []


def test_andere_hoehe_wird_rot():
    assert any("Höhe" in m for m in gate.vergleichen({"x": _bild(hoehe=1200)}, {"x": _bild(hoehe=900)}))


def test_neues_und_fehlendes_bild_wird_rot():
    assert any("nicht abgenommen" in m for m in gate.vergleichen({"x": _bild(), "y": _bild()}, {"x": _bild()}))
    assert any("nicht mehr gerendert" in m for m in gate.vergleichen({"x": _bild()}, {"x": _bild(), "y": _bild()}))


def test_bild_ohne_ok_zaehlt_nicht_als_abgenommen():
    alt = {"x": {**_bild(), "ok": False}}
    assert any("nicht mit „ok“" in m for m in gate.vergleichen({"x": _bild()}, alt))


def test_ohne_abnahmedatei_ist_rot(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "ABNAHME", tmp_path)
    meldung = gate.pruefen_gegen("9.9.9-test", {"x": _bild()})
    assert meldung and "fehlt" in meldung[0]
    (tmp_path / "9.9.9-test.txt").write_text(gate.KOPF + gate.zeile("x", 900, "abc", _bild()["S"]) + "\tok\n",
                                             encoding="utf-8")
    assert gate.pruefen_gegen("9.9.9-test", {"x": _bild()}) == []          # Gegenprobe: mit Datei grün
    assert gate.pruefen_gegen("9.9.9-test", {"x": _bild(text="neu")}) != []


def test_release_ruft_das_gate_und_die_freigabe_haengt_daran():
    wf = (WURZEL / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "durchsicht_gate.py pruefen" in wf, "Der Release-Lauf vergleicht nicht mit der Abnahme"
    assert re.search(r"fonts-dejavu", wf), "Der Release-Lauf installiert die feste Schrift nicht"
    freigabe = re.search(r"\n  freigabe:.*?needs:\s*\[([^\]]*)\]", wf, re.S)
    assert freigabe and "durchsicht" in freigabe.group(1), "Die Freigabe wartet nicht auf die Durchsicht"
