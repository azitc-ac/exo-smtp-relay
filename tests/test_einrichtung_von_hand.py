"""Assistent ohne Microsoft-Anmeldung: bis zum Ende begehbar, und die Übersicht ist vorher erreichbar."""
import pytest

import settings_store
from test_oberflaeche import _anmelden, client  # noqa: F401
from webui.routen.einrichtung import offene_schritte

HAND = {"password_ok": True, "hostname": "relay.example.org", "dns": {"ok": True}, "tls": {"vorhanden": True, "fehler": ""},
        "geraete": 1, "von_hand": True, "rueckweg_da": True, "adressen_da": True, "connector_von_hand": True}


def test_von_hand_wird_die_einrichtung_fertig():
    assert offene_schritte(HAND) == []


@pytest.mark.parametrize("fehlt,schritt", [("rueckweg_da", 3), ("adressen_da", 3), ("connector_von_hand", 4)])
def test_was_fehlt_haelt_den_schritt_offen(fehlt, schritt):
    assert offene_schritte({**HAND, fehlt: False}) == [schritt]


def test_ohne_die_wahl_zaehlt_die_handarbeit_nicht():
    """Der Haken allein darf Schritt 4 nicht erledigen, wenn der Weg über die App gewählt ist."""
    assert offene_schritte({**HAND, "von_hand": False}) == [3, 4]


def test_587_mit_oauth_braucht_keinen_connector():
    assert offene_schritte({**HAND, "connector_von_hand": False, "ohne_connector": True}) == []


def test_app_des_assistenten_geht_vor(client):  # noqa: F811
    _anmelden(client)
    settings_store.update({"EINRICHTUNG_VON_HAND": True, "AZURE_APP_CREATED": True})
    assert client.get("/api/setup/status").json()["von_hand"] is False


def test_weg_durch_den_assistenten(client):  # noqa: F811
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.example.org"})
    seite = client.get("/einrichtung").text
    assert 'id="hand-waehlen"' in seite and 'id="hand-smarthost"' not in seite
    assert client.post("/api/setup/von-hand", json={"an": True}).json()["ok"]
    seite = client.get("/einrichtung").text
    assert 'id="hand-smarthost"' in seite and "Jetzt anmelden" not in seite and "New-InboundConnector" in seite
    assert client.post("/api/einstellungen", json={"EXO_SMARTHOST": "contoso-com.mail.protection.outlook.com",
                                                   "ADRESSEN_ZUSAETZLICH": "@example.org"}).json()["ok"]
    assert 3 not in client.get("/api/setup/status").json()["offene_schritte"]
    assert 4 in client.get("/api/setup/status").json()["offene_schritte"]
    client.post("/api/setup/von-hand", json={"connector": True})
    assert 4 not in client.get("/api/setup/status").json()["offene_schritte"]


@pytest.mark.parametrize("daten", [{}, {"an": "ja"}, {"connector": 1}, ["an"]])
def test_unbrauchbare_angaben(client, daten):  # noqa: F811
    _anmelden(client)
    assert client.post("/api/setup/von-hand", json=daten).status_code == 400


def test_befehl_ist_literal_und_je_variante_richtig(monkeypatch):
    import exo_setup
    monkeypatch.setattr(exo_setup, "connector_name", lambda: "O'Neil $(whoami) - Inbound")
    am_zert = exo_setup.connector_befehl("relay.example.org", True)
    assert "-Name 'O''Neil $(whoami) - Inbound'" in am_zert
    assert "-RequireTls $true -TlsSenderCertificateName 'relay.example.org'" in am_zert and "IPS" not in am_zert
    an_ip = exo_setup.connector_befehl("relay.example.org", False)
    assert "-SenderIPAddresses {IPS} -RequireTls $false" in an_ip and "TlsSender" not in an_ip


def test_uebersicht_vor_dem_abschluss(client):  # noqa: F811
    _anmelden(client)
    assert client.get("/", follow_redirects=False).headers["location"] == "/einrichtung"
    r = client.get("/uebersicht", follow_redirects=False)
    assert r.status_code == 200 and 'id="db-einrichtung-offen"' in r.text and 'id="ereignis-body"' in r.text
    settings_store.update({"SETUP_COMPLETE": True})
    for pfad in ("/", "/uebersicht"):
        assert 'id="db-einrichtung-offen"' not in client.get(pfad).text
    assert '<a href="/uebersicht" class="active">' in client.get("/").text


def test_schritt_sechs_nennt_das_fehlende_zertifikat_vorher(client):  # noqa: F811
    _anmelden(client)
    assert 'id="abschluss-braucht-zertifikat"' in client.get("/einrichtung").text
