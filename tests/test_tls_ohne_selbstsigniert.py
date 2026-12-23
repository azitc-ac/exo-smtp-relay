"""Kein selbstsigniertes Zertifikat (Muster des Gateways).

Mit einem selbstsignierten Zertifikat (SAN: Rechnername) liefe die Oberfläche weiter, während das
Let's-Encrypt-Zertifikat schon bereitliegt und erst beim nächsten Neustart still aktiv wird; eine
offene Aktualisierungsseite bekäme dann nur „Failed to fetch“. Deshalb gilt:
  * ohne Zertifikat HTTP und kein STARTTLS, mit Zertifikat einer CA HTTPS;
  * ein neues Zertifikat → Band „Neustart nötig“, Neustart per Knopf, der Browser wechselt geprüft;
  * eine Erneuerung mit denselben Namen lädt die Oberfläche ohne Neustart nach;
  * der Hostname wird beim Eintragen gegen das interne DNS geprüft.
"""
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

import conftest  # noqa: E402
import zert_hilfe  # noqa: E402
from test_oberflaeche import client, _anmelden, _anmeldedaten  # noqa: E402,F401


# ── Zertifikat ───────────────────────────────────────────────────────────────

def test_altlast_selbstsigniert_wird_beim_start_entfernt(client):
    import config
    import tls_cert
    zert_hilfe.ablegen("relay-manuell", selbst=True)
    assert tls_cert.info()["selbstsigniert"]
    assert tls_cert.altlast_entfernen() is True
    assert not Path(config.SMTP_TLS_CERT).exists() and not Path(config.SMTP_TLS_KEY).exists()
    assert tls_cert.info() == {"vorhanden": False}


def test_zertifikat_einer_ca_bleibt(client):
    import tls_cert
    zert_hilfe.ablegen("relay.firma.at")
    assert tls_cert.altlast_entfernen() is False
    assert tls_cert.info()["hostnames"] == ["relay.firma.at"]


def test_kein_weg_erzeugt_mehr_ein_selbstsigniertes():
    import tls_cert
    assert not hasattr(tls_cert, "selbstsigniert_erzeugen") and not hasattr(tls_cert, "sicherstellen")
    for datei in (WURZEL / "app").rglob("*.py"):
        text = datei.read_text(encoding="utf-8")
        assert "selbstsigniert_erzeugen" not in text, datei
    from webui.app import ROUTENMODULE
    pfade = {r.path for m in ROUTENMODULE for r in m.router.routes}
    assert "/api/tls/selbstsigniert" not in pfade


def test_pfx_import_weist_selbstsigniertes_ab(client):
    _anmelden(client)
    r = client.post("/api/tls/import", files={"datei": ("x.pfx", zert_hilfe.pfx("relay.firma.at", selbst=True))},
                    data={"passwort": "", "hostname": "relay.firma.at"})
    assert r.status_code == 400 and "selbstsigniert" in r.json()["error"]
    r = client.post("/api/tls/import", files={"datei": ("x.pfx", zert_hilfe.pfx("relay.firma.at"))},
                    data={"passwort": "", "hostname": "relay.firma.at"})
    assert r.status_code == 200 and r.json()["hostnames"] == ["relay.firma.at"]


def test_hostname_speichern_erzeugt_kein_zertifikat(client):
    import config
    _anmelden(client)
    r = client.post("/api/setup/hostname", json={"hostname": "relay.firma.at"})
    assert r.json()["ok"] and r.json()["dns"]["ok"]
    assert not Path(config.SMTP_TLS_CERT).exists()


# ── Anmeldung über HTTP und HTTPS ────────────────────────────────────────────

def _cookie_kopf(antwort) -> str:
    return "; ".join(v for k, v in antwort.headers.multi_items() if k.lower() == "set-cookie")


def test_secure_cookie_folgt_dem_schema_nicht_der_datei(client):
    """Liegt ein Zertifikat da, läuft die Oberfläche bis zum Neustart trotzdem über HTTP. Ein
    Secure-Cookie würde der Browser dort verwerfen — Anmeldung ohne Meldung gescheitert."""
    from fastapi.testclient import TestClient
    from webui.app import app
    zert_hilfe.ablegen("relay.firma.at")
    http = TestClient(app, base_url="http://localhost")
    kopf = _cookie_kopf(http.post("/auth/local", json=_anmeldedaten()))
    assert kopf and "secure" not in kopf.lower(), kopf
    kopf = _cookie_kopf(client.post("/auth/local", json=_anmeldedaten()))
    assert "secure" in kopf.lower(), kopf


def test_rueckadresse_mit_dem_schema_der_laufzeit():
    from types import SimpleNamespace
    from webui.routen.einrichtung import _herkunft_uri
    anfrage = SimpleNamespace(headers={"host": "relay-manuell:8443"},
                              url=SimpleNamespace(scheme="http", netloc="relay-manuell:8443"))
    assert _herkunft_uri(anfrage) == "http://relay-manuell:8443/auth/callback"
    anfrage.url.scheme = "https"
    assert _herkunft_uri(anfrage) == "https://relay-manuell:8443/auth/callback"


# ── Neustart nötig ───────────────────────────────────────────────────────────

def test_band_neustart_noetig_mit_ziel(client, monkeypatch):
    import tls_stand
    _anmelden(client)
    monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    zert_hilfe.ablegen("bisher.firma.at")
    tls_stand.merken_beim_start(True)                       # läuft schon über HTTPS
    assert 'id="tls-neustart-banner"' not in client.get("/einstellungen").text, "ohne neues Zertifikat kein Band"
    zert_hilfe.ablegen("relay.firma.at")                    # anderer Name: kein Neustart von selbst
    import settings_store
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.at"})
    seite = client.get("/einstellungen").text
    assert 'id="tls-neustart-banner"' in seite and 'id="tls-neustart-btn"' in seite
    assert "https://relay.firma.at:" in seite
    monkeypatch.setenv("RELAY_BETRIEBSART", "manuell")
    seite = client.get("/einstellungen").text
    assert 'id="tls-neustart-banner"' in seite and 'id="tls-neustart-btn"' not in seite


def test_neustart_endpunkt(client, monkeypatch):
    import threading
    _anmelden(client)
    geplant = []
    monkeypatch.setattr(threading, "Timer", lambda t, f, args=(): geplant.append((t, f, args)) or
                        type("T", (), {"start": lambda self: None})())
    monkeypatch.setenv("RELAY_BETRIEBSART", "manuell")
    r = client.post("/api/tls/neustart", json={})
    assert r.status_code == 409 and geplant == []
    monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    zert_hilfe.ablegen("relay.firma.at")
    r = client.post("/api/tls/neustart", json={})
    assert r.json() == {"ok": True, "ziel": "https://relay.firma.at:" + str(__import__("config").WEBUI_PORT) + "/", "adresse_neu": False}
    assert len(geplant) == 1 and geplant[0][2] == (3,), "Prozess endet mit Code 3 → Wrapper/systemd/Docker starten neu"


def test_wechsel_wie_gateway_ohne_abfrage_des_ziels_und_ohne_zaehler():
    """Eine Abfrage https://<Name>/health aus der HTTP-Seite scheitert im Browser („Failed to fetch“),
    obwohl der Dienst läuft; ein Zähler „seit N s“ hilft dem Betreiber nicht. Wie im Gateway: auf den eigenen alten Dienst warten, dann die neue Adresse öffnen."""
    base = (WURZEL / "app" / "webui" / "templates" / "base.html").read_text(encoding="utf-8")
    teil = base.split("function tlsWechseln", 1)[1].split("</script>", 1)[0]
    assert "fetch(ziel" not in teil and "no-cors" not in teil, "das Ziel wird nicht abgefragt"
    assert "fetch('/health" in teil and "location.href = ziel" in teil
    assert "/ 1000" not in teil and "const sek" not in teil, "kein Sekundenzähler"

# ── Erneuerung ohne Neustart ─────────────────────────────────────────────────

def test_erneuerung_mit_denselben_namen_ohne_neustart(client, monkeypatch):
    import main
    import tls_stand
    zert_hilfe.ablegen("relay.firma.at")
    tls_stand.merken_beim_start(True)
    alt = tls_stand.stand()["geladen"]
    geladen = []

    class _Ctx:
        def load_cert_chain(self, **kw):
            geladen.append(kw)
    monkeypatch.setattr(main, "_webui_ssl", _Ctx())
    monkeypatch.setattr(main, "_webui_namen", {"relay.firma.at"})
    assert main._webui_tls_nachladen() is False, "nichts Neues: nichts laden"
    zert_hilfe.ablegen("relay.firma.at")                    # Erneuerung
    assert main._webui_tls_nachladen() is True and len(geladen) == 1
    assert tls_stand.stand()["neustart_noetig"] is False and tls_stand.stand()["geladen"] != alt
    zert_hilfe.ablegen("anders.firma.at")                   # anderer Name: angekündigter Neustart
    assert main._webui_tls_nachladen() is False and len(geladen) == 1
    assert tls_stand.stand()["neustart_noetig"] is True


# ── DNS-Prüfung ──────────────────────────────────────────────────────────────

@pytest.fixture
def dns(monkeypatch):
    import dns_pruefung
    monkeypatch.setattr(dns_pruefung, "pruefen", conftest.DNS_ECHT)
    monkeypatch.setattr(dns_pruefung, "_CACHE", {})
    monkeypatch.setattr(dns_pruefung, "eigene_adressen", lambda: {"10.0.0.5"})
    tabelle = {}

    def aufloesen(name):
        if name not in tabelle:
            raise OSError("NXDOMAIN")
        return tabelle[name]
    monkeypatch.setattr(dns_pruefung, "_aufloesen", aufloesen)
    return tabelle


@pytest.mark.parametrize("eintrag, ok, wort", [
    (None, False, "löst nicht auf"),
    (["127.0.0.1"], False, "hosts-Datei"),
    (["10.0.0.9"], False, "dieser Server hat aber 10.0.0.5"),
    (["10.0.0.5"], True, "auf diesen Server"),
])
def test_dns_pruefung(dns, eintrag, ok, wort):
    import dns_pruefung
    if eintrag:
        dns["relay.azitc.org"] = eintrag
    e = dns_pruefung.pruefen("relay.azitc.org", container=False)
    assert e["ok"] is ok and wort in e["hinweis"], e
    if not ok:
        assert "relay.azitc.org → 10.0.0.5" in e["hinweis"], "nennt den Eintrag, der fehlt"


def test_dns_im_container_nur_aufloesen(dns):
    import dns_pruefung
    dns["relay.firma.at"] = ["203.0.113.4"]
    assert dns_pruefung.pruefen("relay.firma.at", container=True)["ok"] is True
    dns["lo.firma.at"] = ["127.0.0.1"]
    assert dns_pruefung.pruefen("lo.firma.at", container=True)["ok"] is False


def test_schritt2_erst_mit_dns_erledigt(client, dns):
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.at"})
    seite = client.get("/einrichtung").text
    schritt = seite.split('id="step-2"', 1)[0].rsplit("<div", 1)[1]
    assert "done" not in schritt and "DNS-Eintrag fehlt" in seite and 'id="le-block"' not in seite
    dns["relay.firma.at"] = ["10.0.0.5"]
    r = client.post("/api/setup/dns-pruefen", json={})
    assert r.json()["dns"]["ok"]
    seite = client.get("/einrichtung").text
    schritt = seite.split('id="step-2"', 1)[0].rsplit("<div", 1)[1]
    # Name und DNS da, aber noch kein Zertifikat: Zwischenstand, nicht erledigt.
    assert "done" not in schritt and 'id="le-block"' in seite
    assert '<span class="step-status pending" title="relay.firma.at">Zertifikat fehlt</span>' in seite


def test_schritt2_erst_mit_zertifikat_erledigt(client, dns, monkeypatch):
    import settings_store
    import tls_cert
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.at"})
    dns["relay.firma.at"] = ["10.0.0.5"]
    client.post("/api/setup/dns-pruefen", json={})
    monkeypatch.setattr(tls_cert, "info", lambda: {"vorhanden": True, "hostnames": ["relay.firma.at"],
                                                    "not_after": "2027-03-04T00:00:00+00:00",
                                                    "selbstsigniert": False, "oeffentlich": True,
                                                    "ca_signiert": True, "lets_encrypt": True,
                                                    "aussteller_name": "Let's Encrypt"})
    seite = client.get("/einrichtung").text
    kopf = seite.split('id="step-2"', 1)[0].rsplit("<div", 1)[1]
    assert "done" in kopf and "Zertifikat fehlt" not in seite.split('id="step-3"', 1)[0]
    assert '<span class="step-status done">relay.firma.at</span>' in seite


def test_browser_dns_erneut_pruefen_nach_erstem_speichern(dns, monkeypatch):
    """Name eingetragen und gespeichert, als der DNS-Eintrag noch fehlte; danach den Eintrag angelegt:
    Der Knopf „DNS erneut prüfen“ muss auch dann da sein (nicht nur, wenn beim Laden schon ein Name
    gespeichert war) — „Speichern“ ist bei gleichem Namen gesperrt, ohne Knopf bliebe nur der Umweg
    über einen anderen Namen. Der Knopf erscheint nach dem Speichern, und sein Klick findet den
    neuen Eintrag."""
    import time
    sync_api = pytest.importorskip("playwright.sync_api")
    from fastapi.testclient import TestClient
    import settings_store
    from webui.app import app
    from webui.deps import _check_auth, _require_admin
    settings_store.update({"PUBLIC_HOSTNAME": ""})
    # Betriebsart fest: Im Docker-Container meldet die DNS-Prüfung absichtlich
    # anders („Ob das der Docker-Host ist …“) — hier geht es um den Knopf, nicht um diese Meldung.
    monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    app.dependency_overrides[_check_auth] = lambda: "test"
    app.dependency_overrides[_require_admin] = lambda: "test"
    c = TestClient(app, base_url="http://testserver")

    def weiter(route):
        anfrage = route.request
        url = anfrage.url.replace("http://testserver", "")
        r = (c.post(url, content=anfrage.post_data_buffer, headers={"content-type": "application/json"})
             if anfrage.method == "POST" else c.get(url))
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page()
            konsole = []
            seite.on("console", lambda m: konsole.append(f"{m.type}: {m.text}"))
            seite.on("pageerror", lambda e: konsole.append(f"Fehler: {e}"))
            seite.route("http://testserver/**", weiter)
            seite.goto("http://testserver/einrichtung")
            knopf = seite.locator("#dns-btn")

            def warte_auf(text):
                try:
                    seite.wait_for_function(
                        f"document.getElementById('dns-status').textContent.includes({text!r})", timeout=5000)
                except Exception:
                    raise AssertionError(f"{text!r} erschien nicht; Status: "
                                         f"{seite.inner_text('#dns-status')!r}; Konsole: {konsole}") from None
            assert not knopf.is_visible(), "ohne gespeicherten Namen ausgeblendet"
            seite.fill("#hostname", "relay.firma.at")
            seite.click("#hostname-btn")
            warte_auf("löst nicht auf")
            assert knopf.is_visible(), "nach dem Speichern ohne DNS-Eintrag muss der Knopf da sein"
            assert "primary" in knopf.get_attribute("class")
            dns["relay.firma.at"] = ["10.0.0.5"]               # jetzt im DNS angelegt
            knopf.click()
            warte_auf("auf diesen Server")
            b.close()
    finally:
        app.dependency_overrides.clear()


def _einrichtung_im_browser(werte: dict, ablauf, antwort: dict):
    """/einrichtung im Browser, /api/setup/auth-paste liefert `antwort`; `ablauf(seite)` misst."""
    sync_api = pytest.importorskip("playwright.sync_api")
    import json as _json
    from fastapi.testclient import TestClient
    import settings_store
    from webui.app import app
    from webui.deps import _check_auth, _require_admin
    settings_store.update(werte)
    app.dependency_overrides[_check_auth] = lambda: "test"
    app.dependency_overrides[_require_admin] = lambda: "test"
    c = TestClient(app, base_url="http://testserver")
    gesendet = []

    def weiter(route):
        url = route.request.url.replace("http://testserver", "")
        if url.startswith("/api/setup/auth-paste"):
            gesendet.append(route.request.post_data)
            route.fulfill(status=200, body=_json.dumps(antwort), headers={"content-type": "application/json"})
            return
        r = c.get(url)
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page()
            seite.route("http://testserver/**", weiter)
            seite.goto("http://testserver/einrichtung")
            ergebnis = ablauf(seite)
            b.close()
            return ergebnis, gesendet
    finally:
        app.dependency_overrides.clear()


_RUECK = "http://localhost/?code=1.AXoA-abc&state=xyz&session_state=s"


def test_browser_einfuegen_geht_von_selbst_weiter():
    """Nach der Anmeldung Anleitung direkt am Feld, Feld im Fokus, und beim
    Einfügen der Rückadresse geht es ohne Klick auf „Einrichtung fortsetzen“ weiter."""
    def ablauf(seite):
        # Ein „Anmeldefenster“ wie nach „Jetzt anmelden“ — nach dem Einfügen muss die Seite es schließen.
        seite.evaluate("window.__testFenster = ANMELDEFENSTER = window.open('about:blank', 'exo-relay-login', 'width=300,height=300')")
        seite.evaluate("pasteZeigen('paste', true)")
        fokus = seite.evaluate("document.activeElement.id")
        anleitung = seite.inner_text("#paste-anleitung")
        seite.fill("#paste-url", _RUECK)                     # wie Strg+V: löst input aus
        seite.wait_for_function("document.getElementById('paste-result').textContent.includes('Eingerichtet')",
                                timeout=5000)
        return fokus, anleitung, seite.evaluate("window.__testFenster.closed")
    (fokus, anleitung, zu), gesendet = _einrichtung_im_browser({}, ablauf, {"ok": True, "app_id": "app-1"})
    assert zu, "Anmeldefenster wurde nach dem Einfügen nicht geschlossen"
    assert fokus == "paste-url"
    assert "Strg" in anleitung and "von selbst weiter" in anleitung
    assert len(gesendet) == 1 and "code=1.AXoA-abc" in gesendet[0], gesendet


def test_browser_rechte_einfuegen_zeigt_das_ergebnis_des_herabstufens():
    """Beim Einfügen nach „Anmelden und herabstufen“ zeigt die Seite das Ergebnis des Herabstufens —
    nicht „Richte ein …“ und immer grün „Eingerichtet“, auch wenn das Herabstufen scheiterte."""
    def ablauf(seite):
        seite.evaluate("pasteZeigen('paste-rechte', true)")
        seite.fill("#paste-rechte-url", _RUECK)
        seite.wait_for_function("document.getElementById('paste-rechte-result').textContent.includes('Rollengruppe')",
                                timeout=5000)
        box = seite.locator("#paste-rechte-result .alert, #paste-rechte-result").first
        return seite.inner_text("#paste-rechte-result"), box.get_attribute("class") or ""
    # Zustand, in dem „Anmelden und herabstufen“ sichtbar ist (test_einrichtung_aufbau,
    # connector_admin_ohne_anmeldung) — nur dort erreicht ein Betreiber das Rechte-Feld.
    werte = {"PUBLIC_HOSTNAME": "relay.firma.at", "AZURE_APP_CREATED": True, "APP_EIGEN": True,
             "CLIENT_ID": "c", "APP_SP_ID": "s", "EXO_CONNECTOR_CREATED": True,
             "RECHTE_LAUF": {"zeit": "2026-11-27T10:00:00Z", "ok": False, "stufe": "admin",
                             "text": "Admin-Anmeldung abgelaufen."}}
    (text, klasse), _ = _einrichtung_im_browser(
        werte, ablauf, {"ok": True, "app_id": "c", "rechte": {"ok": False, "text": "Rollengruppe nicht angelegt: x"}})
    assert "Rollengruppe nicht angelegt" in text and "Eingerichtet" not in text


def test_dns_vorschlag_nur_die_ausgangsadresse(dns, monkeypatch):
    """Der DNS-Vorschlag nennt nur die Ausgangsadresse, keine Adresse interner Brücken (z. B. docker0).
    Geprüft wird weiter gegen alle eigenen Adressen."""
    import dns_pruefung
    monkeypatch.setattr(dns_pruefung, "eigene_adressen", lambda: {"172.17.0.1", "192.168.1.212"})
    monkeypatch.setattr(dns_pruefung, "ausgangsadressen", lambda: {"192.168.1.212"})
    hinweis = dns_pruefung.pruefen("neu.firma.at", container=False, frisch=True)["hinweis"]
    assert "→ 192.168.1.212 " in hinweis and "172.17.0.1" not in hinweis, hinweis
    dns["neu.firma.at"] = ["172.17.0.1"]                      # zeigt auf eine eigene Adresse: gilt
    assert dns_pruefung.pruefen("neu.firma.at", container=False, frisch=True)["ok"]
