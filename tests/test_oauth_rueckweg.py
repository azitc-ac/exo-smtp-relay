"""Die Anmeldung des Rückwegs per OAuth2 (App-Registrierung) ist ausgebaut; gespeicherte Werte bleiben.

Regeln:
* Gespeicherte Werte der früheren Anmeldung werden beim Laden und Speichern nicht gelöscht (sonst ginge ein Wert
  still verloren, den ein Betreiber vielleicht noch braucht).
* „Altwerte vorhanden“ heißt NICHT LEER. Jede gespeicherte Datei trägt beide Schlüssel, meist leer: Mit leeren
  Schlüsseln erscheint weder Hinweis noch Fehlerband noch Warnung, und der Test nennt keinen Grund.
* Port 587 mit Konto und Kennwort läuft ohne Fehlerband, auch mit Altwerten; die Karte weist nur darauf hin.
* Port 587 nur mit Altwerten (kein Konto): Fehlerband im Dashboard, Testmeldung und Start-Warnung nennen den Grund.
* Der Versand nutzt nie mehr XOAUTH2.
"""
import json
import logging
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

SCHLUESSEL_ID = "SUBMIT_CLIENT_ID"
SCHLUESSEL_GEHEIM = "SUBMIT_CLIENT_" + "SECRET"


@pytest.fixture
def speicher(monkeypatch, tmp_path):
    """Das echte settings_store auf einer Datei im Testordner; `lade(dict)` legt einen Stand an und lädt ihn."""
    import config
    import relay_hosts
    import settings_store
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "relay_hosts.db")
    datei = tmp_path / "settings.json"
    monkeypatch.setattr(settings_store, "SETTINGS_FILE", datei)

    def lade(stand: dict):
        datei.write_text(json.dumps(stand), encoding="utf-8")
        monkeypatch.setattr(settings_store, "_data", {})
        settings_store.init()
        return settings_store
    lade.datei = datei
    return lade


def _alt(**mehr):
    return {SCHLUESSEL_ID: "app-id-alt", SCHLUESSEL_GEHEIM: "wert-alt", "EXO_SUBMIT_MODE": "submit", **mehr}


def _seiten(speicher_modul):
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    try:
        c = TestClient(app, base_url="https://testserver")
        return (c.get("/einstellungen").text, c.get("/api/dashboard").json())
    finally:
        app.dependency_overrides.pop(_check_auth, None)


# ── Altwerte bleiben ───────────────────────────────────────────────────────────

def test_altwerte_bleiben_beim_laden_und_speichern_erhalten(speicher):
    s = speicher(_alt(SUBMIT_USER="relay@firma.at"))
    s.update({"GATEWAY_NAME": "Anderer Name"})                  # irgendeine Änderung speichert die ganze Datei
    auf_platte = json.loads(speicher.datei.read_text(encoding="utf-8"))
    assert auf_platte[SCHLUESSEL_ID] == "app-id-alt" and auf_platte[SCHLUESSEL_GEHEIM] == "wert-alt"
    assert auf_platte["EXO_SUBMIT_MODE"] == "submit" and auf_platte["GATEWAY_NAME"] == "Anderer Name"


def test_die_schluessel_stehen_in_den_vorgaben_sonst_loescht_speichern_sie_still(speicher, monkeypatch):
    """Die Zusicherung dahinter: `_save` schreibt nur Schlüssel aus DEFAULTS. Fielen sie dort heraus, ginge der Wert
    beim nächsten Speichern verloren — genau das darf der Ausbau nicht auslösen."""
    import settings_store
    assert SCHLUESSEL_ID in settings_store.DEFAULTS and SCHLUESSEL_GEHEIM in settings_store.DEFAULTS
    # Gegenprobe: ohne die Vorgabe verschwände der Wert
    s = speicher(_alt())
    monkeypatch.delitem(settings_store.DEFAULTS, SCHLUESSEL_ID)
    s.update({"GATEWAY_NAME": "x"})
    assert SCHLUESSEL_ID not in json.loads(speicher.datei.read_text(encoding="utf-8"))


# ── nicht leer ─────────────────────────────────────────────────────────────────

def test_leere_schluessel_zeigen_keinen_hinweis_kein_fehlerband_keine_warnung(speicher, caplog):
    """Jede gespeicherte Datei trägt die Schlüssel leer. Port 587 ohne Konto zeigt das bisherige Fehlerband, aber
    keinen Satz über OAuth2."""
    import smarthost
    s = speicher({SCHLUESSEL_ID: "", SCHLUESSEL_GEHEIM: "", "EXO_SUBMIT_MODE": "submit"})
    assert smarthost.oauth_altwerte() is False
    assert "OAuth2" not in smarthost.konto_fehlt_text()
    with caplog.at_level(logging.WARNING):
        smarthost.warnung_beim_start()
    assert "OAuth2" not in caplog.text
    seite, dashboard = _seiten(s)
    assert 'id="oauth-hinweis"' not in seite
    assert dashboard["rueckweg"]["oauth_alt"] is False


def test_gespeicherte_datei_aus_den_vorgaben_hat_beide_schluessel_leer_und_zeigt_nichts(speicher):
    """Der Normalfall auf einem Rechner ohne je gesetzte Werte: Nach dem Speichern stehen beide Schlüssel leer in
    der Datei."""
    import smarthost
    s = speicher({})
    s.update({"GATEWAY_NAME": "Relay"})
    auf_platte = json.loads(speicher.datei.read_text(encoding="utf-8"))
    assert auf_platte[SCHLUESSEL_ID] == "" and auf_platte[SCHLUESSEL_GEHEIM] == ""
    assert smarthost.oauth_altwerte() is False
    seite, _ = _seiten(s)
    assert 'id="oauth-hinweis"' not in seite


@pytest.mark.parametrize("nur", [SCHLUESSEL_ID, SCHLUESSEL_GEHEIM])
def test_ein_einzelner_altwert_genuegt_fuer_den_hinweis(speicher, nur):
    import smarthost
    speicher({nur: "irgendwas"})
    assert smarthost.oauth_altwerte() is True


# ── Altwerte ohne Konto: Fehlerband, Testmeldung, Warnung ──────────────────────

def test_altwerte_ohne_konto_hinweis_fehlerband_testmeldung_und_warnung(speicher, caplog):
    import smarthost
    s = speicher(_alt())
    seite, dashboard = _seiten(s)
    assert 'id="oauth-hinweis"' in seite and "Anmeldung per OAuth2 entfällt" in seite
    assert 'data-fall="ohne_konto"' in seite and "Trage unter „Port 587 mit Basic Authentication“" in seite
    assert 'id="oauth-hinweis" class="alert warn"' in seite, "ein Warnhinweis wird nicht gekürzt (kein Klassenname hint)"
    assert dashboard["rueckweg"]["konfiguriert"] is False and dashboard["rueckweg"]["oauth_alt"] is True
    assert smarthost.verbindungstest() == {"ok": False, "text": smarthost.konto_fehlt_text()}
    assert "OAuth2" in smarthost.konto_fehlt_text()
    with caplog.at_level(logging.WARNING):
        smarthost.warnung_beim_start()
    assert "OAuth2" in caplog.text
    with pytest.raises(RuntimeError, match="OAuth2"):
        smarthost.send("a@firma.at", ["b@example.net"], b"Subject: x\r\n\r\nx\r\n")


def test_die_warnung_beim_start_gilt_nur_auf_port_587(speicher, caplog):
    """Im Smarthost-Modus (Port 25) stört der Altbestand nicht — dort wird nichts davon benutzt."""
    import smarthost
    speicher(_alt(EXO_SUBMIT_MODE="smarthost"))
    with caplog.at_level(logging.WARNING):
        smarthost.warnung_beim_start()
    assert caplog.text == ""


# ── Altwerte mit Konto: läuft, ohne Fehlerband ─────────────────────────────────

def test_altwerte_mit_konto_laufen_weiter_ohne_fehlerband_mit_hinweis(speicher, monkeypatch, caplog):
    """Der Fall, der bisher per OAuth lief und danach mit Konto und Kennwort weiterläuft: Kein Fehlerband, die Karte
    weist auf die ungenutzten Altwerte hin, der Versand meldet sich mit Konto und Kennwort an — nie mit XOAUTH2."""
    import smarthost
    s = speicher(_alt(SUBMIT_USER="relay@firma.at", SUBMIT_PASSWORD="geheim-test"))
    seite, dashboard = _seiten(s)
    assert dashboard["rueckweg"]["konfiguriert"] is True and dashboard["rueckweg"]["oauth_alt"] is True
    assert 'data-fall="mit_konto"' in seite
    assert "Der Versand läuft über das eingetragene Konto" in seite and "Trage unter" not in seite
    schritte = []

    class _Smtp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self): schritte.append("ehlo")
        def starttls(self, context=None): schritte.append("starttls")
        def login(self, u, p): schritte.append(("login", u, p))
        def auth(self, *a, **k): schritte.append("auth")
        def data(self, msg): return 250, b"ok"

    monkeypatch.setattr(smarthost, "verbinden", lambda *a, **k: _Smtp())
    monkeypatch.setattr(smarthost, "_uebergeben", lambda smtp, f, r, c: ("250 ok", {}))
    with caplog.at_level(logging.WARNING):
        smarthost.warnung_beim_start()
        antwort = smarthost.send("a@firma.at", ["b@example.net"], b"Subject: x\r\n\r\nx\r\n")
    assert ("login", "relay@firma.at", "geheim-test") in schritte and "auth" not in schritte
    assert antwort["ziel"].endswith("als relay@firma.at")
    assert "OAuth2" not in caplog.text                             # keine Start-Warnung: der Versand ist möglich
    assert smarthost.verbindungstest()["ok"] is True


def test_tokenerwerb_steht_nur_im_oauth_modul():
    """Struktur: Token holen und Erneuern liegen in oauth_rueckweg.py; smarthost.py ruft es nur auf."""
    quelle = (WURZEL / "app" / "smarthost.py").read_text(encoding="utf-8")
    assert "_acquire_oauth_token" not in quelle and "import msal" not in quelle
    assert "acquire_token" not in quelle


# ── Bestehende Einschaltungen bleiben (Reiter Erweitert) ───────────────────────

def test_bestehende_einschaltungen_bleiben_und_die_bereiche_zeigen_eingeschaltet(speicher, monkeypatch):
    """Die Funktionen im Reiter Erweitert sind nur für Neuinstallationen ab Werk aus. Ein Stand mit eingeschalteten
    Funktionen behält sie beim Laden und Speichern, und die Bereiche zeigen „eingeschaltet“."""
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    stand = {"SMTP_PROXY_QUELLEN": ["192.0.2.1"], "EXO_SMARTHOST_ANNAHME": True, "DIREKT_ENABLED": True,
             "DKIM_DOMAINS": {"firma.at": "s1"}, "DOMAIN_ROUTES": {"partner.example": "exo"}}
    s = speicher(stand)
    s.update({"GATEWAY_NAME": "Relay"})
    auf_platte = json.loads(speicher.datei.read_text(encoding="utf-8"))
    for k, v in stand.items():
        assert auf_platte[k] == v, k
    seite, _ = _seiten(s)
    import re
    kurz = lambda kennung: re.search(r'id="%s"[^>]*>([^<]*)<' % kennung, seite).group(1).strip()   # noqa: E731
    assert kurz("proxy-kurz") == "eingeschaltet" and kurz("exo-annahme-kurz") == "eingeschaltet"


def test_der_hinweis_passt_zum_zustand(speicher):
    """Drei Zustände, drei Sätze: Smarthost (Port 25), Port 587 mit Konto, Port 587 ohne Konto."""
    import smarthost
    faelle = [
        (_alt(EXO_SUBMIT_MODE="smarthost"), "smarthost", "Der Rückweg läuft über den Smarthost"),
        (_alt(SUBMIT_USER="relay@firma.at", SUBMIT_PASSWORD="x"), "mit_konto", "Der Versand läuft über das eingetragene Konto"),
        (_alt(), "ohne_konto", "Trage unter „Port 587 mit Basic Authentication“"),
    ]
    texte = set()
    for stand, fall, satz in faelle:
        s = speicher(stand)
        assert smarthost.oauth_fall() == fall
        seite, _ = _seiten(s)
        assert f'data-fall="{fall}"' in seite and satz in seite, fall
        texte.add(satz)
    assert len(texte) == 3
    speicher({SCHLUESSEL_ID: "", SCHLUESSEL_GEHEIM: "", "EXO_SUBMIT_MODE": "submit"})
    assert smarthost.oauth_fall() == ""


def test_postfix_bereich_zeigt_einen_kurzzustand_und_die_firewall_ihre_adresse(speicher):
    s = speicher({"DIREKT_ENABLED": True})
    seite, _ = _seiten(s)
    assert 'id="postfix-kurz"' in seite and "Direktversand an" in seite
    s = speicher({"DIREKT_ENABLED": False})
    seite, _ = _seiten(s)
    assert "Direktversand aus" in seite
    assert '<label for="proxy-quellen">Adresse der Firewall</label>' in seite
    assert seite.count("Vorgeschaltete Firewall (PROXY-Protokoll)") == 1
