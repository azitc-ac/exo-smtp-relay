"""Das Relay meldet sich bei Exchange mit dem Hostnamen aus Schritt 2. Sonst stünde der interne
Windows-Name (etwa „relay.home.local“) als „Received: from …“ in jeder zugestellten Mail, obwohl
das Zertifikat und die eigene Received-Zeile den eingestellten Namen tragen.

Geprüft an einem echten SMTP-Server, der das EHLO mitschreibt, über JEDEN Weg nach außen
(Zustellung und Verbindungstest, smarthost und submit). Zusätzlich die Struktur: Nur
`smarthost.verbinden` darf eine SMTP-Verbindung öffnen, damit ein neuer Weg den Namen nicht vergisst.
"""
import re
import socket
import sys
from pathlib import Path

import pytest
from aiosmtpd.controller import Controller

APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))

NAME = "relay-klick.example.org"


def _freier_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Mitschrift:
    def __init__(self):
        self.helo = []

    async def handle_EHLO(self, server, session, envelope, hostname, responses):
        self.helo.append(hostname)
        session.host_name = hostname
        return responses


@pytest.fixture
def server(einstellungen, monkeypatch):
    import smarthost
    m = _Mitschrift()
    port = _freier_port()
    ctl = Controller(m, hostname="127.0.0.1", server_hostname="localhost", port=port)   # ohne TLS: STARTTLS scheitert NACH dem EHLO
    ctl.start()
    einstellungen.update({"EXO_SMARTHOST": "127.0.0.1", "EXO_PORT": port, "SUBMIT_HOST": "127.0.0.1",
                          "SUBMIT_PORT": port, "SUBMIT_USER": "konto@firma.at", "SUBMIT_PASSWORD": "x",
                          "PUBLIC_HOSTNAME": NAME})
    monkeypatch.setattr(smarthost, "_acquire_oauth_token", lambda: None)
    try:
        yield m, einstellungen
    finally:
        ctl.stop()


def _alle_wege(smarthost, einstellungen):
    for modus in ("smarthost", "submit"):
        einstellungen.update({"EXO_SUBMIT_MODE": modus})
        with pytest.raises(Exception):
            smarthost.send("a@firma.at", ["b@firma.at"], b"Subject: x\r\n\r\nx\r\n")
        smarthost.verbindungstest()


def test_jeder_weg_meldet_sich_mit_dem_eingestellten_hostnamen(server):
    import smarthost
    m, einstellungen = server
    _alle_wege(smarthost, einstellungen)
    assert len(m.helo) == 4, m.helo
    assert set(m.helo) == {NAME}, m.helo


def test_ohne_hostnamen_bleibt_es_beim_rechnernamen(server, monkeypatch):
    import smarthost
    import socket

    def verboten(*a, **k):
        raise AssertionError("socket.getfqdn() aufgerufen — wartet bei langsamem DNS bis zu 35 s")
    monkeypatch.setattr(socket, "getfqdn", verboten)
    m, einstellungen = server
    einstellungen.update({"PUBLIC_HOSTNAME": "  "})
    _alle_wege(smarthost, einstellungen)
    # Rückfall: Rechnername mit Punkt, sonst „[127.0.0.1]“ (etwa im Container) — ohne DNS-Frage
    assert len(m.helo) == 4 and set(m.helo) == {smarthost.rechnername()}, m.helo


def test_nur_verbinden_oeffnet_smtp_verbindungen():
    treffer = [f"{p.relative_to(APP)}:{n}" for p in APP.rglob("*.py")
               for n, z in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
               if re.search(r"smtplib\.SMTP(_SSL)?\(", z)]
    assert [t.split(":")[0] for t in treffer] == ["smarthost.py"], treffer
