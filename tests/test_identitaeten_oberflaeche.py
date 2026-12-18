"""Sende-Identitäten in der Oberfläche: Wege (Liste, Anlegen mit Postfach, Ändern, Löschen) und die Karte auf der Relay-Seite.

Diese Tests MÜSSEN fehlschlagen, wenn:
  - ein Passwort-Hash in der Liste stünde,
  - das Anlegen kein Postfach in Exchange einrichten ließe oder dessen Scheitern verschwiege,
  - ein Weg ohne Anmeldung an der Oberfläche erreichbar wäre,
  - das Löschen der Identität das Postfach in Exchange anfasste.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_backup import client, relay  # noqa: F401,E402


@pytest.fixture
def ident(monkeypatch, tmp_path):
    import sende_identitaeten
    import smtp_relay
    monkeypatch.setattr(sende_identitaeten, "PFAD", tmp_path / "sende_identitaeten.json")
    monkeypatch.setattr(sende_identitaeten, "_cache", None)
    monkeypatch.setattr(smtp_relay, "_eigene_domaenen", lambda: {"firma.at", "firma.onmicrosoft.com"})
    return sende_identitaeten


def test_wege_verlangen_die_anmeldung(relay):
    from fastapi.testclient import TestClient
    from webui.app import app
    c = TestClient(app, base_url="https://testserver", follow_redirects=False)
    for methode, pfad in (("get", "/api/relay/identitaeten"), ("get", "/api/relay/domaenen"), ("post", "/api/relay/identitaet"),
                          ("post", "/api/relay/identitaet/postfach"), ("post", "/api/relay/identitaet/loeschen")):
        assert getattr(c, methode)(pfad).status_code in (401, 302, 303, 307), pfad


def test_domaenen_vorauswahl_ist_nicht_die_startdomaene(client, ident):
    r = client.get("/api/relay/domaenen").json()
    assert r["ok"] and r["standard"] == "firma.at"


def test_anlegen_richtet_das_postfach_ein_und_die_liste_hat_keinen_hash(client, ident, monkeypatch):
    import identitaet_postfach
    gesehen = []
    monkeypatch.setattr(identitaet_postfach, "einrichten",
                        lambda alias, name, adresse: gesehen.append((alias, adresse)) or {"ok": True, "angelegt": True, "text": "Postfach angelegt"})
    r = client.post("/api/relay/identitaet", json={"name": "Drucker", "login": "drucker.eg", "passwort": "geheim-1234", "domaene": "firma.at"}).json()
    assert r["ok"] and r["postfach"]["ok"] and gesehen == [("drucker.eg", "drucker.eg@firma.at")]
    liste = client.get("/api/relay/identitaeten").json()
    assert [i["login"] for i in liste["identitaeten"]] == ["drucker.eg"]
    assert "geheim-1234" not in str(liste) and "hash" not in str(liste).lower()


def test_scheitert_das_postfach_bleibt_die_identitaet_und_der_fehler_steht_in_der_antwort(client, ident, monkeypatch):
    import identitaet_postfach
    monkeypatch.setattr(identitaet_postfach, "einrichten", lambda *a: {"ok": False, "angelegt": False, "text": "Exchange lehnt ab."})
    r = client.post("/api/relay/identitaet", json={"name": "D", "login": "drucker.eg", "passwort": "geheim-1234", "domaene": "firma.at"}).json()
    assert r["ok"] and r["postfach"] == {"ok": False, "angelegt": False, "text": "Exchange lehnt ab."}
    assert len(client.get("/api/relay/identitaeten").json()["identitaeten"]) == 1


def test_loeschen_fasst_exchange_nicht_an(client, ident, monkeypatch):
    import identitaet_postfach
    monkeypatch.setattr(identitaet_postfach, "einrichten", lambda *a: {"ok": True, "angelegt": True, "text": "ok"})
    rec = client.post("/api/relay/identitaet", json={"name": "D", "login": "drucker.eg", "passwort": "geheim-1234", "domaene": "firma.at"}).json()["identitaet"]
    monkeypatch.setattr(identitaet_postfach, "einrichten", lambda *a: pytest.fail("Exchange darf nicht angefasst werden"))
    assert client.post("/api/relay/identitaet/loeschen", json={"id": rec["id"]}).json() == {"ok": True}
    assert client.get("/api/relay/identitaeten").json()["identitaeten"] == []


def test_schalter_speichert_ueber_den_gemeinsamen_weg(client, ident):
    r = client.post("/api/relay/identitaet", json={"id": "gibt-es-nicht", "aktiv": False})
    assert r.status_code == 404


# ── Karte im Browser ──────────────────────────────────────────────────────────

def _relay_seite(client, ablauf, bild=None):
    sync_api = pytest.importorskip("playwright.sync_api")

    def weiter(route):
        req = route.request
        pfad = req.url.replace("https://testserver", "")
        if req.method == "POST":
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
        seite = b.new_page(viewport={"width": 1200, "height": 1400})
        seite.route("https://testserver/**", weiter)
        fehler = []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        seite.goto("https://testserver/relay")
        seite.wait_for_timeout(500)
        ergebnis = ablauf(seite)
        assert fehler == [], fehler
        if bild:
            seite.screenshot(path=bild, full_page=True)
        b.close()
    return ergebnis


def test_browser_identitaet_anlegen_zeigt_zeile_und_meldung_am_ort(client, ident, monkeypatch):
    import identitaet_postfach
    monkeypatch.setattr(identitaet_postfach, "einrichten", lambda *a: {"ok": True, "angelegt": True, "text": "Postfach angelegt und für das Relay freigegeben."})

    def ablauf(seite):
        seite.check("#SUBMISSION_ENABLED")
        seite.wait_for_timeout(400)
        seite.fill("#neu-id-login", "drucker.eg")
        seite.fill("#neu-id-name", "Drucker EG")
        seite.click("text=Generieren")
        vorschau = seite.inner_text("#neu-id-vorschau")
        seite.click("text=Identität anlegen")
        seite.wait_for_timeout(800)
        return vorschau, seite.inner_text("#neu-id-result"), seite.inner_text("#identitaeten-body"), seite.inner_text("#submission-hinweis")
    vorschau, meldung, tabelle, hinweis = _relay_seite(client, ablauf)
    assert "drucker.eg@firma.at" in vorschau
    assert "Identität angelegt" in meldung and "Postfach angelegt" in meldung
    assert "drucker.eg" in tabelle and "nie" in tabelle
    assert ":587" in hinweis
    import settings_store
    assert settings_store.get("SUBMISSION_ENABLED") is True
