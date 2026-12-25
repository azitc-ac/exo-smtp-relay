"""Ordnung der Oberfläche ohne Browser: Gesamtzeile der Übersicht, eine Geräteliste mit Zahlen, Neustart nach dem
Wiederherstellen, Statuszeilen für App und Connector, Lastgrenzen, eingeklapptes Zertifikat."""
import json
import re
import types
from datetime import datetime, timedelta, timezone

import pytest

from test_backup import client, relay  # noqa: F401  (Fixtures: Anmeldung und Datenverzeichnis)


def _iso(**vor):
    return (datetime.now(timezone.utc) - timedelta(**vor)).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── Gesamtzeile ──────────────────────────────────────────────────────────────

@pytest.fixture
def lage(monkeypatch):
    """Alles in Ordnung; jeder Test verändert genau eine Sache."""
    import annahme
    import direktweg
    import mail_audit
    import runtime_state
    import settings_store
    import zustellprotokoll
    monkeypatch.setattr(settings_store, "get", lambda k, *a: {"LOG_TIMEZONE": "UTC"}.get(k))
    w = {"annahme": annahme._antwort(True, "Relay nimmt Post an", "", "ok"), "letzte": {"ts": _iso(minutes=5), "action": "relay"},
         "bereit": False, "status": {"erreichbar": True, "bericht": {"stand": _iso(seconds=20), "warteschlange": 0}}, "postfix": []}
    monkeypatch.setattr(runtime_state, "smtp_controller", types.SimpleNamespace(server=object()))
    monkeypatch.setattr(annahme, "stand", lambda: w["annahme"])
    monkeypatch.setattr(mail_audit, "letzte_uebergabe", lambda: w["letzte"])
    monkeypatch.setattr(direktweg, "bereit", lambda: w["bereit"])
    monkeypatch.setattr(direktweg, "status", lambda: w["status"])
    monkeypatch.setattr(zustellprotokoll, "letzte", lambda n=20: w["postfix"][:n])
    return w


def test_gut_nur_mit_belegter_zustellung(lage):
    import gesamtstand
    z = gesamtstand.stand()
    assert z["gut"] and z["zustand"] == "ok" and "letzte Zustellung" in z["text"]
    lage["bereit"], lage["postfix"] = True, [{"status": "zugestellt"}]
    assert gesamtstand.stand()["gut"], "Direktversand mit leerer Warteschlange und zugestellter Mail"


@pytest.mark.parametrize("aendern, kennung, zustand, text", [
    (lambda w: w.update(letzte=None), "nie", "aus", "Zugestellt wurde noch nichts"),
    (lambda w: w.update(letzte={"ts": _iso(days=3), "action": "relay"}), "ruhig", "aus", "Seit über 24 Stunden kam keine Mail"),
    (lambda w: w.update(letzte={"ts": _iso(minutes=5), "action": "relay_fehler"}), "fehler", "fehler", "vorläufig abgewiesen"),
    (lambda w: w.update(letzte={"ts": _iso(days=3), "action": "relay_fehler"}), "fehler", "fehler", "vorläufig abgewiesen"),
    (lambda w: w.update(letzte={"ts": _iso(minutes=5), "action": "relay_zurueckgehalten"}), "zurueckgehalten", "warnung", "vorläufig abgelehnt"),
    (lambda w: w.update(bereit=True, status={"erreichbar": False, "bericht": None}), "postfix_weg", "fehler", "nicht erreichbar"),
    (lambda w: w.update(bereit=True, status={"erreichbar": True, "bericht": None}), "postfix_stumm", "warnung", "keinen aktuellen Stand"),
    (lambda w: w.update(bereit=True, status={"erreichbar": True, "bericht": {"stand": _iso(hours=2), "warteschlange": 0}}),
     "postfix_stumm", "warnung", "keinen aktuellen Stand"),
    (lambda w: (w.update(bereit=True), w["status"]["bericht"].update(warteschlange=1)), "warteschlange", "warnung", "1 Mail wartet"),
    (lambda w: (w.update(bereit=True), w["status"]["bericht"].update(warteschlange=4)), "warteschlange", "warnung", "4 Mails warten"),
    (lambda w: w.update(bereit=True, postfix=[{"status": "abgewiesen"}]), "postfix_letzte", "warnung", "nicht zugestellt"),
])
def test_ohne_beleg_nie_in_ordnung(lage, aendern, kennung, zustand, text):
    import gesamtstand
    aendern(lage)
    z = gesamtstand.stand()
    assert not z["gut"] and (z["kennung"], z["zustand"]) == (kennung, zustand) and text in z["text"], z


@pytest.mark.parametrize("kennung", ["aus", "netze", "geraete", "geraete_netz", "adressen", "rueckweg"])
def test_annahme_gestoert_heisst_nicht_in_ordnung(lage, kennung):
    import annahme
    import gesamtstand
    lage["annahme"] = annahme._antwort(False, "Relay nimmt keine Post an", kennung)
    z = gesamtstand.stand()
    assert not z["gut"] and z["zustand"] in ("warnung", "fehler")


def test_eingang_steht_heisst_nicht_in_ordnung(lage, monkeypatch):
    import gesamtstand
    import runtime_state
    monkeypatch.setattr(runtime_state, "smtp_controller", None)
    assert gesamtstand.stand()["kennung"] == "eingang"


def test_letzte_uebergabe_zaehlt_testmails_und_keine_abweisungen(relay):  # noqa: F811
    import mail_audit
    assert mail_audit.letzte_uebergabe()["action"] == "relay"
    def ein(action, quelle):
        mail_audit.log_event(sender="s@firma.at", recipients=["e@firma.at"], subject="x", message_id="", action=action, quelle=quelle)
    ein("relay_abgelehnt", "10.0.0.9")
    assert mail_audit.letzte_uebergabe()["action"] == "relay", "eine Abweisung sagt nichts über die Zustellung"
    ein("relay_fehler", mail_audit.testmail_quelle("10.0.0.5"))
    assert mail_audit.letzte_uebergabe()["action"] == "relay_fehler", "eine gescheiterte Testmail belegt den gestörten Weg"


def test_kacheln_zaehlen_geraete_und_logins_aber_keine_post_aus_exchange(client):  # noqa: F811
    import mail_audit
    vorher = client.get("/api/dashboard").json()
    for quelle in ("exo", "587:drucker.eg", "10.0.0.6"):
        for action in ("relay", "relay_abgelehnt", "relay_zurueckgehalten"):
            mail_audit.log_event(sender="s@firma.at", recipients=["e@firma.at"], subject="x", message_id="", action=action, quelle=quelle)
    r = client.get("/api/dashboard").json()
    assert {k: r["gesamt"][k] - vorher["gesamt"][k] for k in ("zugestellt", "abgelehnt")} == {"zugestellt": 2, "abgelehnt": 2}
    assert r["zurueckgehalten"] == 2 and vorher["zurueckgehalten"] == 0


def test_uebersicht_liefert_die_gesamtzeile_und_keine_zweite_geraeteliste(client):  # noqa: F811
    assert set(client.get("/api/dashboard").json()["gesamtstand"]) >= {"gut", "zustand", "text"}
    seite = client.get("/").text
    assert 'id="db-gesamt-stand"' in seite and 'id="geraete-body"' not in seite and "30/90/180/360" not in seite


# ── Geräte ───────────────────────────────────────────────────────────────────

def test_geraeteliste_traegt_die_zahlen_des_zeitraums(client):  # noqa: F811
    import mail_audit
    mail_audit.log_event(sender="s@firma.at", recipients=["k@extern.example"], subject="x", message_id="", action="relay",
                         quelle="10.0.0.5", tls=True, extern=True)
    r = client.get("/api/relay/liste?tage=7").json()
    s = {g["ip"]: g["statistik"] for g in r["geraete"]}
    assert r["tage"] == 7 and s["10.0.0.6"]["zugestellt"] == 0
    assert (s["10.0.0.5"]["tls"], s["10.0.0.5"]["klartext"], s["10.0.0.5"]["extern"], s["10.0.0.5"]["intern"]) == (1, 1, 1, 1)
    assert client.get("/api/relay/liste?tage=5").json()["tage"] == 30, "unbekannter Zeitraum: Vorgabe"


# ── Neustart nach dem Wiederherstellen ───────────────────────────────────────

def test_neustart_geht_auch_nach_dem_wiederherstellen_der_einstellungen(relay, monkeypatch):  # noqa: F811
    """Mit den Einstellungen wechseln Sitzungsgeheimnis und Passwort: Die alte Sitzung wäre sofort ungültig und der
    Knopf „Jetzt neu starten“ bekäme 401."""
    import threading
    import aktualisierung
    import settings_store
    import sitzung
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _hash_password
    monkeypatch.setattr(aktualisierung, "betriebsart", lambda: "docker")
    gestartet = []
    monkeypatch.setattr(threading, "Timer", lambda s, f, a=(): types.SimpleNamespace(start=lambda: gestartet.append(a)))
    settings_store.update({"ADMIN_PASSWORD_HASH": _hash_password("altes-relay-1"), "SESSION_SECRET": "geheimnis-des-alten-relays"})
    import backup_manager
    archiv, _ = backup_manager.create_backup("")
    settings_store.update({"ADMIN_PASSWORD_HASH": _hash_password("neues-relay-1"), "SESSION_SECRET": "geheimnis-des-neuen-relays"})
    c = TestClient(app, base_url="https://testserver", headers={"origin": "https://testserver"})
    assert c.post("/auth/local", json={"username": "admin", "password": "neues-relay-1"}).status_code == 200
    vorher = c.cookies.get(sitzung.SESSION_COOKIE)
    r = c.post("/api/backup/restore", files={"file": ("b.zip", archiv)}, data={"auswahl": json.dumps(["data/settings.json"])})
    assert r.json()["ok"] and settings_store.get("SESSION_SECRET") == "geheimnis-des-alten-relays"
    assert sitzung.verify_session_cookie(vorher) is None, "andere, ältere Sitzungen enden"
    n = c.post("/api/tls/neustart", json={})
    assert n.status_code == 200 and n.json()["ok"] and "adresse_neu" in n.json() and gestartet == [(3,)]


@pytest.mark.parametrize("art, knopf", [("docker", True), ("windows", True), ("manuell", False)])
def test_backup_seite_bietet_den_neustart_je_betriebsart(client, monkeypatch, art, knopf):  # noqa: F811
    import aktualisierung
    monkeypatch.setattr(aktualisierung, "betriebsart", lambda: art)
    seite = client.get("/backup").text
    assert ("startest du das Relay hier mit einem Klick neu" in seite) is knopf


# ── Einstellungen ────────────────────────────────────────────────────────────

def _karte(seite, kennung):
    return re.search(rf'<div class="settings-card"[^>]*id="{kennung}"[^>]*>.*?(?=<div class="settings-card"|<div class="reiter-fenster"|<script>)',
                     seite, re.S).group(0)


GRENZEN = ("SMTP_ARBEITER", "SMTP_MAX_EMPFAENGER", "SMTP_MAX_VERBINDUNGEN", "SMTP_MAX_JE_ADRESSE")


def test_lastgrenzen_stehen_erklaert_in_einer_eigenen_karte(client):  # noqa: F811
    seite = client.get("/einstellungen").text
    grenzen, betrieb = _karte(seite, "lastgrenzen"), _karte(seite, "betrieb")
    for k in GRENZEN:
        zeile = re.search(rf'<label for="{k}">.*?</div>', grenzen, re.S).group(0)
        assert 'class="hint"' in zeile, f"{k} ohne Erklärung"
        assert k not in betrieb
    assert 'id="speicher-stand"' in betrieb


@pytest.mark.parametrize("tage, art, zu", [(80, {}, True), (5, {}, False), (80, {"staging": True}, False), (80, {"fehler": "kaputt"}, False)])
def test_gueltiges_zertifikat_klappt_das_formular_zu(client, monkeypatch, tage, art, zu):  # noqa: F811
    import tls_cert
    monkeypatch.setattr(tls_cert, "info", lambda *a, **k: {
        "vorhanden": True, "hostnames": ["relay.firma.at"], "not_after": _iso(days=-tage), "tage_rest": tage, "staging": False,
        "lets_encrypt": True, "ca_signiert": True, "oeffentlich": True, "aussteller": "CN=R11", **art})
    karte = _karte(client.get("/einstellungen").text, "tls")
    klappe = re.search(r'<details id="tls-einrichten"[^>]*>', karte).group(0)
    assert (" open" not in klappe) is zu
    farbe = re.search(r'<button class="btn (\w+)" onclick="dns01Auto', karte).group(1)
    assert farbe == ("secondary" if zu else "primary")
    assert karte.index('id="LE_METHODE"') < karte.index('id="DNS01_PROVIDER"') < karte.index('id="le-btn"')


@pytest.mark.parametrize("werte, app, connector", [
    ({"CLIENT_ID": ""}, ("warnung", "Noch keine App"), ("warnung", "Noch kein Connector")),
    ({"CLIENT_ID": "c"}, ("ok", "von Hand eingetragen"), ("warnung", "Noch kein Connector")),
    ({"CLIENT_ID": "c", "AZURE_APP_CREATED": True, "APP_EIGEN": True, "APP_SP_ID": "s", "RECHTE_HERABGESTUFT": "",
      "EXO_CONNECTOR_CREATED": True, "EXO_CONNECTOR_LAUF": {"zeit": "2026-11-01T09:00:00Z", "ips": ["203.0.113.10"]}},
     ("warnung", "noch mit der Rolle Exchange-Administrator"), ("ok", "erkannt an der IP 203.0.113.10")),
    ({"CLIENT_ID": "c", "AZURE_APP_CREATED": True, "APP_EIGEN": True, "APP_SP_ID": "s", "RECHTE_HERABGESTUFT": "2026-11-01",
      "EXO_CONNECTOR_CREATED": True, "EXO_CONNECTOR_LAUF": {"zeit": "2026-11-01T09:00:00Z", "hostname": "relay.firma.at", "ips": []}},
     ("ok", "nur Leserechte"), ("ok", "erkannt am Zertifikat für relay.firma.at")),
    ({"CLIENT_ID": "", "EXO_SUBMIT_MODE": "oauth"}, ("warnung", "Noch keine App"), ("aus", "ist keiner nötig")),
])
def test_statuszeilen_fuer_app_und_connector(client, monkeypatch, werte, app, connector):  # noqa: F811
    import exo_mailboxes
    import settings_store
    settings_store.update(werte)
    monkeypatch.setattr(exo_mailboxes, "zustand", lambda: {
        "postfaecher": 2, "handeintraege": 0, "letzter_erfolg": "", "letzter_fehler": "", "abfrage_moeglich": True,
        "abfrage_hinweis": "", "cache_datei": True})
    seite = client.get("/einstellungen").text
    for kennung, (zustand, text) in (("app-stand", app), ("conn-stand", connector)):
        zeile = re.search(rf'<div id="{kennung}" class="statuszeile" data-zustand="(\w+)".*?</div>', seite, re.S)
        assert zeile.group(1) == zustand and text in zeile.group(0), zeile.group(0)
    assert 'href="/einrichtung#step-3"' in _karte(seite, "tenant") and 'href="/einrichtung#' in _karte(seite, "connector")


def test_gescheiterter_abruf_macht_die_app_zeile_nicht_gruen(client, monkeypatch):  # noqa: F811
    import exo_mailboxes
    import settings_store
    from webui.routen import einstellungen
    settings_store.update({"CLIENT_ID": "c"})
    monkeypatch.setattr(exo_mailboxes, "zustand", lambda: {"letzter_fehler": "AADSTS700027"})
    assert einstellungen._app_stand()["zustand"] == "warnung"


def test_menue_hat_update_und_backup_als_einen_punkt(client):  # noqa: F811
    for pfad in ("/backup", "/aktualisierung"):
        seite = client.get(pfad).text
        menue = seite.split('id="nav-links"', 1)[1].split("</div>", 1)[0]
        assert re.findall(r">([^<]+)</a>", menue) == ["Übersicht", "Geräte", "Einrichtung", "Einstellungen", "Update &amp; Backup", "Protokolle"]
        assert f'href="{pfad}" class="nav-sub-tab active"' in seite
