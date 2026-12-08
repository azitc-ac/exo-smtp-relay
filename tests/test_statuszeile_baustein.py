"""Jede Statusanzeige läuft über den Baustein `statusZeigen()` / `statuszeile()`.

Eine Statusanzeige ist ein Element, dessen id auf `-stand` oder `-status` endet: Sie
zeigt einen Zustand, der sich durch eine Aktion ändert. Sie wird

  * serverseitig über das Makro `statuszeile('id', zustand)` aus `_statuszeile.html`
    gerendert (nie als Hinweis-Text mit eigener Farbe), und
  * im Browser nur über `statusZeigen(el, zustand, text)` fortgeschrieben — nie per
    `textContent`/`innerHTML`, denn das ließe Farbe, Symbol und Aufleuchten stehen.

Regel: Der Zustand steht in der Karte, in der man ihn schaltet; Folgekarten
verweisen nur auf die Quelle. Eine Zeile mit `quelle` braucht deshalb einen Verweis
(`href`), sonst ist sie ein zweiter, unverbundener Zustand.

Was keine Statusanzeige im Sinn des Bausteins ist, steht mit Grund in `AUSNAHMEN` (im Relay leer).
"""
import re
from pathlib import Path

WEBUI = Path(__file__).resolve().parent.parent / "app" / "webui"
VORLAGEN = sorted((WEBUI / "templates").glob("*.html"))

ID_MUSTER = re.compile(r'\bid="([A-Za-z0-9_-]*-(?:stand|status))"')

# Keine Ausnahmen: Im Relay ist jede Anzeige mit id …-stand/-status eine Statuszeile.
AUSNAHMEN: dict[str, str] = {}


def _ids():
    for f in VORLAGEN:
        text = f.read_text(encoding="utf-8")
        # id="…" im Rohtext UND die über das Makro gerenderten ids — sonst wäre eine
        # umgestellte Zeile für die Prüfung unsichtbar (Gegenprobe: roh beschreiben → rot).
        gefunden = set(ID_MUSTER.findall(text)) | set(re.findall(r"statuszeile\(\s*'([^']+)'", text))
        for i in sorted(gefunden):
            yield f, text, i


def test_jede_statusanzeige_ist_baustein_oder_begruendete_ausnahme():
    lose = []
    for f, text, i in _ids():
        if i in AUSNAHMEN:
            continue
        if re.search(r"statuszeile\(\s*'" + re.escape(i) + "'", text):
            continue
        lose.append(f"{f.name}: {i}")
    assert not lose, (
        "Statusanzeige ohne Baustein — serverseitig {% call statuszeile('id', zustand) %}, "
        "im Browser statusZeigen(); oder mit Grund in AUSNAHMEN: " + ", ".join(lose))


def test_baustein_zeilen_werden_nie_roh_beschrieben():
    roh = []
    for f, text, i in _ids():
        if i in AUSNAHMEN:
            continue
        if re.search(r"getElementById\('" + re.escape(i) + r"'\)\s*\.(?:textContent|innerHTML|style)", text):
            roh.append(f"{f.name}: {i}")
        # Variable aus getElementById('i'), danach .textContent/.innerHTML auf ihr
        for m in re.finditer(r"(?:const|let|var)\s+(\w+)\s*=\s*document\.getElementById\('" + re.escape(i) + r"'\)", text):
            rest = text[m.end():]
            ende = re.search(r"\n\s*(?:async\s+)?function\b", rest)   # nur im selben Funktionsrumpf
            rumpf = rest[:ende.start()] if ende else rest
            if re.search(r"\b" + m.group(1) + r"\.(?:textContent|innerHTML)\s*=", rumpf):
                roh.append(f"{f.name}: {i} (über {m.group(1)})")
    assert not roh, "Statuszeile roh beschrieben statt über statusZeigen(): " + ", ".join(roh)


def test_ausnahmen_sind_keine_leichen():
    """Eine Ausnahme ohne Element lässt die Liste verwildern."""
    vorhanden = {i for _, _, i in _ids()}
    alt = sorted(set(AUSNAHMEN) - vorhanden)
    assert not alt, f"AUSNAHMEN nennt Elemente, die es nicht gibt: {alt}"


def test_quelle_braucht_verweis():
    """`quelle` ohne href ist ein zweiter, unverbundener Zustand (Regel: Folgekarten verweisen)."""
    ohne = []
    for f in VORLAGEN:
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(r"statuszeile\('([^']+)',\s*'[^']+',\s*'([^']*)'(?:,\s*'([^']*)')?\)", text):
            if m.group(2) and not m.group(3):
                ohne.append(f"{f.name}: {m.group(1)}")
        for m in re.finditer(r"quelle:\s*\{([^}]*)\}", text):
            if "href" not in m.group(1):
                ohne.append(f"{f.name}: quelle {{{m.group(1)[:40]}}}")
    assert not ohne, "Statuszeile mit Quelle ohne Verweis: " + ", ".join(ohne)


def test_statuszeile_farben_nur_ueber_zustand():
    """Der Baustein setzt data-zustand — Farben stehen in style.css UND dark-mode.css."""
    css = (WEBUI / "static" / "style.css").read_text(encoding="utf-8")
    dunkel = (WEBUI / "static" / "dark-mode.css").read_text(encoding="utf-8")
    for z in ("ok", "warnung", "fehler", "aus", "laedt"):
        assert f'.statuszeile[data-zustand="{z}"]' in css, z
        assert f'[data-theme="dark"] .statuszeile[data-zustand="{z}"]' in dunkel, z
