"""Rückweg: Wartezeiten nach RFC 5321 4.5.3.2 — die Antwort auf das Ende der Daten wartet bis zu 10 Minuten."""
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

import smarthost  # noqa: E402


class _Sock:
    def __init__(self):
        self.zeiten = []

    def settimeout(self, s):
        self.zeiten.append(s)


class _Smtp:
    """Zeichnet auf, mit welcher Wartezeit der Socket beim jeweiligen Schritt steht."""

    def __init__(self):
        self.sock = _Sock()
        self.bei = {}

    def data(self, msg):
        self.bei["data"] = self.sock.zeiten[-1]
        return 250, b"2.6.0 Queued mail for delivery"

    def sendmail(self, von, an, inhalt):
        self.bei["vor_data"] = self.sock.zeiten[-1]
        self.data(inhalt)
        return {}


def test_rfc_werte():
    assert smarthost.BEFEHL_WARTE_S >= 300, "MAIL/RCPT: 5 Minuten"
    assert smarthost.DATA_ENDE_WARTE_S >= 600, "Antwort nach DATA: 10 Minuten"


def test_daten_ende_wartet_zehn_minuten_befehle_fuenf():
    smtp = _Smtp()
    antwort, abgelehnt = smarthost._uebergeben(smtp, "a@example.org", ["b@example.net"], b"x")
    assert smtp.bei["vor_data"] == smarthost.BEFEHL_WARTE_S
    assert smtp.bei["data"] == smarthost.DATA_ENDE_WARTE_S
    assert antwort.startswith("250") and abgelehnt == {}


def test_daten_ende_wartet_auch_wenn_der_socket_fehlt():
    smtp = _Smtp()
    smtp.sock = None
    smtp.data = lambda msg: (250, b"ok")
    smtp.sendmail = lambda von, an, inhalt: smtp.data(inhalt) and {}
    antwort, _ = smarthost._uebergeben(smtp, "a@example.org", ["b@example.net"], b"x")
    assert antwort.startswith("250")


# ── Zeitüberschreitung NACH dem Datenende wird erkannt (und sonst nichts) ────

import smtplib  # noqa: E402

import pytest  # noqa: E402


class _SmtpMitAntworten:
    """Wie smtplib.data(): erste Antwort auf DATA, dann der Inhalt, zweite Antwort auf das Datenende."""

    def __init__(self, scheitert_bei):
        self.sock = _Sock()
        self.scheitert_bei = scheitert_bei
        self.n = 0

    def getreply(self):
        self.n += 1
        if self.n == self.scheitert_bei:
            try:
                raise TimeoutError("The read operation timed out")
            except TimeoutError as e:
                raise smtplib.SMTPServerDisconnected(f"Connection unexpectedly closed: {e}")
        return 250, b"ok"

    def data(self, msg):
        self.getreply()
        return self.getreply()

    def sendmail(self, von, an, inhalt):
        self.data(inhalt)
        return {}


def test_timeout_auf_die_antwort_nach_dem_datenende_ist_zeitueberschreitung_nach_data():
    smtp = _SmtpMitAntworten(scheitert_bei=2)
    with pytest.raises(smarthost.ZeitueberschreitungNachDaten):
        smarthost._uebergeben(smtp, "a@example.org", ["b@example.net"], b"x")


def test_timeout_vor_dem_datenende_bleibt_ein_gewoehnlicher_fehler():
    smtp = _SmtpMitAntworten(scheitert_bei=1)
    with pytest.raises(smtplib.SMTPServerDisconnected) as e:
        smarthost._uebergeben(smtp, "a@example.org", ["b@example.net"], b"x")
    assert not isinstance(e.value, smarthost.ZeitueberschreitungNachDaten)
