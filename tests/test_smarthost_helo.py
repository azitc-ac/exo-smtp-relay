"""Das Relay meldet sich bei Exchange mit dem Hostnamen aus Schritt 2 (Klicktest Lauf 3 M13,
03.12.2026): Vorher stand der interne Windows-Name („relay-manuell.home.local“) als
„Received: from …“ in jeder zugestellten Mail, obwohl das Zertifikat und die eigene
Received-Zeile den eingestellten Namen tragen.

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
    ctl = Controller(m, hostname="127.0.0.1", port=port)   # ohne TLS: STARTTLS scheitert NACH dem EHLO
    ctl.start()
    einstellungen.update({"EXO_SMARTHOST": "127.0.0.1", "EXO_PORT": port, "SUBMIT_HOST": "127.0.0.1",
                          "SUBMIT_PORT": port, "SUBMIT_USER": "konto@firma.de", "SUBMIT_PASSWORD": "x",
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
            smarthost.send("a@firma.de", ["b@firma.de"], b"Subject: x\r\n\r\nx\r\n")
        smarthost.verbindungstest()


def test_jeder_weg_meldet_sich_mit_dem_eingestellten_hostnamen(server):
    import smarthost
    m, einstellungen = server
    _alle_wege(smarthost, einstellungen)
    assert len(m.helo) == 4, m.helo
    assert set(m.helo) == {NAME}, m.helo


def test_ohne_hostnamen_bleibt_es_beim_rechnernamen(server):
    import smarthost
    m, einstellungen = server
    einstellungen.update({"PUBLIC_HOSTNAME": "  "})
    _alle_wege(smarthost, einstellungen)
    # smtplibs eigener Rückfall (getfqdn nur mit Punkt, sonst „[127.0.0.1]“ — so im Container auf der VM)
    import smtplib
    assert len(m.helo) == 4 and set(m.helo) == {smtplib.SMTP().local_hostname}, m.helo


def test_nur_verbinden_oeffnet_smtp_verbindungen():
    treffer = [f"{p.relative_to(APP)}:{n}" for p in APP.rglob("*.py")
               for n, z in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
               if re.search(r"smtplib\.SMTP(_SSL)?\(", z)]
    assert treffer == ["smarthost.py:53"], treffer
