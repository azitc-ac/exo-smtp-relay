"""Kunden-Klicktest 03.12.2026 — PFX-Import und eindeutige Knöpfe.
M11/M22: zwei gleich beschriftete „PFX importieren“, Kennwort ohne Beschriftung hinter dem Knopf, Import
startete bei der Dateiauswahl (wer zuerst wählte, importierte ohne Kennwort). M18: Statuszeile blieb auf
„Kein Zertifikat“. M19: kein Hinweis auf die interne CA. M10/M17: PFX nicht im Assistenten, „Let's Encrypt
empfohlen“ auch für .home.local, „Automatisch erneuern“ angehakt, obwohl es nicht wirkt."""
import collections
import re
from html.parser import HTMLParser

import pytest

from test_oberflaeche import _anmelden, client  # noqa: F401  (Fixture)


class _Knoepfe(HTMLParser):
    def __init__(self):
        super().__init__()
        self.knoepfe, self._akt = [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "button" or (tag in ("a", "label") and "btn" in (a.get("class") or "").split()):
            self._akt = [tag, ""]

    def handle_data(self, data):
        if self._akt:
            self._akt[1] += data

    def handle_endtag(self, tag):
        if self._akt and tag == self._akt[0]:
            self.knoepfe.append(" ".join(self._akt[1].split()))
            self._akt = None


# „Speichern“ am Ende jeder Karte speichert genau diese Karte — Konvention wie im Gateway (common.js).
_ERLAUBT_DOPPELT = {"Speichern"}


@pytest.mark.parametrize("pfad", ["/", "/relay", "/einstellungen", "/einrichtung", "/backup", "/aktualisierung", "/log"])
def test_kein_knopftext_zweimal_auf_einer_seite(client, pfad):  # noqa: F811
    """Geschwister-Suchlauf M11 als Test: gleich beschriftete Knöpfe auf EINER Seite."""
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de", "LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos"})
    p = _Knoepfe()
    p.feed(client.get(pfad).text)
    doppelt = {k: n for k, n in collections.Counter(p.knoepfe).items() if n > 1 and k and k not in _ERLAUBT_DOPPELT}
    assert not doppelt, doppelt


def _pfx_bloecke(seite):
    return {m.group(1): seite[m.start():seite.index("</button>", m.start())]
            for m in re.finditer(r'<div class="pfx-import" id="([\w-]+)"', seite)}


def test_einstellungen_zwei_eindeutige_pfx_bloecke_kennwort_vor_datei_vor_knopf(client):  # noqa: F811
    _anmelden(client)
    seite = client.get("/einstellungen").text
    assert "PFX importieren" not in seite
    bloecke = _pfx_bloecke(seite)
    assert set(bloecke) == {"auth-pfx", "tls-pfx"}, bloecke.keys()
    assert "Auth-Zertifikat (PFX) hochladen" in bloecke["auth-pfx"]
    assert "TLS-Zertifikat (PFX) hochladen" in bloecke["tls-pfx"]
    for kid, b in bloecke.items():
        pw, datei, knopf = b.index(f'id="{kid}-pw"'), b.index(f'id="{kid}-datei"'), b.index(f'id="{kid}-btn"')
        assert pw < datei < knopf, kid                                     # Kennwort → Datei → Knopf
        assert f'<label for="{kid}-pw">Kennwort der PFX-Datei</label>' in b, kid
        assert re.search(rf'id="{kid}-btn" disabled', b), kid             # erst nach der Dateiwahl
        datei_tag = b[b.rindex("<input", 0, datei):b.index(">", datei)]
        assert "pfxGewaehlt" in datei_tag and "Hochladen" not in datei_tag, datei_tag  # Wahl ≠ Import


def test_interner_name_pfx_zuerst_ohne_le_empfehlung(client):  # noqa: F811
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay-manuell.home.local", "LE_METHODE": "dns01", "DNS01_PROVIDER": ""})
    import dns_pruefung
    orig = dns_pruefung.pruefen
    dns_pruefung.pruefen = lambda name: {"ok": True, "hinweis": ""}
    try:
        seite = client.get("/einrichtung").text
    finally:
        dns_pruefung.pruefen = orig
    schritt = seite.split('id="step-2"', 1)[1].split('id="step-3"', 1)[0]
    assert 'id="le-empfohlen"' not in schritt and 'id="le-nicht-moeglich"' in schritt
    assert 'id="ass-pfx"' in schritt and schritt.index('id="pfx-weg"') < schritt.index("TLS-Zertifikat von Let's Encrypt")
    haken = re.search(r'<input type="checkbox" id="LE_AUTO_RENEW"[^>]*>', schritt).group(0)
    assert "disabled" in haken and "checked" not in haken, haken


def test_oeffentlicher_name_le_empfohlen_pfx_daneben(client):  # noqa: F811
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de", "LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos",
                           "LE_AUTO_RENEW": True})
    import dns_pruefung
    orig = dns_pruefung.pruefen
    dns_pruefung.pruefen = lambda name: {"ok": True, "hinweis": ""}
    try:
        seite = client.get("/einrichtung").text
    finally:
        dns_pruefung.pruefen = orig
    schritt = seite.split('id="step-2"', 1)[1].split('id="step-3"', 1)[0]
    assert 'id="le-empfohlen"' in schritt and 'id="ass-pfx"' in schritt
    haken = re.search(r'<input type="checkbox" id="LE_AUTO_RENEW"[^>]*>', schritt).group(0)
    assert "checked" in haken and "disabled" not in haken, haken


@pytest.mark.parametrize("name, oeffentlich", [
    ("relay.firma.de", True), ("relay-manuell.home.local", False), ("relay", False),
    ("10.0.0.5", False), ("relay.lan", False), ("relay.corp", False), ("", False)])
def test_oeffentlicher_name(name, oeffentlich):
    import tls_cert
    assert tls_cert.oeffentlicher_name(name) is oeffentlich


def test_test_ca_gilt_als_nicht_oeffentlich_und_wird_benannt(client):  # noqa: F811
    import tls_cert
    import zert_hilfe
    zert_hilfe.ablegen("relay.firma.de")
    i = tls_cert.info()
    assert i["oeffentlich"] is False and i["aussteller_name"] == "Test-CA R1"
    _anmelden(client)
    seite = client.get("/einstellungen").text
    assert "Keine öffentliche CA" in seite and "„Test-CA R1“" in seite
