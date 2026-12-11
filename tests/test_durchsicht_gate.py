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


def test_hinweistext_haengt_nicht_von_der_adresse_des_rechners_ab(tmp_path):
    """Die Namensprüfung nennt die eigene Adresse des Rechners; das Gate setzt sie fest, sonst
    wäre der Text auf jedem Läufer ein anderer (Abweichung nur im Release-Lauf)."""
    import subprocess
    import sys
    skript = (
        "import socket, sys, importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('g', r'{WURZEL / 'tools' / 'durchsicht_gate.py'}')\n"
        "g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)\n"
        "g._umgebung()\n"
        "import dns_pruefung\n"
        "dns_pruefung._aufloesen = lambda n: []\n"
        "dns_pruefung.socket.socket = type('S', (), {'__init__': lambda s, *a: None, 'connect': lambda s, z: None,\n"
        "    'getsockname': lambda s: ('203.0.113.77', 0), '__enter__': lambda s: s, '__exit__': lambda s, *a: None})\n"
        "print(sorted(dns_pruefung.eigene_adressen()), sorted(dns_pruefung.ausgangsadressen()))\n"
    )
    aus = subprocess.run([sys.executable, "-c", skript], capture_output=True, text=True, timeout=60)
    assert "203.0.113.77" not in aus.stdout, aus.stdout + aus.stderr
    assert "10.99.0.7" in aus.stdout, aus.stdout + aus.stderr


def test_protokollszene_hat_eine_sehr_lange_zeile():
    """Die Szene „Protokoll“ zeigt feste Zeilen, darunter eine lange — sonst bliebe der Kasten leer
    und Umbruch oder Überlauf blieben in den Bildern unsichtbar."""
    assert len(gate.LOG_ZEILEN) >= 3
    assert max(len(z) for z in gate.LOG_ZEILEN) > 200
    quelle = (WURZEL / "tools" / "durchsicht_gate.py").read_text("utf-8")
    assert 'aufnehmen(s, "log-mit-zeilen"' in quelle


def test_gate_browser_startet_mit_deutscher_umgebung():
    """Datumsfelder folgen der Umgebung des Browsers: ohne LC_ALL/LANG zeigt jedes „mm/dd/yyyy“."""
    quelle = (WURZEL / "tools" / "durchsicht_gate.py").read_text("utf-8")
    assert '"LC_ALL": "de_DE.UTF-8"' in quelle and '"LANG": "de_DE.UTF-8"' in quelle
    assert 'timezone_id="Europe/Vienna"' in quelle and 'locale="de-DE"' in quelle


def test_fehlerwaechter_meldet_500_konsolenfehler_und_js_fehler_aber_nicht_das_live_protokoll():
    """Der Wächter, der das Gate abbrechen lässt: Antwort ≥ 500, Konsolenfehler, JS-Fehler. Der absichtlich
    abgebrochene Live-Protokoll-Strom zählt nicht."""
    import pytest
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                                       # noqa: BLE001
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            def fall(seite_html, extra):
                s = b.new_page()
                liste = gate.fehler_sammeln(s)

                def weiter(route):
                    u = route.request.url
                    if u.endswith("/api"):
                        route.fulfill(status=500, body="x")
                    elif u.endswith("/log/stream"):
                        route.abort()
                    else:
                        route.fulfill(status=200, headers={"content-type": "text/html"}, body=seite_html)
                s.route("https://t.example/**", weiter)
                s.goto("https://t.example/")
                s.wait_for_timeout(300)
                s.close()
                return liste
            ruhig = fall("<p>ok</p><script>new EventSource('/log/stream').onerror=()=>{}</script>", "")
            assert ruhig == [], ruhig
            h500 = fall("<script>fetch('/api')</script>", "")
            assert any(x.startswith("Antwort 500") for x in h500), h500
            kons = fall("<script>console.error('kaputt')</script>", "")
            assert any("kaputt" in x for x in kons), kons
            js = fall("<script>nichtda()</script>", "")
            assert any("JS-Fehler" in x for x in js), js
        finally:
            b.close()
