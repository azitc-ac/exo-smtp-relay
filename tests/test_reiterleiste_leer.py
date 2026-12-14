"""reiterleistenEinrichten() greift nur auf `.nav-sub-tabs`; auf einer Seite ohne solche Leiste tut sie nichts
(auch das Gateway, das eigene Reiter hat, bekommt dieselbe Datei)."""
from pathlib import Path

import pytest

COMMON = Path(__file__).resolve().parent.parent / "app" / "webui" / "static" / "common.js"


def _lauf(html):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            s = b.new_page()
            fehler = []
            s.on("pageerror", lambda e: fehler.append(str(e)))
            s.set_content(html)
            s.add_script_tag(content=COMMON.read_text(encoding="utf-8"))
            vorher = s.evaluate("document.body.innerHTML")
            s.evaluate("reiterleistenEinrichten()")
            return fehler, vorher, s.evaluate("document.body.innerHTML")
        finally:
            b.close()


def test_ohne_leiste_ist_sie_ein_no_op():
    fehler, vorher, nachher = _lauf('<ul class="reiter"><li>Eins</li><li>Zwei</li></ul><p>Text</p>')
    assert fehler == [] and vorher == nachher


def test_mit_leiste_bekommt_sie_einen_rahmen_und_zwei_pfeile():
    fehler, vorher, nachher = _lauf('<ul class="nav-sub-tabs"><li class="nav-sub-tab active">A</li></ul>')
    assert fehler == []
    assert 'class="nav-sub-rahmen"' in nachher and nachher.count("nav-sub-pfeil") == 2
