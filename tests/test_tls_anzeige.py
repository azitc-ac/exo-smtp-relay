"""Zertifikatsanzeige: ein Datumsformat (TT.MM.JJJJ), Statuszeilen und Erneuerungskasten
folgen sofort dem, was gerade passiert ist — nicht erst nach dem Neuladen."""
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from test_erneuerung import NAME, _st  # noqa: E402
from test_oberflaeche import _anmelden, client  # noqa: E402,F401  (Fixture)

VORLAGEN = Path(__file__).resolve().parent.parent / "app/webui/templates"


def test_datum_tt_mm_jjjj():
    import erneuerung
    assert erneuerung.datum("2027-03-03T00:00:00") == "03.03.2027"
    assert erneuerung.datum("2027-03-03T23:59:59Z") == "03.03.2027"
    assert erneuerung.datum("") == ""
    assert erneuerung.datum("kaputt") == "kaputt"


def test_vorlagen_zeigen_kein_rohes_isodatum():
    """Kein Ausschnitt [:10] / slice(0, 10) aus einem ISO-Zeitpunkt in den Vorlagen — dafür gibt es
    den Filter „datum“ und datumDe() (base.html)."""
    funde = []
    for p in VORLAGEN.glob("*.html"):
        for nr, zeile in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\[:10\]|slice\(0,\s*10\)", zeile):
                funde.append(f"{p.name}:{nr}: {zeile.strip()}")
    assert not funde, funde


def test_seiten_zeigen_gueltig_bis_deutsch(client, monkeypatch):  # noqa: F811
    import settings_store
    import tls_cert
    monkeypatch.setattr(tls_cert, "info", lambda: {**_st(), "selbstsigniert": False, "oeffentlich": True,
                                                    "aussteller_name": "Let's Encrypt"})
    settings_store.update({"PUBLIC_HOSTNAME": NAME, "LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos"})
    _anmelden(client)
    for pfad in ("/einstellungen", "/einrichtung"):
        html = client.get(pfad).text
        assert "gültig bis 03.03.2027" in html, pfad
        assert "2027-03-03" not in html, pfad


def test_api_erneuerung_folgt_der_gespeicherten_einstellung(client, monkeypatch):  # noqa: F811
    import settings_store
    import tls_cert
    monkeypatch.setattr(tls_cert, "info", lambda: _st())
    settings_store.update({"PUBLIC_HOSTNAME": NAME, "LE_DOMAIN": NAME, "LE_METHODE": "dns01",
                           "DNS01_PROVIDER": "ionos", "LE_AUTO_RENEW": True})
    _anmelden(client)
    gruen = client.get("/api/tls/erneuerung").json()
    assert gruen["art"] == "success" and "automatisch erneuert" in gruen["text"], gruen
    settings_store.update({"DNS01_PROVIDER": ""})
    gelb = client.get("/api/tls/erneuerung").json()
    assert gelb["art"] == "warn" and "NICHT automatisch" in gelb["text"], gelb


def _browser(monkeypatch, pfad, schritte):
    """Öffnet pfad im echten Browser gegen die App (TestClient), führt schritte(seite) aus."""
    sync_api = pytest.importorskip("playwright.sync_api")
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    c = TestClient(app, base_url="http://testserver")

    def weiter(route):
        url = route.request.url.replace("http://testserver", "")
        if url.startswith("/log/stream"):
            route.abort()
            return
        r = c.request(route.request.method, url, content=route.request.post_data_buffer,
                      headers={"content-type": route.request.headers.get("content-type", "")})
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page(viewport={"width": 1280, "height": 900})
            seite.route("http://testserver/**", weiter)
            seite.goto("http://testserver" + pfad)
            erg = schritte(seite)
            b.close()
            return erg
    finally:
        app.dependency_overrides.clear()


def test_browser_statuszeile_folgt_dem_neuen_zertifikat(client, monkeypatch):  # noqa: F811
    """Nach dem Ausstellen steht neben der Erfolgsmeldung nicht mehr „Kein Zertifikat“."""
    import settings_store
    settings_store.update({"PUBLIC_HOSTNAME": NAME})

    def schritte(seite):
        seite.evaluate("""r => { window.setTimeout = function () {};   // kein Neuladen im Test
            leFertig(document.getElementById('le-result'), r); }""",
                       {"ok": True, "hostnames": [NAME], "not_after": "2027-03-01T10:00:00",
                        "aussteller_anzeige": "Let's Encrypt YR2", "lets_encrypt": True})
        return seite.evaluate("() => Array.from(document.querySelectorAll('[data-tls-status]')).map(e => e.textContent)")
    texte = _browser(monkeypatch, "/einstellungen", schritte)
    assert texte, "keine Statuszeile"
    for t in texte:
        assert "gültig bis 01.03.2027" in t and "Kein Zertifikat" not in t and "Let's Encrypt YR2" in t, t


def test_browser_erneuerungskasten_nach_speichern(client, monkeypatch):  # noqa: F811
    """Provider auf „keiner“ und Speichern: Der Kasten wird sofort gelb, nicht erst nach dem Neuladen."""
    import settings_store
    import tls_cert
    monkeypatch.setattr(tls_cert, "info", lambda: {**_st(), "selbstsigniert": False, "oeffentlich": True,
                                                    "aussteller_name": "Let's Encrypt"})
    settings_store.update({"PUBLIC_HOSTNAME": NAME, "LE_DOMAIN": NAME, "LE_METHODE": "dns01",
                           "DNS01_PROVIDER": "ionos", "LE_AUTO_RENEW": True})

    def schritte(seite):
        vorher = seite.evaluate("() => document.getElementById('erneuerung-status').dataset.zustand")
        seite.evaluate("""() => { const s = document.getElementById('DNS01_PROVIDER'); s.value = '';
            s.dispatchEvent(new Event('change')); }""")
        seite.evaluate("() => speichern('le-btn', LE_FELDER)")
        seite.wait_for_function("() => document.getElementById('erneuerung-status').dataset.zustand === 'warnung'",
                                timeout=5000)
        return vorher, seite.evaluate("() => document.getElementById('erneuerung-status').textContent")
    vorher, text = _browser(monkeypatch, "/einstellungen", schritte)
    assert vorher == "ok", vorher
    assert "NICHT automatisch" in text, text


def test_letzter_vorgang_deutsch_und_ohne_kuerzel(client, monkeypatch):  # noqa: F811
    """„Letzter Vorgang“: gültig bis TT.MM.JJJJ und „DNS-01 über IONOS“ statt „DNS01“/„ionos“ — auch
    für einen Eintrag, den eine ältere Fassung gespeichert hat."""
    import settings_store
    settings_store.update({"PUBLIC_HOSTNAME": NAME, "LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos",
                           "LE_LAUF": {"zeit": "2026-12-04T13:18:00Z", "ok": True, "weg": "dns01",
                                       "text": "DNS-01 (ionos): ausgestellt, gültig bis 2027-03-04"}})
    _anmelden(client)
    for pfad in ("/einstellungen", "/einrichtung"):
        zeile = client.get(pfad).text.split('id="le-lauf"', 1)[1].split("</p>", 1)[0]
        flach = " ".join(zeile.split())
        assert "DNS-01 über IONOS" in flach and "Ausgestellt, gültig bis 04.03.2027" in flach, flach
        assert "DNS01" not in flach and "(ionos)" not in flach and "2027-03-04" not in flach, flach


def test_letzter_vorgang_neu_geschrieben_ohne_isodatum(monkeypatch):
    """Alle Stellen, die LE_LAUF schreiben, schreiben das Datum deutsch und den Provider getrennt."""
    import re
    app = Path(__file__).resolve().parent.parent / "app"
    funde = []
    for p in list(app.glob("*.py")) + list(app.glob("webui/routen/*.py")):
        text = p.read_text(encoding="utf-8")
        for m in re.finditer(r"lauf_vermerken\((.*?)\)\n", text, re.S):
            aufruf = m.group(1)
            if "[:10]" in aufruf or re.search(r"DNS-01 \(\{provider\}\)|\"DNS-01: ", aufruf):
                funde.append(f"{p.name}: {aufruf[:80]}")
    assert not funde, funde
