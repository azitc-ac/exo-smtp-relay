"""Eine Einstellungszeile hat genau eine von zwei Formen.

Ohne prüfbare Regel reißt jede Layoutkorrektur an anderer Stelle eine neue
Lücke. Beispiel: Eine feste Spaltenbreite für Beschriftungen bringt die
Eingabefelder zum Fluchten, presst aber Kontrollkästchen-Texte auf drei bis
vier Zeilen.

⚠️ Der zweite Test ist der wichtigere: Ein Werkzeug, das richtige Stellen
anmahnt, wird weggedrückt. Geprüft
wird deshalb auch, was ausdrücklich NICHT beanstandet werden darf.
"""
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
SKRIPT = WURZEL / "tools" / "zeilencheck.py"
VORLAGEN = WURZEL / "app" / "webui" / "templates"
import re as _re

STYLE = (WURZEL / "app" / "webui" / "static" / "style.css").read_text("utf-8")

# ⚠️ CSS OHNE Kommentare — und zwar für JEDE Prüfung hier.
#
# Falle: Ein Test sucht eine Eigenschaft im Regelblock und findet sie im
# Kommentar darüber, der sie erklärt. Entfernt man die Eigenschaft, bleibt er
# grün — er täuscht eine Absicherung vor.
#
# Die Stylesheets dieses Projekts sind kommentarreich, weil dort die
# Begründungen stehen. Deshalb hier einmal zentral entfernt, statt es in jeder
# Prüfung zu wiederholen.
STYLE_PUR = _re.sub(r"/\*.*?\*/", " ", STYLE, flags=_re.S)


def test_bestand_haelt_die_zwei_formen():
    r = subprocess.run([sys.executable, str(SKRIPT)], cwd=str(WURZEL),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_beschriftung_steht_ueber_dem_feld():
    """Die Zeile ist eine Spalte: Beschriftung oben, Eingabe darunter, auf jeder
    Breite. Eine feste Beschriftungsspalte zwänge lange Beschriftungen in
    Umbrüche und liesse rechts Fläche leer.

    ⚠️ Auf die WIRKUNG prüfen, nicht auf das Vorkommen eines Selektors; die
    gerenderte Gegenprobe steht in test_mobil_alle_seiten
    (test_einstellungszeilen_gerendert)."""
    import re
    regel = re.search(r"(?m)^\.settings-row\s*\{([^}]*)\}", STYLE_PUR)
    assert regel, "keine Grundregel für .settings-row"
    assert re.search(r"flex-direction:\s*column", regel.group(1)), (
        "Die Einstellungszeile steht nicht als Spalte — die Beschriftung rückt "
        "neben das Feld.")
    assert not re.search(r"\.settings-row > label[^{]*\{[^}]*flex:\s*0 0 \d+px", STYLE_PUR), (
        "Die Beschriftung hat wieder eine feste Spaltenbreite.")


def test_keine_zeile_setzt_die_ausrichtung_von_hand():
    """Eine Zeile mit `align-items` im Stilattribut hebt das Strecken auf: Die
    Kontrollspalte schrumpft auf ihren Inhalt, ihr Erklärtext bricht mitten in
    der Karte um."""
    import re
    funde = [f"{p.name}: {m.group(0)[:80]}"
             for p in sorted(VORLAGEN.glob("*.html"))
             for m in re.finditer(r'class="settings-row"[^>]*style="[^"]*align-items[^"]*"',
                                  p.read_text("utf-8"))]
    assert not funde, funde


def test_feldspalte_gilt_nur_fuer_direkte_kinder():
    """⚠️ Die Feldspalte darf nur direkte Kinder der Zeile treffen.

    Ohne Kindkombinator trifft die Regel jedes Label, das erstes Kind seines
    Elternteils ist — auch die Kontrollkästchen in `.settings-control`. Die ist
    senkrecht aufgebaut, dort wird aus der Basis eine HÖHE: 200px Leere
    zwischen den Kästchen.
    """
    assert ".settings-row > label:first-child" in STYLE_PUR
    import re
    assert not re.search(r"(?<!>)(?<!\.)\s\.settings-row label:first-child",
                         STYLE_PUR), (
        "`.settings-row label:first-child` ohne `>` trifft auch verschachtelte "
        "Labels — in der senkrechten Kontrollspalte wird daraus eine Höhe.")


def _baum(tmp_path, zeile: str):
    ziel = tmp_path / "app" / "webui" / "templates"
    ziel.mkdir(parents=True)
    (ziel / "x.html").write_text(zeile, encoding="utf-8")
    sys.path.insert(0, str(WURZEL / "tools"))
    import zeilencheck
    return zeilencheck.pruefe(tmp_path)


def test_nachgebaute_beschriftungsspalte_wird_gemeldet(tmp_path):
    """Gegenprobe: Der Prüfer meldet eine Zeile mit von Hand gebauter Spalte — sonst wäre das Grün leer."""
    zeile = ('<div class="settings-row">\n  <label style="min-width:200px">Name</label>\n'
             '  <input id="n">\n</div>\n')
    assert _baum(tmp_path, zeile), "Nachbau der Beschriftungsspalte wurde nicht gemeldet"


def test_ueberschrift_als_zeile_wird_gemeldet(tmp_path):
    zeile = ('<div class="settings-row">\n  <label>Optionen</label>\n'
             '  <input type="checkbox" id="c">\n  <label class="checkbox-label" for="c">Alles senden</label>\n</div>\n')
    assert _baum(tmp_path, zeile), "Überschrift als Zeile wurde nicht gemeldet"


def test_kurzer_zusatz_neben_dem_schalter_bleibt_erlaubt(tmp_path):
    """Die Gegenrichtung: Der Prüfer darf nicht alles anmahnen."""
    zeile = ('<div class="settings-row">\n  <label for="c">Relay eingeschaltet</label>\n'
             '  <input type="checkbox" id="c">\n  <span class="hint">Abgeschaltet weist der Dienst ab.</span>\n</div>\n')
    assert _baum(tmp_path, zeile) == []
