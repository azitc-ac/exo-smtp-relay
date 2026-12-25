"""Eingaben werden geprüft, bevor „gespeichert“ dasteht, und Meldungen sagen, was wirklich geschah."""
import socket

import pytest

from test_backup import client, relay  # noqa: F401  (Fixtures: Anmeldung, eigenes Datenverzeichnis samt Einstellungsdatei)
from test_umbau_relay_browser import seite  # noqa: F401


@pytest.mark.parametrize("wert, wort", [
    ({"LOG_RETENTION_DAYS": "-5"}, "Aufbewahrung"), ({"LOG_RETENTION_DAYS": ""}, "Aufbewahrung"),
    ({"AENDERUNGEN_RETENTION_DAYS": 0}, "Änderungsprotokoll"), ({"LOG_TIMEZONE": "Mars/Olymp"}, "Mars/Olymp"),
    ({"LOG_TIMEZONE": ""}, "Zeitzone"), ({"LOG_TIMEZONE": "../irgendwo"}, "Zeitzone"), ({"LOG_TIMEZONE": "Europe"}, "Zeitzone"),
    ({"ADRESSEN_ZUSAETZLICH": "a@firma.example, bloedsinn"}, "bloedsinn")])
def test_unsinnige_werte_werden_nicht_gespeichert(client, wert, wort):  # noqa: F811
    import settings_store
    k = next(iter(wert))
    vorher = settings_store.get(k)
    r = client.post("/api/einstellungen", json=wert, headers={"origin": "https://testserver"})
    assert r.status_code == 400 and wort in r.json()["error"] and settings_store.get(k) == vorher


def test_gueltige_werte_gehen_weiter(client):  # noqa: F811
    import settings_store
    r = client.post("/api/einstellungen", headers={"origin": "https://testserver"},
                    json={"LOG_RETENTION_DAYS": "14", "LOG_TIMEZONE": " Europe/Vienna ",
                          "ADRESSEN_ZUSAETZLICH": "a@firma.example\n@firma.example"})
    assert r.json()["ok"], r.text
    assert settings_store.get("LOG_RETENTION_DAYS") == 14 and settings_store.get("LOG_TIMEZONE") == "Europe/Vienna"
    assert settings_store.get("ADRESSEN_ZUSAETZLICH") == ["a@firma.example", "@firma.example"]


def test_smarthost_test_prueft_nicht_still_den_alten_wert(seite):  # noqa: F811
    s = seite("/einstellungen", {"/api/smarthost/test": {"ok": True, "text": "STARTTLS erfolgreich"}})
    s.evaluate("""() => { const f = document.getElementById('EXO_SMARTHOST'); f.value = 'gibtsnicht.example';
      f.dispatchEvent(new Event('input', {bubbles: true}));
      return testen(document.getElementById('smarthost-test-btn'), '/api/smarthost/test', 'rueckweg-result'); }""")
    assert "Speichere zuerst" in s.text_content("#rueckweg-result")
    assert not [w for w, _d in s.gesendet if w == "/api/smarthost/test"]


def test_grund_bleibt_stehen_wenn_der_knopf_im_ueberwachten_bereich_liegt(seite):  # noqa: F811
    """Die Fehlermeldung ist dort selbst eine Änderung im Bereich: Sie darf sich nicht durch „noch nicht gespeichert“ ersetzen."""
    s = seite("/relay")
    s.evaluate("""() => { const d = document.createElement('div'); d.id = 'bereich';
      d.innerHTML = '<input id="b-feld"><button id="b-knopf" data-wache-container="#bereich">Speichern</button>';
      document.body.appendChild(d); wacheEinrichten(d); }""")
    s.fill("#b-feld", "a")
    s.evaluate("() => wacheFertig('b-knopf', false, 'Der Grund')")
    s.wait_for_timeout(100)
    hinweis = s.locator("#bereich .speicher-hinweis")
    assert hinweis.text_content() == "Der Grund" and s.locator("#b-knopf").is_enabled()
    s.fill("#b-feld", "ab")
    assert "noch nicht gespeichert" in hinweis.text_content()


def test_gescheiterte_uebergabe_heisst_nicht_angenommen(relay, monkeypatch):  # noqa: F811
    import annahme
    import gesamtstand
    import mail_audit
    import netzfehler
    monkeypatch.setattr(gesamtstand, "eingang_bedient", lambda: True)
    monkeypatch.setattr(annahme, "stand", lambda: {"zustand": "ok", "text": ""})
    monkeypatch.setattr(mail_audit, "letzte_uebergabe", lambda: {"action": "relay_fehler", "ts": "2026-12-25T00:00:00Z"})
    text = gesamtstand.stand()["text"]
    assert "vorläufig abgewiesen" in text and "angenommen" not in text
    assert "nicht gefunden" in netzfehler.text(socket.gaierror(8, "nodename nor servname provided"))


@pytest.mark.parametrize("wert, soll", [(-5, 30), (0, 30), ("", 30), ("viel", 30), (None, 30), (7, 7), (99999, 3650)])
def test_gespeicherte_unsinnige_frist_loescht_das_protokoll_nicht(relay, monkeypatch, wert, soll):  # noqa: F811
    """Der Wert kann aus einem Backup oder einer älteren Fassung stammen, an der Prüfung beim Speichern vorbei."""
    import mail_audit
    import settings_store
    monkeypatch.setitem(settings_store._data, "LOG_RETENTION_DAYS", wert)
    assert mail_audit.aufbewahrung_tage() == soll


def test_uebersicht_nennt_den_namen_des_geraets(seite):  # noqa: F811
    import mail_audit
    import relay_hosts
    relay_hosts.speichern("192.0.2.10", kommentar="Drucker <b>EG</b>")
    for q in ("192.0.2.10", "192.0.2.99"):
        mail_audit.log_event(sender="a@firma.example", recipients=["b@firma.example"], subject="Scan", message_id=q, action="relay", quelle=q)
    s = seite("/")
    s.wait_for_selector("#ereignis-body code")
    zeilen = s.locator("#ereignis-body tr").all_text_contents()
    assert sum("Drucker <b>EG</b>" in z for z in zeilen) == 1 and s.locator("#ereignis-body b").count() == 0


def test_geraeteseite_sagt_was_am_geraet_einzustellen_ist(client):  # noqa: F811
    text = client.get("/relay").text
    i = text.index('id="am-geraet"')
    assert "STARTTLS" in text[i:i + 1200] and "Anmeldung: keine" in text[i:i + 1200]


def test_einrichtung_ueberschreibt_kein_vorhandenes_geraet(seite):  # noqa: F811
    import relay_hosts
    relay_hosts.speichern("192.0.2.10", kommentar="Warenwirtschaft", extern=True)
    s = seite("/einrichtung")
    s.evaluate("""() => { document.getElementById('neu-ip').value = '192.0.2.10'; document.getElementById('neu-kommentar').value = 'Kopierer';
      return geraetHinzufuegen(document.getElementById('neu-kommentar').closest('.wizard-step').querySelector('[onclick^="geraetHinzufuegen"]')); }""")
    assert "Warenwirtschaft" in s.text_content("#neu-result")
    assert relay_hosts.host("192.0.2.10")["kommentar"] == "Warenwirtschaft"


@pytest.mark.parametrize("ip", ["0.0.0.0", "::", "224.0.0.1", "255.255.255.255", "bloedsinn"])
def test_nur_adressen_einzelner_geraete(client, ip):  # noqa: F811
    import relay_hosts
    r = client.post("/api/relay/geraet", json={"ip": ip, "neu": True}, headers={"origin": "https://testserver"})
    assert r.status_code == 400 and "gültige IP-Adresse" in r.json()["error"] and relay_hosts.host(ip) is None
