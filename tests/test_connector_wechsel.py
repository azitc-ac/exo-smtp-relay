"""Der Inbound-Connector-Skript wechselt sauber zwischen Adress- und Zertifikatsvariante."""
import re
from pathlib import Path

import pytest

from test_oberflaeche import _anmelden, client  # noqa: F401  (Fixture)

SKRIPT = Path(__file__).resolve().parent.parent / "app" / "scripts" / "setup_relay_connector.ps1"


def test_zertifikatsvariante_raeumt_alte_adressen_ab():
    text = SKRIPT.read_text(encoding="utf-8-sig")
    block = re.search(r"aktualisiere \(Zertifikatsvariante\)\"\s*(.*?)\}\s*else", text, re.S).group(1)
    assert "-SenderIPAddresses $null" in block, "sonst bleibt nach einem Wechsel Adresse UND Zertifikatsname stehen"


def test_adressvariante_raeumt_den_zertifikatsnamen_ab():
    text = SKRIPT.read_text(encoding="utf-8-sig")
    block = re.search(r"aktualisiere \(Adressvariante\)\"\s*(.*?)\}\s*else", text, re.S).group(1)
    assert "-TlsSenderCertificateName $null" in block


# ── Umstellen von der IP auf das Zertifikat nur mit Bestätigung ──────────────

@pytest.fixture
def exo(monkeypatch):
    """Einrichtung mit Connector an der IP; liefert die Aufrufe des Skripts."""
    import exo_setup
    import settings_store
    import tls_cert
    aufrufe = []
    monkeypatch.setattr(settings_store, "_data", {**settings_store.DEFAULTS, "CLIENT_ID": "x", "TENANT_DOMAIN": "firma.at",
                                                  "EXO_CONNECTOR_LAUF": {"ips": ["198.51.100.7"], "hostname": "relay.firma.at"}})
    monkeypatch.setattr(settings_store, "_save", lambda *a, **k: None)
    monkeypatch.setattr(exo_setup, "_voraussetzungen", lambda: (True, ""))
    monkeypatch.setattr(exo_setup, "_run", lambda args: aufrufe.append(args) or {"ok": True, "output": ""})
    monkeypatch.setattr(tls_cert, "info", lambda *a, **k: {"vorhanden": True, "ca_signiert": True, "oeffentlich": False})
    return exo_setup, aufrufe


def test_leeres_feld_loescht_die_ip_nicht(exo):
    exo_setup, aufrufe = exo
    r = exo_setup.connector_einrichten("relay.firma.at", [])
    assert not r["ok"] and "198.51.100.7" in r["output"] and aufrufe == []
    assert exo_setup.connector_ips() == ["198.51.100.7"]


def test_bestaetigter_wechsel_und_nachziehen_mit_ip_gehen(exo):
    exo_setup, aufrufe = exo
    assert exo_setup.connector_einrichten("relay.firma.at", ["198.51.100.7"])["ok"]
    assert "198.51.100.7" in aufrufe[-1]
    assert exo_setup.connector_einrichten("relay.firma.at", [], ip_entfernen=True)["ok"]
    assert "-SenderIPAddresses" not in aufrufe[-1] and exo_setup.connector_ips() == []
    assert exo_setup.connector_einrichten("relay.firma.at", [])["ok"], "schon am Zertifikat erkannt: keine Rückfrage"


@pytest.mark.parametrize("pfad, seite", [("/api/setup/connector", "/einrichtung"), ("/api/exo/connector", "/einstellungen")])
def test_routen_und_seiten(exo, client, pfad, seite):  # noqa: F811
    _anmelden(client)
    import settings_store
    settings_store._data.update({"PUBLIC_HOSTNAME": "relay.firma.at", "AZURE_APP_CREATED": True, "EXO_CONNECTOR_CREATED": True,
                                 "EXO_CONNECTOR_LAUF": {"ips": ["198.51.100.7"], "hostname": "relay.firma.at"}, "CLIENT_ID": "x",
                                 "TENANT_DOMAIN": "firma.at"})
    assert 'value="198.51.100.7" data-bisher="198.51.100.7"' in client.get(seite).text
    assert client.post(pfad, json={"sender_ips": ""}).json()["ok"] is False and exo[1] == []
    assert client.post(pfad, json={"sender_ips": "", "ip_entfernen": "ja"}).json()["ok"] is False, "nur ein echtes true bestätigt"
    assert client.post(pfad, json={"sender_ips": "", "ip_entfernen": True}).json()["ok"] is True
