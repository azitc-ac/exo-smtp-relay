"""„587 mit OAuth“ in der Oberfläche: Wege (Status, Prüfen, Zertifikat, Absender) und die Karte im Browser
(Rückmeldung am Ort). Eine Anmeldung als Benutzer (Browser, Gerätecode) gibt es nicht mehr."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_backup import client, relay  # noqa: F401,E402


@pytest.fixture
def ablage(monkeypatch, tmp_path):
    import config
    import geheimspeicher
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    alt = geheimspeicher.backend_setzen(geheimspeicher.SchluesseldateiBackend())
    yield geheimspeicher
    geheimspeicher.backend_setzen(alt)


def test_status_ohne_einrichtung(client, ablage):
    r = client.get("/api/oauth/status").json()
    assert r["ok"] and r["bereit"] is False
    assert "angemeldet" not in r and "rueckleitung" not in r and "flow" not in r


def test_wege_verlangen_die_anmeldung_an_der_oberflaeche(relay):
    from fastapi.testclient import TestClient
    from webui.app import app
    c = TestClient(app, base_url="https://testserver", follow_redirects=False)
    for methode, pfad in (("get", "/api/oauth/status"), ("post", "/api/oauth/pruefen"), ("post", "/api/oauth/absender"),
                          ("post", "/api/oauth/app/zertifikat"), ("get", "/api/oauth/app/zertifikat.cer"),
                          ("post", "/api/oauth/app/" + "secret")):
        antwort = getattr(c, methode)(pfad)
        assert antwort.status_code in (401, 302, 303, 307), (pfad, antwort.status_code)


def test_die_wege_der_benutzeranmeldung_gibt_es_nicht_mehr(client, ablage):
    for methode, pfad in (("post", "/api/oauth/anmelden"), ("get", "/api/oauth/geraet"), ("post", "/api/oauth/abmelden"),
                          ("get", "/oauth/rueckleitung")):
        assert getattr(client, methode)(pfad).status_code in (404, 405), pfad


def test_pruefen_fuehrt_die_anmeldung_aus(client, ablage, monkeypatch):
    import smarthost
    gesehen = []
    monkeypatch.setattr(smarthost, "verbindungstest", lambda absender="": gesehen.append(absender) or {"ok": True, "text": "OK"})
    assert client.post("/api/oauth/pruefen", json={"absender": "a@example.com"}).json() == {"ok": True, "text": "OK"}
    assert gesehen == ["a@example.com"]


def test_dashboard_meldet_oauth_als_konfiguriert_erst_mit_app_und_nachweis(client, ablage):
    import oauth_app
    import settings_store
    settings_store.update({"EXO_SUBMIT_MODE": "oauth", "OAUTH_CLIENT_ID": "app-1", "OAUTH_TENANT": "t-1"})
    assert client.get("/api/dashboard").json()["rueckweg"]["konfiguriert"] is False
    oauth_app.zertifikat_erzeugen()
    assert client.get("/api/dashboard").json()["rueckweg"]["konfiguriert"] is True


# ── Karte im Browser ──────────────────────────────────────────────────────────

def _browser(client, ablaeufe):
    sync_api = pytest.importorskip("playwright.sync_api")
    gesendet = []

    def weiter(route):
        req = route.request
        pfad = req.url.replace("https://testserver", "")
        if req.method == "POST":
            gesendet.append((pfad, req.post_data))
            r = client.post(pfad, content=req.post_data, headers={"content-type": "application/json"})
        else:
            r = client.get(pfad)
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})

    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium fehlt: {exc}")
        seite = b.new_page(viewport={"width": 1200, "height": 1000})
        seite.route("https://testserver/**", weiter)
        laden = []
        seite.on("load", lambda: laden.append(1))
        seite.goto("https://testserver/einstellungen")
        seite.click("[data-reiter='exo']") if seite.query_selector("[data-reiter='exo']") else None
        ergebnis = ablaeufe(seite)
        b.close()
    return ergebnis, len(laden), gesendet


def _sichtbar(seite, sel):
    return seite.evaluate("(s) => { const e = document.querySelector(s); return !!e && getComputedStyle(e).display !== 'none'; }", sel)


def test_browser_oauth_zeigt_nur_die_app_anmeldung(client, ablage):
    def ablauf(seite):
        seite.check("#modus-oauth")
        sichtbar = {n: _sichtbar(seite, n) for n in ("#teil-oauth", "#teil-smarthost", "#oauth-appteil", "#OAUTH_CLIENT_ID")}
        uebrig = [n for n in ("#OAUTH_FLOW", "#oauth-anmelden-btn", "#oauth-abmelden-btn", "#oauth-rueckleitung-zeile",
                              "#oauth-geraetecode") if seite.query_selector(n)]
        return sichtbar, uebrig, seite.inner_text("#oauth-status")
    (sichtbar, uebrig, status), geladen, _ = _browser(client, ablauf)
    assert sichtbar == {"#teil-oauth": True, "#teil-smarthost": False, "#oauth-appteil": True, "#OAUTH_CLIENT_ID": True}
    assert uebrig == [], "keine Felder und Knöpfe der Benutzeranmeldung"
    assert "App-Anmeldung fehlt" in status
    assert geladen == 1


def test_browser_pruefen_meldet_am_ort_und_gibt_den_text_des_servers_wieder(client, ablage, monkeypatch):
    import smarthost
    monkeypatch.setattr(smarthost, "verbindungstest", lambda absender="": {"ok": False, "text": "SMTP AUTH ist abgeschaltet (Test)"})

    def ablauf(seite):
        seite.check("#modus-oauth")
        seite.click("#oauth-pruefen-btn")
        seite.wait_for_timeout(600)
        return seite.inner_text("#oauth-result")
    text, _, gesendet = _browser(client, ablauf)
    assert "SMTP AUTH ist abgeschaltet (Test)" in text
    assert [p for p, _ in gesendet] == ["/api/oauth/pruefen"]
