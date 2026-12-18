"""Eigene App für „Port 587 mit OAuth“: Zertifikat oder Secret nur in der Geheimablage, Felder je Anmeldeart.

Regeln:
* Zertifikat und Secret liegen nie in den Einstellungen, nie im Klartext auf der Platte, nie in der Antwort der Oberfläche.
* Die interaktiven Anmeldearten brauchen weder Zertifikat noch Secret (öffentlicher Client); nur die App-Anmeldung.
* Die Oberfläche zeigt je Anmeldeart nur die passenden Felder.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_backup import client, relay  # noqa: F401,E402
from test_oauth_rueckweg import speicher  # noqa: F401,E402

GEHEIM = "secret-GEHEIMER-WERT-987"


def test_zertifikat_liegt_nur_in_der_geheimablage(speicher, tmp_path):
    import oauth_app
    s = speicher({"OAUTH_CLIENT_ID": "a", "OAUTH_TENANT": "t"})
    info = oauth_app.zertifikat_erzeugen()
    assert info["vorhanden"] and len(info["thumbprint"]) == 40
    assert "BEGIN" not in speicher.datei.read_text(encoding="utf-8"), "kein Schlüssel in den Einstellungen"
    for datei in tmp_path.rglob("*"):
        if datei.is_file():
            assert b"BEGIN PRIVATE KEY" not in datei.read_bytes(), datei
    assert oauth_app.zertifikat_cer()[:1] == b"\x30", "DER-Zertifikat für den Upload in Entra"
    cred = oauth_app.credential()
    assert cred["private_key"].startswith("-----BEGIN") and cred["thumbprint"].upper() == info["thumbprint"]
    assert s.get("OAUTH_APP_AUTH") == "zertifikat"


def test_secret_liegt_nur_in_der_geheimablage(speicher, tmp_path):
    import oauth_app
    speicher({"OAUTH_APP_AUTH": "secret"})
    oauth_app.secret_setzen(GEHEIM)
    assert oauth_app.credential() == GEHEIM and oauth_app.secret_vorhanden()
    for datei in tmp_path.rglob("*"):
        if datei.is_file():
            assert GEHEIM.encode() not in datei.read_bytes(), datei
    with pytest.raises(ValueError):
        oauth_app.secret_setzen("   ")


def test_ohne_nachweis_sagt_der_fehler_was_zu_tun_ist(speicher):
    import oauth_app
    speicher({"OAUTH_APP_AUTH": "zertifikat"})
    with pytest.raises(ValueError, match="Zertifikat der App fehlt"):
        oauth_app.credential()
    speicher({"OAUTH_APP_AUTH": "secret"})
    with pytest.raises(ValueError, match="Secret der App fehlt"):
        oauth_app.credential()


def test_interaktive_anmeldearten_brauchen_weder_zertifikat_noch_secret(speicher):
    import geheimspeicher
    import oauth_rueckweg
    import smarthost
    speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "devicecode", "OAUTH_CLIENT_ID": "app-1"})
    geheimspeicher.schreiben(oauth_rueckweg.REFRESH_NAME, "R")
    assert smarthost.oauth_bereit() is True, "kein Zertifikat und kein Secret nötig"


def test_routen_speichern_und_zeigen_nie_den_wert(client):
    import oauth_app
    import settings_store
    r = client.post("/api/oauth/app/secret", json={"secret": GEHEIM})
    assert r.status_code == 200 and r.json()["ok"] and GEHEIM not in r.text
    assert settings_store.get("OAUTH_APP_AUTH") == "secret" and oauth_app.credential() == GEHEIM
    status = client.get("/api/oauth/status")
    assert status.json()["app"]["secret"] is True and GEHEIM not in status.text
    assert client.post("/api/oauth/app/secret", json={"secret": ""}).status_code == 400
    z = client.post("/api/oauth/app/zertifikat")
    assert z.status_code == 200 and z.json()["zertifikat"]["vorhanden"] and "BEGIN" not in z.text
    cer = client.get("/api/oauth/app/zertifikat.cer")
    assert cer.status_code == 200 and cer.content == oauth_app.zertifikat_cer()
    assert "PRIVATE" not in cer.content.decode("latin-1")


def test_cer_ohne_zertifikat_gibt_404(client):
    assert client.get("/api/oauth/app/zertifikat.cer").status_code == 404


def test_felder_je_anmeldeart_im_browser(client):
    sync_api = pytest.importorskip("playwright.sync_api")

    def weiter(route):
        req = route.request
        pfad = req.url.replace("https://testserver", "")
        r = client.post(pfad, content=req.post_data, headers={"content-type": "application/json"}) \
            if req.method == "POST" else client.get(pfad)
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})

    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium fehlt: {exc}")
        seite = b.new_page(viewport={"width": 1200, "height": 1000})
        seite.route("https://testserver/**", weiter)
        seite.goto("https://testserver/einstellungen")
        seite.click("[data-reiter='exo']")
        seite.check("#modus-oauth")
        sichtbar = {}
        for flow in ("clientcredentials", "authcode", "devicecode"):
            seite.select_option("#OAUTH_FLOW", flow)
            sichtbar[flow] = {n: seite.is_visible(n) for n in ("#oauth-appteil", "#oauth-rueckleitung-zeile", "#OAUTH_CLIENT_ID",
                                                              "#OAUTH_TENANT", "#oauth-anmelden-btn")}
        seite.select_option("#OAUTH_FLOW", "clientcredentials")
        seite.select_option("#OAUTH_APP_AUTH", "secret")
        secret_sichtbar = seite.is_visible("#oauth-secret"), seite.is_visible("#oauth-zert")
        seite.select_option("#OAUTH_APP_AUTH", "zertifikat")
        zert_sichtbar = seite.is_visible("#oauth-secret"), seite.is_visible("#oauth-zert")
        b.close()
    cc, ac, dc = sichtbar["clientcredentials"], sichtbar["authcode"], sichtbar["devicecode"]
    assert cc["#oauth-appteil"] and not cc["#oauth-rueckleitung-zeile"] and not cc["#oauth-anmelden-btn"]
    assert not ac["#oauth-appteil"] and ac["#oauth-rueckleitung-zeile"] and ac["#oauth-anmelden-btn"]
    assert not dc["#oauth-appteil"] and not dc["#oauth-rueckleitung-zeile"] and dc["#oauth-anmelden-btn"]
    assert all(v["#OAUTH_CLIENT_ID"] and v["#OAUTH_TENANT"] for v in sichtbar.values()), "App-ID und Mandant immer"
    assert secret_sichtbar == (True, False) and zert_sichtbar == (False, True)
