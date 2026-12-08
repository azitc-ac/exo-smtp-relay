"""Meldungen: EINE showAlert/hideAlert (base.html), Farben nie aus JavaScript.

Lokale Überschreibungen von showAlert verhalten sich uneinheitlich (die einen
blenden aus, die anderen nicht). Eine Fehlermeldung, die verschwindet, während
man wegsieht, sagt nicht mehr, ob das Speichern gewirkt hat; die Meldung
bleibt deshalb überall stehen. Per JavaScript gesetzte Farben normalisiert der
Browser zu rgb(), die Dunkelmodus-Regeln greifen dann nicht.
"""
from __future__ import annotations

import re
from pathlib import Path

VORLAGEN = Path(__file__).parent.parent / "app/webui/templates"
STATISCH = Path(__file__).parent.parent / "app/webui/static"

# Farben aus JavaScript: null erlaubt.
# Erfasst werden Zuweisungen an style.color/background/…Color und style.cssText-
# Anweisungen (samt Folgezeilen), die eine Farbe enthalten. Zurücksetzen auf ''
# zählt nicht. Ausnahmen nur mit Grund.
_JS_FARBE = re.compile(r"\.style\.(color|background|backgroundColor|border\w*Color)\s*=(?!\s*['\"]['\"])")
# setProperty('color', …) umgeht die Zuweisungsform oben und wird eigens erfasst.
_SETPROPERTY = re.compile(r"\.style\.setProperty\(\s*['\"](color|background(-color)?|border(-\w+)?-color)['\"]")
_CSSTEXT = re.compile(r"style\.cssText\s*=")
_FARBANGABE = re.compile(r"(?<![-\w])(color|background(-color)?|border(-\w+)?-color)\s*:")
AUSNAHMEN = {
    ("common.js", "overlay.style.cssText"):
        "Abdunkelung hinter einem Dialog: halbtransparentes Schwarz (rgba) wirkt in "
        "beiden Modi gleich, es gibt keinen hellen Wert umzuschalten",
}


def _anweisung(text: str, i: int) -> str:
    """Anweisung ab i bis Zeilenende, über Folgezeilen hinweg, solange eine Zeile mit + endet."""
    j = text.find("\n", i)
    teil = text[i:j if j >= 0 else None]
    while j >= 0:
        k = text.find("\n", j + 1)
        folge = text[j:k if k >= 0 else None]
        # Die Anweisung geht weiter, wenn die Zeile mit + endet ODER die nächste mit + beginnt.
        if not (teil.rstrip().endswith("+") or folge.strip().startswith("+")):
            break
        teil += folge
        j = k
    return teil


def js_farben(text: str):
    for m in _JS_FARBE.finditer(text):
        yield m.start()
    for m in _SETPROPERTY.finditer(text):
        yield m.start()
    for m in _CSSTEXT.finditer(text):
        if _FARBANGABE.search(_anweisung(text, m.start())):
            yield m.start()


def test_show_alert_nur_in_base():
    treffer = [p.name for p in sorted(VORLAGEN.glob("*.html"))
               if re.search(r"function\s+(showAlert|hideAlert)\s*\(", p.read_text(encoding="utf-8"))]
    assert treffer == ["base.html"], treffer


def test_keine_farben_aus_javascript():
    funde = []
    # Vorlagen UND statische Skripte: dieselbe Regel gilt für JEDES Skript.
    for p in sorted(VORLAGEN.glob("*.html")) + sorted(STATISCH.glob("*.js")):
        text = p.read_text(encoding="utf-8")
        for i in js_farben(text):
            zeile = text[text.rfind("\n", 0, i) + 1:text.find("\n", i)].strip()
            if any(p.name == d and k in zeile for d, k in AUSNAHMEN):
                continue
            funde.append(f"{p.name}:{text.count(chr(10), 0, i) + 1}: {zeile[:100]}")
    assert not funde, ("Farbe per JavaScript gesetzt (greift im Dunkelmodus nicht): data-* setzen und im CSS "
                       "färben, Ergebnis per showMsg()/savePartial(), Umschalter per .btn-toggle:\n"
                       + "\n".join(funde))


def test_pruefer_erkennt_farben():
    assert list(js_farben("el.style.color = ok ? '#16a34a' : '#dc2626';"))
    assert list(js_farben("b.style.borderBottomColor = '#4f46e5';"))
    assert list(js_farben("x.style.cssText = 'padding:4px;color:#94a3b8';"))       # Farbe hinter ;
    assert list(js_farben("x.style.cssText = 'padding:4px;' +\n  'background:#eff6ff';"))  # Folgezeile
    assert list(js_farben("el.style.setProperty('background-color', '#fef2f2');"))
    assert list(js_farben("x.style.cssText = 'padding:4px;'\n  + 'background:#eff6ff';"))      # + am Zeilenanfang
    assert not list(js_farben("el.style.color = '';"))
    assert not list(js_farben("el.style.color = '' ;"))
    assert not list(js_farben("x.style.cssText = 'display:flex;gap:4px';"))
