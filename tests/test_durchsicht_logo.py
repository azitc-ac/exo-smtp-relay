"""Das Anmelde-Logo darf die Referenzsummen der Durchsicht nicht vom Zeitpunkt der Aufnahme abhängen lassen.

Es ist ein animiertes SVG im <img>; die Regeln der Seite (animation:none) und reduced_motion des Browsers
erreichen es dort nicht. Das Gate liefert es deshalb im Ruhezustand aus."""
import sys

import pytest

from conftest import WURZEL

sys.path.insert(0, str(WURZEL / "tools"))
import durchsicht_gate as gate  # noqa: E402


def test_logo_wird_im_ruhezustand_ausgeliefert():
    svg = (WURZEL / "app" / "webui" / "static" / "login-logo.svg").read_text(encoding="utf-8")
    assert "animation: flug" in svg, "das Logo ist animiert (sonst braucht es das nicht)"
    ruhend = gate.logo_ruhend(svg)
    assert ".post{display:none!important}" in ruhend and ruhend.count("</style>") == 1
    assert ruhend.replace(".post{display:none!important}", "") == svg, "sonst bleibt alles unverändert"


def test_gate_liefert_das_logo_ueber_diesen_weg_aus():
    quelle = (WURZEL / "tools" / "durchsicht_gate.py").read_text(encoding="utf-8")
    assert "logo_ruhend(svg)" in quelle and "/static/login-logo.svg" in quelle


def test_aufleuchten_einer_statuszeile_gehoert_nicht_ins_bild():
    """statusZeigen setzt data-neu für 1,6 s (bei „weniger Bewegung“ als Rahmen). Das Gate nimmt es vor der
    Aufnahme weg — sonst hinge das Bild davon ab, ob die Aufnahme vor oder nach diesen 1,6 s fällt."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        try:
            s = b.new_page()
            s.set_content('<div class="statuszeile" data-zustand="fehler" data-neu>x</div>'
                          '<style>.statuszeile[data-neu]{outline:2px solid red}</style>')
            gate._ruhe(s)
            assert s.evaluate("() => document.querySelectorAll('[data-neu]').length") == 0
        finally:
            b.close()
