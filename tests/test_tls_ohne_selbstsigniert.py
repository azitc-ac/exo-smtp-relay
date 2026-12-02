"""Kein selbstsigniertes Zertifikat mehr (Entscheidung Alex 01.12.2026, Muster des Gateways).

Abnahme 0.2.66-beta: Die Oberfläche lief mit dem selbstsignierten Zertifikat (SAN: Rechnername), das
Let's-Encrypt-Zertifikat lag seit Stunden bereit und wurde erst beim Update-Neustart still aktiv.
Die offene Aktualisierungsseite bekam danach drei Minuten „Failed to fetch“. Jetzt:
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
    zert_hilfe.ablegen("relay.firma.de")
    assert tls_cert.altlast_entfernen() is False
    assert tls_cert.info()["hostnames"] == ["relay.firma.de"]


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
    r = client.post("/api/tls/import", files={"datei": ("x.pfx", zert_hilfe.pfx("relay.firma.de", selbst=True))},
                    data={"passwort": "", "hostname": "relay.firma.de"})
    assert r.status_code == 400 and "selbstsigniert" in r.json()["error"]
    r = client.post("/api/tls/import", files={"datei": ("x.pfx", zert_hilfe.pfx("relay.firma.de"))},
                    data={"passwort": "", "hostname": "relay.firma.de"})
    assert r.status_code == 200 and r.json()["hostnames"] == ["relay.firma.de"]


def test_hostname_speichern_erzeugt_kein_zertifikat(client):
    import config
    _anmelden(client)
    r = client.post("/api/setup/hostname", json={"hostname": "relay.firma.de"})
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
    zert_hilfe.ablegen("relay.firma.de")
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
    zert_hilfe.ablegen("bisher.firma.de")
    tls_stand.merken_beim_start(True)                       # läuft schon über HTTPS
    assert 'id="tls-neustart-banner"' not in client.get("/einstellungen").text, "ohne neues Zertifikat kein Band"
    zert_hilfe.ablegen("relay.firma.de")                    # anderer Name: kein Neustart von selbst
    import settings_store
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de"})
    seite = client.get("/einstellungen").text
    assert 'id="tls-neustart-banner"' in seite and 'id="tls-neustart-btn"' in seite
    assert "https://relay.firma.de:" in seite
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
    zert_hilfe.ablegen("relay.firma.de")
    r = client.post("/api/tls/neustart", json={})
    assert r.json() == {"ok": True, "ziel": "https://relay.firma.de:" + str(__import__("config").WEBUI_PORT) + "/"}
    assert len(geplant) == 1 and geplant[0][2] == (3,), "Prozess endet mit Code 3 → Wrapper/systemd/Docker starten neu"


def test_seite_wechselt_erst_wenn_der_browser_das_ziel_erreicht():
    """Ohne Prüfung spränge die Seite auf eine Adresse, die dieser PC nicht auflöst — die Sackgasse
    der Abnahme in neuem Gewand."""
    base = (WURZEL / "app" / "webui" / "templates" / "base.html").read_text(encoding="utf-8")
    teil = base.split("function tlsWechseln", 1)[1].split("</script>", 1)[0]
    pruefung = teil.index("mode: 'no-cors'")
    wechsel = teil.index("location.href = ziel")
    assert pruefung < wechsel
    assert "FRIST" in teil and "internen DNS" in teil


# ── Erneuerung ohne Neustart ─────────────────────────────────────────────────

def test_erneuerung_mit_denselben_namen_ohne_neustart(client, monkeypatch):
    import main
    import tls_stand
    zert_hilfe.ablegen("relay.firma.de")
    tls_stand.merken_beim_start(True)
    alt = tls_stand.stand()["geladen"]
    geladen = []

    class _Ctx:
        def load_cert_chain(self, **kw):
            geladen.append(kw)
    monkeypatch.setattr(main, "_webui_ssl", _Ctx())
    monkeypatch.setattr(main, "_webui_namen", {"relay.firma.de"})
    assert main._webui_tls_nachladen() is False, "nichts Neues: nichts laden"
    zert_hilfe.ablegen("relay.firma.de")                    # Erneuerung
    assert main._webui_tls_nachladen() is True and len(geladen) == 1
    assert tls_stand.stand()["neustart_noetig"] is False and tls_stand.stand()["geladen"] != alt
    zert_hilfe.ablegen("anders.firma.de")                   # anderer Name: angekündigter Neustart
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
    dns["relay.firma.de"] = ["203.0.113.4"]
    assert dns_pruefung.pruefen("relay.firma.de", container=True)["ok"] is True
    dns["lo.firma.de"] = ["127.0.0.1"]
    assert dns_pruefung.pruefen("lo.firma.de", container=True)["ok"] is False


def test_schritt2_erst_mit_dns_erledigt(client, dns):
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de"})
    seite = client.get("/einrichtung").text
    schritt = seite.split('id="step-2"', 1)[0].rsplit("<div", 1)[1]
    assert "done" not in schritt and "DNS-Eintrag fehlt" in seite and 'id="le-block"' not in seite
    dns["relay.firma.de"] = ["10.0.0.5"]
    r = client.post("/api/setup/dns-pruefen", json={})
    assert r.json()["dns"]["ok"]
    seite = client.get("/einrichtung").text
    schritt = seite.split('id="step-2"', 1)[0].rsplit("<div", 1)[1]
    assert "done" in schritt and 'id="le-block"' in seite
