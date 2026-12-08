"""Lauftexte („… wird geprüft …“, „läuft …“, „Verbinde…“) erscheinen nur über das gemeinsame Muster.

Eine Anzeige, die einen laufenden Vorgang nur als Text zeigt, dreht nicht und wirkt nach einem Hänger wie
„fertig“. Deshalb muss jede solche Zeichenkette in Vorlagen und JS an einem der gemeinsamen Aufrufe
hängen (gleiche Zeile oder die zwei davor): knopfAktion (dreht den Knopf bzw. die Anzeige),
laeuftZeigen, statusZeigen(…, 'laedt', …), die Statusplakette des Protokolls (setStatus), das Protokoll
des Lauf-Kastens der Aktualisierung (_aktProtokoll) oder der Textrückruf von knopfAktion (text(…)).
"""
import pathlib
import re

WURZEL = pathlib.Path(__file__).resolve().parents[1] / "app" / "webui"
DATEIEN = sorted(list((WURZEL / "templates").glob("*.html")) + list((WURZEL / "static").glob("*.js")))

LAUFTEXT = re.compile(
    r"""['"][^'"\n]*(?:\bwird [^'"\n]*(?:prüft|geprüft|übernommen|gelesen|eingespielt|wiederhergestellt)\s*(?:…|\.\.\.)"""
    r"""|\bläuft\b[^'"\n]*(?:…|\.\.\.|\()|Verbinde|Suche läuft)[^'"\n]*['"]""", re.I)
MUSTER = re.compile(r"knopfAktion\(|laeuftZeigen\(|statusZeigen\([^)]*'laedt'|setStatus\(|_aktProtokoll\(|\btext\(")


def verstoesse(dateien=DATEIEN):
    aus = []
    for p in dateien:
        zeilen = p.read_text(encoding="utf-8").splitlines()
        for i, z in enumerate(zeilen):
            if z.lstrip().startswith(("//", "*", "/*", "<!--", "{#")) or not LAUFTEXT.search(z):
                continue
            if not MUSTER.search("\n".join(zeilen[max(0, i - 2): i + 1])):
                aus.append(f"{p.name}:{i + 1}: {z.strip()[:110]}")
    return aus


def test_lauftexte_nur_ueber_das_gemeinsame_muster():
    assert verstoesse() == []


def test_pruefung_erkennt_einen_lauftext_als_blossen_text(tmp_path):
    f = tmp_path / "x.html"
    f.write_text("zelle.textContent = 'DNS wird geprüft …';\n")
    assert verstoesse([f]) != []
    f.write_text("laeuftZeigen(zelle, 'DNS wird geprüft …');\n")
    assert verstoesse([f]) == []
