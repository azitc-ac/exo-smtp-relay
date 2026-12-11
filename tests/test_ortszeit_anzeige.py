"""Zeitpunkte, die ein Betreiber liest, stehen in der Anzeige-Zeitzone und deutsch — nie roh in UTC
und nie in der Zeitzone des Browsers.

Eine Regel trägt erst, wenn ein Test sie erzwingt: Es gibt EINEN Filter (`ortszeit`, Python/Jinja) und EINE
Funktion (`ortszeitJs`, Skript in base.html). Wer an anderer Stelle formatiert, fällt hier auf.

Ausnahmen (begründet):
* Zeilen des Live-Protokolls („2026-12-01 10:00:01 INFO …“) sind Inhalt des Protokolls, kein Anzeigetext.
* `log_manager.py` normiert nur die EINGABE eines Zeitfilters.
* `direktweg._ortszeit` fällt ohne Oberfläche auf „… UTC“ zurück (nur außerhalb der Weboberfläche).
* `static/common.js` ist gespiegelt; seine `toLocaleString` formatiert eine Zahl (Betrag), keine Zeit.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"

_PY_ROH = re.compile(r"""replace\(['"]T['"], ['"] ['"]\)|['"]%d\.%m\.%Y %H:%M(:%S)? UTC['"]""")
_WEB_ROH = re.compile(r"""replace\(['"]T['"],\s*['"] ['"]\)|\}\}\s*UTC\b|\[:10\]|\.(?:slice|substring|substr)\(\s*0\s*,\s*10\s*\)""")
_LOCALE = re.compile(r"""\.toLocale(?:Date|Time)?String\(""")

PY_AUSNAHMEN = {"log_manager.py", "direktweg.py"}
JS_AUSNAHMEN = {"common.js"}


def _py_funde(text: str) -> list[str]:
    return [z.strip()[:90] for z in text.splitlines() if _PY_ROH.search(z) and not z.lstrip().startswith("#")]


def _web_funde(text: str) -> list[str]:
    funde = []
    for z in text.splitlines():
        if z.lstrip().startswith("//"):
            continue
        if _WEB_ROH.search(z):
            funde.append(z.strip()[:90])
        elif _LOCALE.search(z) and "timeZone" not in z:
            funde.append("toLocale…String ohne timeZone: " + z.strip()[:70])
    return funde


def test_ortszeit_rechnet_in_die_eingestellte_zone(monkeypatch):
    from webui import deps
    monkeypatch.setattr(deps.settings_store, "get", lambda k, d=None: "Europe/Berlin" if k == "LOG_TIMEZONE" else d)
    assert deps.ortszeit("2026-12-07T19:18:22Z") == "07.12.2026 20:18"
    assert deps.ortszeit("2026-07-01T23:30:00Z") == "02.07.2026 01:30"          # Tageswechsel + Sommerzeit
    assert deps.ortszeit("2026-12-07T19:18:22") == "07.12.2026 20:18"           # ohne Zone gilt UTC
    assert deps.ortszeit("") == "" and deps.ortszeit(None) == ""
    assert deps.ortszeit("gestern") == "gestern"                                # kein Zeitpunkt: unverändert


def test_kein_roher_utc_zeitstempel_in_python_texten():
    funde = []
    for datei in sorted(APP.rglob("*.py")):
        if datei.name in PY_AUSNAHMEN:
            continue
        funde += [f"{datei.relative_to(APP)}: {f}" for f in _py_funde(datei.read_text(encoding="utf-8"))]
    assert not funde, "Roher UTC-Zeitstempel für den Betreiber — webui.deps.ortszeit nutzen:\n  " + "\n  ".join(funde)


def test_keine_rohe_zeit_und_keine_browserzone_in_vorlagen_und_skripten():
    funde = []
    for datei in sorted((APP / "webui").rglob("*")):
        if datei.suffix not in {".html", ".js"} or datei.name in JS_AUSNAHMEN:
            continue
        funde += [f"{datei.relative_to(APP)}: {f}" for f in _web_funde(datei.read_text(encoding="utf-8"))]
    assert not funde, ("Rohe ISO-Zeit oder Browser-Zeitzone — `|ortszeit` bzw. ortszeitJs()/uhrzeitJs() nutzen:\n  "
                       + "\n  ".join(funde))


def test_gegenprobe_die_muster_schlagen_an():
    """Ohne diese Probe wäre ein stilles Nichtfinden von einem Grün nicht zu unterscheiden."""
    assert _py_funde("x = zeit[:16].replace('T', ' ')")
    assert _py_funde("x = t.strftime('%d.%m.%Y %H:%M UTC')")
    assert _web_funde("return d.toLocaleString('de-DE', {hour: '2-digit'});")
    assert _web_funde("const s = String(iso).slice(0, 10);")
    assert not _web_funde("return d.toLocaleString('de-DE', {timeZone: ZEITZONE});")


def test_jede_seite_nutzt_die_gemeinsame_zeitfunktion():
    """Die Funktion steht einmal in base.html; keine Seite baut sich eine eigene."""
    base = (APP / "webui/templates/base.html").read_text(encoding="utf-8")
    assert "function ortszeitJs(" in base and "function uhrzeitJs(" in base and "const ZEITZONE" in base
    for datei in sorted((APP / "webui/templates").glob("*.html")):
        if datei.name == "base.html":
            continue
        text = datei.read_text(encoding="utf-8")
        assert "function ortszeitJs(" not in text and "const ZEITZONE" not in text, f"{datei.name}: eigene Zeitfunktion"


def test_ortszeitjs_rechnet_in_die_zone_und_deutsch():
    node = shutil.which("node")
    if not node:
        pytest.skip("node fehlt (in der CI vorhanden)")
    q = (APP / "webui/templates/base.html").read_text(encoding="utf-8")
    i = q.index("function ortszeitJs(")
    j = q.index("function uhrzeitJs(")
    k = q.index("\n      }\n", j) + 9
    js = ("const ZEITZONE = 'Europe/Berlin';\n" + q[i:k]
          + "\nconsole.log(JSON.stringify([ortszeitJs('2026-12-07T19:18:22Z'), ortszeitJs('2026-12-07T19:18:22Z', true),"
            " ortszeitJs('2026-07-01T23:30:00Z'), ortszeitJs(''), ortszeitJs('gestern'), ortszeitJs('2026-12-07T19:18:22Z', false, true),"
            " uhrzeitJs(new Date('2026-12-07T19:18:22Z'))]))")
    r = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=20, check=True)
    import json
    assert json.loads(r.stdout) == ["07.12.2026 20:18", "07.12.2026 20:18:22", "02.07.2026 01:30", "", "gestern",
                                    "07.12.26 20:18", "20:18:22"]


def _dkim_liste(monkeypatch, seit):
    import dkim_signatur as d
    monkeypatch.setattr(d, "_domaenen", lambda: {"example.com": "s1"})
    monkeypatch.setattr(d, "dns_eintrag", lambda dom: {"domain": dom, "selektor": "s1", "name": "n", "wert": "w"})
    monkeypatch.setattr(d, "wechsel_eintrag", lambda dom: {"selektor": "s2", "name": "n2", "wert": "w2"})
    monkeypatch.setattr(d, "_wechsel", lambda: {"example.com": {"seit": seit}})
    monkeypatch.setattr(d, "_alt", lambda: {})
    return d.liste()[0]["wechsel"]["seit"]


def test_dkim_seit_steht_in_der_anzeige_zeitzone(monkeypatch):
    import settings_store
    monkeypatch.setattr(settings_store, "_data", {**settings_store._data, "LOG_TIMEZONE": "Europe/Berlin"})
    assert _dkim_liste(monkeypatch, "2026-12-07T19:18:22+00:00") == "07.12.2026 20:18"
    monkeypatch.setattr(settings_store, "_data", {**settings_store._data, "LOG_TIMEZONE": "America/New_York"})
    assert _dkim_liste(monkeypatch, "2026-12-07T19:18:22+00:00") == "07.12.2026 14:18", "folgt der Einstellung"
    assert _dkim_liste(monkeypatch, "kein Zeitpunkt") == "", "unlesbar: leer, kein Absturz"


def test_dkim_zeit_hat_keinen_ausweichweg_auf_utc():
    """Im App-Kontext gibt es EINE Funktion (settings_store.ortszeit) ohne Weiche: kein Import aus der
    Oberfläche, kein `except`, kein UTC-Text — sonst fiele ein Repo ohne diese Oberfläche still auf UTC zurück."""
    import ast
    quelle = (APP / "dkim_signatur.py").read_text(encoding="utf-8")
    baum = ast.parse(quelle)
    fn = next(n for n in ast.walk(baum) if isinstance(n, ast.FunctionDef) and n.name == "_anzeige_zeit")
    kurz = ast.get_source_segment(quelle, fn)
    assert "settings_store.ortszeit(" in kurz, kurz
    assert not [n for n in ast.walk(fn) if isinstance(n, (ast.Try, ast.Import, ast.ImportFrom))], \
        "keine Weiche: weder try/except noch ein Import in der Funktion"
    assert "UTC" not in kurz.split('"""')[2], "kein UTC-Rückfall im Code"
    assert "webui" not in quelle, "die Spiegeldatei kennt die Oberfläche nicht"
