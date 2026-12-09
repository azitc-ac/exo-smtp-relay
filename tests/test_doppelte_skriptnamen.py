"""tools/doppelte_skriptnamen.js: Kein globaler Name zweimal in dem, was eine Seite lädt.

Die Prüfung läuft über die echte Oberfläche; hier wird geprüft, dass sie trennt (Gegenproben an künstlichen
Seiten): eine Funktion, die auch common.js oder base.html hat; ein zweites `const`; ein Baustein, der zweimal
eingebunden wird. Eine gleichnamige Funktion IN einer Funktion ist kein Fund.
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


def _pruefe(web: Path) -> dict:
    js = (f"const s = require({json.dumps(str(WURZEL / 'tools/doppelte_skriptnamen.js'))});"
          f"console.log(JSON.stringify(s.pruefe({json.dumps(str(web))})));")
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def _web(tmp_path: Path, seite: str, base: str = "", common: str = "function a() {}", teile: dict | None = None) -> Path:
    (tmp_path / "templates").mkdir(parents=True)
    (tmp_path / "static").mkdir()
    (tmp_path / "static" / "common.js").write_text(common, encoding="utf-8")
    (tmp_path / "templates" / "base.html").write_text(f"<script>{base}</script>{{% block c %}}{{% endblock %}}", encoding="utf-8")
    (tmp_path / "templates" / "seite.html").write_text('{% extends "base.html" %}{% block c %}' + seite + "{% endblock %}",
                                                       encoding="utf-8")
    for name, inhalt in (teile or {}).items():
        (tmp_path / "templates" / name).write_text(inhalt, encoding="utf-8")
    return tmp_path


def test_echte_oberflaeche_ist_frei_von_doppelten_namen():
    erg = _pruefe(WURZEL / "app" / "webui")
    assert erg["seiten"] >= 7, erg
    assert not erg["funde"], "\n".join(erg["funde"])


def test_funktion_die_common_js_schon_hat_ist_ein_fund(tmp_path):
    erg = _pruefe(_web(tmp_path, "<script>function a() {}</script>"))
    assert erg["funde"] and "„a“" in erg["funde"][0] and "common.js" in erg["funde"][0], erg


def test_zweites_const_aus_base_und_seite_ist_ein_fund(tmp_path):
    erg = _pruefe(_web(tmp_path, "<script>const ZONE = 2;</script>", base="const ZONE = 1;"))
    assert erg["funde"] and "„ZONE“" in erg["funde"][0], erg


def test_baustein_zweimal_eingebunden_ist_ein_fund(tmp_path):
    erg = _pruefe(_web(tmp_path, '{% include "_t.html" %}{% include "_t.html" %}',
                       teile={"_t.html": "<script>function senden() {}</script>"}))
    assert erg["funde"] and "„senden“" in erg["funde"][0], erg


def test_gleicher_name_in_einer_funktion_ist_kein_fund(tmp_path):
    erg = _pruefe(_web(tmp_path, "<script>function x() { function a() {} }</script>"))
    assert erg["funde"] == [], erg


def test_baustein_einmal_eingebunden_ist_kein_fund(tmp_path):
    erg = _pruefe(_web(tmp_path, '{% include "_t.html" %}', teile={"_t.html": "<script>function senden() {}</script>"}))
    assert erg["funde"] == [], erg
