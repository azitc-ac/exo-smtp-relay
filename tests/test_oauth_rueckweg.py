"""Gespeicherte Werte der früheren Wege gehen beim Laden und Speichern nicht verloren; der Tokenerwerb steht nur im
OAuth-Modul. (Das Sichern der Altwerte und der Stand „umstellung“ prüft test_basic_entfallen.py.)"""
import re
import json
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

# ── Altwerte ohne Konto: Fehlerband, Testmeldung, Warnung ──────────────────────

# ── Altwerte mit Konto: läuft, ohne Fehlerband ─────────────────────────────────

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


def test_firewall_zeigt_kurzzustand_und_adresse_das_postfix_protokoll_steht_unter_protokolle(speicher):
    seite, _ = _seiten(speicher({"SMTP_PROXY_QUELLEN": ["192.0.2.1"]}))
    assert re.search(r'id="proxy-kurz">eingeschaltet<', seite)
    seite, _ = _seiten(speicher({"SMTP_PROXY_QUELLEN": []}))
    assert re.search(r'id="proxy-kurz">aus<', seite)
    assert 'id="postfix-kurz"' not in seite, "keine Einstellung, sondern ein Reiter unter Protokolle"
    assert '<label for="proxy-quellen">Adresse der Firewall</label>' in seite
    assert seite.count("Vorgeschaltete Firewall (PROXY-Protokoll)") == 1
