"""„587 mit OAuth“ in der Oberfläche: Wege (Status, Anmelden, Rückleitung, Gerätecode, Abmelden, Prüfen) und die Karte
im Browser (Umschalten ohne Neuladen, Rückmeldung am Ort)."""
import base64
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_backup import client, relay  # noqa: F401,E402


def _jwt(**felder):
    teil = base64.urlsafe_b64encode(json.dumps(felder).encode()).rstrip(b"=").decode()
    return f"k.{teil}.s"


@pytest.fixture
def ablage(monkeypatch, tmp_path):
    import config
    import geheimspeicher
    import oauth_rueckweg
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    alt = geheimspeicher.backend_setzen(geheimspeicher.SchluesseldateiBackend())
    oauth_rueckweg._cache.clear()
    oauth_rueckweg._sitzungen.clear()
    yield geheimspeicher
    geheimspeicher.backend_setzen(alt)


def _fake(monkeypatch, antworten):
    import oauth_rueckweg
    aufrufe = []
    monkeypatch.setattr(oauth_rueckweg, "_post", lambda url, daten: aufrufe.append((url, dict(daten))) or antworten.pop(0))
    return aufrufe


def test_status_ohne_anmeldung(client, ablage):
    r = client.get("/api/oauth/status").json()
    assert r["ok"] and r["angemeldet"] is False and r["rueckleitung"] == "https://testserver/oauth/rueckleitung"


def test_wege_verlangen_die_anmeldung_an_der_oberflaeche(relay):
    from fastapi.testclient import TestClient
    from webui.app import app
    c = TestClient(app, base_url="https://testserver", follow_redirects=False)
    for methode, pfad in (("get", "/api/oauth/status"), ("post", "/api/oauth/anmelden"), ("post", "/api/oauth/abmelden"),
                          ("post", "/api/oauth/pruefen"), ("get", "/api/oauth/geraet")):
        antwort = getattr(c, methode)(pfad)
        assert antwort.status_code in (401, 302, 303, 307), (pfad, antwort.status_code)


def test_anmelden_im_browser_liefert_adresse_mit_rueckleitung_und_merkt_die_app(client, ablage):
    import settings_store
    r = client.post("/api/oauth/anmelden", json={"flow": "authcode", "client_id": "app-1", "tenant": "contoso.com"}).json()
    assert r["ok"] and "login.microsoftonline.com/contoso.com/" in r["auth_url"]
    assert "redirect_uri=https%3A%2F%2Ftestserver%2Foauth%2Frueckleitung" in r["auth_url"]
    assert settings_store.get("OAUTH_CLIENT_ID") == "app-1" and settings_store.get("OAUTH_FLOW") == "authcode"


def test_anmelden_ohne_app_id_sagt_was_fehlt(client, ablage):
    r = client.post("/api/oauth/anmelden", json={"flow": "authcode"})
    assert r.status_code == 400 and "App-ID" in r.json()["error"]
    r = client.post("/api/oauth/anmelden", json={"flow": "clientcredentials", "client_id": "x"})
    assert r.status_code == 400


def test_rueckleitung_speichert_token_nur_in_der_ablage(client, ablage, monkeypatch, tmp_path):
    import settings_store
    url = client.post("/api/oauth/anmelden", json={"flow": "authcode", "client_id": "app-1"}).json()["auth_url"]
    state = url.split("state=")[1].split("&")[0]
    _fake(monkeypatch, [{"access_token": _jwt(upn="admin@example.com"), "expires_in": 3600,
                         "refresh_token": "REFRESH-GEHEIM"}])
    seite = client.get("/oauth/rueckleitung", params={"code": "C", "state": state})
    assert "Angemeldet als admin@example.com" in seite.text and "oauth-done" in seite.text
    assert settings_store.get("OAUTH_USER") == "admin@example.com"
    assert ablage.lesen("OAUTH_REFRESH_TOKEN") == "REFRESH-GEHEIM"
    assert "REFRESH-GEHEIM" not in (tmp_path / "settings.json").read_text(encoding="utf-8") \
        if (tmp_path / "settings.json").exists() else True
    assert client.get("/api/oauth/status").json()["angemeldet"] is True


def test_rueckleitung_fehler_und_fremder_state_sind_verstaendlich(client, ablage):
    seite = client.get("/oauth/rueckleitung", params={"error": "invalid_request",
                                                      "error_description": "AADSTS50011: redirect"})
    assert "Umleitungs-URI" in seite.text and "oauth-fail" in seite.text
    seite = client.get("/oauth/rueckleitung", params={"code": "C", "state": "fremd"})
    assert "abgelaufen" in seite.text and "oauth-fail" in seite.text


def test_rueckleitung_ohne_sitzung_fuehrt_nichts_aus(relay, ablage, monkeypatch):
    from fastapi.testclient import TestClient
    from webui.app import app
    import oauth_rueckweg
    monkeypatch.setattr(oauth_rueckweg, "pkce_abschliessen", lambda *a: pytest.fail("darf nicht laufen"))
    seite = TestClient(app, base_url="https://testserver").get("/oauth/rueckleitung", params={"code": "C", "state": "s"})
    assert "Nicht an der Oberfläche angemeldet" in seite.text


def test_geraetecode_wartet_dann_angemeldet(client, ablage, monkeypatch):
    _fake(monkeypatch, [
        {"device_code": "DC", "user_code": "ABCD-1234", "verification_uri": "https://microsoft.com/devicelogin",
         "interval": 5, "expires_in": 900},
        {"error": "authorization_pending"},
        {"access_token": _jwt(upn="u@example.com"), "expires_in": 3600, "refresh_token": "RD"}])
    r = client.post("/api/oauth/anmelden", json={"flow": "devicecode", "client_id": "app-1"}).json()
    assert r["ok"] and r["code"] == "ABCD-1234" and r["adresse"].endswith("/devicelogin")
    assert client.get("/api/oauth/geraet").json()["status"] == "wartet"
    fertig = client.get("/api/oauth/geraet").json()
    assert fertig["status"] == "ok" and fertig["angemeldet"] is True
    assert client.get("/api/oauth/geraet").json()["status"] == "fehler", "nach dem Ende gibt es keine laufende Anmeldung mehr"


def test_abmelden_loescht_die_gespeicherte_anmeldung(client, ablage):
    ablage.schreiben("OAUTH_REFRESH_TOKEN", "R")
    assert client.post("/api/oauth/abmelden").json() == {"ok": True, "angemeldet": False}
    assert ablage.lesen("OAUTH_REFRESH_TOKEN") is None


def test_pruefen_fuehrt_die_anmeldung_aus(client, ablage, monkeypatch):
    import smarthost
    gesehen = []
    monkeypatch.setattr(smarthost, "verbindungstest", lambda absender="": gesehen.append(absender) or {"ok": True, "text": "OK"})
    assert client.post("/api/oauth/pruefen", json={"absender": "a@example.com"}).json() == {"ok": True, "text": "OK"}
    assert gesehen == ["a@example.com"]


def test_dashboard_meldet_oauth_als_konfiguriert_erst_wenn_angemeldet(client, ablage, monkeypatch):
    import settings_store
    settings_store.update({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "authcode", "OAUTH_CLIENT_ID": "app-1"})
    assert client.get("/api/dashboard").json()["rueckweg"]["konfiguriert"] is False
    ablage.schreiben("OAUTH_REFRESH_TOKEN", "R")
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


def test_browser_umschalten_zeigt_die_felder_je_anmeldeart_ohne_neuladen(client, ablage):
    def ablauf(seite):
        seite.check("#modus-oauth")
        a = (_sichtbar(seite, "#teil-oauth"), _sichtbar(seite, "#teil-submit"), _sichtbar(seite, "#teil-smarthost"),
             _sichtbar(seite, "#oauth-delegiert"), _sichtbar(seite, "#oauth-anmelden-btn"))
        seite.select_option("#OAUTH_FLOW", "authcode")
        b = (_sichtbar(seite, "#oauth-delegiert"), _sichtbar(seite, "#oauth-anmelden-btn"), _sichtbar(seite, "#oauth-rueckleitung-zeile"))
        seite.select_option("#OAUTH_FLOW", "devicecode")
        c = _sichtbar(seite, "#oauth-rueckleitung-zeile")
        statustext = seite.inner_text("#oauth-status")
        return a, b, c, statustext
    (a, b, c, status), geladen, _ = _browser(client, ablauf)
    assert a == (True, False, False, False, False), "App-Anmeldung: keine App-ID-Felder, kein Anmelden-Knopf"
    assert b == (True, True, True), "Browser-Anmeldung: Felder, Knopf und Rückleitungsadresse"
    assert c is False, "Gerätecode braucht keine Rückleitungsadresse"
    assert "Noch nicht angemeldet" in status
    assert geladen == 1, "Umschalten lädt nicht neu"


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
