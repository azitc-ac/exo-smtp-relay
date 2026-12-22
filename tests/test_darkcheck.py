"""Der Dunkelmodus-Prüfer muss die Fälle sehen, für die er gebaut ist.

Ein Kasten, der per `el.style.background = '#dcfce7'` hellgrün gefärbt wird,
leuchtet im Dunkelmodus auf — genau dafür gibt es die Prüfung. Drei Fallen, an
denen ein Prüfer 0 Lücken meldet und doch etwas übersieht:

1. `_JS_STYLE` fängt die Zuweisung, `_DECL` sucht im Wert aber ein
   `eigenschaft:#hex`. Bei `el.style.background = '#hex'` steht die
   Eigenschaft LINKS vom Gleichheitszeichen — im Wert also nichts, was das
   Muster trifft. Die Schleife liefe leer durch.
2. `border-top:1px solid #e2e8f0` trifft ein einfaches `_DECL` ebenfalls nicht:
   zwischen `:` und dem Hex steht noch `1px solid`.
3. Eine Ausnahme je DATEI (statt je Stelle) nimmt mehr heraus als gemeint —
   etwa einen hellen Trennstrich zwei Funktionen weiter.

⚠️ Ein grüner Lauf beweist nichts, solange nicht geprüft ist, dass der Prüfer
bei zurückgebautem Fehler ROT wird; die Fälle unten sind deshalb Mutationen.

Der letzte Test prüft die GEGENRICHTUNG: Ein Werkzeug, das auch Richtiges
anmahnt, wird weggedrückt.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
SKRIPT = WURZEL / "tools" / "darkcheck.py"
VORLAGEN = WURZEL / "app" / "webui" / "templates"
CSS = WURZEL / "app" / "webui" / "static" / "dark-mode.css"


def _lauf(vorlagen: Path) -> int:
    return subprocess.run(
        [sys.executable, str(SKRIPT), str(vorlagen), str(CSS)],
        capture_output=True, text=True, cwd=str(WURZEL)).returncode


def test_bestand_ist_sauber():
    assert _lauf(VORLAGEN) == 0


@pytest.fixture
def kopie(tmp_path):
    """Die Mutationen laufen auf einer Kopie — der Baum bleibt unberührt."""
    ziel = tmp_path / "templates"
    shutil.copytree(VORLAGEN, ziel)
    return ziel


# (Name, Datei, gesuchter Text, Ersatz, soll_anschlagen)
FAELLE = [
    ("nackter Hex ohne Eigenschaftsnamen", "einstellungen.html",
     "ziel.dataset.ergebnis = r.ok ? r.zustand : 'nicht_geprueft';",
     "ziel.style.background = '#dcfce7';", True),
    # ⚠️ Der Rahmen steht NEBEN einer Textfarbe, und das ist der Punkt: Stünde er allein, bliebe der
    # Fall grün, auch wenn die Kurzschreibweise fehlt — der Rückfall auf den nackten Hex stuft die
    # Zuweisung über cssText ohnehin als Fläche ein. Mit Textfarbe daneben hat `_DECL` einen Treffer,
    # der Rückfall entfällt, und der Rahmen wird nur gesehen, wenn das Muster `1px solid` überspringt.
    ("Rahmen in Kurzschreibweise neben einer Textfarbe", "einstellungen.html",
     "ziel.dataset.ergebnis = r.ok ? r.zustand : 'nicht_geprueft';",
     "ziel.style.cssText = 'color:#dc2626;border-top:1px solid #e2e8f0';", True),
    ("Fläche per cssText", "einstellungen.html",
     "ziel.dataset.ergebnis = r.ok ? r.zustand : 'nicht_geprueft';",
     "ziel.style.cssText = 'background:#f8fafc';", True),
    # Gegenrichtung: Textfarbe steht auf dem Grund der Seite und ist auf hell wie dunkel lesbar.
    # Schlägt sie an, meldet die Prüfung viele Vorlagen auf einmal — und wird dann pauschal weggedrückt.
    ("Textfarbe darf nicht anschlagen", "einstellungen.html",
     "ziel.dataset.ergebnis = r.ok ? r.zustand : 'nicht_geprueft';",
     "ziel.style.color = '#dc2626';", False),
]


@pytest.mark.parametrize("name,datei,alt,neu,soll", FAELLE,
                         ids=[f[0] for f in FAELLE])
def test_mutation(kopie, name, datei, alt, neu, soll):
    p = kopie / datei
    text = p.read_text("utf-8")
    assert alt in text, (
        f"Anker {alt!r} steht nicht mehr in {datei} — die Mutation trifft ins "
        f"Leere und der Test bestätigt sich selbst.")
    p.write_text(text.replace(alt, neu, 1), "utf-8")
    rc = _lauf(kopie)
    if soll:
        assert rc != 0, f"{name}: die Prüfung übersieht den zurückgebauten Fehler"
    else:
        assert rc == 0, f"{name}: die Prüfung beanstandet etwas Zulässiges"


def test_ausnahmen_gelten_je_farbe_nicht_je_datei():
    """Die strukturelle Ursache, nicht nur ihr Symptom."""
    quelle = SKRIPT.read_text("utf-8")
    assert "JS_FLAECHEN_OK" in quelle, (
        "Ausnahmen für JS-gesetzte Flächen fehlen — ohne sie greift entweder "
        "die dateiweite Liste oder es gibt gar keine.")
    assert "erlaubt = JS_FLAECHEN_OK.get(fname, {})" in quelle, (
        "Die Auswertung hält die Farben nicht gegen die Liste.")
