"""DKIM-Schlüssel in der Oberfläche (Einstellungen → DKIM-Schlüssel, /api/dkim/*).

Rot, sobald
  * Erzeugen Schlüsseldatei (600) und Selektor nicht ablegt oder der TXT-Wert nicht zum
    öffentlichen Teil des abgelegten Schlüssels passt,
  * „DNS prüfen“ passend, fehlend und abweichend nicht unterscheidet,
  * Karte oder Schnittstelle außerhalb von Docker benutzbar sind,
  * der private Schlüssel in einer Antwort, im HTML oder im Protokoll auftaucht,
  * eine DKIM-Einstellung keinen Punkt in der Karte oder keine Vorgabe hat,
  * ein Schlüsselwechsel still passiert, vor dem DNS-Eintrag umstellt oder danach den alten
    Selektor behält.
"""
import base64
import json
import logging
import os
import re
from pathlib import Path

import pytest

import direktversand
import dkim_signatur
import direktweg
import nur_docker

WURZEL = Path(__file__).resolve().parents[1]


@pytest.fixture
def lage(einstellungen, monkeypatch, tmp_path):
    """Docker, Schlüssel unter tmp_path, öffentliches DNS als Wörterbuch (`lage.dns`)."""
    import config
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    einstellungen.update({"DKIM_DOMAINS": {}, "DKIM_WECHSEL": {}, "DKIM_ALT": {}, "DIREKT_AUSSEN_IP": ""})
    dns = {}
    monkeypatch.setattr(direktversand, "_txt", lambda name: list(dns.get(name, [])))
    einstellungen["__dns"] = dns
    return einstellungen


@pytest.fixture
def client(lage):
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    try:
        yield TestClient(app, base_url="https://testserver")
    finally:
        app.dependency_overrides.pop(_check_auth, None)


def _schluesseldatei(tmp_path, domain, selektor) -> Path:
    return tmp_path / "dkim" / f"{domain}.{selektor}.pem"


def _oeffentlich(pem: bytes) -> str:
    from cryptography.hazmat.primitives import serialization
    k = serialization.load_pem_private_key(pem, password=None)
    return base64.b64encode(k.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()


def _karte(html: str) -> str:
    return html.split('id="dkim"', 1)[1].split("<!-- ──", 1)[0]


# ── Erzeugen und TXT-Wert ────────────────────────────────────────────────────

def test_erzeugen_legt_schluessel_und_selektor_ab(client, lage, tmp_path):
    r = client.post("/api/dkim/erzeugen", json={"domain": "Example.com", "selektor": "s1"})
    assert r.status_code == 200, r.text
    assert lage["DKIM_DOMAINS"] == {"example.com": "s1"}
    datei = _schluesseldatei(tmp_path, "example.com", "s1")
    assert datei.read_bytes().startswith(b"-----BEGIN PRIVATE KEY-----")
    if os.name == "posix":
        assert datei.stat().st_mode & 0o777 == 0o600
        assert (tmp_path / "dkim").stat().st_mode & 0o777 == 0o700


def test_ohne_selektor_gilt_die_vorgabe(client, lage):
    r = client.post("/api/dkim/erzeugen", json={"domain": "contoso.com"})
    assert r.status_code == 200, r.text
    assert re.fullmatch(r"gw\d{6}", lage["DKIM_DOMAINS"]["contoso.com"])


def test_txt_wert_passt_zum_oeffentlichen_schluessel(client, lage, tmp_path):
    eintrag = client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "selektor": "s1"}).json()["eintrag"]
    pem = _schluesseldatei(tmp_path, "firma.at", "s1").read_bytes()
    assert eintrag["name"] == "s1._domainkey.firma.at"
    assert eintrag["wert"] == "v=DKIM1; k=rsa; p=" + _oeffentlich(pem)
    liste = client.get("/api/dkim").json()["domaenen"]
    assert liste == [{"domain": "firma.at", "selektor": "s1", "name": eintrag["name"], "wert": eintrag["wert"]}]


def test_zweites_erzeugen_ohne_neu_wird_abgelehnt(client, lage, tmp_path):
    client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "selektor": "s1"})
    vorher = _schluesseldatei(tmp_path, "firma.at", "s1").read_bytes()
    r = client.post("/api/dkim/erzeugen", json={"domain": "firma.at"})
    assert r.status_code == 400 and "Neu erzeugen" in r.json()["error"]
    assert _schluesseldatei(tmp_path, "firma.at", "s1").read_bytes() == vorher


def test_neu_erzeugen_legt_neuen_schluessel_nur_bereit(client, lage, tmp_path):
    client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "selektor": "s1"})
    alt = _schluesseldatei(tmp_path, "firma.at", "s1")
    alter_wert = "v=DKIM1; k=rsa; p=" + _oeffentlich(alt.read_bytes())
    r = client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "neu": True})
    assert r.status_code == 200, r.text
    neu = r.json()["eintrag"]
    assert neu["wartet"] is True and neu["selektor"] != "s1"
    assert lage["DKIM_DOMAINS"] == {"firma.at": "s1"}, "signiert wird weiter mit dem bisherigen"
    assert lage["DKIM_WECHSEL"]["firma.at"]["selektor"] == neu["selektor"]
    assert alt.exists(), "der bisherige Schlüssel signiert weiter"
    assert neu["wert"] != alter_wert
    assert neu["wert"] == "v=DKIM1; k=rsa; p=" + _oeffentlich(
        _schluesseldatei(tmp_path, "firma.at", neu["selektor"]).read_bytes())
    zweit = client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "neu": True}).json()["eintrag"]
    assert zweit["selektor"] == neu["selektor"] and zweit["wert"] == neu["wert"], "bereitliegender bleibt"
    zeile = client.get("/api/dkim").json()["domaenen"][0]
    assert zeile["selektor"] == "s1" and zeile["wechsel"]["selektor"] == neu["selektor"]


def _wechsel_bereit(client, lage):
    client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "selektor": "s1"})
    return client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "neu": True}).json()["eintrag"]


@pytest.mark.parametrize("dns", ["fehlt", "abweichend"])
def test_kein_umstellen_ohne_neuen_dns_eintrag(client, lage, tmp_path, dns):
    neu = _wechsel_bereit(client, lage)
    if dns == "abweichend":
        lage["__dns"][neu["name"]] = ["v=DKIM1; k=rsa; p=" + base64.b64encode(b"x" * 270).decode()]
    r = client.post("/api/dkim/umstellen", json={"domain": "firma.at"})
    assert r.status_code == 409 and neu["name"] in r.json()["error"], r.text
    assert lage["DKIM_DOMAINS"] == {"firma.at": "s1"} and "firma.at" in lage["DKIM_WECHSEL"]
    assert _schluesseldatei(tmp_path, "firma.at", "s1").exists()
    assert direktweg.dkim_wechsel_takt() == [] and lage["DKIM_DOMAINS"] == {"firma.at": "s1"}


@pytest.mark.parametrize("weg", ["knopf", "takt"])
def test_umstellen_sobald_der_neue_eintrag_im_dns_steht(client, lage, tmp_path, weg):
    neu = _wechsel_bereit(client, lage)
    lage["__dns"][neu["name"]] = [neu["wert"]]
    if weg == "knopf":
        assert client.post("/api/dkim/umstellen", json={"domain": "firma.at"}).json()["ok"] is True
    else:
            assert direktweg.dkim_wechsel_takt() == ["firma.at"]
    assert lage["DKIM_DOMAINS"] == {"firma.at": neu["selektor"]} and lage["DKIM_WECHSEL"] == {}
    assert not _schluesseldatei(tmp_path, "firma.at", "s1").exists()
    alt = client.get("/api/dkim").json()["domaenen"][0]["alt"]
    assert alt["name"] == "s1._domainkey.firma.at" and re.fullmatch(r"\d\d\.\d\d\.\d{4}", alt["loeschen_ab"])


def test_stuendlicher_lauf_schliesst_den_wechsel_ab(lage, monkeypatch):
    import auth_cert
    import azure_dns_app
    import aktualisierung
    import rechte
    import scheduler
    for modul, name in ((auth_cert, "erneuern"), (azure_dns_app, "taeglich"), (rechte, "nachmessen"),
                        (aktualisierung, "planmaessig_pruefen"), (scheduler, "_tls_pruefen")):
        monkeypatch.setattr(modul, name, lambda *a, **k: None)
    gerufen = []
    monkeypatch.setattr(dkim_signatur, "wechsel_takt", lambda: gerufen.append(1) or [])
    scheduler._stuendlich()
    assert gerufen == [1]
    monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    scheduler._stuendlich()
    assert gerufen == [1], "außerhalb von Docker kein DKIM-Takt"


def test_verwerfen_behaelt_den_bisherigen(client, lage, tmp_path):
    neu = _wechsel_bereit(client, lage)
    assert client.post("/api/dkim/verwerfen", json={"domain": "firma.at"}).json()["ok"] is True
    assert lage["DKIM_DOMAINS"] == {"firma.at": "s1"} and lage["DKIM_WECHSEL"] == {}
    assert not _schluesseldatei(tmp_path, "firma.at", neu["selektor"]).exists()
    assert _schluesseldatei(tmp_path, "firma.at", "s1").exists()
    assert client.post("/api/dkim/verwerfen", json={"domain": "firma.at"}).status_code == 404


def test_entfernen_raeumt_wechsel_und_alt_ab(client, lage):
    neu = _wechsel_bereit(client, lage)
    lage["__dns"][neu["name"]] = [neu["wert"]]
    client.post("/api/dkim/umstellen", json={"domain": "firma.at"})
    _wechsel_bereit(client, lage)
    assert lage["DKIM_ALT"] and lage["DKIM_WECHSEL"]
    client.post("/api/dkim/entfernen", json={"domain": "firma.at"})
    assert lage["DKIM_DOMAINS"] == {} and lage["DKIM_WECHSEL"] == {} and lage["DKIM_ALT"] == {}


def test_neu_erzeugen_signiert_ohne_luecke(client, lage, tmp_path, monkeypatch):
    """Beim Wechsel zeigt DKIM_DOMAINS nie auf eine fehlende Datei, und die Domäne fällt nie
    aus der Signatur heraus: Jeder Zwischenstand hat einen gültigen Schlüssel."""
    client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "selektor": "s1"})
    import settings_store
    echt, staende = settings_store.update, []

    def merken(werte):
        if "DKIM_DOMAINS" in werte:
            sel = werte["DKIM_DOMAINS"].get("firma.at")
            staende.append(bool(sel) and _schluesseldatei(tmp_path, "firma.at", sel).is_file())
        return echt(werte)
    monkeypatch.setattr(settings_store, "update", merken)
    neu = client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "neu": True}).json()["eintrag"]
    lage["__dns"][neu["name"]] = [neu["wert"]]
    assert client.post("/api/dkim/umstellen", json={"domain": "firma.at"}).status_code == 200
    assert staende and all(staende), staende


def test_dkim_logik_kommt_aus_dem_spiegel(lage, monkeypatch):
    """Wechsel und Prüfung laufen über dkim_signatur (gespiegelt) — keine eigene Fassung im Relay."""
    dkim_signatur.schluessel_erzeugen("firma.at", "s1")
    monkeypatch.setattr(dkim_signatur, "schluessel_wechseln", lambda d: {"spiegel": d})
    monkeypatch.setattr(dkim_signatur, "dkim_pruefen", lambda d: {"spiegel": d})
    assert direktweg.dkim_erzeugen("firma.at", neu=True) == {"spiegel": "firma.at"}
    assert direktweg.dkim_pruefen("firma.at") == {"spiegel": "firma.at"}
    assert not hasattr(direktweg, "_neuer_selektor")


def test_neuer_selektor_unterscheidet_sich_immer():
    for alt in ("", "s1", dkim_signatur.neuer_selektor(""), dkim_signatur.neuer_selektor(dkim_signatur.neuer_selektor(""))):
        assert dkim_signatur.neuer_selektor(alt) != alt


def test_fehlende_schluesseldatei_wird_mit_ihrem_selektor_neu_erzeugt(client, lage, tmp_path):
    client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "selektor": "s1"})
    _schluesseldatei(tmp_path, "firma.at", "s1").unlink()
    assert client.get("/api/dkim").json()["domaenen"][0]["fehlt"] is True
    r = client.post("/api/dkim/erzeugen", json={"domain": "firma.at"})
    assert r.status_code == 200 and r.json()["eintrag"]["selektor"] == "s1"
    assert _schluesseldatei(tmp_path, "firma.at", "s1").is_file()


def test_entfernen_loescht_eintrag_und_datei(client, lage, tmp_path):
    client.post("/api/dkim/erzeugen", json={"domain": "firma.at", "selektor": "s1"})
    assert client.post("/api/dkim/entfernen", json={"domain": "firma.at"}).json()["ok"] is True
    assert lage["DKIM_DOMAINS"] == {} and not _schluesseldatei(tmp_path, "firma.at", "s1").exists()
    assert client.post("/api/dkim/entfernen", json={"domain": "firma.at"}).status_code == 404


# ── DNS prüfen (DNS als Wörterbuch) ─────────────────────────────────────────

@pytest.mark.parametrize("veroeffentlicht,zustand", [
    ("richtig", "passt"),
    ("richtig_mit_leerzeichen", "passt"),          # lange TXT-Werte stehen oft in Stücken mit Leerzeichen
    (None, "fehlt"),
    ("fremd", "abweichend"),
])
def test_dns_pruefen(client, lage, veroeffentlicht, zustand):
    eintrag = client.post("/api/dkim/erzeugen", json={"domain": "example.com", "selektor": "s1"}).json()["eintrag"]
    p = eintrag["wert"].split("p=", 1)[1]
    werte = {"richtig": eintrag["wert"],
             "richtig_mit_leerzeichen": "v=DKIM1; k=rsa; p=" + p[:100] + " " + p[100:],
             "fremd": "v=DKIM1; k=rsa; p=" + base64.b64encode(b"x" * 270).decode()}
    if veroeffentlicht:
        lage["__dns"][eintrag["name"]] = [werte[veroeffentlicht]]
    r = client.get("/api/dkim/pruefen", params={"domain": "example.com"}).json()
    assert r["ok"] is True and r["zustand"] == zustand, r
    assert r["name"] == "s1._domainkey.example.com"


def test_dns_pruefen_ohne_schluessel(client, lage):
    r = client.get("/api/dkim/pruefen", params={"domain": "example.com"}).json()
    assert r["zustand"] == "kein_schluessel"


# ── Nur Docker ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("art", ["windows", "manuell"])
def test_ohne_docker_karte_und_schnittstelle_gesperrt(client, lage, monkeypatch, tmp_path, art):
    monkeypatch.setenv("RELAY_BETRIEBSART", art)
    karte = _karte(client.get("/einstellungen").text)
    assert nur_docker.MELDUNG in karte and 'id="dkim-sperre"' in karte
    feld = karte.split('<fieldset id="dkim-felder"', 1)[1].split(">", 1)[0]
    assert "disabled" in feld, "Karte muss außerhalb von Docker gesperrt sein"
    for antwort in (client.get("/api/dkim"),
                    client.post("/api/dkim/erzeugen", json={"domain": "example.com"}),
                    client.post("/api/dkim/entfernen", json={"domain": "example.com"}),
                    client.get("/api/dkim/pruefen", params={"domain": "example.com"})):
        assert antwort.status_code == 400 and antwort.json()["error"] == nur_docker.MELDUNG
    assert lage["DKIM_DOMAINS"] == {} and not (tmp_path / "dkim").exists()
    for aufruf in (direktweg.dkim_liste, lambda: direktweg.dkim_erzeugen("example.com"),
                   lambda: direktweg.dkim_entfernen("example.com"), lambda: direktweg.dkim_pruefen("example.com")):
        with pytest.raises(nur_docker.NurDocker):
            aufruf()


def test_in_docker_ist_die_karte_offen(client, lage):
    karte = _karte(client.get("/einstellungen").text)
    feld = karte.split('<fieldset id="dkim-felder"', 1)[1].split(">", 1)[0]
    assert "disabled" not in feld and 'id="dkim-sperre"' not in karte


@pytest.mark.parametrize("schluessel", ["DKIM_DOMAINS", "DKIM_WECHSEL", "DKIM_ALT"])
def test_allgemeine_schnittstelle_nimmt_dkim_einstellungen_nicht(client, lage, schluessel):
    """Sonst stünde eine Domäne ohne Schlüsseldatei in der Liste — jede Mail scheiterte beim Signieren;
    ein Wechsel ohne Datei stellte auf nichts um."""
    r = client.post("/api/einstellungen", json={schluessel: {"example.com": "s1"}})
    assert r.status_code == 400 and lage[schluessel] == {}


# ── Der private Schlüssel bleibt im Schlüsselordner ─────────────────────────

def test_privater_schluessel_nie_in_antwort_html_oder_protokoll(client, lage, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    texte = [client.post("/api/dkim/erzeugen", json={"domain": "example.com", "selektor": "s1"}).text]
    alt = _schluesseldatei(tmp_path, "example.com", "s1").read_bytes()
    texte += [client.get("/api/dkim").text, client.get("/einstellungen").text,
              client.get("/api/dkim/pruefen", params={"domain": "example.com"}).text]
    r = client.post("/api/dkim/erzeugen", json={"domain": "example.com", "neu": True})
    texte.append(r.text)
    neu = _schluesseldatei(tmp_path, "example.com", r.json()["eintrag"]["selektor"]).read_bytes()
    texte += [client.get("/api/dkim").text, client.get("/einstellungen").text, caplog.text]
    for pem in (alt, neu):
        # Zeilen aus der Mitte des PEM: Sie stehen in keinem öffentlichen Wert.
        zeilen = pem.decode().strip().splitlines()[1:-1]
        marken = zeilen[2:-2:5]
        assert len(marken) >= 3
        for i, t in enumerate(texte):
            assert "PRIVATE KEY" not in t, i
            for m in marken:
                assert m not in t, (i, m)


# ── Jede Einstellung hat einen Punkt in der Karte und eine Vorgabe ───────────

def test_jede_dkim_einstellung_hat_feld_und_vorgabe(client, lage):
    import dkim_signatur
    import settings_store
    quelle = Path(dkim_signatur.__file__).read_text(encoding="utf-8")
    gelesen = set(re.findall(r'settings_store\.(?:get|update)\(\{?"(DKIM_\w+)"', quelle))
    vorgaben = {k for k in settings_store.DEFAULTS if k.startswith("DKIM_")}
    assert gelesen, "dkim_signatur liest keine DKIM-Einstellung? Muster prüfen"
    assert gelesen <= vorgaben, f"ohne Vorgabe: {gelesen - vorgaben}"
    karte = _karte(client.get("/einstellungen").text)
    in_karte = set(re.findall(r'data-einstellung="(\w+)"', karte))
    assert vorgaben | gelesen == in_karte, f"ohne Punkt in der Karte: {(vorgaben | gelesen) - in_karte}"
    assert (vorgaben | gelesen) <= {k for k in vorgaben if nur_docker.betrifft(k)}, "DKIM gehört unter die Docker-Sperre"


# ── Signieren mit dem erzeugten Schlüssel (dkimpy nur im Docker-Image) ───────

def test_signatur_besteht_gegen_den_angezeigten_txt_wert(client, lage):
    dkim = pytest.importorskip("dkim", reason="dkimpy gibt es nur im Docker-Image")
    import dkim_signatur
    eintrag = client.post("/api/dkim/erzeugen", json={"domain": "example.com", "selektor": "s1"}).json()["eintrag"]
    mail = (b"From: Buchhaltung <buchhaltung@example.com>\r\nTo: kunde@contoso.com\r\n"
            b"Subject: Rechnung\r\nDate: Sat, 05 Dec 2026 10:00:00 +0000\r\nMessage-ID: <1@example.com>\r\n\r\nHallo\r\n")
    signiert, ergebnis = dkim_signatur.signieren(mail)
    assert ergebnis == "signiert:example.com"
    dns = {eintrag["name"] + ".": eintrag["wert"].encode()}
    assert dkim.verify(signiert, dnsfunc=lambda name, timeout=5: dns.get(name.decode(), b""))
    fremd, ergebnis = dkim_signatur.signieren(mail.replace(b"@example.com>", b"@contoso.com>", 1))
    assert ergebnis == "ohne_schluessel" and fremd.startswith(b"From:")


# ── Im Browser ───────────────────────────────────────────────────────────────

def test_karte_im_browser(client, lage):
    """Hinzufügen, Zustand aus dem DNS, „DNS prüfen“, Kopieren, Neu erzeugen mit Rückfrage, Entfernen."""
    sync_api = pytest.importorskip("playwright.sync_api")

    def weiter(route):
        anfrage = route.request
        r = client.request(anfrage.method, anfrage.url.replace("https://testserver", ""),
                           content=anfrage.post_data_buffer,
                           headers={"content-type": anfrage.headers.get("content-type", "")})
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})

    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            kontext = b.new_context(viewport={"width": 1280, "height": 900})
            kontext.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://testserver")
            seite = kontext.new_page()
            seite.route("https://testserver/**", weiter)
            rueckfragen = []

            def rueckfrage(d):
                rueckfragen.append(d.message)
                d.accept()
            seite.on("dialog", rueckfrage)
            lage["DIREKT_ENABLED"] = True              # die Karte erscheint erst mit dem Direktversand
            seite.goto("https://testserver/einstellungen#dkim")
            seite.wait_for_function("document.querySelector('#dkim-body').textContent.includes('Noch keine Domäne')")
            ablauf = seite.inner_text("#dkim-ablauf")
            assert "Schlüssel" in ablauf and "TXT-Eintrag" in ablauf and "DNS prüfen" in ablauf

            seite.fill("#dkim-domain", "example.com")
            seite.fill("#dkim-selektor", "s1")
            seite.click("#dkim-hinzu-btn")
            zeile = '#dkim-body tr[data-domain="example.com"]'
            seite.wait_for_selector(zeile + ' [data-dns][data-ergebnis="fehlt"]')

            def farbe(art):
                return seite.evaluate("s => { const e = document.querySelector(s); "
                                      "return [e.dataset.zustand, getComputedStyle(e).color]; }", f"{zeile} [data-{art}]")
            assert farbe("schluessel") == ["ok", "rgb(22, 101, 52)"]              # grün
            assert farbe("dns") == ["warnung", "rgb(146, 64, 14)"]                # gelb: Eintrag fehlt noch
            assert "jetzt den TXT-Eintrag" in seite.inner_text("#dkim-result")
            assert lage["DKIM_DOMAINS"] == {"example.com": "s1"}
            assert "Schlüssel vorhanden" in seite.inner_text(zeile)
            wert = seite.inner_text(zeile + " [data-wert]")
            assert seite.inner_text(zeile + " [data-name]") == "s1._domainkey.example.com"

            seite.click(zeile + ' button:has-text("Wert kopieren")')
            seite.wait_for_function("navigator.clipboard.readText().then(t => t.length > 0)")
            assert seite.evaluate("navigator.clipboard.readText()") == wert

            lage["__dns"]["s1._domainkey.example.com"] = [wert[:-8] + "AAAAAAAA"]
            seite.click(zeile + ' button:has-text("DNS prüfen")')
            seite.wait_for_selector(zeile + ' [data-dns][data-ergebnis="abweichend"]')
            assert farbe("dns") == ["fehler", "rgb(153, 27, 27)"]                 # rot: falscher Wert
            assert "jetzt den TXT-Eintrag" in seite.inner_text("#dkim-result"), "noch nicht erledigt"

            lage["__dns"]["s1._domainkey.example.com"] = [wert]
            seite.click(zeile + ' button:has-text("DNS prüfen")')
            seite.wait_for_selector(zeile + ' [data-dns][data-ergebnis="passt"]')
            assert "veröffentlicht und passend" in seite.inner_text(zeile + " [data-dns]")
            assert farbe("dns") == ["ok", "rgb(22, 101, 52)"]
            fertig = seite.inner_text("#dkim-result")                             # Aufforderung ist erledigt
            assert "jetzt den TXT-Eintrag" not in fertig and "steht im DNS und passt" in fertig
            seite.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
            hell_dunkel = farbe("dns")[1]
            seite.evaluate("document.documentElement.removeAttribute('data-theme')")
            assert hell_dunkel != "rgb(22, 101, 52)", "im dunklen Design eigene Farbe"

            seite.click(zeile + ' button:has-text("Neu erzeugen")')
            seite.wait_for_selector(zeile + ' [data-wechsel]')
            assert rueckfragen and "bereit" in rueckfragen[-1]
            seite.wait_for_selector(zeile + ' [data-dns][data-ergebnis="passt"]')
            assert "liegt bereit" in seite.inner_text("#dkim-result"), "„passt“ gilt dem bisherigen Eintrag, nicht dem neuen"
            assert lage["DKIM_DOMAINS"]["example.com"] == "s1", "signiert weiter mit dem bisherigen"
            assert seite.locator(zeile + ' button:has-text("Neu erzeugen")').count() == 0
            neu_name = seite.inner_text(zeile + " [data-wechsel-name]")
            neu_wert = seite.inner_text(zeile + " [data-wechsel-wert]")
            assert neu_name != "s1._domainkey.example.com"

            seite.click(zeile + ' button:has-text("Jetzt umstellen")')
            seite.wait_for_function("(document.querySelector('" + zeile.replace("'", "\\'")
                                    + " [data-wechsel-meldung]') || {}).textContent")
            assert "noch nicht zu finden" in seite.inner_text(zeile + " [data-wechsel-meldung]")
            assert lage["DKIM_DOMAINS"]["example.com"] == "s1"

            lage["__dns"][neu_name] = [neu_wert]
            seite.click(zeile + ' button:has-text("Jetzt umstellen")')
            seite.wait_for_selector(zeile + ' [data-alt]')
            assert lage["DKIM_DOMAINS"]["example.com"] == neu_name.split(".")[0]
            assert "s1._domainkey.example.com" in seite.inner_text(zeile + " [data-alt]")
            assert seite.locator(zeile + " [data-wechsel]").count() == 0

            seite.click(zeile + ' button:has-text("Entfernen")')
            seite.wait_for_function("document.querySelector('#dkim-body').textContent.includes('Noch keine Domäne')")
            assert len(rueckfragen) == 2 and lage["DKIM_DOMAINS"] == {}
        finally:
            b.close()
