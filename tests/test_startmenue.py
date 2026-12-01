"""Startmenü-Link folgt dem, was die Oberfläche ausliefert (seit 0.2.67).

Ohne Zertifikat http://localhost:<Port>/, mit Zertifikat https://<Name im Zertifikat>:<Port>/ —
nie ein Name, den das Zertifikat nicht trägt. Abnahme 0.2.66-beta: Der Link zeigte auf den
Rechnernamen, das Let's-Encrypt-Zertifikat trug nur relay.azitc.org → Warnseite, und die
Aktualisierungsseite hing nach dem Neustart an „Failed to fetch“.
"""
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

import zert_hilfe  # noqa: E402


@pytest.fixture
def link(tmp_path, monkeypatch, einstellungen):
    import config
    import startmenue
    p = tmp_path / "EXO SMTP Relay.url"
    monkeypatch.setattr(startmenue, "_pfad", lambda: p)
    monkeypatch.setattr(startmenue.sys, "platform", "win32")
    monkeypatch.setattr(config, "WEBUI_PORT", 8443)
    monkeypatch.setattr(config, "SMTP_TLS_CERT", str(tmp_path / "cert.pem"))
    monkeypatch.setattr(config, "SMTP_TLS_KEY", str(tmp_path / "key.pem"))
    einstellungen["LE_DOMAIN"] = ""
    return p


def _url(p: Path) -> str:
    return p.read_bytes().decode().split("URL=", 1)[1].strip()


def test_ohne_installer_link_passiert_nichts(link):
    import startmenue
    assert startmenue.aktualisieren() is False and not link.exists()


def test_ohne_zertifikat_localhost_ueber_http(link):
    import startmenue
    link.write_bytes(b"[InternetShortcut]\r\nURL=https://SRV2:8443/\r\n")
    assert startmenue.aktualisieren() is True
    assert _url(link) == "http://localhost:8443/"
    assert startmenue.aktualisieren() is False, "unverändert: nicht neu schreiben"


def test_mit_zertifikat_der_hostname_im_zertifikat(link, einstellungen):
    import startmenue
    zert_hilfe.ablegen("relay.firma.de")
    link.write_bytes(b"[InternetShortcut]\r\nURL=http://localhost:8443/\r\n")
    assert startmenue.aktualisieren() is True
    assert _url(link) == "https://relay.firma.de:8443/"


def test_nie_ein_name_ausserhalb_des_zertifikats(link, einstellungen, monkeypatch):
    """Genau der Fall der Abnahme: Hostname und Rechnername stehen NICHT im Zertifikat."""
    import startmenue
    einstellungen["PUBLIC_HOSTNAME"] = "anders.firma.de"
    monkeypatch.setattr("socket.gethostname", lambda: "relay-manuell")
    zert_hilfe.ablegen("relay.azitc.org")
    link.write_bytes(b"[InternetShortcut]\r\nURL=https://relay-manuell:8443/\r\n")
    startmenue.aktualisieren()
    assert _url(link) == "https://relay.azitc.org:8443/"


def test_le_domain_wenn_der_hostname_nicht_im_zertifikat_steht(link, einstellungen):
    import startmenue
    einstellungen["PUBLIC_HOSTNAME"] = "intern.firma.local"
    einstellungen["LE_DOMAIN"] = "*.firma.de, mail.firma.de"
    zert_hilfe.ablegen("*.firma.de", "mail.firma.de")
    link.write_bytes(b"x")
    startmenue.aktualisieren()
    assert _url(link) == "https://mail.firma.de:8443/"


def test_port_443_ohne_angabe(link, monkeypatch):
    import config
    import startmenue
    monkeypatch.setattr(config, "WEBUI_PORT", 443)
    zert_hilfe.ablegen("relay.firma.de")
    assert startmenue.ziel_url() == "https://relay.firma.de/"


def test_hostname_aendern_schreibt_den_link_nicht_mehr():
    """Der Link hängt am Zertifikat, nicht am eingetragenen Namen — er wird beim Start nachgeführt
    (main), nicht beim Speichern (bis 0.2.66 settings_store.update)."""
    src = (WURZEL / "app" / "settings_store.py").read_text(encoding="utf-8")
    assert "startmenue" not in src
    main_py = (WURZEL / "app" / "main.py").read_text(encoding="utf-8")
    assert main_py.index("tls_cert.altlast_entfernen()") < main_py.index("startmenue.aktualisieren()")
