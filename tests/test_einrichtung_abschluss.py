"""Einrichtung: „abgeschlossen“ folgt aus den Schritten, nicht allein aus dem Merker."""
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

from webui.routen.einrichtung import offene_schritte  # noqa: E402

SEITE = WURZEL / "app/webui/templates/einrichtung.html"

FERTIG = {"password_ok": True, "hostname": "relay.example.org", "dns": {"ok": True},
          "tls": {"vorhanden": True, "fehler": ""}, "azure_app_created": True,
          "connector_created": True, "geraete": 2}


def test_alles_erledigt_nichts_offen():
    assert offene_schritte(FERTIG) == []


def test_offener_schritt_drei_wird_genannt():
    assert offene_schritte({**FERTIG, "azure_app_created": False}) == [3]


def test_mehrere_offene_schritte_der_reihe_nach():
    z = {**FERTIG, "azure_app_created": False, "connector_created": False, "geraete": 0}
    assert offene_schritte(z) == [3, 4, 5]


def test_schritt_zwei_braucht_namen_dns_und_zertifikat():
    assert offene_schritte({**FERTIG, "tls": {"vorhanden": False}}) == [2]
    assert offene_schritte({**FERTIG, "tls": {"vorhanden": True, "fehler": "abgelaufen"}}) == [2]
    assert offene_schritte({**FERTIG, "dns": {"ok": False}}) == [2]
    assert offene_schritte({**FERTIG, "hostname": ""}) == [2]


def test_kopfzeile_und_schritt_sechs_fragen_die_offenen_schritte():
    t = SEITE.read_text(encoding="utf-8")
    assert "{% if e.setup_complete and not e.offene_schritte %}\n<div class=\"alert success\"" in t
    assert 'id="abschluss-offen"' in t
    assert 'id="step-6">' in t and "e.setup_complete and not e.offene_schritte %}done" in t
    assert "abschliessen(this)\" {% if e.setup_complete and not e.offene_schritte %}disabled" in t
