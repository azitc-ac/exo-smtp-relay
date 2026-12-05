"""tools/spinnercheck.js: Knöpfe mit Serveraufruf laufen über knopfAktion().

Die Prüfung selbst läuft in der CI über alle Vorlagen. Hier wird geprüft, dass
sie trennt: Ein Knopf, dessen Weg einen Abruf erreicht, ist ein Fund — auch
über Zwischenfunktionen, auch bei lesenden Abrufen —, derselbe Weg über
knopfAktion() nicht. Ein Ausnahme-Eintrag ohne Treffer ist ebenfalls ein Fund.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WURZEL = Path(__file__).parent.parent
pytestmark = pytest.mark.skipif(
    shutil.which("node") is None or not (WURZEL / "tools/node_modules/acorn").exists(),
    reason="node/acorn fehlt (cd tools && npm ci)")


def _funde(html: str, datei: str = "probe.html") -> list[str]:
    js = (f"const s = require({json.dumps(str(WURZEL / 'tools/spinnercheck.js'))});"
          f"const fs = require('fs');"
          f"const g = s.funktionen(s.parse(fs.readFileSync({json.dumps(str(WURZEL / 'app/webui/static/common.js'))}, 'utf8')));"
          f"for (const n of ['fetch','postJSON','getJSON','sendJSON','sendeFormular','knopfAktion','laeuftZeigen']) g.delete(n);"
          f"console.log(JSON.stringify(s.pruefe({json.dumps(datei)}, {json.dumps(html)}, g)));")
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True,
                                     check=True).stdout)


def _seite(rumpf: str, knopf: str = 'onclick="los()"') -> str:
    return f'<button {knopf}>Los</button>\n<script>\n{rumpf}\n</script>'


@pytest.mark.parametrize("abruf", ["postJSON('/x', {})", "getJSON('/x')", "sendJSON('DELETE', '/x')"])
def test_abruf_ohne_knopfaktion_ist_ein_fund(abruf):
    assert _funde(_seite(f"async function los() {{ await {abruf}; }}"))


def test_abruf_ueber_zwischenfunktion_ist_ein_fund():
    funde = _funde(_seite("async function laden() { return getJSON('/x'); }\n"
                          "async function los() { await laden(); }"))
    assert funde and "los → laden → getJSON" in funde[0], funde


def test_listener_ist_ein_ausloeser():
    html = ("<button id=k>Los</button><script>\n"
            "document.getElementById('k').addEventListener('click', async () => { await postJSON('/x', {}); });\n"
            "</script>")
    assert _funde(html)


def test_ueber_knopfaktion_kein_fund():
    assert _funde(_seite(
        "async function los() { return knopfAktion(klickKnopf(), '', async () => {"
        " await postJSON('/x', {}); }); }")) == []


def test_savepartial_ist_geschuetzt():
    assert _funde(_seite("async function los() { await savePartial({A: 1}, null); }")) == []


def test_ohne_abruf_kein_fund():
    assert _funde(_seite("function los() { document.title = 'x'; }")) == []


def test_ausnahmen_haben_einen_grund():
    js = (f"console.log(JSON.stringify(require({json.dumps(str(WURZEL / 'tools/spinnercheck.js'))}).AUSNAHMEN))")
    ausnahmen = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True,
                                          check=True).stdout)
    assert ausnahmen
    for k, grund in ausnahmen.items():
        assert ":" in k and len(grund.strip()) >= 6, (k, grund)


def test_bestand_ist_sauber_und_jede_ausnahme_trifft():
    r = subprocess.run(["node", str(WURZEL / "tools/spinnercheck.js"),
                        str(WURZEL / "app/webui/templates"), str(WURZEL / "app/webui/static/common.js")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr


def test_unlesbares_seitenskript_ist_ein_fund():
    # Ohne Aufrufgraph fände die Prüfung auf der Seite still nichts.
    funde = _funde(_seite("async function los() { await postJSON('/x', {}); }\nconst = ;"))
    assert funde and "nicht lesbar" in funde[0], funde


def test_jinja_kommentar_im_skript_stoert_nicht():
    # {#- … -#} mitten im Skript (aktualisierung.html) ist kein JavaScript.
    funde = _funde(_seite("{#- Hinweis für die Vorlage -#}\nasync function los() { await postJSON('/x', {}); }"))
    assert funde and "los → postJSON" in funde[0], funde
